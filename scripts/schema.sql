CREATE TABLE IF NOT EXISTS dim_realty ON CLUSTER energosbyt (
    id UInt64,
    address String,
    square UInt32,
    type String,
    number String,
    rooms UInt8,
    floor UInt8,
    porch UInt8,
    created_at DateTime
)
ENGINE = ReplicatedMergeTree('/clickhouse/tables/{shard}/dim_realty', '{replica}')
ORDER BY id;

CREATE TABLE IF NOT EXISTS dim_gauges ON CLUSTER energosbyt (
    id UInt64,
    name String,
    country String,
    created_at DateTime
)
ENGINE = ReplicatedMergeTree('/clickhouse/tables/{shard}/dim_gauges', '{replica}')
ORDER BY id;

CREATE TABLE IF NOT EXISTS dim_tariffs ON CLUSTER energosbyt (
    id UInt64,
    name String,
    price_day_kwph UInt32,
    price_night_kwph UInt32,
    valid_from DateTime,
    valid_to DateTime,
    created_at DateTime,
    updated_at DateTime
)
ENGINE = ReplicatedReplacingMergeTree('/clickhouse/tables/{shard}/dim_tariffs', '{replica}', updated_at)
ORDER BY (id, valid_from);

CREATE TABLE IF NOT EXISTS dim_users ON CLUSTER energosbyt (
    id UInt64,
    fio String,
    phone String,
    phone_prev String,
    created_at DateTime,
    updated_at DateTime
)
ENGINE = ReplicatedReplacingMergeTree('/clickhouse/tables/{shard}/dim_users', '{replica}', updated_at)
ORDER BY id;

CREATE TABLE IF NOT EXISTS fact_gauge_bindings ON CLUSTER energosbyt (
    gauge_id UInt64,
    realty_id UInt64,
    created_at DateTime,
    sign Int8,
    version UInt64
)
ENGINE = ReplicatedVersionedCollapsingMergeTree('/clickhouse/tables/{shard}/fact_gauge_bindings', '{replica}', sign, version)
ORDER BY (realty_id, gauge_id);

CREATE TABLE IF NOT EXISTS fact_meter_readings ON CLUSTER energosbyt (
    realty_id UInt64,
    user_id UInt64,
    tariff_id UInt64,
    gauge_id UInt64,
    reading_date Date,
    day_kw UInt32,
    night_kw UInt32,
    created_at DateTime
)
ENGINE = ReplicatedReplacingMergeTree('/clickhouse/tables/{shard}/fact_meter_readings', '{replica}', created_at)
PARTITION BY toYYYYMM(reading_date)
ORDER BY (realty_id, reading_date);

CREATE TABLE IF NOT EXISTS fact_invoice ON CLUSTER energosbyt (
    realty_id UInt64,
    user_id UInt64,
    tariff_id UInt64,
    gauge_id UInt64,
    day_kw UInt32,
    night_kw UInt32,
    price UInt64,
    deadline Date,
    created_at DateTime
)
ENGINE = ReplicatedMergeTree('/clickhouse/tables/{shard}/fact_invoice', '{replica}')
PARTITION BY toYYYYMM(created_at)
ORDER BY (realty_id, created_at);

CREATE TABLE IF NOT EXISTS fact_payments ON CLUSTER energosbyt (
    realty_id UInt64,
    user_id UInt64,
    price UInt64,
    invoice_deadline Date,
    created_at DateTime
)
ENGINE = ReplicatedMergeTree('/clickhouse/tables/{shard}/fact_payments', '{replica}')
PARTITION BY toYYYYMM(invoice_deadline)
ORDER BY (realty_id, created_at);

CREATE TABLE IF NOT EXISTS dim_realty_dist ON CLUSTER energosbyt AS dim_realty
ENGINE = Distributed('energosbyt', currentDatabase(), 'dim_realty', (id - 1) % 3);

CREATE TABLE IF NOT EXISTS dim_gauges_dist ON CLUSTER energosbyt AS dim_gauges
ENGINE = Distributed('energosbyt', currentDatabase(), 'dim_gauges', (id - 1) % 3);

CREATE TABLE IF NOT EXISTS dim_tariffs_dist ON CLUSTER energosbyt AS dim_tariffs
ENGINE = Distributed('energosbyt', currentDatabase(), 'dim_tariffs', (id - 1) % 3);

CREATE TABLE IF NOT EXISTS dim_users_dist ON CLUSTER energosbyt AS dim_users
ENGINE = Distributed('energosbyt', currentDatabase(), 'dim_users', (id - 1) % 3);

CREATE TABLE IF NOT EXISTS fact_gauge_bindings_dist ON CLUSTER energosbyt AS fact_gauge_bindings
ENGINE = Distributed('energosbyt', currentDatabase(), 'fact_gauge_bindings', (realty_id - 1) % 3);

CREATE TABLE IF NOT EXISTS fact_meter_readings_dist ON CLUSTER energosbyt AS fact_meter_readings
ENGINE = Distributed('energosbyt', currentDatabase(), 'fact_meter_readings', (realty_id - 1) % 3);

CREATE TABLE IF NOT EXISTS fact_invoice_dist ON CLUSTER energosbyt AS fact_invoice
ENGINE = Distributed('energosbyt', currentDatabase(), 'fact_invoice', (realty_id - 1) % 3);

CREATE TABLE IF NOT EXISTS fact_payments_dist ON CLUSTER energosbyt AS fact_payments
ENGINE = Distributed('energosbyt', currentDatabase(), 'fact_payments', (realty_id - 1) % 3);

CREATE TABLE IF NOT EXISTS mart_billing ON CLUSTER energosbyt (
    billing_month Date,
    realty_id UInt64,
    address String,
    charged UInt64,
    paid UInt64,
    debt Int64
)
ENGINE = ReplicatedMergeTree('/clickhouse/tables/{shard}/mart_billing', '{replica}')
PARTITION BY toYYYYMM(billing_month)
ORDER BY realty_id;

CREATE TABLE IF NOT EXISTS mart_billing_dist ON CLUSTER energosbyt AS mart_billing
ENGINE = Distributed('energosbyt', currentDatabase(), 'mart_billing', (realty_id - 1) % 3);

CREATE TABLE IF NOT EXISTS bad_payments ON CLUSTER energosbyt (
    realty_id UInt64,
    user_id UInt64,
    price UInt64,
    invoice_deadline Date,
    created_at DateTime,
    quarantined_at DateTime
)
ENGINE = ReplicatedMergeTree('/clickhouse/tables/{shard}/bad_payments', '{replica}')
PARTITION BY toYYYYMM(addMonths(invoice_deadline, -1))
ORDER BY (realty_id, invoice_deadline, created_at);

CREATE TABLE IF NOT EXISTS bad_payments_dist ON CLUSTER energosbyt AS bad_payments
ENGINE = Distributed('energosbyt', currentDatabase(), 'bad_payments', (realty_id - 1) % 3);
