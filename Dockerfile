FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.11

RUN groupadd --gid 10001 bondsmith \
    && useradd --uid 10001 --gid 10001 --create-home --shell /bin/bash bondsmith

WORKDIR /app

FROM base AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb /uv /uvx /usr/local/bin/

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-default-groups --no-install-project

COPY README.md ./
COPY src ./src
RUN uv sync --frozen --no-default-groups

FROM builder AS test

RUN uv sync --frozen --no-default-groups --group test

COPY tests ./tests
COPY benchmarks ./benchmarks
COPY data ./data
COPY docs ./docs
COPY scripts ./scripts
COPY Makefile ./

ARG BONDSMITH_GIT_SHA=unknown
ENV PATH="/app/.venv/bin:$PATH" \
    NUMBA_CACHE_DIR="/home/bondsmith/.cache/numba" \
    BONDSMITH_TEST_PROFILE="quick" \
    BONDSMITH_GIT_SHA="${BONDSMITH_GIT_SHA}"

RUN mkdir -p /home/bondsmith/.cache/numba /tmp/bondsmith_out \
    && chown bondsmith:bondsmith /app /home/bondsmith/.cache/numba /tmp/bondsmith_out

USER bondsmith

RUN python -c "import numba, numpy; from bondsmith.pricing import warmup_numba; warmup_numba(); print('numba', numba.__version__, 'numpy', numpy.__version__)"

ENTRYPOINT ["bondsmith"]
CMD ["run"]

FROM base AS runtime

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/src /app/src
COPY data /app/data
COPY benchmarks /app/benchmarks

ARG BONDSMITH_GIT_SHA=unknown
ENV PATH="/app/.venv/bin:$PATH" \
    NUMBA_CACHE_DIR="/home/bondsmith/.cache/numba" \
    BONDSMITH_GIT_SHA="${BONDSMITH_GIT_SHA}"

RUN mkdir -p /home/bondsmith/.cache/numba /tmp/bondsmith_out \
    && chown bondsmith:bondsmith /app /home/bondsmith/.cache/numba /tmp/bondsmith_out

USER bondsmith

RUN python -c "import numba, numpy; from bondsmith.pricing import warmup_numba; warmup_numba(); print('numba', numba.__version__, 'numpy', numpy.__version__)"

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health')"

CMD ["uvicorn", "bondsmith.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
