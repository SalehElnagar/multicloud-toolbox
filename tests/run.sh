#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 ]]; then
  printf 'Usage: bash tests/run.sh IMAGE\n' >&2
  exit 2
fi

image=$1
repo_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
docker image inspect "$image" >/dev/null

scratch=$(mktemp -d "${TMPDIR:-/tmp}/multicloud toolbox smoke.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
scratch=$(cd -- "$scratch" && pwd -P)

run_image() {
  docker run --rm --pull=never --network=none "$image" "$@"
}

printf 'Checking direct CLI invocation and container exit status\n'
run_image terraform version -json > "$scratch/terraform-version.json"
grep -q '"terraform_version"' "$scratch/terraform-version.json"
status=0
run_image sh -c 'exit 42' || status=$?
if [[ $status != 42 ]]; then
  printf 'Expected container exit status 42, got %s\n' "$status" >&2
  exit 1
fi

printf 'Checking the default non-root user and writable home\n'
# Expand the home and UID inside the container.
# shellcheck disable=SC2016
run_image sh -ec 'test "$(id -u)" -ne 0 && test -w "$HOME"'

check_provider() {
  local fixture=$1 interpreter=$2
  docker run --rm --pull=never --network=none \
    --mount "type=bind,source=$repo_root/$fixture,target=/tmp/toolbox-check,readonly" \
    "$image" "$interpreter" /tmp/toolbox-check
}

printf 'Checking patched provider clients offline\n'
check_provider image/azure/smoke-test.sh bash
check_provider image/google/smoke.sh bash
check_provider image/google/test-http.py python3
check_provider image/aws/check-compatibility.py /opt/aws-cli/bin/python

docker run --rm --pull=never --network=none \
  --mount "type=bind,source=$repo_root/image/bicep,target=/test,readonly" \
  "$image" /usr/bin/python3 -IB /test/test_launcher.py

printf 'Checking Bicep first use and warming its verified user cache\n'
if run_image bicep --version > "$scratch/no-network.log" 2>&1; then
  echo 'The first Bicep invocation unexpectedly succeeded with an empty cache and networking disabled' >&2
  exit 1
fi
mkdir "$scratch/bicep-cache"
docker run --rm --pull=never --user "$(id -u):$(id -g)" --env HOME=/tmp \
  --env XDG_CACHE_HOME=/cache --env DOTNET_BUNDLE_EXTRACT_BASE_DIR=/tmp/bicep-extract \
  --mount "type=bind,source=$scratch/bicep-cache,target=/cache" \
  "$image" bicep --version

printf 'checking a writable mount\n' > "$scratch/from-host.txt"
for path in \
  examples/terraform/main.tf \
  examples/bicep/main.bicep \
  examples/ansible/playbook.yml \
  examples/helm/Chart.yaml \
  examples/helm/values.yaml \
  examples/helm/templates/configmap.yaml \
  tests/fixtures/signature/blob.txt \
  tests/fixtures/signature/blob.sigstore.json \
  tests/fixtures/signature/public.pem \
  tests/in-container.sh; do
  mkdir -p "$scratch/$(dirname -- "$path")"
  cp "$repo_root/$path" "$scratch/$path"
done

docker run --rm --pull=never --network=none \
  --user "$(id -u):$(id -g)" \
  --mount "type=bind,source=$scratch,target=/workspace with spaces" \
  --env 'XDG_CACHE_HOME=/workspace with spaces/bicep-cache' \
  --workdir '/workspace with spaces' \
  "$image" bash tests/in-container.sh "$(id -u):$(id -g)"

cmp "$scratch/from-host.txt" "$scratch/from-container.txt"
if [[ ! -O "$scratch/from-container.txt" ]]; then
  printf 'The mounted output is not owned by the current host user\n' >&2
  exit 1
fi
printf 'All toolbox smoke tests passed\n'
