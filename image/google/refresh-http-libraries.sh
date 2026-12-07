#!/bin/bash
set -euo pipefail

sdk=$1
downloads=$2
temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT

replace_library() {
    local destination=$1 library=$2 metadata=$3
    [[ -d $destination/$library ]]
    # BigQuery carries each original notice inside its import directory.
    if [[ -f $destination/$library/LICENSE ]]; then
        cp -p "$destination/$library/LICENSE" "$temporary/original-LICENSE"
    fi
    rm -r -- "${destination:?}/${library:?}"
    cp -a "$temporary/$library" "$temporary/$metadata" "$destination/"
    if [[ -f $temporary/original-LICENSE ]]; then
        mv "$temporary/original-LICENSE" "$destination/$library/LICENSE.pre-toolbox-update"
    fi
}

unzip -q "$downloads/requests-2.34.2-py3-none-any.whl" -d "$temporary"
unzip -q "$downloads/urllib3-2.8.0-py3-none-any.whl" -d "$temporary"
replace_library "$sdk/platform/bq/third_party" requests requests-2.34.2.dist-info
replace_library "$sdk/platform/bq/third_party" urllib3 urllib3-2.8.0.dist-info
replace_library "$sdk/platform/gsutil/third_party/urllib3/src" urllib3 urllib3-2.8.0.dist-info
