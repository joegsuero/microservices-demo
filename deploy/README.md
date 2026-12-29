# The marketplace on Kubernetes and AWS

The seven services of [`production/`](../production/), on a cluster. The same manifests run on
your computer with [kind](https://kind.sigs.k8s.io/) and on AWS with EKS, and the services'
code is the same as with compose: not a line of it knows where it runs.

| | Your computer | AWS |
|:--|:--|:--|
| Cluster | kind | EKS, two `t3.medium` nodes |
| Postgres | a pod | RDS, reachable from the cluster only |
| Redis, traces, emails | pods | pods; the disk of Redis is EBS |
| The image | loaded into the cluster | ECR |
| Getting in | `127.0.0.1:8080` | `kubectl port-forward`; nothing is published |
| Cost | none | about **$0.21 an hour**, some $160 if left on for a month |

```
deploy/
  k8s/
    render.py         writes base/services.yaml from who calls whom, and the Secrets
    base/             what is the same in every cluster
    overlays/kind/    Postgres as a pod, ports on this computer
    overlays/aws/     Postgres is RDS, disks are EBS
    roll-out.sh       secrets, infrastructure, migrations and services, in that order
  kind/up.sh          the cluster on your computer
  aws/                Terraform, up.sh and down.sh
  tests/bin/docker    lets the system tests of compose run against a cluster
```

## On your computer

Needs Docker, kind, kubectl and Python 3.

```sh
deploy/kind/up.sh
pip install -r production/requirements.txt pytest pytest-timeout requests
PATH="$PWD/deploy/tests/bin:$PATH" pytest production/tests/system -q
kind delete cluster --name marketplace
```

It uses the ports of the compose stack, so stop that one first. CI does the same on every push
([`deploy.yml`](../.github/workflows/deploy.yml)).

## On AWS

> **It costs money from `up.sh` until `down.sh`**, whether or not anybody uses it. CI checks this
> Terraform with `validate`, which does not ask AWS: read the plan it shows before you say yes.

Needs an AWS account, Terraform 1.11 or later, the AWS CLI signed in, Docker, kubectl and Python 3.

1. Set a **spend limit** for the project in AWS Settings. It is what stops the bill if you
   forget to: `TF_VAR_alert_email` only gets you a warning.
2. `deploy/aws/up.sh`. Terraform lists what it will make and asks. The cluster and the database
   take a while.
3. Open the API, and look at the traces and the emails:

   ```sh
   kubectl --context marketplace-aws -n marketplace port-forward svc/gateway 8080:8000 &
   kubectl --context marketplace-aws -n marketplace port-forward svc/mailpit 8025:8025 &
   kubectl --context marketplace-aws -n marketplace port-forward svc/jaeger 16686:16686 &
   ```

4. The system tests go through those ports. The ones that inject faults are skipped here.

   ```sh
   MARKETPLACE_CONTEXT=marketplace-aws PATH="$PWD/deploy/tests/bin:$PATH" \
       pytest production/tests/system -q
   ```

5. `deploy/aws/down.sh`. It deletes everything, data included, and lists what is left with the
   project's tag, which should be nothing.

The Terraform state is a file in `deploy/aws/`, and git ignores it. **Do not lose it while the
stack is up**: `down.sh` needs it to know what to delete.

### What it costs

On demand prices in `us-east-1` looked up on December 29, 2026, before tax and traffic.

| | An hour |
|:--|--:|
| EKS control plane | $0.100 |
| Two `t3.medium` nodes | $0.083 |
| RDS `db.t4g.micro` | about $0.016 |
| Two public addresses | $0.010 |
| **Total** | **about $0.21** |

The disks (some 60 GB) add a few dollars in a whole month, and cents in a day.

## Why it is like this

- **A Secret for each service**, with the password of its database and the signing keys of its
  pairs, and nothing else. `render.py` works them out from the same `CALLS` that compose uses,
  so nobody mounts the wrong one by hand.
- **Postgres is `postgres` everywhere.** On AWS that name is an `ExternalName` that points to
  RDS, so no service has another configuration.
- **The databases are made by a user that is no superuser**, on your computer too, because RDS
  gives you no superuser. What only a superuser can do fails in CI and not on AWS.
- **Migrations are Jobs that finish before the services start**, not something each replica
  does when it starts.
- **Ready and alive are different questions.** A service is ready when its table and Redis
  answer, and alive when its port does: with Redis down, restarting all of them would fix nothing.
- **Pods run without root**, on a read-only disk, with no Linux capabilities and no Kubernetes token.
- **The database password is not in the Terraform state**: it goes in a write-only argument.

## What it leaves out

- **A public address.** The gateway hands out tokens, so publishing it means a domain and TLS:
  the AWS Load Balancer Controller and an ACM certificate.
- **More than one replica**, autoscaling and disruption budgets. The nodes are for a demo.
- **Private nodes.** They have public addresses, closed to the outside, to save the NAT gateway.
- **Network policies** between the services. Today what separates them is the signature of each call.
- **Deploying from CI.** With a cluster that lives for some hours, it is done from your computer.
- **Google Cloud.** `k8s/base` should serve as it is; it needs an overlay and its Terraform.
