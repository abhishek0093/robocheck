# All commands run in the roboreview conda env (CONDA_ENV=... picks another; ENV= uses the current Python).
# Settings come from .env (copy .env.example). ARGS passes arguments on: make prelabel ARGS="--model models/shirt-packing-v1.pt".
CONDA_ENV ?= roboreview
ENV := conda run --no-capture-output -n $(CONDA_ENV)
-include .env
export

.PHONY: install install-ml test test-e2e download frames review demo export train prelabel report ls-start ls-setup

install:
	$(ENV) python -m pip install -r requirements.txt
	cd web && $(ENV) npm ci --no-fund --no-audit && $(ENV) npm run build

install-ml:
	$(ENV) python -m pip install -r requirements-ml.txt

test:
	$(ENV) python -m pytest -q -m "not e2e"
	cd web && $(ENV) npm test

test-e2e:
	$(ENV) python -m playwright install chromium
	$(ENV) python -m pytest -q -m e2e

download:
	$(ENV) python -m roboreview.cli download $(ARGS)

frames:
	$(ENV) python -m roboreview.cli frames $(ARGS)

review:
	$(ENV) python -m roboreview.cli review $(ARGS)

demo:
	$(ENV) python -m roboreview.cli review --root examples $(ARGS)

export:
	$(ENV) python -m roboreview.cli export $(ARGS)

train:
	$(ENV) python -m roboreview.cli train $(ARGS)

prelabel:
	$(ENV) python -m roboreview.cli prelabel $(ARGS)

report:
	$(ENV) python -m roboreview.cli report $(ARGS)

ls-start:
	@echo "Starting Label Studio at $(LABEL_STUDIO_URL) (login details in .env)"
	@LABEL_STUDIO_LOCAL_FILES_SERVING_ENABLED=true LABEL_STUDIO_LOCAL_FILES_DOCUMENT_ROOT=$(CURDIR) \
	$(ENV) label-studio start --port 8080 --data-dir $(CURDIR)/ls-data --no-browser \
	  --username $(LABEL_STUDIO_USERNAME) --password $(LABEL_STUDIO_PASSWORD) \
	  --user-token $(LABEL_STUDIO_USER_TOKEN) --enable-legacy-api-token

ls-setup:
	$(ENV) python -m roboreview.cli ls-setup
