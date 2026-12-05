VENV := backend/.venv
STAMP := $(VENV)/.installed

$(STAMP): backend/pyproject.toml backend/constraints.txt
	python3.12 -m venv $(VENV)
	$(VENV)/bin/pip install -q -e 'backend[dev]' -c backend/constraints.txt
	touch $@

lock: $(STAMP)  # after a deliberate upgrade that passes make test
	{ echo '# Exact versions that pass make test; regenerate with make lock.'; $(VENV)/bin/pip freeze --exclude-editable; } > backend/constraints.txt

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

eval: $(STAMP)
	cd backend && .venv/bin/python -m canary.eval.runner

eval-quick: $(STAMP)
	cd backend && .venv/bin/python -m canary.eval.runner --seeds 101-103 --quick

docker:
	docker compose up --build

demo: docker  # then open http://127.0.0.1:8000 and press Start (seed 42)

.PHONY: lock dev test lint calibrate train eval eval-quick docker demo
