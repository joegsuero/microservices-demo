#!/bin/sh
# One database and one user per service: none of them reads another's tables.
set -eu
for service in accounts catalog inventory payments orders; do
    password="$(cat /run/secrets/db-$service)"
    psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<SQL
CREATE USER $service WITH PASSWORD '$password';
CREATE DATABASE $service OWNER $service;
REVOKE ALL ON DATABASE $service FROM PUBLIC;
SQL
done
