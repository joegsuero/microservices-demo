# One image for every Marketplace service: each container picks its own command.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# Empty: install from PyPI. Offline: --no-index --find-links /wheels (scripts/wheels.sh).
ARG PIP_ARGS=""
WORKDIR /app
COPY requirements.txt .
COPY requirements.txt .wheels* /wheels/
RUN if [ -f /wheels/requirements-without-framework.txt ]; then req=/wheels/requirements-without-framework.txt; \
    else req=requirements.txt; fi; \
    pip install --no-cache-dir $PIP_ARGS -r "$req" && rm -rf /wheels

COPY marketplace ./marketplace
COPY config ./config

RUN useradd --system --uid 10001 marketplace
USER marketplace
