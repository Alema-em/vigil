.PHONY: up down test sim lint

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
	docker compose exec -T backend python -m simulator.generate --rate 5 --accounts 20 --duration 10 --seed 42 --url http://127.0.0.1:8000
