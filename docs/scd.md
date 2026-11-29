# Воспроизведение сценариев SCD

Запустите проект по [инструкции в README](../README.md#запуск) и загрузите исходные данные командой `make setup`. Блоки запросов в [api/energosbyt.http](../api/energosbyt.http) пронумерованы в том же порядке. Подключитесь к [клиенту ClickHouse](../README.md#данные-и-объёмы), чтобы выполнить SQL из примеров

### 1. Фамилия владельца (SCD 1)

Выполните PATCH для владельца 1 с `fio` равным `Соколов Алексей Ильич`. GET и запрос ниже показывают новое значение. После слияния частей предыдущая строка удаляется движком

```sql
SELECT fio FROM dim_users FINAL WHERE id = 1;
```

### 2. Две смены телефона (SCD 3)

Передайте владельцу 1 сначала `+79111111111`, затем `+79222222222`. GET и SQL показывают `+79222222222` в `phone` и `+79111111111` в `phone_prev`

```sql
SELECT phone, phone_prev FROM dim_users FINAL WHERE id = 1;
```

### 3. Граница действия тарифа (SCD 2)

Запросы `GET /tariffs?date=2025-10-31` и `GET /tariffs?date=2025-11-01` возвращают цены `540/270` и `620/310` копеек. Интервал заканчивается без включения границы

```sql
SELECT valid_from, valid_to, price_day_kwph, price_night_kwph
FROM dim_tariffs FINAL
WHERE id = 1 ORDER BY valid_from;
```

### 4. Пересчёт старого счёта (SCD 2)

Для счёта объекта 1 за октябрь 2025 подбираем тариф по дате выставления. `recalculated` равен сохранённому `price`. Запрос только читает данные, поэтому исходный счёт сохраняется

```sql
SELECT i.created_at, i.price, t.price_day_kwph, t.price_night_kwph,
       i.day_kw * t.price_day_kwph + i.night_kw * t.price_night_kwph AS recalculated
FROM fact_invoice AS i
INNER JOIN (SELECT * FROM dim_tariffs FINAL) AS t ON i.tariff_id = t.id
WHERE i.realty_id = 1 AND i.deadline = '2025-11-10'
  AND t.valid_from <= i.created_at AND i.created_at < t.valid_to;
```

### 5. Корректировка показания

Дважды передайте показание объекта 1 за 1 октября 2026. Во втором запросе измените `day_kw` с 8 500 на 8 510. GET за этот день и SQL возвращают ровно одну строку с `day_kw = 8510`

```sql
SELECT reading_date, day_kw, night_kw, created_at
FROM fact_meter_readings FINAL
WHERE realty_id = 1 AND reading_date = '2026-10-01';
```

### 6. Замена счётчика

До запроса на объекте 1 активен счётчик 1 с версией 1. POST с `gauge_id = 2` добавляет аннулирование старой установки и новую строку одним INSERT. После запроса SQL показывает одну строку со счётчиком 2, `sign = 1` и `version = 2`

```sql
SELECT gauge_id, sign, version
FROM fact_gauge_bindings FINAL WHERE realty_id = 1;
```

### 7. Удаление ошибочного показания

Вставьте через POST пример с лишним нулём из коллекции. Он использует отдельную дату 1 ноября 2026, чтобы удаление не затронуло сгенерированные показания. Первый SELECT находит ошибочное значение, второй возвращает 0 строк

```sql
SELECT day_kw FROM fact_meter_readings FINAL
WHERE realty_id = 1 AND reading_date = '2026-11-01';

ALTER TABLE fact_meter_readings
DELETE WHERE realty_id = 1 AND reading_date = '2026-11-01' AND day_kw = 85100
SETTINGS mutations_sync = 2;

SELECT count() FROM fact_meter_readings FINAL
WHERE realty_id = 1 AND reading_date = '2026-11-01';
```
