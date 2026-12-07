#!/bin/bash
set -euo pipefail

assets=$1
shared_pip_directory=$2
source_directory=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
az_python=/opt/az/bin/python3

# Run in the same image layer as dpkg so old versions are absent from the image history.
"$az_python" -I -m pip --isolated --disable-pip-version-check install --no-index --no-cache-dir \
    --no-deps --only-binary=:all: --require-hashes --find-links="$assets" \
    --requirement "$source_directory/requirements.txt"

mkdir -p "$shared_pip_directory"
new_pip_wheel=$("$az_python" -IB "$source_directory/prepare-pip.py" build "$assets" "$shared_pip_directory")
"$az_python" -I -m pip --isolated --disable-pip-version-check install --no-index --no-cache-dir \
    --no-deps "$new_pip_wheel"
"$az_python" -IB "$source_directory/prepare-pip.py" refresh-ensurepip "$new_pip_wheel" 26.2.2
"$az_python" -I -m pip --isolated --disable-pip-version-check check

install -Dm 0644 "$source_directory/artifacts.tsv" /usr/local/share/multicloud-toolbox/azure/artifacts.tsv
install -Dm 0644 "$source_directory/requirements.txt" /usr/local/share/multicloud-toolbox/azure/requirements.txt
install -Dm 0644 "$source_directory/NOTICE.md" /usr/local/share/multicloud-toolbox/azure/NOTICE.md
