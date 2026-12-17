#!/bin/sh
# Una base y un usuario por servicio: ninguno lee las tablas de otro.
set -eu
for servicio in cuentas catalogo inventario pagos pedidos; do
    clave="$(cat /run/secrets/bd-$servicio)"
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<SQL
CREATE USER $servicio WITH PASSWORD '$clave';
CREATE DATABASE $servicio OWNER $servicio;
REVOKE ALL ON DATABASE $servicio FROM PUBLIC;
SQL
done
