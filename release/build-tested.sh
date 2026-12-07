#!/usr/bin/env bash
set -euo pipefail

arch=$1
machine=$2
bundle=$3
test "$(uname -m)" = "$machine"
mkdir -p "$bundle"
materials="$bundle/materials"
mkdir "$materials"

case "$arch" in
  amd64)
    trivy_arch=64bit
    trivy_sha=c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6
    ;;
  arm64)
    trivy_arch=ARM64
    trivy_sha=fd74c0251b136a68532f1cdbe38c3a52c2da1b4f11b0b81f643babfbc36ca595
    ;;
  *) echo "Unsupported architecture: $arch" >&2; exit 1 ;;
esac

trivy_version=0.77.0
trivy_archive="trivy_${trivy_version}_Linux-${trivy_arch}.tar.gz"
curl --fail --silent --show-error --location --retry 3 \
  "https://github.com/aquasecurity/trivy/releases/download/v${trivy_version}/${trivy_archive}" \
  --output "$bundle/$trivy_archive"
printf '%s  %s\n' "$trivy_sha" "$bundle/$trivy_archive" | sha256sum --check
tar -xf "$bundle/$trivy_archive" -C "$bundle" trivy
"$bundle/trivy" --version

git_commit=$(git rev-parse HEAD)
source_url="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY"
docker buildx build --platform "linux/$arch" \
  --label "org.opencontainers.image.revision=$git_commit" \
  --label "org.opencontainers.image.source=$source_url" \
  --label "org.opencontainers.image.version=$GITHUB_REF_NAME" \
  --attest=type=sbom,generator=docker.io/docker/buildkit-syft-scanner@sha256:a190379321cf51fba8c284a1834555b55e7bf58d577d574db23370461defc430 \
  --provenance=mode=max \
  --metadata-file "$bundle/build.json" \
  --output "type=oci,oci-mediatypes=true,dest=$bundle/image.tar" .

index_digest=$(jq -er '."containerimage.digest" | select(test("^sha256:[a-f0-9]{64}$"))' "$bundle/build.json")
registry_name=toolbox-release-registry
docker run --detach --name "$registry_name" --publish 127.0.0.1:5000:5000 \
  docker.io/library/registry:3@sha256:29172d09b5bc18e830ee72cb587f969766f6305b479daacab52575e1bbc27469
go_container=
cleanup() {
  if [[ -n "$go_container" ]]; then
    docker rm "$go_container" >/dev/null
  fi
  docker rm --force "$registry_name" >/dev/null
}
trap cleanup EXIT
registry=127.0.0.1:5000
# A just-published Docker port may accept and close a connection before the registry listens.
curl --fail --silent --show-error --retry 10 --retry-all-errors --retry-delay 1 \
  --connect-timeout 2 --max-time 4 "http://$registry/v2/" >/dev/null

# Test the same image manifest and layers that will be copied from the archive to Docker Hub.
local_image="$registry/toolbox"
skopeo copy --all --preserve-digests --dest-tls-verify=false \
  "oci-archive:$bundle/image.tar" "docker://$local_image:tested"
