.DEFAULT_GOAL = run
.PHONY: run rund services stop clean gen load setup teardown schema kafka-schema streamer-start streamer-stop airflow-wait demo-orphan demo-fix

export AIRFLOW_UID := $(shell id -u)

compose = docker compose --env-file .env.local

run:
	mkdir -p volume/airflow/logs
	$(compose) up -d --build

rund:
	mkdir -p volume/airflow/logs
	$(compose) up --build

services:
	$(compose) ps

stop:
	$(compose) --profile streamer down

clean:
	$(compose) --profile streamer down -v

gen:
	python3 scripts/generate.py

schema:
	sh scripts/cluster.sh schema

kafka-schema:
	sh scripts/cluster.sh kafka-schema

load:
	sh scripts/cluster.sh load

setup:
	$(MAKE) schema
	$(MAKE) kafka-schema
	$(MAKE) gen
	$(MAKE) load

teardown:
	$(compose) --profile streamer stop streamer energosbyt_airflow
	sh scripts/cluster.sh teardown

streamer-start:
	test -s data/dim_realty.csv -a -s data/fact_invoice.csv -a -s data/fact_gauge_bindings.csv
	$(compose) up -d --no-deps --pull never streamer

streamer-stop:
	$(compose) --profile streamer stop streamer
	sh scripts/cluster.sh drain

airflow-wait:
	set -a && . ./.env.local && set +a && \
		curl --fail --silent --show-error --retry 30 --retry-all-errors --retry-delay 4 \
		--max-time 5 "http://127.0.0.1:$$AIRFLOW_PORT/healthz"

demo-orphan:
	sh scripts/cluster.sh demo-orphan

demo-fix:
	sh scripts/cluster.sh demo-fix
