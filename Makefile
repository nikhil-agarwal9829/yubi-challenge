.PHONY: run serve test test-full bench data lint typecheck docker-build clean

IMAGE_TEST := bondsmith:test
IMAGE_RUNTIME := bondsmith:runtime
OUT ?= ./out
DATA ?=
VALUATION_DATE ?=
DEFAULT_YIELD ?=
BENCH_MAX_N ?= 1000000
GIT_SHA := $(strip $(shell git rev-parse --short HEAD 2>NUL || git rev-parse --short HEAD 2>/dev/null))
BUILD_SHA := $(if $(GIT_SHA),$(GIT_SHA),unknown)

ifeq ($(OS),Windows_NT)
run:
	@powershell -NoProfile -Command "$$t0 = [Diagnostics.Stopwatch]::StartNew(); docker build --target test --build-arg BONDSMITH_GIT_SHA=$(BUILD_SHA) -t $(IMAGE_TEST) .; if ($$LASTEXITCODE -ne 0) { exit $$LASTEXITCODE }; $$t0.Stop(); $$bsec = [math]::Round($$t0.Elapsed.TotalSeconds, 2); $$envArgs = @('-e', \"BONDSMITH_DOCKER_BUILD_SEC=$$bsec\"); if ('$(strip $(VALUATION_DATE))' -ne '') { $$envArgs += @('-e', 'BONDSMITH_VALUATION_DATE=$(strip $(VALUATION_DATE))') }; if ('$(strip $(DEFAULT_YIELD))' -ne '') { $$envArgs += @('-e', 'BONDSMITH_DEFAULT_YIELD=$(strip $(DEFAULT_YIELD))') }; if ('$(strip $(DATA))' -eq '') { docker run --rm @envArgs $(IMAGE_TEST) } else { New-Item -ItemType Directory -Force -Path '$(OUT)' | Out-Null; docker run --rm @envArgs -v '$(abspath $(DATA)):/data:ro' -v '$(abspath $(OUT)):/out' $(IMAGE_TEST) run --input /data --out /out }"
else
run:
	@t0=$$(date +%s); docker build --target test --build-arg BONDSMITH_GIT_SHA=$(BUILD_SHA) -t $(IMAGE_TEST) . && t1=$$(date +%s) && bsec=$$((t1 - t0)) && set -- -e "BONDSMITH_DOCKER_BUILD_SEC=$$bsec" && { [ -z "$(strip $(VALUATION_DATE))" ] || set -- "$$@" -e "BONDSMITH_VALUATION_DATE=$(strip $(VALUATION_DATE))"; } && { [ -z "$(strip $(DEFAULT_YIELD))" ] || set -- "$$@" -e "BONDSMITH_DEFAULT_YIELD=$(strip $(DEFAULT_YIELD))"; } && if [ -z "$(strip $(DATA))" ]; then docker run --rm "$$@" $(IMAGE_TEST); else mkdir -p "$(OUT)" && chmod 0777 "$(OUT)" && docker run --rm "$$@" -v "$(abspath $(DATA)):/data:ro" -v "$(abspath $(OUT)):/out" $(IMAGE_TEST) run --input /data --out /out; fi
endif

docker-build:
	docker build --target runtime --build-arg BONDSMITH_GIT_SHA=$(BUILD_SHA) -t $(IMAGE_RUNTIME) .

serve: docker-build
	docker run --rm -p 8000:8000 $(IMAGE_RUNTIME)

test:
	BONDSMITH_TEST_PROFILE=quick uv run pytest -q --cov=src --cov-report=term-missing

test-full:
	BONDSMITH_TEST_PROFILE=full uv run pytest -q --cov=src --cov-report=term-missing

bench:
	uv run python benchmarks/run_benchmarks.py --max-n $(BENCH_MAX_N)

data:
	uv run bondsmith simulate --n 1000 --seed 42 --out data/sample

lint:
	uv run ruff check src tests scripts
	uv run ruff format --check src tests scripts

typecheck:
	uv run mypy --strict src

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov dist build
