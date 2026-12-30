#!/bin/sh
# The user that a managed Postgres would give: it creates roles and databases, and is no superuser.
set -eu
psql -v ON_ERROR_STOP=1 -v password="$(cat /run/secrets/db-admin)" \
     --username "$POSTGRES_USER" --dbname postgres <<'SQL'
CREATE ROLE marketplace_admin LOGIN CREATEDB CREATEROLE PASSWORD :'password';
SQL
