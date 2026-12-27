CREATE TABLE IF NOT EXISTS kafka_gauge_readings_shard@SHARD@ AS fact_meter_readings
ENGINE = Kafka
SETTINGS kafka_broker_list = 'energosbyt_kafka:9092',
         kafka_topic_list = 'gauges_shard@SHARD@',
         kafka_group_name = 'clickhouse_gauges_shard@SHARD@',
         kafka_format = 'JSONEachRow',
         kafka_num_consumers = 1,
         kafka_flush_interval_ms = 1000;

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_kafka_to_meter_readings_shard@SHARD@
TO fact_meter_readings AS
SELECT realty_id, user_id, tariff_id, gauge_id, reading_date, day_kw, night_kw, created_at
FROM kafka_gauge_readings_shard@SHARD@;

CREATE TABLE IF NOT EXISTS kafka_payments_shard@SHARD@ AS fact_payments
ENGINE = Kafka
SETTINGS kafka_broker_list = 'energosbyt_kafka:9092',
         kafka_topic_list = 'payments_shard@SHARD@',
         kafka_group_name = 'clickhouse_payments_shard@SHARD@',
         kafka_format = 'JSONEachRow',
         kafka_num_consumers = 1,
         kafka_flush_interval_ms = 1000;

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_kafka_to_payments_shard@SHARD@
TO fact_payments AS
SELECT realty_id, user_id, price, invoice_deadline, created_at
FROM kafka_payments_shard@SHARD@;
