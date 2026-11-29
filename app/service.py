from datetime import date, datetime, timedelta, timezone
from threading import Lock

from app.db import insert, select

MIN_READING_DATE = date(1970, 1, 1)
MAX_READING_DATE = date(2149, 6, 6)
DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"

write_lock = Lock()


class NotFound(Exception):
    pass


def _next_timestamp(previous=None):
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    if previous:
        now = max(now, datetime.fromisoformat(previous) + timedelta(seconds=1))
    return now.strftime(DATETIME_FORMAT)


def _user_row(user_id, columns):
    rows = select(
        f"SELECT {columns} FROM dim_users FINAL WHERE id = {{user_id:UInt64}}",
        user_id=user_id,
    )
    if not rows:
        raise NotFound
    return rows[0]


def _require_realty(realty_id):
    if not select("SELECT id FROM dim_realty WHERE id = {realty_id:UInt64}", realty_id=realty_id):
        raise NotFound


def get_user(user_id):
    return _user_row(user_id, "id, fio, phone, phone_prev")


def update_user(user_id, changes):
    with write_lock:
        row = _user_row(user_id, "id, fio, phone, phone_prev, created_at, updated_at")
        if "phone" in changes and row["phone"] != changes["phone"]:
            row["phone_prev"] = row["phone"]
        row.update(changes, updated_at=_next_timestamp(row["updated_at"]))
        insert("dim_users", row)


def get_realty(realty_id):
    rows = select(
        """SELECT id, address, square, type, number, rooms, floor, porch
           FROM dim_realty WHERE id = {realty_id:UInt64}""",
        realty_id=realty_id,
    )
    if not rows:
        raise NotFound
    return rows[0]


def add_reading(realty_id, reading_date, reading):
    with write_lock:
        row = select(
            """
            SELECT
                EXISTS(SELECT 1 FROM dim_realty WHERE id = {realty_id:UInt64})
                    AND EXISTS(SELECT 1 FROM dim_users WHERE id = {user_id:UInt64})
                    AND EXISTS(SELECT 1 FROM dim_gauges WHERE id = {gauge_id:UInt64})
                    AND EXISTS(SELECT 1 FROM dim_tariffs WHERE id = {tariff_id:UInt64})
                    AS found,
                (SELECT maxOrNull(created_at) FROM fact_meter_readings
                 WHERE realty_id = {realty_id:UInt64} AND reading_date = {reading_date:Date})
                    AS previous
            """,
            realty_id=realty_id,
            user_id=reading["user_id"],
            gauge_id=reading["gauge_id"],
            tariff_id=reading["tariff_id"],
            reading_date=reading_date,
        )[0]
        if not row["found"]:
            raise NotFound
        insert(
            "fact_meter_readings",
            reading | {"realty_id": realty_id, "created_at": _next_timestamp(row["previous"])},
        )


def list_readings(realty_id, start, end):
    _require_realty(realty_id)
    readings = []
    if start <= MAX_READING_DATE and end >= MIN_READING_DATE:
        readings = select(
            """SELECT reading_date, user_id, tariff_id, gauge_id, day_kw, night_kw
               FROM fact_meter_readings FINAL
               WHERE realty_id = {realty_id:UInt64} AND reading_date BETWEEN {start:Date} AND {end:Date}
               ORDER BY reading_date""",
            realty_id=realty_id, start=max(start, MIN_READING_DATE), end=min(end, MAX_READING_DATE),
        )
    return {"readings": readings, "count": len(readings)}


def list_invoices(realty_id, limit, offset):
    _require_realty(realty_id)
    rows = select(
        """SELECT tariff_id, gauge_id, day_kw, night_kw, price, deadline, created_at
           FROM fact_invoice WHERE realty_id = {realty_id:UInt64} ORDER BY created_at DESC""",
        realty_id=realty_id,
    )
    return {"invoices": rows[offset : offset + limit], "count": len(rows)}


def get_tariff(on):
    moment = f"{on} 00:00:00"
    tariffs = select(
        """SELECT id, name, price_day_kwph, price_night_kwph, valid_from, valid_to
           FROM dim_tariffs FINAL
           WHERE toString(valid_from) <= {moment:String} AND {moment:String} < toString(valid_to)
           ORDER BY valid_from DESC, id LIMIT 1""",
        moment=moment,
    )
    if not tariffs:
        raise NotFound
    return tariffs[0]


def install_gauge(realty_id, gauge_id):
    with write_lock:
        found = select(
            """
            SELECT EXISTS(SELECT 1 FROM dim_realty WHERE id = {realty_id:UInt64})
                AND EXISTS(SELECT 1 FROM dim_gauges WHERE id = {gauge_id:UInt64}) AS found
            """,
            realty_id=realty_id, gauge_id=gauge_id,
        )[0]["found"]
        if not found:
            raise NotFound
        active = select(
            """SELECT gauge_id, realty_id, created_at, sign, version
               FROM fact_gauge_bindings FINAL WHERE realty_id = {realty_id:UInt64} AND sign = 1
               ORDER BY version DESC LIMIT 1""",
            realty_id=realty_id,
        )
        version = active[0]["version"] + 1 if active else 1
        replacement = {
            "gauge_id": gauge_id,
            "realty_id": realty_id,
            "created_at": _next_timestamp(),
            "sign": 1,
            "version": version,
        }
        rows = [active[0] | {"sign": -1}] if active else []
        insert("fact_gauge_bindings", *rows, replacement)
