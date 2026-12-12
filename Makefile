# TatkalGuard developer entry points (plan §6.6).
# Compatible with GNU make 3.81 (macOS default): no .ONESHELL, !=, $(file), undefine, .RECIPEPREFIX.
# Every target delegates to a script so CI and local runs are identical.

SHELL := /bin/bash
GIT_SHA := $(shell git rev-parse --short HEAD 2>/dev/null || echo dev)

.PHONY: help setup lint typecheck test-unit test-integration ml-train build test-e2e \
        test-concurrency test-infra check ci cluster-up cluster-down infra-up infra-down \
        doctor up down seed elk-up

help:
	@echo "Targets: setup lint typecheck test-unit test-integration ml-train build test-e2e"
	@echo "         test-concurrency test-infra check ci cluster-up cluster-down infra-up"
	@echo "         infra-down doctor up down seed elk-up"

setup:
	bash scripts/ci/setup.sh
	uv run pre-commit install

lint:
	bash scripts/ci/lint.sh

typecheck:
	bash scripts/ci/typecheck.sh

test-unit:
	bash scripts/ci/unit.sh

test-integration:
	bash scripts/ci/integration.sh

ml-train:
	GIT_SHA=$(GIT_SHA) bash scripts/ci/ml.sh

build:
	GIT_SHA=$(GIT_SHA) bash scripts/ci/build.sh

test-e2e:
	GIT_SHA=$(GIT_SHA) bash scripts/ci/e2e.sh

test-concurrency:
	GIT_SHA=$(GIT_SHA) bash scripts/ci/concurrency-gate.sh

test-infra:
	bash scripts/ci/infra-lint.sh

check: lint typecheck test-unit test-infra

ci: check
	GIT_SHA=$(GIT_SHA) bash scripts/ci/ml.sh
	GIT_SHA=$(GIT_SHA) bash scripts/ci/build.sh
	bash scripts/ci/integration.sh
	GIT_SHA=$(GIT_SHA) bash scripts/ci/e2e.sh
	GIT_SHA=$(GIT_SHA) bash scripts/ci/concurrency-gate.sh
	GIT_SHA=$(GIT_SHA) bash scripts/ci/trivy.sh

cluster-up:
	bash scripts/dev/cluster-up.sh

cluster-down:
	bash scripts/dev/cluster-down.sh

infra-up:
	bash scripts/dev/infra-up.sh

infra-down:
	bash scripts/dev/infra-down.sh

doctor:
	bash scripts/dev/doctor.sh

up:
	bash scripts/dev/up.sh

down:
	bash scripts/dev/down.sh

seed:
	bash scripts/dev/seed.sh

elk-up:
	bash scripts/dev/elk-up.sh
