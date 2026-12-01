from datetime import date

from app.db import select

MIN_READING_DATE = date(1970, 1, 1)
MAX_READING_DATE = date(2149, 6, 6)


class NotFound(Exception):
    pass


def _require_realty(realty_id):
    if not select("SELECT id FROM dim_realty_dist WHERE id = {realty_id:UInt64}", realty_id=realty_id):
        raise NotFound


def get_user(user_id):
    rows = select(
        """SELECT id, fio, phone, phone_prev FROM dim_users_dist FINAL
           WHERE id = {user_id:UInt64}""",
        user_id=user_id,
    )
    if not rows:
        raise NotFound
    return rows[0]


def get_realty(realty_id):
    rows = select(
        """SELECT id, address, square, type, number, rooms, floor, porch
           FROM dim_realty_dist WHERE id = {realty_id:UInt64}""",
        realty_id=realty_id,
    )
    if not rows:
        raise NotFound
    return rows[0]


def list_readings(realty_id, start, end):
    _require_realty(realty_id)
    readings = []
    if start <= MAX_READING_DATE and end >= MIN_READING_DATE:
        readings = select(
            """SELECT reading_date, user_id, tariff_id, gauge_id, day_kw, night_kw
               FROM fact_meter_readings_dist FINAL
               WHERE realty_id = {realty_id:UInt64} AND reading_date BETWEEN {start:Date} AND {end:Date}
               ORDER BY reading_date""",
            realty_id=realty_id, start=max(start, MIN_READING_DATE), end=min(end, MAX_READING_DATE),
        )
    return {"readings": readings, "count": len(readings)}


def list_invoices(realty_id, limit, offset):
    _require_realty(realty_id)
    rows = select(
        """SELECT tariff_id, gauge_id, day_kw, night_kw, price, deadline, created_at
           FROM fact_invoice_dist WHERE realty_id = {realty_id:UInt64} ORDER BY created_at DESC""",
        realty_id=realty_id,
    )
    return {"invoices": rows[offset : offset + limit], "count": len(rows)}


def get_tariff(on):
    moment = f"{on} 00:00:00"
    tariffs = select(
        """SELECT id, name, price_day_kwph, price_night_kwph, valid_from, valid_to
           FROM dim_tariffs_dist FINAL
           WHERE toString(valid_from) <= {moment:String} AND {moment:String} < toString(valid_to)
           ORDER BY valid_from DESC, id LIMIT 1""",
        moment=moment,
    )
    if not tariffs:
        raise NotFound
    return tariffs[0]


def list_payments(realty_id, limit, offset):
    _require_realty(realty_id)
    return select(
        """
        SELECT
            (SELECT count() FROM fact_payments_dist WHERE realty_id = {realty_id:UInt64}) AS count,
            (
                SELECT arrayReverseSort(payment -> (payment.created_at, payment.invoice_deadline, payment.price),
                    groupArray(CAST((price, invoice_deadline, created_at),
                        'Tuple(price UInt64, invoice_deadline Date, created_at DateTime)')))
                FROM (
                    SELECT price, invoice_deadline, created_at
                    FROM fact_payments_dist WHERE realty_id = {realty_id:UInt64}
                    ORDER BY created_at DESC, invoice_deadline DESC, price DESC
                    LIMIT {limit:UInt64} OFFSET {offset:UInt64}
                )
            ) AS payments
        SETTINGS output_format_json_named_tuples_as_objects = 1
        """,
        realty_id=realty_id,
        limit=limit,
        offset=offset,
    )[0]
