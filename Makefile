# make check   the static checks, the recomputations, line 3's training data, the isolation check, the series runners and the memory probe, each shown its breaks (no cluster)
# make up      the verified flagship release, the weights, and a kind cluster
# make test    the CPU row measured on that cluster, every number recomputed
# make down    the kind cluster gone (the release and the weights stay in .cache/)
SHELL := /bin/bash
export PATH := $(CURDIR)/.cache/bin:$(PATH)
FLAGSHIP_DIR = $(shell ./scripts/sources.sh path flagship)
BOUNDARY_DIR = $(shell ./scripts/sources.sh path boundary)

.PHONY: tools check up test down

tools:
	@./scripts/install-tools.sh >/dev/null

check: tools
	./tests/plant_runner.sh
	PLANTS=tests/plant-runner-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/plant_runner.sh
	./scripts/validate.sh
	FLAGSHIP="$(FLAGSHIP_DIR)" BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/static-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- bash scripts/validate.sh
	./tests/recompute.sh
	FLAGSHIP="$(FLAGSHIP_DIR)" PLANTS=tests/recompute-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/recompute.sh
	python3 -I tests/boundary_parts.py
	PLANTS=tests/boundary-parts-plants.tsv python3 -I -u tests/plant-violations.py -- python3 -I tests/boundary_parts.py
	./tests/line2.sh
	BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/line2-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- bash tests/line2.sh
	BOUNDARY="$(BOUNDARY_DIR)" ./tests/metal_cuda.sh
	BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/metal-cuda-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- bash tests/metal_cuda.sh
	BOUNDARY="$(BOUNDARY_DIR)" ./tests/mac_questions.sh
	BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/mac-questions-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- bash tests/mac_questions.sh
	BOUNDARY="$(BOUNDARY_DIR)" python3 -I tests/versions_parts.py
	BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/versions-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- python3 -I tests/versions_parts.py
	BOUNDARY="$(BOUNDARY_DIR)" python3 -I tests/files_parts.py
	BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/files-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- python3 -I tests/files_parts.py
	FLAGSHIP="$(FLAGSHIP_DIR)" python3 -I tests/agents_parts.py
	FLAGSHIP="$(FLAGSHIP_DIR)" PLANTS=tests/agents-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- python3 -I tests/agents_parts.py
	BOUNDARY="$(BOUNDARY_DIR)" python3 -I tests/long_context_parts.py
	BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/long-context-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- python3 -I tests/long_context_parts.py
	BOUNDARY="$(BOUNDARY_DIR)" python3 -I tests/long_context_granite_parts.py
	BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/long-context-granite-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- python3 -I tests/long_context_granite_parts.py
	BOUNDARY="$(BOUNDARY_DIR)" ./tests/long_context_bench.sh
	BOUNDARY="$(BOUNDARY_DIR)" QUESTION=granite ./tests/long_context_bench.sh
	BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/long-context-bench-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/long_context_bench.sh
	BOUNDARY="$(BOUNDARY_DIR)" ./tests/metal_cuda_bench.sh
	BOUNDARY="$(BOUNDARY_DIR)" PLANTS=tests/metal-cuda-bench-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/metal_cuda_bench.sh
	FLAGSHIP="$(FLAGSHIP_DIR)" ./tests/train_data.sh
	FLAGSHIP="$(FLAGSHIP_DIR)" PLANTS=tests/train-data-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- bash tests/train_data.sh
	./tests/card_alone.sh
	PLANTS=tests/card-alone-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/card_alone.sh
	./tests/isolation.sh
	PLANTS=tests/isolation-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/isolation.sh
	./tests/series.sh
	FLAGSHIP="$(FLAGSHIP_DIR)" PLANTS=tests/series-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/series.sh
	FLAGSHIP="$(FLAGSHIP_DIR)" ./tests/mac_series.sh
	FLAGSHIP="$(FLAGSHIP_DIR)" PLANTS=tests/mac-series-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/mac_series.sh
	./tests/kasa_log.sh
	PLANTS=tests/kasa-log-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/kasa_log.sh
	./tests/shelly_log.sh
	PLANTS=tests/shelly-log-plants.tsv PLANT_JOBS=cores python3 -I -u tests/plant-violations.py -- bash tests/shelly_log.sh
	./tests/nightly.sh
	PLANTS=tests/nightly-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/nightly.sh
	./tests/memory_probe.sh
	PLANTS=tests/memory-probe-plants.tsv python3 -I -u tests/plant-violations.py -- bash tests/memory_probe.sh

up: tools
	./scripts/up.sh

test: tools
	./tests/e2e.sh

down:
	./scripts/down.sh
