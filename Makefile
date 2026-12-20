# Prometheus BCI - Makefile
# Requires: conda (Miniconda or Anaconda)

ENV_NAME = timeflux
PYTHON_VERSION = 3.12
APP_CONFIG = app.yaml
PORT = 8002

.PHONY: help install setup run clean update logs config lab lock smoke \
       docker-build docker-run docker-run-hw docker-stop docker-test docker-logs

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-15s\033[0m %s\n", $$1, $$2}'

setup: ## Create the conda environment and install dependencies
	conda create -y --name $(ENV_NAME) python=$(PYTHON_VERSION) pytables
	$(MAKE) install

install: ## Install the locked Python dependencies
	conda run -n $(ENV_NAME) pip install -r requirements.lock

update: ## Install the locked dependencies again (after a git pull)
	conda run -n $(ENV_NAME) pip install -r requirements.lock

lock: ## Resolve requirements.txt again into requirements.lock (needs uv), then run make smoke
	uv pip compile requirements.txt requirements-lab.txt --universal --python-version 3.10 -o requirements.lock

smoke: ## Start the application with simulated sensors and check that it works
	conda run -n $(ENV_NAME) python scripts/smoke_test.py

sync-ui: ## Copy shared UI assets to every route
	@for dir in ui/data_monitoring ui/real_time_detections/brain_metrics ui/real_time_detections/heart_metrics ui/real_time_detections/head_motions ui/real_time_detections/facial_expressions ui/real_time_detections/eeg_quality ui/real_time_detections/multimodal ui/real_time_detections/neurofeedback_art ui/mind_control/motor ui/mind_control/obi1 ui/mind_control/prometheus ui/mind_control/prometheus_2 ui/experiments/nback ui/experiments/stroop ui/experiments/vep ui/robotic_arm ui/settings; do \
		cp ui/common/assets/css/prometheus.css "$$dir/assets/css/shared.css"; \
		cp ui/common/assets/js/nav-sidebar.js "$$dir/assets/js/nav-sidebar.js"; \
	done
	@echo "UI assets synchronized."

config: ## Open the .env configuration UI
	@python3 scripts/setup_ui.py

run: config ## Configure, then launch the Timeflux application
	@mkdir -p logs data
	@echo "  Launching Timeflux in 3s..."
	@sleep 3
	conda run -n $(ENV_NAME) timeflux -d $(APP_CONFIG)

clean: ## Remove the conda environment
	conda env remove -y --name $(ENV_NAME)

lab: ## Offline lab: a report from an EEG recording (make lab FILE=recording.edf)
	@python3 -m lab $(if $(FILE),$(FILE),--demo) --open

logs: ## Show the latest log file
	@ls -t logs/*.log 2>/dev/null | head -1 | xargs cat 2>/dev/null || echo "No log found"

# ── Docker (config in deploy/) ──────────────────────────────────────────────

COMPOSE = docker compose -f deploy/docker-compose.yml

docker-build: ## Build the Docker image
	$(COMPOSE) build prometheus

docker-run: ## Run in simulation mode (dummy EEG, fake PPG)
	@mkdir -p data logs models
	$(COMPOSE) up -d prometheus

docker-run-hw: ## Run with hardware access (USB/BT EEG, camera, BITalino)
	@mkdir -p data logs models
	$(COMPOSE) --profile hardware up -d prometheus-hw

docker-stop: ## Stop the container
	$(COMPOSE) --profile hardware down

docker-test: ## Run the tests in Docker
	$(COMPOSE) build tests
	$(COMPOSE) run --rm tests

docker-logs: ## Follow the container logs
	$(COMPOSE) logs -f prometheus
