SHELL := /bin/sh
BLOOD ?= blood
STRIP ?= strip
CC ?= cc

.PHONY: all check test embed build build-bloodflow build-bloodsheet build-bloodframe \
        integration ui-test security-test demo bench stress-10m stress-bloodflow verify install macos-apps clean help

all: build

help:
	@echo "Blood Trio Makefile targets:"
	@echo "  make check            - Run 'blood check' on all 3 projects"
	@echo "  make test             - Run 'blood test' + BloodSheet UI JS tests"
	@echo "  make embed            - Regenerate ui.blood embeds for BloodFlow & BloodSheet"
	@echo "  make build            - Build & strip all 3 native release binaries (macOS & Linux)"
	@echo "  make integration      - Run all 3 integration test suites"
	@echo "  make security-test    - Run cross-project security & edge-case tests"
	@echo "  make verify           - Full pre-push gate (embed + check + test + build + integration + security)"
	@echo "  make demo             - Run end-to-end 3-tool demo pipeline"
	@echo "  make bench            - Compile rss_timer and benchmark 100k rows"
	@echo "  make stress-10m       - Run 10M-row stress test across BloodFrame, BloodSheet & BloodFlow"
	@echo "  make stress-bloodflow - Run 10M-row BloodFlow CSV/JSON/JSONL/Top-K pipeline stress test"
	@echo "  make install          - Build and install all binaries into ~/.local/bin"
	@echo "  make macos-apps       - Build native macOS .app and .dmg bundles into dist/"
	@echo "  make clean            - Remove compiled binaries and temporary artifacts"

embed:
	python3 bloodflow/scripts/embed.py
	python3 bloodsheet/scripts/embed.py

check:
	cd bloodflow  && $(BLOOD) check
	cd bloodsheet && $(BLOOD) check
	cd bloodframe && $(BLOOD) check

ui-test:
	node bloodsheet/tests/ui_js_test.mjs

test: ui-test
	cd bloodflow  && $(BLOOD) test
	cd bloodsheet && $(BLOOD) test
	cd bloodframe && $(BLOOD) test

build-bloodflow:
	cd bloodflow && $(BLOOD) build --release --opt z --lto full bloodflow.main -o bloodflow && $(STRIP) bloodflow

build-bloodsheet:
	cd bloodsheet && $(BLOOD) build --release --opt 3 --lto full bloodsheet.main -o bloodsheet && $(STRIP) bloodsheet

build-bloodframe:
	cd bloodframe && $(BLOOD) build --release --opt 3 --lto full bloodframe.main -o bloodframe && $(STRIP) bloodframe

build: build-bloodflow build-bloodsheet build-bloodframe
	@ls -lh bloodflow/bloodflow bloodsheet/bloodsheet bloodframe/bloodframe

integration:
	sh bloodflow/tests/integration.sh
	sh bloodsheet/tests/integration.sh
	sh bloodframe/tests/integration.sh

security-test:
	python3 scripts/security_edge_tests.py

demo:
	sh scripts/demo.sh

scripts/rss_timer: scripts/rss_timer.c
	$(CC) -O2 scripts/rss_timer.c -o scripts/rss_timer

bench: scripts/rss_timer
	python3 scripts/bench_trio.py --rows 100000 --repeats 7

stress-10m: scripts/rss_timer
	python3 scripts/stress_10m.py --rows 10000000 --cleanup-rows 1000000

stress-bloodflow: scripts/rss_timer
	python3 scripts/stress_bloodflow_pipelines.py

verify: embed check test build integration security-test
	@echo "ALL VERIFICATION GATES PASSED"

install:
	sh install.sh --from-source

macos-apps: build
	sh macos-apps/build-macos-apps.sh dist

clean:
	rm -f bloodflow/bloodflow bloodsheet/bloodsheet bloodframe/bloodframe scripts/rss_timer
