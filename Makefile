# All commands run in the robocheck conda env (CONDA_ENV=... picks another; ENV= uses the current Python).
# Settings come from .env (copy .env.example). ARGS passes arguments on: make report ARGS="--taxonomy my-task.json".
CONDA_ENV ?= robocheck
ENV := conda run --no-capture-output -n $(CONDA_ENV)
-include .env
export

.PHONY: install install-ml install-label test test-e2e review import import-labels audit apply-labels frames export update from-videos label use-model demo demo-wheel train prelabel report

install:
	$(ENV) python -m pip install -r requirements.txt
	cd web && $(ENV) npm ci --no-fund --no-audit && $(ENV) npm run build

install-ml:
	$(ENV) python -m pip install -r requirements-ml.txt

install-label:
	$(ENV) python -m pip install -r requirements-label.txt

test:
	$(ENV) python -m pytest -q -m "not e2e"
	cd web && $(ENV) npm test

test-e2e:
	$(ENV) python -m playwright install chromium
	$(ENV) python -m pytest -q -m e2e

review:
	$(ENV) python -m robocheck.cli review $(ARGS)

import:
	$(ENV) python -m robocheck.cli import-lerobot $(ARGS)

import-labels:
	$(ENV) python -m robocheck.cli import-labels $(ARGS)

audit:
	$(ENV) python -m robocheck.cli audit $(ARGS)

apply-labels:
	$(ENV) python -m robocheck.cli apply-labels $(ARGS)

frames:
	$(ENV) python -m robocheck.cli frames $(ARGS)

export:
	$(ENV) python -m robocheck.cli export $(ARGS)

update:
	$(ENV) python -m robocheck.cli update $(ARGS)

from-videos:
	$(ENV) python -m robocheck.cli from-videos $(ARGS)

label:
	$(ENV) python -m robocheck.cli label $(ARGS)

use-model:
	$(ENV) python -m robocheck.cli use-model $(ARGS)

demo:
	$(ENV) python -m robocheck.demo $(ARGS)

# The wheel for a GitHub release: the package, the built web app and the demo's clips. Needs uv.
demo-wheel:
	$(ENV) python -c "from pathlib import Path; from robocheck.demo import make_clips; make_clips(Path('build/demo'))"
	cd web && $(ENV) npm run build
	uv build --wheel

train:
	$(ENV) python -m robocheck.cli train $(ARGS)

prelabel:
	$(ENV) python -m robocheck.cli prelabel $(ARGS)

report:
	$(ENV) python -m robocheck.cli report $(ARGS)
