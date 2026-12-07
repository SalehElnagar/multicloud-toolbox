#!/bin/bash
set -euo pipefail

source_commit=b501ae55ece88511bfb26bc0cd4fe828a857fa8d
source_module=k8s.io/cloud-provider-gcp
package=$source_module/cmd/gke-gcloud-auth-plugin
version_package=k8s.io/component-base/version
git_version=v37.0.0-22-gb501ae55e
upstream_build_date=2026-10-27T23:43:04Z
script_dir=$(dirname "$(realpath "$0")")

case "$1" in
    prepare)
        tar -xf "$2/gke-plugin-source" --strip-components=1
        git apply "$script_dir/gke-dependencies.patch"
        sha256sum go.mod go.sum > .module-files.sha256
        go mod download
        go mod verify
        sha256sum -c .module-files.sha256
        ;;
    build)
        output=$2
        mkdir -p "$output/licenses/gke-gcloud-auth-plugin"
        ldflags="-X $version_package.gitVersion=$git_version"
        ldflags+=" -X $version_package.gitCommit=$source_commit"
        ldflags+=" -X $version_package.buildDate=$upstream_build_date -s -w"
        go build -buildvcs=false -trimpath -ldflags "$ldflags" \
            -o "$output/gke-gcloud-auth-plugin" "$package"
        sha256sum -c .module-files.sha256
        go build -trimpath -ldflags "-s -w" -o "$output/gcloud-crc32c" "$script_dir/crc32c.go"
        {
            printf 'Source: https://github.com/kubernetes/cloud-provider-gcp/tree/%s\n' "$source_commit"
            printf 'Dependency patch: '
            sha256sum "$script_dir/gke-dependencies.patch" | cut -d' ' -f1
            go version -m "$output/gke-gcloud-auth-plugin"
        } > "$output/gke-gcloud-auth-plugin-build.txt"
        install -m 0644 LICENSE "$output/licenses/gke-gcloud-auth-plugin/LICENSE"
        install -m 0644 "$(go env GOROOT)/LICENSE" "$output/licenses/gke-gcloud-auth-plugin/GO-LICENSE"
        go list -deps -f '{{with .Module}}{{.Path}} {{.Dir}}{{end}}' "$package" | sort -u \
            | while read -r module directory; do
                [[ $module != "$source_module" ]] || continue
                destination="$output/licenses/gke-gcloud-auth-plugin/$module"
                mkdir -p "$destination"
                find "$directory" -maxdepth 1 -type f \
                    \( -iname 'license*' -o -iname 'notice*' -o -iname 'copying*' -o -iname 'patents*' \) \
                    -exec cp -t "$destination" -- {} +
            done
        ;;
    *)
        printf 'Usage: %s {prepare DOWNLOADS_DIR|build OUTPUT_DIR}\n' "$0" >&2
        exit 2
        ;;
esac
