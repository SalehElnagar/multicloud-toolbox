#!/bin/bash
set -euo pipefail

temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT
export CLOUDSDK_CONFIG=$temporary/gcloud
export KUBECONFIG=$temporary/kubeconfig
export BOTO_CONFIG=$temporary/boto
export CLOUDSDK_CORE_DISABLE_PROMPTS=true

printf '%s' 123456789 > "$temporary/checksum"
[[ $(gcloud-crc32c -e "$temporary/checksum") == 4waSgw== ]]
[[ $(printf '%s' 123456789 | gcloud-crc32c -) == 3808858755 ]]
for subprocess in false true; do
    CLOUDSDK_STORAGE_USE_GCLOUD_CRC32C=$subprocess gcloud storage hash \
        --hex --skip-md5 --format=json "$temporary/checksum" \
        | jq -e 'length == 1 and .[0].crc32c_hash == "e3069283"' > /dev/null
done

gcloud version | grep -F 'Google Cloud SDK 594.0.1'
gsutil version -l | grep -F 'compiled crcmod: True'
gsutil hash -c "$temporary/checksum" | grep -F '4waSgw=='
bq version | grep -F 'This is BigQuery CLI'
gke-gcloud-auth-plugin --version | grep -F 'v37.0.0-22-gb501ae55e'
CLOUDSDK_AUTH_ACCESS_TOKEN=offline-example-token gke-gcloud-auth-plugin \
    | jq -e '.kind == "ExecCredential" and .status.token == "offline-example-token"' > /dev/null

python_bundle=/usr/lib/google-cloud-sdk/platform/bundledpythonunix
"$python_bundle/bin/pip" --version | grep -F 'pip 26.3+toolbox.1'
"$python_bundle/bin/python3" -IB -m venv "$temporary/venv"
"$temporary/venv/bin/python" -IB -m pip --version | grep -F 'pip 26.3+toolbox.1'
"$temporary/venv/bin/python" -IB -m pip check

verification=$(dpkg --verify google-cloud-cli google-cloud-cli-gke-gcloud-auth-plugin)
if [[ -n $verification ]]; then
    printf "%s\n" "$verification" >&2
    exit 1
fi
