#!/bin/sh
# Prepara .ruedas/: todas las dependencias como ruedas, para construir la imagen
# sin red (las máquinas sin salida a PyPI desde los contenedores, como la de CI).
#
#   scripts/ruedas.sh [ruta-a-un-clon-de-remote-framework]
#   docker compose build --build-arg PIP_ARGS="--no-index --find-links /ruedas"
#
# Con red no hace falta: `docker compose build` instala de PyPI y de GitHub.
set -eu
cd "$(dirname "$0")/.."
rm -rf .ruedas && mkdir .ruedas
if [ $# -ge 1 ]; then
    # El framework desde un clon local, en el commit que fija requirements.txt.
    pip wheel --no-deps -w .ruedas "$1"
    grep -v '^remote-framework' requirements.txt > .ruedas/requisitos-sin-framework.txt
    extras="$(sed -n 's/^remote-framework\[\([^]]*\)\].*/\1/p' requirements.txt)"
    echo "remote-framework[$extras]" >> .ruedas/requisitos-sin-framework.txt
    pip wheel -w .ruedas --find-links .ruedas -r .ruedas/requisitos-sin-framework.txt
else
    pip wheel -w .ruedas -r requirements.txt
fi
