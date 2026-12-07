#!/usr/bin/env bash
# Exercise the admin config using the Terraform and Bicep versions in the product.
set -euo pipefail
image=${1:?usage: bash tests/infra.sh IMAGE}
cd "$(dirname "$0")/.."
# Stream only public inputs. Local backend state, plans and .tfvars stay on the host.
COPYFILE_DISABLE=1 tar -cf - infra/terraform/*.tf infra/terraform/.terraform.lock.hcl \
  infra/terraform/tests/*.tftest.hcl infra/azure/main.bicep |
  docker run --rm -i --pull=never "$image" bash -euc '
    workdir=$(mktemp -d)
    cd "$workdir"
    tar -xf -
    terraform -chdir=infra/terraform fmt -check -recursive
    terraform -chdir=infra/terraform init -backend=false -lockfile=readonly -input=false
    terraform -chdir=infra/terraform validate
    terraform -chdir=infra/terraform test
    bicep build infra/azure/main.bicep --no-restore --stdout > template.json
    jq -e ".resources | length > 0" template.json >/dev/null
  '
