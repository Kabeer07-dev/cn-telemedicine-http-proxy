# Makefile for CS3001 Project 20: Telemedicine HTTP/1.1 Server & Caching Proxy

SHELL := /bin/bash
PYTHON := python3

.PHONY: all setup topo-up topo-down verify-topo server proxy test run-all analyze demo explain clean

all: setup topo-up

setup:
	@echo "Verifying environment and toolchain..."
	@bash scripts/check_env.sh
	@mkdir -p evidence/routing results docs

topo-up:
	@echo "Setting up network namespaces and topology..."
	@sudo bash scripts/topo_up.sh

topo-down:
	@echo "Tearing down network namespaces..."
	@sudo bash scripts/topo_down.sh

verify-topo:
	@echo "Verifying topology, routing, and reachability..."
	@sudo bash scripts/verify_topo.sh

server:
	@echo "Starting HTTP/1.1 Server in namespace 'server'..."
	@sudo ip netns exec server $(PYTHON) -m src.server.server --host 10.0.3.2 --port 8000

proxy:
	@echo "Starting Caching Proxy in namespace 'proxy'..."
	@sudo ip netns exec proxy $(PYTHON) -m src.proxy.proxy --listen 10.0.1.3:8080 --upstream 10.0.3.2:8000

client:
	@echo "Running Benchmark Client in namespace 'client'..."
	@sudo ip netns exec client $(PYTHON) -m src.client.client $(ARGS)

test:
	@echo "Running integration and compliance test suite..."
	@pytest -v tests/

run-all:
	@echo "Running complete benchmark matrix..."
	@sudo $(PYTHON) -m benchmarks.run_matrix

analyze:
	@echo "Generating analysis figures and summary tables..."
	@$(PYTHON) -m benchmarks.plot_results

demo:
	@echo "Launching live demonstration..."
	@bash demo/live_demo.sh

explain:
	@echo "Running offline AI explainer..."
	@$(PYTHON) explainer/explain.py $(ARGS)

clean:
	@echo "Cleaning runtime artifacts and logs..."
	@sudo bash scripts/topo_down.sh 2>/dev/null || true
	@rm -rf __pycache__ src/*/__pycache__ tests/__pycache__ .pytest_cache
	@find . -type f -name "*.pyc" -delete
