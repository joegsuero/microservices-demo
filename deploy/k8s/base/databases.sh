#!/bin/sh
# One database and one user per service, as production/infra/postgres-init.sh does for compose.
# The difference: this one runs from outside the server, as a user that can create databases
# and roles but is no superuser, which is what a managed Postgres gives you. Safe to repeat.
set -eu
PGPASSWORD="$(cat /run/secrets/db-admin)"
export PGPASSWORD
until pg_isready -q; do sleep 2; done
for service in accounts catalog inventory payments orders; do
    password="$(cat "/run/secrets/db-$service")"
    psql -v ON_ERROR_STOP=1 -v service="$service" -v password="$password" -d postgres <<'SQL'
SELECT format('CREATE ROLE %I LOGIN', :'service')
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'service') \gexec
ALTER ROLE :"service" PASSWORD :'password';
-- Creating a role gives the right to grant it, not to act as it, and to give it a
-- database one must be able to act as it.
GRANT :"service" TO CURRENT_USER WITH INHERIT TRUE, SET TRUE;
SELECT format('CREATE DATABASE %I OWNER %I', :'service', :'service')
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'service') \gexec
REVOKE ALL ON DATABASE :"service" FROM PUBLIC;
SQL
done
