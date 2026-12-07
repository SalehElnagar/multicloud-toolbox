#!/bin/bash
# Prepare authenticated modules online. Compile exactly that graph with networking disabled.
set -euo pipefail

config=$(cd "$(dirname "$0")" && pwd)
export GOWORK=off CGO_ENABLED=0 GOOS=linux GOTOOLCHAIN=local GOTELEMETRY=off GOFLAGS=-mod=readonly
share=/out/usr/local/share
bin=/out/usr/local/bin
mkdir -p "$bin" "$share/multicloud-toolbox"

for tool in gitleaks kubectl kubelogin tofu; do
    flags='-s -w'
    tags=''
    target=.
    case "$tool" in
        gitleaks)
            tags=gore2regex
            flags+=' -X github.com/zricethezav/gitleaks/v8/version.Version=8.30.1'
            ;;
        kubectl)
            tags=selinux,notest,grpcnotrace
            target=./cmd/kubectl
            # The source archive embeds the commit. Mark our dependency change explicitly.
            for pkg in k8s.io/client-go/pkg/version k8s.io/component-base/version; do
                flags+=" -X $pkg.gitVersion=v1.37.3 -X $pkg.gitMajor=1 -X $pkg.gitMinor=37 -X $pkg.gitTreeState=dirty"
            done
            ;;
        kubelogin)
            flags+=' -X main.gitTag=v0.2.22'
            ;;
        tofu)
            target=./cmd/tofu
            flags+=' -X github.com/opentofu/opentofu/version.dev=no'
            ;;
    esac

    mkdir -p "/src/$tool"
    cd "/src/$tool"
    case ${1:-} in
        prepare)
            tar -xf "/downloads/$tool" --strip-components=1
            git apply "$config/$tool.patch"
            sha256sum -c "$config/$tool.sha256"
            for arch in amd64 arm64; do
                GOARCH="$arch" go list -deps -tags "$tags" "$target" > /dev/null
            done
            go mod verify
            ;;
        compile)
            : "${GOARCH:?set GOARCH to the target architecture}"
            sha256sum -c "$config/$tool.sha256"
            go build -trimpath -buildvcs=false -tags "$tags" -ldflags "$flags" -o "$bin/$tool" "$target"
            go version -m "$bin/$tool" > "$share/multicloud-toolbox/$tool-build.txt"
            licenses="$share/licenses/multicloud-toolbox/$tool"
            install -Dm 0644 LICENSE "$licenses/LICENSE"
            for notice in LICENSE PATENTS; do
                install -Dm 0644 "$(go env GOROOT)/$notice" "$licenses/go/$notice"
            done
            # Collect notices from modules actually linked for this architecture, including replacements.
            go list -deps -tags "$tags" -f '{{with .Module}}{{if not .Main}}{{if and .Replace .Replace.Version}}{{with .Replace}}{{.Path}} {{.Version}} {{.Dir}}{{end}}{{else}}{{.Path}} {{if .Replace}}local{{else}}{{.Version}}{{end}} {{.Dir}}{{end}}{{end}}{{end}}' "$target" \
                | sort -u | while read -r module version directory; do
                    [[ -n $module ]] || continue
                    destination="$licenses/modules/$module@$version"
                    mkdir -p "$destination"
                    (
                        cd "$directory"
                        find . -type f \( -iname 'license*' -o -iname 'notice*' -o -iname 'copying*' \
                            -o -iname 'third*license*' -o -iname 'third*notice*' -o -iname 'patents*' \) \
                            -print0 | while IFS= read -r -d '' notice; do
                                install -Dm 0644 "$notice" "$destination/$notice"
                            done
                    )
                done
            install -Dm 0644 "$config/$tool.patch" "$share/multicloud-toolbox/go-tools/$tool.patch"
            ;;
        *) echo "Usage: $0 prepare|compile" >&2; exit 2 ;;
    esac
    sha256sum -c "$config/$tool.sha256"
done
