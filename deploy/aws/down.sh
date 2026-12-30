#!/bin/sh
# Deletes everything up.sh made, data included. Terraform lists it, and asks.
set -eu
cd "$(dirname "$0")/../.."
. deploy/aws/env.sh
region="$(terraform -chdir=deploy/aws output -raw region)"

# First what Kubernetes made and Terraform does not know: the disk of Redis. It goes with its
# claim, and only while the cluster is there to delete it.
if aws eks describe-cluster --region "$region" --name marketplace >/dev/null 2>&1; then
    aws eks update-kubeconfig --region "$region" --name marketplace --alias marketplace-aws
    kubectl --context marketplace-aws delete namespace marketplace --ignore-not-found --timeout=180s
    kubectl --context marketplace-aws wait --for=delete persistentvolume --all --timeout=120s
fi
terraform -chdir=deploy/aws destroy

echo 'Still in the account with the tag of this project (a list with nothing in it is what you want;'
echo 'AWS can take some minutes to forget what was just deleted):'
aws resourcegroupstaggingapi get-resources --region "$region" \
    --tag-filters Key=Project,Values=microservices-demo \
    --query 'ResourceTagMappingList[].ResourceARN' --output text
