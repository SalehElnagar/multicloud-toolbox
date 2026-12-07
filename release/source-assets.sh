#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C

receipt_name=source-receipt.json
part_bytes=1073741824
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fail() {
  echo "::error::$*" >&2
  exit 1
}

sha() {
  sha256sum "$1" | cut -d ' ' -f 1
}

verify_sha() {
  printf '%s  %s\n' "$1" "$2" | sha256sum --check --status ||
    fail "SHA-256 mismatch or missing file: ${2##*/}"
}

oci_blob() {
  local archive=$1 digest=$2 output=$3
  [[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]] || fail "Invalid OCI blob digest"
  tar --occurrence -xOf "$archive" "blobs/sha256/${digest#sha256:}" > "$output"
  verify_sha "${digest#sha256:}" "$output"
}

extract_sbom() {
  local archive=$1 platform=$2 attestation=$3 out=$4 layer blob size outer_bound
  local manifest_type=application/vnd.oci.image.manifest.v1+json
  oci_blob "$archive" "$platform" "$work/platform-manifest.json"
  jq -es --arg mt "$manifest_type" '
    length == 1 and (.[0] | .schemaVersion == 2 and .mediaType == $mt and (has("artifactType") | not)
      and .config.mediaType == "application/vnd.oci.image.config.v1+json" and (.layers | type == "array"))
  ' "$work/platform-manifest.json" >/dev/null || fail "Invalid platform image manifest for $platform"
  oci_blob "$archive" "$attestation" "$out/oci-attestation.json"
  layer=$(jq -ers --arg platform "$platform" --arg mt "$manifest_type" \
    --argjson target_size "$(wc -c < "$work/platform-manifest.json")" '
    select(length == 1) | .[0]
    | select(.schemaVersion == 2 and .mediaType == $mt)
    | has("subject") as $outer
    | select(if $outer then
        .artifactType == "application/vnd.docker.attestation.manifest.v1+json"
        and .subject.mediaType == $mt and .subject.digest == $platform and .subject.size == $target_size
      else has("artifactType") | not end)
    | select(any(.layers[]; .mediaType == "application/vnd.in-toto+json"
      and ((.annotations["in-toto.io/predicate-type"] // "") | startswith("https://slsa.dev/provenance/"))))
    | [.layers[] | select(.mediaType == "application/vnd.in-toto+json"
      and .annotations["in-toto.io/predicate-type"] == "https://spdx.dev/Document")]
    | select(length == 1) | .[0] | select(.size | type == "number" and . > 0 and . == floor)
    | [.digest, .size, $outer] | @tsv
  ' "$out/oci-attestation.json") || fail "Invalid attestation manifest, subject or layers for $platform"
  IFS=$'\t' read -r blob size outer_bound <<< "$layer"
  oci_blob "$archive" "$blob" "$out/platform.spdx.intoto.json"
  [[ $(wc -c < "$out/platform.spdx.intoto.json") -eq $size ]] || fail "Incorrect SPDX layer size"
  # Unnamed BuildKit exports can bind the statement solely through the OCI artifact subject.
  jq -neS --arg platform "${platform#sha256:}" --argjson outer "$outer_bound" '
    first(inputs) as $statement | select(isempty(inputs)) | $statement
    | select(._type == "https://in-toto.io/Statement/v1" or ._type == "https://in-toto.io/Statement/v0.1")
    | select(.predicateType == "https://spdx.dev/Document")
    | select(.subject | type == "array" and (length > 0 or $outer) and all(.[]; .digest.sha256 == $platform))
    | .predicate | select(.SPDXID == "SPDXRef-DOCUMENT" and (.spdxVersion | startswith("SPDX-"))
      and (.packages | type == "array" and length > 0))
  ' "$out/platform.spdx.intoto.json" > "$work/platform.spdx.json" ||
    fail "SPDX subject or document does not match tested platform $platform"
  mv "$work/platform.spdx.json" "$out/platform.spdx.json"
}

pack_source() {
  local materials=$1 bundle=$2 epoch=$3 arch archive part
  local -a parts
  arch=$(jq -er '.arch | select(. == "amd64" or . == "arm64")' "$bundle/receipt.json")
  archive="toolbox-source-$arch.tar.gz"
  # Stream the full gzip archive to avoid storing a second copy on the runner.
  tar --sort=name --mtime="@$epoch" --owner=0 --group=0 --numeric-owner \
    --mode='u+rwX,go+rX,go-w' -C "$materials" -cf - . \
    | gzip -n | split --bytes="$part_bytes" --numeric-suffixes --suffix-length=4 - "$work/$archive.part-"
  parts=("$work/$archive".part-*)
  (( ${#parts[@]} <= 499 )) || fail "The source archive exceeds the release asset count limit"
  for part in "${parts[@]}"; do
    jq -cn --arg name "${part##*/}" --arg sha256 "$(sha "$part")" \
      --argjson size "$(wc -c < "$part")" '{name:$name, sha256:$sha256, size:$size}'
  done > "$work/parts.jsonl"
  local full_sha
  full_sha=$(cat "${parts[@]}" | sha256sum | cut -d ' ' -f 1)
  jq -eS --arg name "$archive" --arg sha256 "$full_sha" --slurpfile parts "$work/parts.jsonl" '
    .source_archive = {name:$name, sha256:$sha256, size:($parts | map(.size) | add), parts:$parts}
  ' "$bundle/receipt.json" > "$work/receipt.json"
  # The receipt becomes eligible for upload only after all parts exist.
  mv "${parts[@]}" "$bundle/"
  mv "$work/receipt.json" "$bundle/receipt.json"
}

# curl reads no local config and sends no token. Redirects stay on HTTPS.
anonymous() {
  curl -q --fail --silent --show-error --retry 3 --proto '=https' --proto-redir '=https' "$@"
}

check_receipt() {
  local arch=$1 receipt=$2
  jq -e --arg arch "$arch" --arg commit "$(git rev-parse HEAD)" --argjson part_bytes "$part_bytes" '
    def hex: type == "string" and test("^[a-f0-9]{64}$");
    def digest: type == "string" and test("^sha256:[a-f0-9]{64}$");
    .arch == $arch and .commit == $commit
    and (.index | digest) and (.platform | digest) and (.attestation | digest)
    and (.archive_sha | hex) and (.spdx_sha | hex)
    and (.review_issues | type == "array")
    and all(.review_issues[]; (.id | hex) and (.component | type == "string"))
    and (.source_archive | .name == ("toolbox-source-" + $arch + ".tar.gz") and (.sha256 | hex)
      and (.parts | type == "array" and length > 0 and length <= 499)
      and (.size == (.parts | map(.size) | add))
      and (.name as $name | .parts as $parts | all(range($parts | length);
        . as $i | $parts[$i] as $p | ($p.sha256 | hex)
        and ($p.name == ($name + ".part-" + ("0000" + ($i | tostring))[-4:]))
        and ($p.size == ($p.size | floor) and $p.size > 0 and $p.size <= $part_bytes)
        and ($i == ($parts | length) - 1 or $p.size == $part_bytes))))
  ' "$receipt" >/dev/null || fail "Invalid source receipt for $arch"
}

check_local_parts() {
  local arch=$1 bundle=$2 part name digest size
  check_receipt "$arch" "$bundle/receipt.json"
  jq -er '.source_archive.parts[] | [.name, .sha256, .size] | @tsv' "$bundle/receipt.json" > "$work/parts.tsv"
  local -a parts=()
  while IFS=$'\t' read -r name digest size; do
    part="$bundle/$name"
    verify_sha "$digest" "$part"
    test "$(wc -c < "$part" | tr -d '[:space:]')" = "$size" || fail "Wrong size for $name"
    parts+=("$part")
  done < "$work/parts.tsv"
  digest=$(cat "${parts[@]}" | sha256sum | cut -d ' ' -f 1)
  test "$digest" = "$(jq -er '.source_archive.sha256' "$bundle/receipt.json")" ||
    fail "Reassembled $arch source archive has a different SHA-256"
}

public_assets() {
  local id=$1 page response
  for page in {1..11}; do
    response=$(anonymous "$GITHUB_API_URL/$api_path/$id/assets?per_page=100&page=$page") || return
    jq -c 'if type == "array" then .[] else error("invalid asset list") end' <<< "$response"
    if (( $(jq 'length' <<< "$response") < 100 )); then
      return 0
    fi
  done
  fail "Public release exceeds the GitHub asset limit"
}

asset_url() {
  local name=$1 digest=$2 size=$3
  jq -er --arg name "$name" --arg digest "$digest" --arg size "$size" '
    [.[] | select(.name == $name)] | select(length == 1) | .[0]
    | select(.state == "uploaded" and .digest == $digest and ($size == "" or (.size | tostring) == $size))
    | .browser_download_url | select(startswith("https://github.com/"))
  ' "$work/public-assets.json"
}

check_public_source() {
  local expected=$1 receipt_url arch name digest size url id
  [[ "$expected" =~ ^sha256:[a-f0-9]{64}$ ]] || fail "Invalid public source receipt digest"
  anonymous "$GITHUB_API_URL/$api_path/tags/$version" \
    | jq -e --arg version "$version" 'select(.tag_name == $version and .draft == false)' > "$work/release.json"
  id=$(jq -er '.id' "$work/release.json")
  public_assets "$id" > "$work/public-assets.jsonl"
  jq -s . "$work/public-assets.jsonl" > "$work/public-assets.json"
  receipt_url=$(asset_url "$receipt_name" "$expected" "") || fail "Missing or changed public source receipt"
  anonymous --location "$receipt_url" --output "$work/public-receipt.json"
  verify_sha "${expected#sha256:}" "$work/public-receipt.json"
  jq -e --arg version "$version" '
    .version == $version and ([.images[].arch] == ["amd64", "arm64"])
  ' "$work/public-receipt.json" >/dev/null
  jq -e --arg receipt "$receipt_name" --slurpfile assets "$work/public-assets.json" '
    ([.images[].source_archive.parts[].name] + [$receipt] | sort) == ($assets[0] | map(.name) | sort)
  ' "$work/public-receipt.json" >/dev/null || fail "Public release asset set differs from the source receipt"
  for arch in amd64 arm64; do
    jq -e --arg arch "$arch" '.images[] | select(.arch == $arch)' "$work/public-receipt.json" > "$work/$arch.json"
    check_receipt "$arch" "$work/$arch.json"
  done
  jq -er '.images[].source_archive.parts[] | [.name, .sha256, .size] | @tsv' \
    "$work/public-receipt.json" > "$work/public-parts.tsv"
  while IFS=$'\t' read -r name digest size; do
    url=$(asset_url "$name" "sha256:$digest" "$size") || fail "Missing or changed public asset $name"
    # GitHub reports the stored digest. The anonymous HEAD also follows the download redirect.
    anonymous --location --head "$url" >/dev/null || fail "Public download is inaccessible: $name"
  done < "$work/public-parts.tsv"
}

check_review() {
  local input=$1 url=$2 issue reports link
  [[ "$url" == "https://github.com/$GITHUB_REPOSITORY/issues/"* ]] &&
    [[ "${url##*/}" =~ ^[1-9][0-9]*$ ]] &&
    [[ "$url" == "https://github.com/$GITHUB_REPOSITORY/issues/${url##*/}" ]] ||
    fail 'Set REDISTRIBUTION_REVIEW_URL to the public redistribution issue in this repository.'
  issue=$(anonymous "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/issues/${url##*/}") ||
    fail "The redistribution issue is inaccessible anonymously"
  jq -er --arg url "$url" '
    select(.html_url == $url and .pull_request == null and .user.type == "User"
      and (.author_association | IN("OWNER", "MEMBER", "COLLABORATOR")))
    | [.body | scan("(?:^|\n)```json[ \t]*\r?\n(.*?)\r?\n```[ \t]*\r?(?=\n|$)"; "m")]
    | select(length == 1) | .[0][0] | fromjson
  ' <<< "$issue" > "$work/review.json" ||
    fail 'The redistribution issue needs one JSON block authored by a maintainer.'
  reports="https://github.com/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
  jq -e --arg reports "$reports" --slurpfile input "$input" '
    $input[0] as $build
    | .decision == "approve-redistribution" and .tag == $build.version and .reports == $reports
    and .commit == $build.images[0].commit
    and .platforms == ($build.images | map({key:.arch, value:.platform}) | from_entries)
    and .receipt_digests == $build.receipt_digests
    and (.resolutions | type == "array")
    and all(.resolutions[]; (.ids | type == "array" and length > 0)
      and (.disposition | IN("fulfilled", "not-applicable"))
      and (.rationale | type == "string" and test("\\S"))
      and (.evidence | type == "string" and test("^https://[^[:space:]]+$")))
    and ([.resolutions[].ids[]] | sort) == ([$build.images[].review_issues[].id] | unique)
  ' "$work/review.json" >/dev/null ||
    fail 'The redistribution decision must match the tested tag, commit, platform and receipt digests, build reports and unresolved items.'
  jq -r '[.resolutions[].evidence] | unique[]' "$work/review.json" > "$work/review-links.txt"
  while IFS= read -r link; do
    anonymous --location --head "$link" >/dev/null || fail "A public redistribution evidence link is inaccessible: $link"
  done < "$work/review-links.txt"
  jq --arg url "$url" --arg author "$(jq -er '.user.login' <<< "$issue")" \
    '. + {url:$url, author:$author}' "$work/review.json" > "$work/decision.json"
}

find_release() {
  gh api --paginate --slurp "$api_path?per_page=100" | jq -c --arg tag "$version" '
    [flatten(1)[] | select(.tag_name == $tag)]
    | if length > 1 then error("multiple releases for tag") else .[0] end
  '
}

check_release_owner() {
  local release=$1 notes=$2 title=$3
  jq -e --arg notes "$notes" --arg title "$title" '
    .body == $notes and .name == $title and .author.login == "github-actions[bot]"
  ' <<< "$release" >/dev/null || fail "An unrelated or modified release already exists for $version"
}

check_release_assets() {
  local id=$1 required=$2
  gh api --paginate --slurp "$api_path/$id/assets?per_page=100" | jq 'flatten(1)' > "$work/current-assets.json"
  jq -e --slurpfile expected "$work/expected-assets.json" --argjson required "$required" '
    length == (map(.name) | unique | length)
    and (if $required then length == ($expected[0] | length) else true end)
    and all(.[]; . as $asset | any($expected[0][];
      .name == $asset.name and .sha256 == $asset.digest and $asset.state == "uploaded"))
  ' "$work/current-assets.json" >/dev/null || fail "Unexpected, incomplete, or changed release assets for $version"
}

publish_source() {
  local bundle=$1 review_url=${REDISTRIBUTION_REVIEW_URL:-}
  local arch name file release id draft receipt_digest title notes marker
  local -a files=()

  for arch in amd64 arm64; do
    check_local_parts "$arch" "$bundle/$arch"
    while IFS=$'\t' read -r name _; do
      files+=("$bundle/$arch/$name")
    done < "$work/parts.tsv"
  done
  jq -s --arg version "$version" --arg amd "sha256:$(sha "$bundle/amd64/receipt.json")" \
    --arg arm "sha256:$(sha "$bundle/arm64/receipt.json")" \
    '{version:$version, receipt_digests:{amd64:$amd, arm64:$arm}, images:.}' \
    "$bundle/amd64/receipt.json" "$bundle/arm64/receipt.json" > "$work/build.json"
  check_review "$work/build.json" "$review_url"
  jq -S --slurpfile review "$work/decision.json" '.review = $review[0]' "$work/build.json" > "$work/$receipt_name"
  files+=("$work/$receipt_name")
  receipt_digest="sha256:$(sha "$work/$receipt_name")"
  jq --arg name "$receipt_name" --arg digest "$receipt_digest" '
    [.images[].source_archive.parts[] | {name, sha256:("sha256:" + .sha256)}] + [{name:$name, sha256:$digest}]
  ' "$work/$receipt_name" > "$work/expected-assets.json"

  title="Toolbox $version source materials"
  marker="<!-- toolbox-source: $version $(git rev-parse HEAD) run $GITHUB_RUN_ID -->"
  notes=$(printf '%s\n\n%s' \
    "Corresponding source, notices and receipts for the tested images. See the [redistribution review]($review_url)." "$marker")
  release=$(find_release)
  if [[ "$release" == null ]]; then
    gh release create "$version" --verify-tag --draft --prerelease --latest=false --title "$title" --notes "$notes"
    release=$(find_release)
  fi
  check_release_owner "$release" "$notes" "$title"
  id=$(jq -er '.id' <<< "$release")
  draft=$(jq -er '.draft | tostring' <<< "$release")
  if [[ "$draft" == true ]]; then
    check_release_assets "$id" false
  else
    check_release_assets "$id" true
  fi
  for file in "${files[@]}"; do
    name=${file##*/}
    if ! jq -e --arg name "$name" 'any(.[]; .name == $name)' "$work/current-assets.json" >/dev/null; then
      gh release upload "$version" "$file"
    fi
  done
  if [[ "$draft" == true ]]; then
    check_release_owner "$(gh api "$api_path/$id")" "$notes" "$title"
    check_release_assets "$id" true
    gh release edit "$version" --draft=false --prerelease --latest=false
  fi
  check_public_source "$receipt_digest"
  echo "receipt_digest=$receipt_digest" >> "$GITHUB_OUTPUT"
  printf '\n[Verified public source and notices](%s) · [Redistribution review](%s)\n' \
    "$(jq -r '.html_url' "$work/release.json")" "$review_url" >> "$GITHUB_STEP_SUMMARY"
}

mode=$1
shift
case "$mode" in
  extract-spdx) extract_sbom "$@" ;;
  pack) pack_source "$@" ;;
  check-local) check_local_parts "$@" ;;
  publish|verify)
    version=$GITHUB_REF_NAME
    api_path="repos/$GITHUB_REPOSITORY/releases"
    if [[ "$mode" == publish ]]; then
      publish_source "$@"
    else
      check_public_source "$@"
    fi
    ;;
  *) fail "Unexpected source asset mode: $mode" ;;
esac
