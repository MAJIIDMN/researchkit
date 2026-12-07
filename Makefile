# Keep system-wide PYTHONPATH entries (e.g. ROS) out of the project venv.
unexport PYTHONPATH
# --no-sync: keep whichever extras `make setup` installed.
RUN := uv run --no-sync
CONFIG ?= configs/systems/multi.yaml
DATASET ?= evals/toy_questions.jsonl
SYSTEMS ?= configs/systems/single.yaml configs/systems/multi_no_critic.yaml configs/systems/multi.yaml configs/systems/multi_data.yaml
QUESTION ?= How did kelp farming change the economy, and how did the tern colony recover?

.PHONY: help setup lint format test run eval ablation serve stages docker

help:             ## list targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed 's/:.*##/\t/'

setup:            ## install the package, dev tools and every extra (llm, web, ui, data)
	uv sync --extra llm --extra web --extra ui --extra data
	@test -f .env || cp .env.example .env

lint:             ## ruff lint and format check
	$(RUN) ruff check .
	$(RUN) ruff format --check .

format:           ## apply ruff fixes and formatting
	$(RUN) ruff check --fix .
	$(RUN) ruff format .

test:             ## offline test suite (no network, no API keys)
	$(RUN) pytest

run:              ## research QUESTION with CONFIG (offline by default), output under runs/<id>/
	$(RUN) researchkit run "$(QUESTION)" -c $(CONFIG)

eval:             ## run CONFIG over DATASET, write runs/eval-<stamp>-<system>/
	$(RUN) researchkit eval -c $(CONFIG) -d $(DATASET)

ablation:         ## compare SYSTEMS on DATASET, write runs/ablation-<stamp>/ablation.md
	$(RUN) researchkit ablation $(foreach c,$(SYSTEMS),-c $(c)) -d $(DATASET)

serve:            ## live trace viewer on http://localhost:8501
	$(RUN) streamlit run app/trace_viewer.py --server.address=127.0.0.1

stages:           ## list the implementations each stage can use
	$(RUN) researchkit stages

docker:           ## build the image and serve the viewer on http://localhost:8501
	docker compose up --build
