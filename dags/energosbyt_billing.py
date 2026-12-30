import logging
from contextlib import closing
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import clickhouse_connect
from airflow.exceptions import AirflowException
from airflow.sdk import Connection, dag, get_current_context, task

MOSCOW = ZoneInfo("Europe/Moscow")
logger = logging.getLogger(__name__)

REFRESH = """
INSERT INTO mart_billing_dist (billing_month, realty_id, address, charged, paid, debt)
SETTINGS insert_distributed_sync = 1, insert_quorum = 2
SELECT
    toDate(%(month)s), i.realty_id, r.address,
    sum(i.charged), sum(p.paid),
    toInt64(sum(i.charged)) - toInt64(sum(p.paid))
FROM (
    SELECT realty_id, deadline, sum(price) AS charged
    FROM fact_invoice_dist
    WHERE deadline >= %(deadline_start)s AND deadline < %(deadline_end)s
    GROUP BY realty_id, deadline
) AS i
GLOBAL LEFT JOIN (
    SELECT realty_id, invoice_deadline, sum(price) AS paid
    FROM fact_payments_dist
    WHERE invoice_deadline >= %(deadline_start)s AND invoice_deadline < %(deadline_end)s
    GROUP BY realty_id, invoice_deadline
) AS p ON i.realty_id = p.realty_id AND i.deadline = p.invoice_deadline
GLOBAL LEFT JOIN dim_realty_dist AS r ON i.realty_id = r.id
GROUP BY i.realty_id, r.address
"""

VALIDATE = """
SELECT mart.rows, mart.charged, mart.paid, invoices.objects, invoices.charged
FROM (
    SELECT count() AS rows, sum(charged) AS charged, sum(paid) AS paid
    FROM mart_billing_dist WHERE billing_month = %(month)s
) AS mart
CROSS JOIN (
    SELECT uniqExact(realty_id) AS objects, sum(price) AS charged
    FROM fact_invoice_dist
    WHERE deadline >= %(deadline_start)s AND deadline < %(deadline_end)s
) AS invoices
"""

ORPHANS = """
FROM fact_payments_dist AS p
GLOBAL LEFT ANTI JOIN (
    SELECT realty_id, deadline
    FROM fact_invoice_dist
    WHERE deadline >= %(deadline_start)s AND deadline < %(deadline_end)s
) AS i ON p.realty_id = i.realty_id AND p.invoice_deadline = i.deadline
WHERE p.invoice_deadline >= %(deadline_start)s AND p.invoice_deadline < %(deadline_end)s
"""


def warehouse():
    connection = Connection.get("energosbyt_ch")
    return closing(
        clickhouse_connect.get_client(
            host=connection.host,
            port=connection.port,
            username=connection.login,
            password=connection.password or "",
            database=connection.schema,
        )
    )


def billing_window(month):
    start = date.fromisoformat(month)
    deadline_start = (start + timedelta(days=32)).replace(day=1)
    deadline_end = (deadline_start + timedelta(days=32)).replace(day=1)
    return {"month": start, "deadline_start": deadline_start, "deadline_end": deadline_end}


def drop_month(client, table, month):
    partition = date.fromisoformat(month).strftime("%Y%m")
    client.command(
        f"ALTER TABLE {table} ON CLUSTER energosbyt DROP PARTITION {partition} SETTINGS alter_sync = 2"
    )


@task
def refresh_billing_month():
    interval_start = get_current_context()["data_interval_start"]
    month = interval_start.astimezone(MOSCOW).date().replace(day=1).isoformat()
    with warehouse() as client:
        drop_month(client, "mart_billing", month)
        client.command(REFRESH, parameters=billing_window(month))
    return month


@task
def validate_billing(month):
    window = billing_window(month)
    with warehouse() as client:
        rows, charged, paid, fact_objects, fact_charged = client.query(
            VALIDATE, parameters=window
        ).first_row
        if rows != fact_objects or charged != fact_charged:
            raise AirflowException(
                f"{month}: витрина rows={rows}, charged={charged}. "
                f"факт objects={fact_objects}, charged={fact_charged}"
            )
        orphans = client.query("SELECT count() " + ORPHANS, parameters=window).first_row[0]
    return {"month": month, "charged": charged, "paid": paid, "orphans": orphans}


@task.branch
def pick_path(result):
    return "quarantine" if result["orphans"] else "publish"


@task
def quarantine(result):
    month = result["month"]
    with warehouse() as client:
        drop_month(client, "bad_payments", month)
        client.command(
            """
            INSERT INTO bad_payments_dist
                (realty_id, user_id, price, invoice_deadline, created_at, quarantined_at)
            SETTINGS insert_distributed_sync = 1, insert_quorum = 2
            SELECT p.realty_id, p.user_id, p.price, p.invoice_deadline, p.created_at, now()
            """ + ORPHANS,
            parameters=billing_window(month),
        )
    return result


@task
def publish(result):
    month = result["month"]
    with warehouse() as client:
        drop_month(client, "bad_payments", month)
    logger.info("Витрина за %s опубликована", month)
    return result


@task(trigger_rule="none_failed_min_one_success")
def summary(validation, published, quarantined):
    result = quarantined if validation["orphans"] else published
    logger.info(
        "Месяц %s, начислено %s, оплачено %s, сирот %s",
        result["month"], result["charged"], result["paid"], result["orphans"],
    )
    return result


@dag(
    dag_id="energosbyt_billing",
    schedule="0 3 11 * *",
    start_date=datetime(2023, 11, 1, tzinfo=MOSCOW),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(seconds=15)},
)
def billing():
    month = refresh_billing_month()
    result = validate_billing(month)
    branch = pick_path(result)
    quarantined = quarantine(result)
    published = publish(result)
    branch >> [quarantined, published]
    summary(result, published, quarantined)


energosbyt_billing = billing()
