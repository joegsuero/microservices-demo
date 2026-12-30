# shellcheck shell=sh disable=SC2089,SC2090   # the quotes are part of the value: a list, for Terraform
# Sourced by up.sh and down.sh, from the root of the repository.
TF_VAR_db_admin_password="$(cat production/secrets/db-admin)"
if [ -z "${TF_VAR_admin_cidrs:-}" ]; then
    TF_VAR_admin_cidrs="[\"$(curl -fsS --max-time 10 https://checkip.amazonaws.com)/32\"]"
fi
export TF_VAR_db_admin_password TF_VAR_admin_cidrs
