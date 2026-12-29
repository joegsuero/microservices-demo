#!/bin/sh
# Puts the marketplace in a cluster, in order: secrets, what it needs, migrations, services.
# Run again after a change: it applies what is different.
#
#   CONTEXT=kind-marketplace deploy/k8s/roll-out.sh kind
#   CONTEXT=... IMAGE=... RDS_ADDRESS=... deploy/k8s/roll-out.sh aws      (up.sh does it)
set -eu
overlay="$1"
: "${CONTEXT:?the kubectl context to deploy to}"
image="${IMAGE:-marketplace:local}"
cd "$(dirname "$0")"

k() { kubectl --context "$CONTEXT" -n marketplace "$@"; }
manifests="$(mktemp)"
trap 'rm -f "$manifests"' EXIT
kubectl kustomize "overlays/$overlay" \
    | sed -e "s#image: marketplace:local#image: $image#" -e "s#RDS_ADDRESS#${RDS_ADDRESS:-}#" > "$manifests"

why() {
    k get pods -o wide || true
    k get events --sort-by=.lastTimestamp | tail -30 || true
    k logs -l tier=job --all-containers --prefix --tail=30 || true
    exit 1
}

kubectl --context "$CONTEXT" create namespace marketplace --dry-run=client -o yaml \
    | kubectl --context "$CONTEXT" apply -f -
python3 render.py --secrets | k apply -f -

k apply -f "$manifests" -l tier=infra
k wait --for=condition=Available deployment -l tier=infra --timeout=300s || why

# A Job can't be changed, and these are safe to repeat.
k delete job -l tier=job --ignore-not-found
k apply -f "$manifests" -l tier=job
k wait --for=condition=Complete job -l tier=job --timeout=300s || why

k apply -f "$manifests" -l tier=app
k wait --for=condition=Available deployment -l tier=app --timeout=300s || why
k get pods
