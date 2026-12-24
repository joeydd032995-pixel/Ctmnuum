# Foundation image for FND-CICD-G2. Base image pinned by digest [DECISION: ADR-0014].
# python:3.13-slim digest recorded 2026-12-24 from docker.io/library/python:3.13-slim.
# Multi-stage: uv and the download cache stay in the builder so the runtime image
# does not ship the installer that Trivy flagged on the first single-stage build.

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

WORKDIR /app

RUN pip install --disable-pip-version-check --no-cache-dir uv==0.8.17

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY services ./services
COPY packages ./packages
COPY scripts ./scripts

FROM python:3.13-slim@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin continuum

COPY --from=builder /app /app

# Runtime does not install packages. pip vendors setuptools/msgpack/urllib3 that
# Trivy reports as High findings on the release candidate.
RUN rm -rf /usr/local/lib/python3.13/site-packages/pip \
    /usr/local/lib/python3.13/site-packages/pip-*.dist-info \
    /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.13

USER 10001
CMD ["python", "-c", "print('continuum foundation image')"]
