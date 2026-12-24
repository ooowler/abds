#!/bin/sh
set -eu

compose() {
    docker compose --env-file .env.local "$@"
}

client() {
    node=$1
    shift
    compose exec -T "energosbyt_ch$node" sh -c 'exec clickhouse-client --database "$CLICKHOUSE_DATABASE" "$@"' client "$@"
}

kafka() {
    command=$1
    shift
    compose exec -T -e 'KAFKA_HEAP_OPTS=-Xms32m -Xmx128m' \
        energosbyt_kafka "$command" --bootstrap-server localhost:9092 "$@"
}

case "$1" in
    schema)
        compose up -d --no-recreate --wait --wait-timeout 180 \
            energosbyt_ch1 energosbyt_ch2 energosbyt_ch3 energosbyt_ch4 energosbyt_ch5 energosbyt_ch6
        client 1 --multiquery < scripts/schema.sql
        ;;
    kafka-schema)
        for shard in 1 2 3; do
            for flow in gauges payments; do
                kafka kafka-topics --create --if-not-exists --partitions 1 \
                    --replication-factor 1 --topic "${flow}_shard$shard"
            done
            sed "s/@SHARD@/$shard/g" scripts/kafka.sql | client "$((2 * shard - 1))" --multiquery
        done
        ;;
    load)
        tables="dim_realty dim_gauges dim_tariffs dim_users fact_gauge_bindings fact_invoice"
        for table in $tables; do
            test -s "data/$table.csv"
        done
        for table in $tables; do
            client 1 --query "TRUNCATE TABLE $table ON CLUSTER energosbyt SYNC"
            client 1 --query "INSERT INTO ${table}_dist SETTINGS distributed_foreground_insert=1, insert_quorum=2 FORMAT CSV" \
                < "data/$table.csv"
        done
        ;;
    drain)
        groups=$(kafka kafka-consumer-groups --list)
        set --
        for group in $groups; do
            case "$group" in
                clickhouse_gauges_shard[1-3]|clickhouse_payments_shard[1-3]) set -- "$@" --group "$group" ;;
            esac
        done
        [ "$#" -gt 0 ] || exit 0
        attempts=0
        while [ "$attempts" -lt 20 ]; do
            offsets=$(kafka kafka-consumer-groups --describe "$@")
            if printf '%s\n' "$offsets" | awk '$1 ~ /^clickhouse_/ && $3 ~ /^[0-9]+$/ && $5 != "0" && $6 != "0" {exit 1}'; then
                exit 0
            fi
            attempts=$((attempts + 1))
            sleep 2
        done
        printf '%s\n' "$offsets" >&2
        exit 1
        ;;
    demo-orphan)
        client 1 --query "INSERT INTO fact_payments_dist
            SETTINGS insert_distributed_sync = 1, insert_quorum = 2
            SELECT 900000001, 1, 1200, toDate('2023-12-10'), toDateTime('2023-12-09 12:00:00')
            WHERE NOT EXISTS (
                SELECT 1 FROM fact_payments_dist
                WHERE realty_id = 900000001 AND invoice_deadline = '2023-12-10'
                    AND created_at = '2023-12-09 12:00:00'
            )"
        ;;
    demo-fix)
        client 1 --query "ALTER TABLE fact_payments ON CLUSTER energosbyt
            DELETE WHERE realty_id = 900000001 AND invoice_deadline = '2023-12-10'
                AND created_at = '2023-12-09 12:00:00'
            SETTINGS mutations_sync = 2"
        ;;
    teardown)
        for shard in 1 2 3; do
            client "$((2 * shard - 1))" --multiquery --query "
                DROP TABLE IF EXISTS mv_kafka_to_meter_readings_shard$shard SYNC;
                DROP TABLE IF EXISTS mv_kafka_to_payments_shard$shard SYNC;
                DROP TABLE IF EXISTS kafka_gauge_readings_shard$shard SYNC;
                DROP TABLE IF EXISTS kafka_payments_shard$shard SYNC;"
        done
        tables="dim_realty dim_gauges dim_tariffs dim_users fact_gauge_bindings fact_meter_readings fact_invoice fact_payments mart_billing bad_payments"
        for table in $tables; do
            printf 'DROP TABLE IF EXISTS %s_dist ON CLUSTER energosbyt SYNC;\n' "$table"
            printf 'DROP TABLE IF EXISTS %s ON CLUSTER energosbyt SYNC;\n' "$table"
        done | client 1 --multiquery
        # DROP SYNC removes the replicas and their Keeper registrations before cleaning metadata.
        if [ "$(client 1 --query "SELECT count() FROM system.zookeeper WHERE path = '/clickhouse' AND name = 'tables'")" -ne 0 ]; then
            compose exec -T energosbyt_keeper1 clickhouse-keeper-client --port 9181 \
                --query "rmr /clickhouse/tables 100000"
        fi
        queue=$(client 1 --query "SELECT name FROM system.zookeeper WHERE path = '/clickhouse/task_queue/ddl' AND startsWith(name, 'query-')")
        for entry in $queue; do
            compose exec -T energosbyt_keeper1 clickhouse-keeper-client --port 9181 \
                --query "rmr /clickhouse/task_queue/ddl/$entry 1000"
        done
        groups=$(kafka kafka-consumer-groups --list)
        for group in $groups; do
            case "$group" in
                clickhouse_gauges_shard[1-3]|clickhouse_payments_shard[1-3])
                    kafka kafka-consumer-groups --delete --group "$group"
                    ;;
            esac
        done
        kafka kafka-topics --delete --if-exists --topic '(gauges|payments)_shard[1-3]'
        attempts=0
        topics=$(kafka kafka-topics --list)
        while printf '%s\n' "$topics" | grep -Eq '^(gauges|payments)_shard[1-3]$'; do
            attempts=$((attempts + 1))
            [ "$attempts" -lt 20 ] || exit 1
            sleep 2
            topics=$(kafka kafka-topics --list)
        done
        compose run --rm --no-deps streamer rm -f streamer-state/next-date
        rm -rf data/
        ;;
esac
