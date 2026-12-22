VENV := .venv
PY := $(abspath $(VENV))/bin/python
HAS_FRONTEND := $(wildcard frontend/package.json)

.PHONY: install lock dev test build docker eval

install:
	python3.12 -m venv $(VENV)
	$(PY) -m pip install --upgrade pip
	$(PY) -m pip install -r backend/requirements-dev.txt
ifneq ($(HAS_FRONTEND),)
	cd frontend && npm ci
endif

# Re-pin every backend dependency after editing a requirements*.in file (needs uv).
# Add UPGRADE=--upgrade to move to the newest allowed versions.
lock:
	cd backend && uv pip compile $(UPGRADE) --universal --python-version 3.12 \
		--custom-compile-command "make lock" requirements.in -o requirements.txt
	cd backend && uv pip compile $(UPGRADE) --universal --python-version 3.12 \
		--custom-compile-command "make lock" requirements-dev.in -o requirements-dev.txt

dev:
ifneq ($(HAS_FRONTEND),)
	(cd frontend && npm run dev) & \
	cd backend && $(PY) -m uvicorn app.main:app --reload --env-file ../.env
else
	cd backend && $(PY) -m uvicorn app.main:app --reload --env-file ../.env
endif

test:
	cd backend && $(PY) -m pytest
	cd backend && $(PY) -m ruff check . ../scripts
ifneq ($(HAS_FRONTEND),)
	cd frontend && npx tsc --noEmit && npx vitest run
endif

build:
	cd frontend && npm run build

docker:
	docker build -t verity:local .

eval:
	$(PY) scripts/run_eval.py
