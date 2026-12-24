# Проверка кластера и потока

После `make run` и `make setup` задайте функции для отправки сообщений и запросов. Примеры ниже описывают ожидаемые результаты на свежем стеке

```sh
ch() {
  node="$1"
  shift
  docker compose exec -T "energosbyt_ch${node}" clickhouse-client --database energosbyt "$@"
}
publish() {
  docker compose exec -T energosbyt_kafka kafka-console-producer \
    --bootstrap-server localhost:9092 --topic "$1"
}
```

## Топология и маршрутизация

```sh
ch 1 --query "SELECT shard_num, replica_num, host_name
    FROM system.clusters WHERE cluster = 'energosbyt' ORDER BY shard_num, replica_num"
publish gauges_shard1 <<'JSON'
{"realty_id":1,"user_id":1,"gauge_id":1,"tariff_id":1,"reading_date":"2026-10-01","day_kw":1250,"night_kw":300,"created_at":"2026-10-01 20:00:00"}
JSON
ch 1 --query "SELECT hostName() AS host, day_kw
    FROM clusterAllReplicas('energosbyt', energosbyt.fact_meter_readings)
    WHERE realty_id = 1 AND reading_date = '2026-10-01'
      AND created_at = '2026-10-01 20:00:00' ORDER BY host"
```

Первый запрос показывает по две реплики в каждом из трёх шардов. После репликации второй запрос чтения показывает запись на ch1 и ch2. Остальные четыре узла этой записи не получают

## Корректировка и API

```sh
publish gauges_shard1 <<'JSON'
{"realty_id":1,"user_id":1,"gauge_id":1,"tariff_id":1,"reading_date":"2026-10-01","day_kw":1260,"night_kw":302,"created_at":"2026-10-01 20:01:00"}
JSON
ch 1 --query "SELECT reading_date, day_kw, night_kw
    FROM fact_meter_readings_dist FINAL
    WHERE realty_id = 1 AND reading_date = '2026-10-01'"
curl -fsS 'http://localhost:8081/realty/1/readings?date_from=2026-10-01&date_to=2026-10-01'
```

После обработки сообщения SQL возвращает одну строку с 1260 и 302 кВт·ч. API возвращает те же значения и `count = 1`

## Отказ второй реплики

```sh
docker compose stop energosbyt_ch2
publish gauges_shard1 <<'JSON'
{"realty_id":1,"user_id":1,"gauge_id":1,"tariff_id":1,"reading_date":"2026-10-02","day_kw":1270,"night_kw":305,"created_at":"2026-10-02 20:00:00"}
JSON
ch 1 --query "SELECT day_kw FROM fact_meter_readings FINAL
    WHERE realty_id = 1 AND reading_date = '2026-10-02'"
docker compose up -d --wait energosbyt_ch2
ch 2 --query "SYSTEM SYNC REPLICA fact_meter_readings"
ch 2 --query "SELECT day_kw FROM fact_meter_readings FINAL
    WHERE realty_id = 1 AND reading_date = '2026-10-02'"
```

На ch1 появляется 1270 при выключенной ch2. После запуска ch2 догоняет журнал и возвращает ту же строку. На обычное чтение с ch1 и Kafka-приём отказ ch2 не влияет. При отказе первой реплики Kafka сохраняет данные, но поток этого шарда продолжится после возвращения первой реплики

## Показания, лаг и платежи после полного потока

Для дашборда запустите `make streamer-start` и дождитесь штатного завершения контейнера `streamer`. Затем выполните `make streamer-stop` и запросы ниже. Для чистых графиков начните отдельный прогон после `make teardown` и `make setup`, без контрольных сообщений из предыдущих сценариев

```sh
ch 1 --query "SELECT hostName() AS host, count() AS rows
    FROM clusterAllReplicas('energosbyt', energosbyt.fact_meter_readings) FINAL
    GROUP BY host ORDER BY host"
docker compose exec -T energosbyt_kafka kafka-consumer-groups \
  --bootstrap-server localhost:9092 --describe --all-groups
ch 1 --query "SELECT
    (SELECT sum(price) FROM fact_payments_dist) AS paid,
    (SELECT sum(price) FROM fact_invoice_dist) AS charged"
ch 1 --query "SELECT realty_id, invoice_deadline, count() AS payments
    FROM fact_payments_dist GROUP BY realty_id, invoice_deadline
    HAVING payments > 1 ORDER BY realty_id, invoice_deadline LIMIT 5"
curl -fsS 'http://localhost:8081/realty/1/payments?limit=1&offset=0'
```

После схождения реплик счётчики внутри каждого шарда совпадают, а Kafka показывает лаг 0 для шести групп. Сумма платежей находится между 0 и суммой начислений, и в выборке есть счета с двумя платежами. В Grafana панель потребления показывает 36 месяцев. Расход считается по приращениям показаний одного счётчика, поэтому первая запись нового счётчика начинает новую последовательность. В панели собираемости платежи относятся к месяцу счёта по его сроку оплаты
