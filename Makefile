.PHONY: up down test sim lint reset eval dataset train eval-combined demo demo-data watch frontend-dev frontend-test loadtest

ifeq ($(OS),Windows_NT)
VENV_PYTHON := backend/.venv/Scripts/python.exe
PY := .venv\Scripts\python.exe
else
VENV_PYTHON := backend/.venv/bin/python
PY := .venv/bin/python
endif

ifeq ($(wildcard $(VENV_PYTHON)),)
ifeq ($(OS),Windows_NT)
PY := py -3.12
else
PY := python
endif
endif

up:
	docker compose up --build -d

down:
	docker compose down

test:
	cd backend && $(PY) -m pytest
	cd backend && $(PY) -m pytest ../loadtest/test_run.py

lint:
	cd backend && $(PY) -m ruff check .
	cd backend && $(PY) -m ruff format --check .

sim:
	docker compose exec -T backend python -m simulator.generate --accounts 50 --days 7 --rate 200 --seed 42 --fraud-rate 0.05 --labels /data/labels.jsonl --url http://127.0.0.1:8000

reset:
	docker compose exec -T postgres psql -U vigil -d vigil -c "TRUNCATE TABLE alerts, rule_results, ground_truth, transactions RESTART IDENTITY CASCADE;"
	docker compose exec -T redis redis-cli FLUSHDB

eval:
	docker compose exec -T backend python -m scripts.eval_rules --labels /data/labels.jsonl

dataset: reset
	docker compose exec -T backend python -m simulator.generate --accounts 200 --days 30 --rate 0 --seed 7 --fraud-rate 0.02 --min-per-pattern 40 --start 2026-01-01T00:00:00+00:00 --labels /data/labels.jsonl --url http://127.0.0.1:8000

train:
	docker compose exec -T backend python -m app.ml.train --labels /data/labels.jsonl --model models/isolation_forest.joblib --train-days 21 --fit-days 14 --seed 42
	docker compose restart backend

eval-combined:
	docker compose exec -T backend python -m scripts.eval_combined --labels /data/labels.jsonl --model models/isolation_forest.joblib --train-days 21 --output /docs/evaluation.md --pr-curve /docs/pr_curve.png
	cd backend && $(PY) -m scripts.update_readme_results

demo:
	cd backend && $(PY) -c "from pathlib import Path; import sys; p=Path('../models/isolation_forest.joblib'); sys.exit(0 if p.is_file() else (sys.stderr.write('no trained model in models/; run make dataset && make train\n') or 1))"
	$(MAKE) reset
	docker compose exec -T backend python -m simulator.generate --accounts 100 --days 5 --rate 15 --seed 42 --fraud-rate 0.05 --labels /data/labels.jsonl --url http://127.0.0.1:8000

demo-data:
	cd backend && $(PY) -c "from pathlib import Path; import sys; p=Path('../models/isolation_forest.joblib'); sys.exit(0 if p.is_file() else (sys.stderr.write('no trained model in models/; run make dataset && make train\n') or 1))"
	$(MAKE) reset
	docker compose exec -T backend python -m simulator.generate --accounts 180 --days 13 --rate 20 --seed 42 --fraud-rate 0.05 --start 2026-01-01T00:00:00+00:00 --labels /data/labels.jsonl --url http://127.0.0.1:8000
	cd backend && $(PY) -m scripts.export_demo --seed 42 --rate 20 --warmup-days 5 --output ../frontend/public/demo/replay.json

watch:
	cd backend && $(PY) -m scripts.watch_alerts --url ws://127.0.0.1:8000/ws/alerts

frontend-dev:
	cd frontend && npm run dev

frontend-test:
	cd frontend && npm run typecheck && npm run lint && npm test

loadtest:
	cd backend && $(PY) ../loadtest/run.py --url http://127.0.0.1:8000 --label latest
