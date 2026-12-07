#!/bin/bash
set -euo pipefail

output=/out
licenses=$output/licenses
mkdir -p "$licenses"

# Match the tagged upstream GoReleaser recipe and keep the embedded default rules.
go build -trimpath -buildvcs=false -tags gore2regex \
    -ldflags '-s -w -X=github.com/zricethezav/gitleaks/v8/version.Version=8.30.1' \
    -o "$output/gitleaks" .
sha256sum -c .module-files.sha256
go version -m "$output/gitleaks" > "$output/gitleaks-build.txt"

install -m 0644 LICENSE "$licenses/"
for notice in LICENSE PATENTS; do
    install -Dm 0644 "$(go env GOROOT)/$notice" "$licenses/go/$notice"
done

go list -deps -tags gore2regex -f '{{with .Module}}{{if not .Main}}{{.Path}} {{.Version}} {{.Dir}}{{end}}{{end}}' . \
    | sort -u \
    | while read -r module version directory; do
        [[ -n $module ]] || continue
        destination="$licenses/modules/$module@$version"
        mkdir -p "$destination"
        (
            cd "$directory"
            find . -type f \( -iname 'license*' -o -iname 'notice*' -o -iname 'copying*' \
                -o -iname 'third*license*' -o -iname 'third*notice*' -o -iname 'patents*' \) \
                -exec cp --parents --target-directory="$destination" {} +
        )
    done
