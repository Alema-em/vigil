.PHONY: up down test sim lint reset eval

ifeq ($(OS),Windows_NT)
VENV_PYTHON := backend/.venv/Scripts/python.exe
PY := .venv\Scripts\python.exe
else
VENV_PYTHON := backend/.venv/bin/python
PY := .venv/bin/python
endif

ifeq ($(wildcard $(VENV_PYTHON)),)
PY := python
endif

up:
	docker compose up --build -d

down:
	docker compose down

test:
	cd backend && $(PY) -m pytest

lint:
	cd backend && $(PY) -m ruff check .
	cd backend && $(PY) -m ruff format --check .

sim:
	docker compose exec -T backend python -m simulator.generate --accounts 50 --days 7 --rate 200 --seed 42 --fraud-rate 0.05 --labels /data/labels.jsonl --url http://127.0.0.1:8000

reset:
	docker compose exec -T postgres psql -U vigil -d vigil -c "TRUNCATE TABLE rule_results, ground_truth, transactions RESTART IDENTITY CASCADE;"
	docker compose exec -T redis redis-cli FLUSHDB

eval:
	docker compose exec -T backend python -m scripts.eval_rules --labels /data/labels.jsonl