skopeo inspect --raw --tls-verify=false "docker://$local_image:tested" > "$bundle/index.json"
test "$(skopeo manifest-digest "$bundle/index.json")" = "$index_digest"
platform_digest=$(jq -er --arg arch "$arch" '
  [.manifests[] | select(.platform.os == "linux" and .platform.architecture == $arch)]
  | select(length == 1) | .[0].digest | select(test("^sha256:[a-f0-9]{64}$"))
' "$bundle/index.json")
attestation_digest=$(jq -er --arg digest "$platform_digest" '
  [.manifests[] | select(.annotations["vnd.docker.reference.type"] == "attestation-manifest"
    and .annotations["vnd.docker.reference.digest"] == $digest)]
  | select(length == 1) | .[0].digest | select(test("^sha256:[a-f0-9]{64}$"))
' "$bundle/index.json")
bash release/source-assets.sh extract-spdx "$bundle/image.tar" "$platform_digest" "$attestation_digest" "$materials"
spdx="$materials/platform.spdx.json"
spdx_sha=$(sha256sum "$spdx" | cut -d ' ' -f 1)
archive_sha=$(sha256sum "$bundle/image.tar" | cut -d ' ' -f 1)
jq -n --arg arch "$arch" --arg commit "$git_commit" --arg index "$index_digest" \
  --arg platform "$platform_digest" --arg attestation "$attestation_digest" \
  --arg archive_sha "$archive_sha" --arg spdx_sha "$spdx_sha" \
  '{arch:$arch, commit:$commit, index:$index, platform:$platform, attestation:$attestation,
    archive_sha:$archive_sha, spdx_sha:$spdx_sha}' > "$materials/tested-image.json"

tested_image="$local_image@$platform_digest"
docker pull --platform "linux/$arch" "$tested_image"
test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$tested_image")" = "linux/$arch"
bash tests/run.sh "$tested_image"

scan_failed=0
"$bundle/trivy" image --image-src docker --scanners vuln --timeout 10m \
  --format json --output "$bundle/trivy.json" "$tested_image" || scan_failed=1
"$bundle/trivy" image --image-src docker --scanners vuln --timeout 10m \
  --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 --exit-on-eol 1 "$tested_image" || scan_failed=1

tested_id=$(docker image inspect --format '{{.Id}}' "$tested_image")
launcher=/usr/local/share/multicloud-toolbox/bicep/bicep
launcher_sha=$(sha256sum image/bicep/bicep | cut -d ' ' -f 1)
docker run --rm --pull=never --read-only --network=none --user 0 --entrypoint /bin/bash \
  "$tested_id" -euc '
    test "$(readlink -f /usr/local/bin/bicep)" = "$1"
    test "$(find / -xdev -name bicep -type f)" = "$1"
    test ! -e /home/toolbox/.cache/multicloud-toolbox/bicep
    test ! -e /root/.cache/multicloud-toolbox/bicep
    printf "%s  %s\n" "$2" "$1" | sha256sum --check
  ' -- "$launcher" "$launcher_sha"
jq -n --arg launcher "$launcher" --arg sha256 "$launcher_sha" \
  '{launcher:$launcher, sha256:$sha256, preinstalled_binary:false}' > "$materials/bicep-launcher.json"

base_image=$(awk '$1 == "FROM" && $3 == "AS" && $4 == "ubuntu" {print $2}' Dockerfile)
go_image=$(awk '$1 == "FROM" && $4 == "AS" && $5 == "go-base" {print $3}' Dockerfile)
[[ "$base_image" =~ @sha256:[a-f0-9]{64}$ && "$go_image" =~ @sha256:[a-f0-9]{64}$ ]]
docker pull --platform "linux/$arch" "$base_image"
docker pull --platform "linux/$arch" "$go_image"
go_container=$(docker create --platform "linux/$arch" "$go_image" /bin/true)
docker cp "$go_container:/usr/local/go" "$bundle/go-sdk"
"$bundle/go-sdk/bin/go" version

collect_failed=0
run_collector() {
  local name=$1
  shift
  if ! "$@"; then
    echo "::error::$name source and notice collection failed. See the redistribution evidence artifact."
    collect_failed=1
  fi
}
run_collector Ubuntu python3 licensing/collect-ubuntu-source.py "$tested_id" "$materials/ubuntu" \
  --base-image "$base_image" --fallback-snapshot 20261120T000000Z
run_collector Bundled python3 licensing/collect-bundled-source.py "$tested_id" "$materials/bundled" --sbom "$spdx"
run_collector Go python3 licensing/go_components.py "$tested_id" "$materials/go" \
  --cache "$bundle/go-source-cache" --go "$bundle/go-sdk/bin/go"

# Keep each collector report available even when scans or collection block the build.
test "$collect_failed" -eq 0
jq -e --arg image "$tested_id" --arg arch "$arch" '
  .image_id == $image and .architecture == $arch and .downloads_verified == true
  and (.base_image_id | test("^sha256:[a-f0-9]{64}$")) and (.base_packages | length > 0)
  and .missing_ubuntu_sources == [] and .missing_package_copyright == []
' "$materials/ubuntu/ubuntu-source.json" >/dev/null
jq -e --arg image "$tested_id" --arg arch "$arch" --arg spdx "$spdx_sha" '
  .image_id == $image and .architecture == $arch and .sbom_sha256 == $spdx
  and .downloads_verified == true and all(.issues[]; .severity == "review")
' "$materials/bundled/manifest.json" >/dev/null
jq -e --arg image "$tested_id" '
  .image == $image and .technical_complete == true and all(.issues[]; .severity == "review")
' "$materials/go/manifest.json" >/dev/null

# IDs collapse equivalent decisions across architectures while retaining the reports.
python3 - "$materials" <<'SOURCE_REVIEW'
import hashlib
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
issues = {}
for collector in ("bundled", "go"):
    for finding in json.loads((root / collector / "manifest.json").read_text())["issues"]:
        item = {
            "collector": collector,
            "component": finding["component"],
            "detail": finding["detail"],
        }
        key = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
        issues[key] = {"id": key, **item}
(root / "review-issues.json").write_text(json.dumps(list(issues.values()), indent=2, sort_keys=True) + "\n")
SOURCE_REVIEW

if (( scan_failed )); then
  echo "::error::Trivy did not pass the release gate. See the vulnerability report."
  exit 1
fi

jq --slurpfile issues "$materials/review-issues.json" '.review_issues = $issues[0]' \
  "$materials/tested-image.json" > "$bundle/receipt.json"
bash release/source-assets.sh pack "$materials" "$bundle" "$(git log -1 --format=%ct)"
receipt_sha=$(sha256sum "$bundle/receipt.json" | cut -d ' ' -f 1)
printf 'sha256:%s\n' "$receipt_sha" > "$bundle/receipt-digest.txt"
{
  echo "### Tested image ($arch)"
  echo
  echo "- Image manifest \`$platform_digest\`"
  echo "- OCI index \`$index_digest\`"
  echo "- SBOM and provenance manifest \`$attestation_digest\`"
  echo "- SPDX SHA-256 \`$spdx_sha\`"
  echo "- Platform receipt \`sha256:$receipt_sha\`"
  echo "- Source archive SHA-256 \`$(jq -r '.source_archive.sha256' "$bundle/receipt.json")\`"
  echo "- Redistribution decisions \`$(jq 'length' "$materials/review-issues.json")\`"
} >> "$GITHUB_STEP_SUMMARY"
