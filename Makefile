.DEFAULT_GOAL = run
.PHONY: run rund services stop clean gen load setup teardown schema kafka-schema streamer-start streamer-stop

compose = docker compose --env-file .env.local

run:
	$(compose) up -d --build

rund:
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
	$(compose) --profile streamer stop streamer
	sh scripts/cluster.sh teardown

streamer-start:
	test -s data/dim_realty.csv -a -s data/fact_invoice.csv -a -s data/fact_gauge_bindings.csv
	$(compose) up -d --no-deps --pull never streamer

streamer-stop:
	$(compose) --profile streamer stop streamer
	sh scripts/cluster.sh drain
