# Simple helpers for EG4 API client (uses local venv)

PYTHON ?= python3
VENV ?= .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

.PHONY: help venv deps install setup example cli backend-init db-init db-clean db-reinit db-status pre-merge-db-clean collect5 count show5 show5-keys web web-only dev collector services-install services-enable services-disable services-status clean

help:
	@echo "Available targets:"
	@echo "  venv     - Create local virtualenv in $(VENV)"
	@echo "  deps     - Install runtime dependencies into venv"
	@echo "  install  - Install package in editable mode into venv"
	@echo "  setup    - Run interactive setup and print SOC (venv)"
	@echo "  example  - Run the example script (venv)"
	@echo "  cli      - Run CLI via module (venv)"
	@echo "  clean    - Remove the local virtualenv"
	@echo "  backend-init - Create SQLite DB and tables"
	@echo "  db-init  - Alias for backend-init (create DB/tables)"
	@echo "  db-clean - Remove local SQLite DB files in ./data"
	@echo "  db-reinit - Drop and recreate local DB (db-clean + backend-init)"
	@echo "  db-status - Print DB URL, filesystem path, and existence"
	@echo "  pre-merge-db-clean - Alias for db-clean (use before merging branches)"
	@echo "  collect5 - Run collector for 5 iterations @60s"
	@echo "  count    - Print sample row count"
	@echo "  show5    - Print 6-line CSV (header + 5 latest rows)"
	@echo "  show5-keys - Print key names for latest sample (runtime/energy/battery)"
	@echo "  web      - Run web UI only (collector starts after setup)"
	@echo "  web-only - Run only the web UI on :8000"
	@echo "  collector - Run background collector (60s loop)"
	@echo "  services-install - Install systemd units (requires sudo)"
	@echo "  services-enable  - Enable web + collector services (sudo)"
	@echo "  services-disable - Disable web + collector services (sudo)"
	@echo "  services-status  - Status web + collector (sudo)"

$(VENV)/bin/python:
	$(PYTHON) -m venv $(VENV) && $(VENV)/bin/python -m ensurepip --upgrade

venv: $(VENV)/bin/python

deps: venv
	$(PIP) install -r requirements.txt

install: venv
	$(PIP) install -e . --no-warn-script-location

setup: deps
	$(PY) eg4_setup.py

example: deps
	$(PY) examples/check_eg4.py

cli: deps
	PYTHONPATH=src $(PY) -m eg4_inverter_api.cli

web: deps
	PYTHONPATH=src $(PY) -m uvicorn inverter_web.app:app --host 0.0.0.0 --port 8000 --reload

web-only: deps
	PYTHONPATH=src $(PY) -m uvicorn inverter_web.app:app --host 0.0.0.0 --port 8000 --reload

collector: deps
	PYTHONPATH=src $(PY) -m eg4_inverter_api.backend.collector --iterations 0 --interval 60

backend-init: deps
	PYTHONPATH=src $(PY) -c "from eg4_inverter_api.backend.db import create_all, get_db_url; url=create_all(); print('DB at', get_db_url())"

# Alias

db-init: backend-init

db-clean:
	rm -f data/*.db

db-reinit: db-clean backend-init

db-status: deps
	@PYTHONPATH=src $(PY) -c "from eg4_inverter_api.backend.db import get_db_url; import os; url=get_db_url(); path=url.replace('sqlite:///',''); print(f'DB URL: {url}'); print(f'Path: {path}'); print(f'Exists: {os.path.exists(path)}')"

pre-merge-db-clean: db-clean

collect5: deps
	PYTHONPATH=src $(PY) -m eg4_inverter_api.backend.collector --iterations 5 --interval 60

count: deps
	PYTHONPATH=src $(PY) -c "from eg4_inverter_api.backend.db import count_samples; print('Rows:', count_samples())"

show5: deps
	PYTHONPATH=src $(PY) -m eg4_inverter_api.backend.show_last

show5-keys: deps
	PYTHONPATH=src $(PY) -m eg4_inverter_api.backend.show_last_keys

clean:
	rm -rf $(VENV)

services-install:
	@echo "Installing systemd units to /etc/systemd/system (requires sudo)..."
	sudo bash scripts/systemd/install.sh

services-enable:
	sudo systemctl enable inverter-web.service inverter-collector.service

services-disable:
	sudo systemctl disable inverter-web.service inverter-collector.service || true

services-status:
	sudo systemctl status inverter-web.service inverter-collector.service --no-pager || true
