# Shortcuts for the commands of the lab READMEs. Run "make" to list them.
# Make prints each command before it runs it: copy it to run it by hand.
SHELL := /bin/bash
.DEFAULT_GOAL := help

COMPOSE := docker compose -p infrahub-talk
SCHEMAS := /lab/00_setup/schemas/library/base \
	/lab/00_setup/schemas/library/extensions/location_site \
	/lab/00_setup/schemas/library/extensions/cable \
	/lab/00_setup/schemas/lab.yml

# Defaults: set any of them on the command line, for example "make impact BRANCH=maint-rtr-par-01".
BRANCH ?= main
SITES ?= 3
CHECK ?= firewall_dual_homing
ROUTER ?= rtr-par-01
SOURCE ?= webshop-01
DESTINATION ?= crm-02
# A step target without BEAT lists the beats of its step.
BEAT ?= --help

.PHONY: help setup up preflight down reset info cypher load_schema seed \
	explanation branch_cost push_checks check ci dependencies impact traversal paths lint

help: ## Show this help
	@echo "Usage: make TARGET [VARIABLE=value ...]"
	@awk 'BEGIN {FS = ":.*## "} /^##@ / {printf "\n%s\n", substr($$0, 5)} /^[a-z_]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo
	@echo "Variables and defaults: BRANCH=$(BRANCH) SITES=$(SITES) CHECK=$(CHECK) ROUTER=$(ROUTER)"
	@echo "  SOURCE=$(SOURCE) DESTINATION=$(DESTINATION) BEAT (a beat name; without it, the list of beats)"
	@echo "  INFRAHUB_PORT (UI port for make up, default 8000)"
	@echo
	@echo "Examples:"
	@echo "  make setup"
	@echo "  make explanation BEAT=edit"
	@echo "  make impact BRANCH=maint-rtr-par-01"

##@ The stack
setup: up load_schema seed push_checks ## Everything before the first demo: start, schemas, data, checks (about 4 min)

# Laptop sizing: 1 API worker instead of 4, and 2 task workers so that a hung flow run blocks only one of them.
# Set both on every start, also by hand: without them, compose goes back to 4 API workers. Use the defaults to measure.
up: ## Start the stack with the laptop sizing, then run the preflight check
	WEB_CONCURRENCY=1 INFRAHUB_TASK_WORKER_REPLICAS=2 $(COMPOSE) up -d --wait
	./potential_issues/preflight.sh

preflight: ## Check that the task workers take flows: after every start, before a demo
	./potential_issues/preflight.sh

down: ## Stop the stack, keep the data
	$(COMPOSE) down

reset: ## Stop the stack and delete all its data
	$(COMPOSE) down -v

info: ## Print the Infrahub version and the connection status
	./run.sh infrahubctl info

cypher: ## Open a Cypher shell on the Neo4j database
	$(COMPOSE) exec database cypher-shell -u neo4j -p admin

##@ Step 0: setup
load_schema: ## Load the schema library and the lab extension
	./run.sh infrahubctl schema load $(SCHEMAS) --wait 60

seed: ## Create the lab data (SITES, BRANCH)
	./run.sh python /lab/00_setup/seed.py --sites $(SITES) --branch $(BRANCH)

##@ Step 1: what a branch is in the graph
explanation: ## Run one beat of the step (BEAT)
	./run.sh python /lab/01_explanation/scenario.py $(BEAT)

branch_cost: ## Create and delete a branch: time and graph cost
	./run.sh python /lab/01_explanation/branch_cost.py --delete

##@ Step 2: checks on a proposed change
push_checks: ## Publish checks-repo/ to Gitea and import it into Infrahub
	./02_ci/push_checks.sh

check: ## Run one check from the local files, without a proposed change (CHECK, BRANCH)
	./run.sh sh -c 'cd /lab/02_ci/checks-repo && infrahubctl check $(CHECK) --branch $(BRANCH)'

ci: ## Run one beat of the step (BEAT)
	./run.sh python /lab/02_ci/scenario.py $(BEAT)

##@ Step 3: dependencies of a router
dependencies: ## Run one beat of the step (BEAT)
	./run.sh python /lab/03_dependencies/scenario.py $(BEAT)

impact: ## Applications exposed and impacted when a router stops (ROUTER, BRANCH)
	./run.sh python /lab/03_dependencies/impact.py $(ROUTER) --branch $(BRANCH)

##@ Step 4: paths between two applications
traversal: ## Run one beat of the step (BEAT)
	./run.sh python /lab/04_traversal/scenario.py $(BEAT)

paths: ## Paths between two applications, with the status of each hop (SOURCE, DESTINATION, BRANCH)
	./run.sh python /lab/04_traversal/paths.py --source $(SOURCE) --destination $(DESTINATION) --branch $(BRANCH)

##@ The code
lint: ## Format and lint the Python code
	uvx ruff format . && uvx ruff check .
