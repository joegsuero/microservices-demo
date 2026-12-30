#!/bin/sh
# The marketplace on AWS: EKS, RDS and ECR. IT COSTS MONEY from here until down.sh: see README.md.
# Needs terraform, the aws CLI signed in, docker, kubectl and python3. Terraform shows what it
# is about to make, and asks.
set -eu
cd "$(dirname "$0")/../.."
python3 production/scripts/make_secrets.py
. deploy/aws/env.sh

terraform -chdir=deploy/aws init -input=false
terraform -chdir=deploy/aws apply
out() { terraform -chdir=deploy/aws output -raw "$1"; }
region="$(out region)"
repository="$(out repository)"

# The tag says what is inside: the same files, the same image.
tag="$(find production/Dockerfile production/requirements.txt production/marketplace production/config \
       -type f ! -name '*.pyc' | LC_ALL=C sort | xargs cat | python3 -c \
       'import hashlib, sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest()[:12])')"
if ! aws ecr describe-images --region "$region" --repository-name marketplace \
        --image-ids "imageTag=$tag" >/dev/null 2>&1; then
    aws ecr get-login-password --region "$region" \
        | docker login --username AWS --password-stdin "${repository%%/*}"
    docker build --platform linux/amd64 --provenance=false -t "$repository:$tag" production
    docker push "$repository:$tag"
fi

aws eks update-kubeconfig --region "$region" --name "$(out cluster)" --alias marketplace-aws
CONTEXT=marketplace-aws IMAGE="$repository:$tag" RDS_ADDRESS="$(out database)" \
    deploy/k8s/roll-out.sh aws

cat <<'END'

It is up, and it is charging. Nothing is published: open the API from here with
    kubectl --context marketplace-aws -n marketplace port-forward svc/gateway 8080:8000
When you finish:
    deploy/aws/down.sh
END
