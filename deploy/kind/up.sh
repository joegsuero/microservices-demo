#!/bin/sh
# The marketplace in a Kubernetes cluster on this computer. Needs docker, kind, kubectl and python3.
#
#   deploy/kind/up.sh
#   kind delete cluster --name marketplace
set -eu
cd "$(dirname "$0")/../.."
python3 production/scripts/make_secrets.py
docker build -t marketplace:local production
kind get clusters | grep -qx marketplace || kind create cluster --config deploy/kind/cluster.yaml --wait 120s
kind load docker-image marketplace:local --name marketplace
CONTEXT=kind-marketplace deploy/k8s/roll-out.sh kind
echo 'API: http://127.0.0.1:8080/docs   traces: http://127.0.0.1:16686   emails: http://127.0.0.1:8025'
