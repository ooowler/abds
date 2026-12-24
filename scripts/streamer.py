import csv
import json
import os
import signal
from collections import defaultdict
from datetime import date
from functools import partial
from pathlib import Path
from threading import Event

from confluent_kafka import Producer

from scripts.generate import DATA, DAY, END, START, daily_usage

CHECKPOINT = Path("streamer-state/next-date")


def add_message(batch, flow, realty_id, event):
    shard = (realty_id - 1) % 3 + 1
    batch[f"{flow}_shard{shard}"].append({"value": json.dumps(event, separators=(",", ":"))})


def reading_batches(realties, bindings, on, counters, batch):
    stamp = str(on)
    day_number = (on - START).days
    for realty_id in realties:
        if realty_id in bindings:
            counters[realty_id] = (bindings[realty_id], 0, 0)
        gauge_id, day_total, night_total = counters[realty_id]
        day_kw, night_kw = daily_usage(realty_id, day_number)
        day_total += day_kw
        night_total += night_kw
        counters[realty_id] = (gauge_id, day_total, night_total)
        if batch is None:
            continue

        reading = {
            "realty_id": realty_id,
            "user_id": realty_id,
            "gauge_id": gauge_id,
            "tariff_id": 1,
            "reading_date": stamp,
            "day_kw": day_total,
            "night_kw": night_total,
            "created_at": f"{stamp} 18:00:00",
        }
        if (realty_id * 31 + day_number) % 100 < 3:
            add_message(
                batch, "gauges", realty_id,
                reading | {"day_kw": day_total - 1, "created_at": f"{stamp} 08:00:00"},
            )
        add_message(batch, "gauges", realty_id, reading)


def load_payments():
    payments = defaultdict(list)
    with (DATA / "fact_invoice.csv").open(newline="", encoding="utf-8") as file:
        for realty, user, _, _, _, _, price, deadline, created_at in csv.reader(file):
            realty_id = int(realty)
            due = date.fromisoformat(deadline)
            category = (realty_id + due.month) % 10
            if category == 0:
                continue

            first_day = date.fromisoformat(created_at[:10]) + DAY
            amounts = [(first_day, int(price))]
            if category in (1, 2):
                half = int(price) // 2
                amounts = [(first_day, half), (due, int(price) - half)]
            for paid_on, amount in amounts:
                payments[paid_on].append({
                    "realty_id": realty_id,
                    "user_id": int(user),
                    "price": amount,
                    "invoice_deadline": deadline,
                    "created_at": f"{paid_on} 12:00:00",
                })
    return payments


def send(producer, batch):
    for topic, messages in batch.items():
        sent = 0
        while sent < len(messages):
            try:
                sent += producer.produce_batch(topic, messages[sent:])
            except BufferError:
                producer.poll(0.1)
            else:
                producer.poll(0.1 if sent < len(messages) else 0)


def record_delivery(errors, error, message):
    if error is not None:
        errors.append(f"{message.topic()}: {error}")


def save_progress(producer, errors, on):
    if producer.flush(30):
        raise RuntimeError("Kafka did not acknowledge the batch in time")
    if errors:
        raise RuntimeError(errors[0])
    temporary = CHECKPOINT.with_suffix(".tmp")
    temporary.write_text(on.isoformat() + "\n")
    temporary.replace(CHECKPOINT)


def request_stop(stop, *_):
    stop.set()


def stream():
    stop = Event()
    signal.signal(signal.SIGTERM, partial(request_stop, stop))
    signal.signal(signal.SIGINT, partial(request_stop, stop))

    with (DATA / "dim_realty.csv").open(newline="", encoding="utf-8") as file:
        realties = [int(row[0]) for row in csv.reader(file)]
    gauge_changes = defaultdict(dict)
    with (DATA / "fact_gauge_bindings.csv").open(newline="", encoding="utf-8") as file:
        for gauge, realty, created_at, sign, _ in csv.reader(file):
            if sign == "1":
                gauge_changes[date.fromisoformat(created_at[:10])][int(realty)] = int(gauge)

    errors = []
    producer = Producer({
        "bootstrap.servers": f'{os.environ["KAFKA_HOST"]}:{os.environ["KAFKA_PORT"]}',
        "enable.idempotence": True,
        "compression.type": "lz4",
        "linger.ms": 20,
        "message.timeout.ms": 30000,
        "on_delivery": partial(record_delivery, errors),
        "delivery.report.only.error": True,
    })
    counters = {}
    payments = load_payments()
    last_day = max(END - DAY, max(payments))
    resume_on = date.fromisoformat(CHECKPOINT.read_text().strip()) if CHECKPOINT.exists() else START
    if resume_on > last_day:
        return

    on = START
    while on < min(resume_on, END) and not stop.is_set():
        reading_batches(realties, gauge_changes[on], on, counters, None)
        on += DAY
    if stop.is_set():
        return

    on = resume_on
    while on <= last_day and not stop.is_set():
        batch = defaultdict(list)
        if on < END:
            reading_batches(realties, gauge_changes[on], on, counters, batch)
        for payment in payments[on]:
            add_message(batch, "payments", payment["realty_id"], payment)
        send(producer, batch)
        on += DAY
        if (on - START).days % 7 == 0:
            save_progress(producer, errors, on)
        stop.wait(0.06)

    if on > resume_on:
        save_progress(producer, errors, on)


if __name__ == "__main__":
    stream()
