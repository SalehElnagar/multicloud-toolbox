#!/bin/bash
set -euo pipefail

downloads=$1
replacements=$2
pip_wheel=$3
output=$4
http_wheels=$5
temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT

script_dir=$(dirname "$(realpath "$0")")
sdk=/usr/lib/google-cloud-sdk
upstream_deb_version=594.0.1-0
old_pip=26.2.2
pip_version=26.3+toolbox.1
# The last modification timestamp of the replaced payload in the upstream CLI deb.
export SOURCE_DATE_EPOCH=1795306099

extract_google_deb() {
    local package=$1
    [[ $(dpkg-deb --field "$downloads/$package" Package) == "$package" ]]
    [[ $(dpkg-deb --field "$downloads/$package" Version) == "$upstream_deb_version" ]]
    [[ $(dpkg-deb --field "$downloads/$package" Architecture) == "$(dpkg --print-architecture)" ]]
    dpkg-deb --raw-extract "$downloads/$package" "$temporary/$package"
}

rebuild_google_deb() {
    local package=$1
    (
        cd "$temporary/$package"
        sed -i -e "s/^Version: .*/Version: $upstream_deb_version+toolbox.1/" \
            -e "s/^Installed-Size: .*/Installed-Size: $(du -ks --exclude=DEBIAN . | cut -f1)/" \
            DEBIAN/control
        find . -path ./DEBIAN -prune -o -type f ! -name "*.pyc" -printf '%P\0' \
            | LC_ALL=C sort -z | xargs -0 md5sum > DEBIAN/md5sums
    )
    dpkg-deb -Zgzip -z2 --build --root-owner-group "$temporary/$package" "$output/$package"
}

replace_bundled_pip() {
    local bundled_python=$1
    local python=$bundled_python/bin/python3
    local site_packages=$bundled_python/lib/python3.14/site-packages
    local original_launchers=$temporary/original-launchers

    mkdir "$original_launchers"
    cp -p "$bundled_python/bin"/{pip,pip3,pip3.14} "$original_launchers/"
    "$python" -IB -m pip --isolated --disable-pip-version-check install \
        --no-index --no-cache-dir --no-deps --no-compile --force-reinstall --root-user-action=ignore \
        --find-links="$(dirname "$pip_wheel")" "pip==$pip_version"
    cp -p "$original_launchers/"* "$bundled_python/bin/"
    python3 "$script_dir/refresh-pip-record.py" "$site_packages/pip-$pip_version.dist-info/RECORD"
    "$python" -IB "$script_dir/../azure/prepare-pip.py" refresh-ensurepip "$pip_wheel" "$old_pip"
    "$python" -IB "$bundled_python/bin/pip" --version
    "$python" -IB -m pip --isolated --no-cache-dir check
    [[ ! -e $site_packages/pip-$old_pip.dist-info ]]
    [[ $("$python" -IB -m ensurepip --version) == "pip $pip_version" ]]
}

mkdir -p "$output"
extract_google_deb google-cloud-cli
extract_google_deb google-cloud-cli-gke-gcloud-auth-plugin
install -m 0755 "$replacements/gcloud-crc32c" "$temporary/google-cloud-cli$sdk/bin/gcloud-crc32c"
install -m 0755 "$replacements/gke-gcloud-auth-plugin" \
    "$temporary/google-cloud-cli-gke-gcloud-auth-plugin$sdk/bin/gke-gcloud-auth-plugin"
replace_bundled_pip "$temporary/google-cloud-cli$sdk/platform/bundledpythonunix"
bash "$script_dir/refresh-http-libraries.sh" "$temporary/google-cloud-cli$sdk" "$http_wheels"
rebuild_google_deb google-cloud-cli
rebuild_google_deb google-cloud-cli-gke-gcloud-auth-plugin
