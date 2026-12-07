#!/usr/bin/env bash
set -euo pipefail

mode=$1
version=$GITHUB_REF_NAME
api_path="repos/$GITHUB_REPOSITORY/releases"
receipt_name=ubuntu-source-receipt.json
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

public_release() {
  curl --fail --silent --show-error --retry 3 "$GITHUB_API_URL/$api_path/tags/$version" \
    | jq -e --arg version "$version" 'select(.tag_name == $version and .draft == false)'
}

asset_url() {
  local asset=$1 digest=$2
  jq -er --arg name "$asset" --arg digest "$digest" '
    .assets[] | select(.name == $name and .state == "uploaded" and .digest == $digest) | .browser_download_url
  ' "$work/release.json"
}

check_public_source() {
  local expected=$1 receipt_url arch source_sha source_url
  [[ "$expected" =~ ^sha256:[a-f0-9]{64}$ ]]
  public_release > "$work/release.json"
  receipt_url=$(asset_url "$receipt_name" "$expected")
  curl --fail --silent --show-error --location --retry 3 "$receipt_url" --output "$work/receipt.json"
  printf '%s  %s\n' "${expected#sha256:}" "$work/receipt.json" | sha256sum --check
  jq -e --arg commit "$(git rev-parse HEAD)" '
    length == 2 and all(.[]; .commit == $commit)
  ' "$work/receipt.json" >/dev/null
  for arch in amd64 arm64; do
    source_sha=$(jq -er --arg arch "$arch" '.[] | select(.arch == $arch) | .ubuntu_source_sha' "$work/receipt.json")
    source_url=$(asset_url "ubuntu-source-$arch.tar.gz" "sha256:$source_sha")
    # Check anonymous access to the archive without re-downloading hundreds of MB.
    curl --fail --silent --show-error --location --head --retry 3 "$source_url" >/dev/null
  done
}

publish_source() {
  local bundle=$1
  local review_url=${REDISTRIBUTION_REVIEW_URL:-}
  if [[ ! "$review_url" =~ ^https://github\.com/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+/(issues|discussions)/[1-9][0-9]*$ ]]; then
    echo '::error::Set REDISTRIBUTION_REVIEW_URL to the public GitHub issue or discussion recording the redistribution review for this tag.'
    exit 1
  fi
  curl --fail --silent --show-error --location --head --retry 3 "$review_url" >/dev/null
  local -a assets=()
  local arch file source_sha
  for arch in amd64 arm64; do
    file="$bundle/$arch/ubuntu-source-$arch.tar.gz"
    source_sha=$(jq -er --arg arch "$arch" --arg commit "$(git rev-parse HEAD)" '
      select(.arch == $arch and .commit == $commit) | .ubuntu_source_sha | select(test("^[a-f0-9]{64}$"))
    ' "$bundle/$arch/receipt.json")
    printf '%s  %s\n' "$source_sha" "$file" | sha256sum --check
    assets+=("$file")
  done
  jq -s . "$bundle/amd64/receipt.json" "$bundle/arm64/receipt.json" > "$work/$receipt_name"
  assets+=("$work/$receipt_name")

  local release
  release=$(gh api --paginate --slurp "$api_path?per_page=100" | jq -c --arg tag "$version" '
    [flatten(1)[] | select(.tag_name == $tag)]
    | if length > 1 then error("multiple releases for tag") else .[0] end
  ')
  if [[ "$release" == null ]]; then
    gh release create "$version" --verify-tag --draft --prerelease --latest=false \
      --title "Toolbox $version source materials" \
      --notes "Verified Ubuntu corresponding source for the candidate and stable image of this version. See the [redistribution review]($review_url) for other component terms and sources."
    release=$(gh api --paginate --slurp "$api_path?per_page=100" | jq -ce --arg tag "$version" '
      [flatten(1)[] | select(.tag_name == $tag)] | select(length == 1) | .[0]
    ')
  fi
  local release_id draft actual expected name
  release_id=$(jq -er '.id' <<< "$release")
  draft=$(jq -r '.draft' <<< "$release")
  for file in "${assets[@]}"; do
    name=${file##*/}
    expected="sha256:$(sha256sum "$file" | cut -d ' ' -f 1)"
    actual=$(gh api "$api_path/$release_id" | jq -r --arg name "$name" '
      .assets[] | select(.name == $name) | if .state == "uploaded" then .digest else "incomplete" end
    ')
    if [[ "$actual" == "$expected" ]]; then
      continue
    fi
    if [[ -n "$actual" || "$draft" != true ]]; then
      echo "::error::GitHub release asset $name is missing from the published release or has different bytes."
      exit 1
    fi
    gh release upload "$version" "$file"
    gh api "$api_path/$release_id" | jq -e --arg name "$name" --arg expected "$expected" '
      any(.assets[]; .name == $name and .state == "uploaded" and .digest == $expected)
    ' >/dev/null
  done
  if [[ "$draft" == true ]]; then
    gh release edit "$version" --draft=false --prerelease --latest=false
  fi
  expected="sha256:$(sha256sum "$work/$receipt_name" | cut -d ' ' -f 1)"
  check_public_source "$expected"
  echo "receipt_digest=$expected" >> "$GITHUB_OUTPUT"
  printf '\n[Verified public Ubuntu source archives](%s) · [Redistribution review](%s)\n' \
    "$(jq -r '.html_url' "$work/release.json")" "$review_url" >> "$GITHUB_STEP_SUMMARY"
}

case "$mode" in
  publish) publish_source "$2" ;;
  verify) check_public_source "$2" ;;
  *) echo "Unexpected source asset mode: $mode" >&2; exit 1 ;;
esac
