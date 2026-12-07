#!/usr/bin/env bash
set -euo pipefail
trap 'printf "Smoke assertion failed at line %s\n" "$LINENO" >&2' ERR

expect_status() {
  local expected=$1 status=0
  shift
  "$@" || status=$?
  if [[ $status != "$expected" ]]; then
    printf 'Expected %s exit status %s, got %s\n' "$1" "$expected" "$status" >&2
    return 1
  fi
}

printf 'Checking bind mount read/write and UID/GID mapping\n'
[[ "$(id -u):$(id -g)" == "$1" ]]
cp from-host.txt from-container.txt
[[ "$(stat -c '%u:%g' from-container.txt)" == "$1" ]]

state="$PWD/smoke-state"
export AZURE_CONFIG_DIR="$state/azure"
export AZURE_BICEP_CHECK_VERSION=false
export AWS_CONFIG_FILE="$state/aws/config"
export AWS_SHARED_CREDENTIALS_FILE="$state/aws/credentials"
export AWS_EC2_METADATA_DISABLED=true
export CLOUDSDK_CONFIG="$state/gcloud"
export CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK=true
export DOTNET_BUNDLE_EXTRACT_BASE_DIR="$state/dotnet"
export CHECKPOINT_DISABLE=1
export TF_CLI_CONFIG_FILE=/dev/null
export TOFU_CLI_CONFIG_FILE=/dev/null
export TF_IN_AUTOMATION=1
mkdir -p "$state" results

printf 'Checking provider-free plans in Terraform and OpenTofu\n'
for engine in terraform tofu; do
  (
    export TF_DATA_DIR="$PWD/results/$engine-data"
    "$engine" -chdir=examples/terraform init -backend=false -input=false -no-color
    expect_status 2 "$engine" -chdir=examples/terraform plan \
      -input=false -no-color -detailed-exitcode -out="$PWD/results/$engine.plan"
    "$engine" -chdir=examples/terraform show -json "$PWD/results/$engine.plan" |
      jq -e '.planned_values.outputs.message.value == "hello from the toolbox"' >/dev/null
  )
done

printf 'Compiling the Bicep template through both commands\n'
bicep build examples/bicep/main.bicep --no-restore --outfile results/standalone.json
az bicep build --file examples/bicep/main.bicep --no-restore --outfile results/azure.json --only-show-errors
cmp results/standalone.json results/azure.json
jq -e '.resources[] | select(.type == "Microsoft.Storage/storageAccounts") |
  .properties.networkAcls.defaultAction == "Deny"' results/azure.json >/dev/null

printf 'Checking that the Ansible playbook changes the file only on the first run\n'
export ANSIBLE_NOCOLOR=1
export ANSIBLE_HOME="$state/ansible"
export ANSIBLE_LOCAL_TEMP="$state/ansible/tmp"
export ANSIBLE_REMOTE_TMP="$state/ansible/remote-tmp"
jq -n --arg dir "$PWD/results" '{output_dir: $dir}' > results/ansible-vars.json
ansible-playbook -i localhost, examples/ansible/playbook.yml -e @results/ansible-vars.json > results/ansible-first.log
ansible-playbook -i localhost, examples/ansible/playbook.yml -e @results/ansible-vars.json > results/ansible-second.log
grep -Eq '^localhost[[:space:]]*:.*changed=1[[:space:]]' results/ansible-first.log
grep -Eq '^localhost[[:space:]]*:.*changed=0[[:space:]]' results/ansible-second.log
[[ "$(cat results/message.txt)" == 'hello from the toolbox' ]]

printf 'Rendering Helm and reading the manifest with kubectl locally\n'
export HELM_CACHE_HOME="$state/helm/cache"
export HELM_CONFIG_HOME="$state/helm/config"
export HELM_DATA_HOME="$state/helm/data"
export KUBECONFIG=/dev/null
export KUBECTL_KUBERC=false
helm template toolbox examples/helm > results/manifest.yaml
cat > results/kustomization.yaml <<'EOF'
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
  - manifest.yaml
namePrefix: local-
EOF
kubectl kustomize results > results/kube-local.yaml
grep -Fxq '  name: local-toolbox-message' results/kube-local.yaml
grep -Fxq '  message: hello from the toolbox' results/kube-local.yaml

printf 'Checking cloud CLI configuration and Kubernetes credential plugins\n'
az account list --all --only-show-errors | jq -e 'length == 0' >/dev/null
az config set core.output=table --only-show-errors
[[ "$(az config get core.output --query value -o tsv --only-show-errors)" == table ]]
[[ -f "$AZURE_CONFIG_DIR/config" ]]
[[ -z "$(aws configure list-profiles)" ]]
aws configure set region us-west-2 --profile toolbox-smoke
[[ "$(aws configure get region --profile toolbox-smoke)" == us-west-2 ]]
[[ -f "$AWS_CONFIG_FILE" && ! -f "$AWS_SHARED_CREDENTIALS_FILE" ]]
gcloud --quiet config configurations create toolbox-smoke
gcloud --quiet config set core/project example-smoke-project
[[ "$(gcloud config get-value core/project 2>/dev/null)" == example-smoke-project ]]
[[ -f "$CLOUDSDK_CONFIG/configurations/config_toolbox-smoke" ]]
kubelogin --version
gke-gcloud-auth-plugin --version

printf 'Checking that Trivy rejects unsafe Azure Storage network defaults\n'
jq '.resources[0].properties.networkAcls.defaultAction = "Allow"' \
  results/azure.json > results/unsafe.json
mkdir -p "$state/trivy-modules"
trivy_config=(trivy config --cache-dir "$state/trivy" --module-dir "$state/trivy-modules"
  --skip-check-update --skip-version-check --disable-telemetry --severity CRITICAL --exit-code 19 --format json)
expect_status 19 "${trivy_config[@]}" --output results/unsafe-scan.json results/unsafe.json
jq -e 'any(.Results[]?.Misconfigurations[]?; .ID == "AZU-0012")' results/unsafe-scan.json >/dev/null
"${trivy_config[@]}" --output results/safe-scan.json results/azure.json

printf 'Checking that Gitleaks allows clean files and redacts a synthetic token\n'
mkdir -p results/clean results/synthetic
cp results/message.txt results/clean/
printf 'token = "%s%s"\n' ghp_ xi91va776jAzG5fVSv2Xfu5hAbu27F0pX3U6 > results/synthetic/token.txt
gitleaks dir --no-banner --redact=100 --exit-code 19 results/clean
expect_status 19 gitleaks dir --no-banner --redact=100 --exit-code 19 --report-format json \
  --report-path results/gitleaks.json results/synthetic
jq -e 'any(.[]; .RuleID == "github-pat" and .Secret == "REDACTED")' results/gitleaks.json >/dev/null

printf 'Verifying a local signed blob and rejecting altered content\n'
signature=tests/fixtures/signature
verify=(cosign verify-blob --key "$signature/public.pem" --bundle "$signature/blob.sigstore.json"
  --insecure-ignore-tlog)
"${verify[@]}" "$signature/blob.txt"
printf 'altered artifact\n' > results/tampered.txt
expect_status 1 "${verify[@]}" results/tampered.txt
