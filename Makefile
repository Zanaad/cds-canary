VENV := backend/.venv
STAMP := $(VENV)/.installed

$(STAMP): backend/pyproject.toml
	python3.12 -m venv $(VENV)
	$(VENV)/bin/pip install -q -e 'backend[dev]'
	touch $@

frontend/node_modules: frontend/package.json
	cd frontend && npm install
	touch $@

dev: $(STAMP) frontend/node_modules
	trap 'kill 0' EXIT; \
	(cd backend && .venv/bin/python -m canary.main --reload) & \
	(cd frontend && npm run dev) & \
	wait

test: $(STAMP) frontend/node_modules
	cd backend && .venv/bin/pytest -q
	cd frontend && npm test

lint: $(STAMP) frontend/node_modules
	cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check .
	cd frontend && npm run lint

calibrate: $(STAMP)
	cd backend && .venv/bin/python -m canary.eval.calibrate

train: $(STAMP)
	cd backend && .venv/bin/python -m canary.ai.train --jobs 4

docker:
	docker compose up --build

.PHONY: dev test lint calibrate train docker
