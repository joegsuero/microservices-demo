# Una imagen para todos los servicios de Mercado: cada contenedor elige su orden.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# Vacío: instala de PyPI. Sin red: --no-index --find-links /ruedas (scripts/ruedas.sh).
ARG PIP_ARGS=""
WORKDIR /app
COPY requirements.txt .
COPY requirements.txt .ruedas* /ruedas/
RUN if [ -f /ruedas/requisitos-sin-framework.txt ]; then req=/ruedas/requisitos-sin-framework.txt; \
    else req=requirements.txt; fi; \
    pip install --no-cache-dir $PIP_ARGS -r "$req" && rm -rf /ruedas

COPY mercado ./mercado
COPY config ./config

RUN useradd --system --uid 10001 mercado
USER mercado
