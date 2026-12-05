.PHONY: run serve test test-full bench data lint typecheck docker-build clean

IMAGE_TEST := bondsmith:test
IMAGE_RUNTIME := bondsmith:runtime
OUT ?= ./out
BENCH_MAX_N ?= 1000000

ifeq ($(OS),Windows_NT)
run:
	@powershell -NoProfile -Command "$$t0 = [Diagnostics.Stopwatch]::StartNew(); docker build --target test -t $(IMAGE_TEST) .; if ($$LASTEXITCODE -ne 0) { exit $$LASTEXITCODE }; $$t0.Stop(); $$bsec = [math]::Round($$t0.Elapsed.TotalSeconds, 2); if ('$(strip $(DATA))' -eq '') { docker run --rm -e BONDSMITH_DOCKER_BUILD_SEC=$$bsec $(IMAGE_TEST) } else { New-Item -ItemType Directory -Force -Path '$(OUT)' | Out-Null; docker run --rm -e BONDSMITH_DOCKER_BUILD_SEC=$$bsec -v '$(abspath $(DATA)):/data:ro' -v '$(abspath $(OUT)):/out' $(IMAGE_TEST) run --input /data --out /out }"
else
run:
	@t0=$$(date +%s); docker build --target test -t $(IMAGE_TEST) . && t1=$$(date +%s) && bsec=$$((t1 - t0)) && if [ -z "$(strip $(DATA))" ]; then docker run --rm -e BONDSMITH_DOCKER_BUILD_SEC="$$bsec" $(IMAGE_TEST); else mkdir -p "$(OUT)" && chmod 0777 "$(OUT)" && docker run --rm -e BONDSMITH_DOCKER_BUILD_SEC="$$bsec" -v "$(abspath $(DATA)):/data:ro" -v "$(abspath $(OUT)):/out" $(IMAGE_TEST) run --input /data --out /out; fi
endif

docker-build:
	docker build --target runtime -t $(IMAGE_RUNTIME) .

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
