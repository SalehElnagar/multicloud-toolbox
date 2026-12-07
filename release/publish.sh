#!/usr/bin/env bash
set -euo pipefail

mode=$1
namespace=$2
repository=$3
shift 3
if [[ ! "$namespace" =~ ^[a-z0-9][a-z0-9_-]*$ || ! "$repository" =~ ^[a-z0-9][a-z0-9._-]*$ ]]; then
  echo '::error::Set release environment variables DOCKERHUB_NAMESPACE and DOCKERHUB_REPOSITORY to bare Docker Hub names.'
  exit 1
fi
image="docker.io/$namespace/$repository"
version=$GITHUB_REF_NAME
candidate="$image:candidate-$version"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

manifest() {
  skopeo inspect --authfile "$HOME/.docker/config.json" --raw "docker://$1"
}

digest_for() {
  manifest "$1" > "$work/manifest.json" || return 1
  skopeo manifest-digest "$work/manifest.json"
}

# A missing tag requires an upload. Conflicts and other registry errors are fatal.
requires_upload() {
  local ref=$1 expected=$2 actual
  if actual=$(digest_for "$ref" 2> "$work/inspect-error"); then
    if [[ "$actual" == "$expected" ]]; then
      return 1
    fi
    echo "::error::$ref already resolves to $actual; expected $expected." >&2
    exit 1
  fi
  if ! grep -q ': manifest unknown' "$work/inspect-error"; then
    cat "$work/inspect-error" >&2
    exit 1
  fi
}

verify_signature() {
  local identity="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/.github/workflows/release.yml@$GITHUB_REF"
  cosign verify --certificate-identity "$identity" \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com "$1" >/dev/null
}

publish_candidate() {
  local bundle=$1 arch path commit expected archive upload_tag source
  local -a sources=()
  commit=$(git rev-parse HEAD)
  for arch in amd64 arm64; do
    path="$bundle/$arch"
    expected=$(jq -er --arg arch "$arch" --arg commit "$commit" '
      select(.arch == $arch and .commit == $commit) | .index | select(test("^sha256:[a-f0-9]{64}$"))
    ' "$path/receipt.json")
    archive=$(jq -er '.archive_sha | select(test("^[a-f0-9]{64}$"))' "$path/receipt.json")
    printf '%s  %s\n' "$archive" "$path/image.tar" | sha256sum --check
    skopeo inspect --raw "oci-archive:$path/image.tar" > "$work/$arch.json"
    test "$(skopeo manifest-digest "$work/$arch.json")" = "$expected"
    upload_tag="$image:stage-${expected#sha256:}"
    if requires_upload "$upload_tag" "$expected"; then
      skopeo copy --all --preserve-digests --authfile "$HOME/.docker/config.json" \
        "oci-archive:$path/image.tar" "docker://$upload_tag"
    fi
    source="$image@$expected"
    test "$(digest_for "$source")" = "$expected"
    sources+=("$source")
  done

  local index result
  # Buildx appends a display newline; preserve the manifest bytes without it.
  index=$(docker buildx imagetools create --dry-run "${sources[@]}")
  printf '%s' "$index" > "$work/candidate.json"
  result=$(skopeo manifest-digest "$work/candidate.json")
  jq -e --slurpfile amd "$bundle/amd64/receipt.json" --slurpfile arm "$bundle/arm64/receipt.json" '
    .mediaType == "application/vnd.oci.image.index.v1+json"
    and ([.manifests[] | select(.platform.os == "linux") | {arch:.platform.architecture, digest}] | sort_by(.arch))
       == [{arch:"amd64", digest:$amd[0].platform}, {arch:"arm64", digest:$arm[0].platform}]
    and ([.manifests[] | select(.annotations["vnd.docker.reference.type"] == "attestation-manifest")
      | {target:.annotations["vnd.docker.reference.digest"], digest}] | sort_by(.digest))
       == ([$amd[0], $arm[0]] | map({target:.platform, digest:.attestation}) | sort_by(.digest))
    and (.manifests | length == 4)
  ' "$work/candidate.json" >/dev/null

  local subject="$image@$result" stage="$image:stage-${result#sha256:}" upload=false
  if requires_upload "$candidate" "$result"; then
    upload=true
  fi
  if requires_upload "$stage" "$result"; then
    docker buildx imagetools create --tag "$stage" "${sources[@]}"
  fi
  test "$(digest_for "$subject")" = "$result"
  if ! verify_signature "$subject"; then
    cosign sign --yes "$subject"
    verify_signature "$subject"
  fi
  if [[ "$upload" == true ]]; then
    docker buildx imagetools create --tag "$candidate" "$subject"
  fi
  test "$(digest_for "$candidate")" = "$result"
  verify_signature "$subject"
  printf 'image=%s\ndigest=%s\n' "$image" "$result" >> "$GITHUB_OUTPUT"
  {
    echo '### Verified release candidate'
    echo
    echo "- Tag \`$candidate\`"
    echo "- Pilot image \`$subject\`"
    echo "- Source commit \`$commit\`"
    echo
    echo 'Run the host checks and user pilot against this digest before approving the promotion job.'
  } >> "$GITHUB_STEP_SUMMARY"
}

promote_stable() {
  local candidate_image=$1 expected=$2 stable="$image:$version" upload=false
  if [[ "$candidate_image" != "$image" || ! "$expected" =~ ^sha256:[a-f0-9]{64}$ ]]; then
    echo '::error::Release environment does not match the recorded candidate image and digest.'
    exit 1
  fi
  test "$(digest_for "$candidate")" = "$expected"
  if requires_upload "$stable" "$expected"; then
    upload=true
  fi

  local subject="$image@$expected"
  verify_signature "$subject"
  if [[ "$upload" == true ]]; then
    # An existing index passed as the sole source is copied without re-encoding.
    docker buildx imagetools create --tag "$stable" "$subject"
  fi
  test "$(digest_for "$stable")" = "$expected"
  verify_signature "$subject"
  {
    echo '### Verified stable image'
    echo
    echo "- Tag \`$stable\`"
    echo "- Signed image \`$subject\`"
    echo "- Certificate identity \`$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/.github/workflows/release.yml@$GITHUB_REF\`"
  } >> "$GITHUB_STEP_SUMMARY"
}

case "$mode" in
  candidate) publish_candidate "$@" ;;
  stable) promote_stable "$@" ;;
  *) echo "Unexpected publication mode: $mode" >&2; exit 1 ;;
esac
