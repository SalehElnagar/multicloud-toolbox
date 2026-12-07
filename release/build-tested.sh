#!/usr/bin/env bash
set -euo pipefail

arch=$1
machine=$2
bundle=$3
test "$(uname -m)" = "$machine"
mkdir -p "$bundle"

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
trap 'docker rm --force "$registry_name" >/dev/null' EXIT
registry=127.0.0.1:5000
curl --fail --silent --show-error --retry-connrefused --retry 10 "http://$registry/v2/" >/dev/null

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
skopeo inspect --raw --tls-verify=false "docker://$local_image@$attestation_digest" \
  | jq -e '[.layers[].annotations["in-toto.io/predicate-type"]] as $types
    | ($types | index("https://spdx.dev/Document") != null)
      and ($types | any(startswith("https://slsa.dev/provenance/")))' >/dev/null

tested_image="$local_image@$platform_digest"
docker pull --platform "linux/$arch" "$tested_image"
test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$tested_image")" = "linux/$arch"
bash tests/run.sh "$tested_image"

"$bundle/trivy" image --image-src docker --scanners vuln --timeout 10m \
  --format json --output "$bundle/trivy.json" "$tested_image"
"$bundle/trivy" image --image-src docker --scanners vuln --timeout 10m \
  --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 --exit-on-eol 1 "$tested_image"

base_image=$(awk '$1 == "FROM" && $3 == "AS" && $4 == "ubuntu" {print $2}' Dockerfile)
[[ "$base_image" =~ @sha256:[a-f0-9]{64}$ ]]
docker pull --platform "linux/$arch" "$base_image"
python3 licensing/collect-ubuntu-source.py "$tested_image" "$bundle/ubuntu-source" \
  --base-image "$base_image" --fallback-snapshot 20261120T000000Z
jq -e '.downloads_verified and (.base_image_id | test("^sha256:[a-f0-9]{64}$"))
  and (.base_packages | length > 0) and (.missing_ubuntu_sources | length == 0)
  and (.missing_package_copyright | length == 0)' "$bundle/ubuntu-source/ubuntu-source.json" >/dev/null
source_archive="$bundle/ubuntu-source-$arch.tar.gz"
tar --sort=name --mtime="@$(git log -1 --format=%ct)" --owner=0 --group=0 --numeric-owner \
  -C "$bundle/ubuntu-source" -czf "$source_archive" .
source_sha=$(sha256sum "$source_archive" | cut -d ' ' -f 1)
archive_sha=$(sha256sum "$bundle/image.tar" | cut -d ' ' -f 1)
jq -n --arg arch "$arch" --arg commit "$git_commit" --arg index "$index_digest" \
  --arg platform "$platform_digest" --arg attestation "$attestation_digest" \
  --arg archive_sha "$archive_sha" --arg source_sha "$source_sha" \
  '{arch:$arch, commit:$commit, index:$index, platform:$platform, attestation:$attestation,
    archive_sha:$archive_sha, ubuntu_source_sha:$source_sha}' \
  > "$bundle/receipt.json"
{
  echo "### Tested image ($arch)"
  echo
  echo "- Image manifest \`$platform_digest\`"
  echo "- OCI index \`$index_digest\`"
  echo "- SBOM and provenance manifest \`$attestation_digest\`"
  echo "- Verified Ubuntu source archive SHA-256 \`$source_sha\`"
} >> "$GITHUB_STEP_SUMMARY"
