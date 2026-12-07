#!/bin/bash
set -euo pipefail

temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT
mkdir "$temporary/source"
tar -xf /downloads/aws-source -C "$temporary/source" --strip-components=1
git -C "$temporary/source" apply /build/image/aws/urllib3-2.8.0.patch

export PIP_DISABLE_PIP_VERSION_CHECK=1
export PIP_NO_CACHE_DIR=1
export PIP_NO_INDEX=1
export PIP_FIND_LINKS=/downloads
export PIP_ONLY_BINARY=:all:

# The upstream wheel build imports runtime dependencies to create completion data.
# Keep the build environment separate from the installed runtime.
python3 -m venv "$temporary/build"
"$temporary/build/bin/python" -m pip install --require-hashes \
    --requirement /build/image/aws-build-requirements.txt \
    --requirement /build/image/aws-requirements.txt
"$temporary/build/bin/python" -m pip wheel --no-build-isolation --no-deps \
    --wheel-dir "$temporary/wheels" "$temporary/source"

python3 -m venv /opt/aws-cli
/opt/aws-cli/bin/python -m pip install --require-hashes \
    --requirement /build/image/aws-requirements.txt
/opt/aws-cli/bin/python -m pip install --no-deps "$temporary"/wheels/awscli-*.whl
/opt/aws-cli/bin/python -m pip check
install -Dm 0644 "$temporary/source/LICENSE.txt" \
    /usr/local/share/licenses/multicloud-toolbox/aws/LICENSE.txt
install -Dm 0644 /build/image/aws/DOWNSTREAM-CHANGES.txt \
    /usr/local/share/licenses/multicloud-toolbox/aws/DOWNSTREAM-CHANGES.txt
