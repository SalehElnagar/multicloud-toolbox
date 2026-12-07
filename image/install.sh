#!/bin/bash
set -euo pipefail

architecture=$1
temporary=$(mktemp -d)
trap 'rm -rf "$temporary"' EXIT
license_directory=/usr/local/share/licenses/multicloud-toolbox

save_archive_licenses() {
    local unpacked=$1 destination=$2
    mkdir -p "$destination"
    (
        cd "$unpacked"
        find . -type f \( -iname 'license*' -o -iname 'notice*' -o -iname 'copying*' \
            -o -iname 'third*license*' -o -iname 'third*notice*' \) \
            -exec cp --parents --target-directory="$destination" {} +
    )
}

deb_packages=()
while IFS=$'\t' read -r name version platform kind url checksum member; do
    [[ $platform == "$architecture" || $platform == all ]] || continue
    case "$kind" in
        binary)
            install -m 0755 "/downloads/$name" "/usr/local/bin/$name"
            ;;
        tar|zip)
            unpacked="$temporary/$name"
            mkdir "$unpacked"
            if [[ $kind == tar ]]; then
                tar -xf "/downloads/$name" -C "$unpacked"
            else
                unzip -q "/downloads/$name" -d "$unpacked"
            fi
            save_archive_licenses "$unpacked" "$license_directory/$name"
            install -m 0755 "$unpacked/$member" "/usr/local/bin/$name"
            rm -rf "$unpacked"
            ;;
        deb)
            # The Google packages are rebuilt with their replacement binaries before installation.
            if [[ $name != google-cloud-cli && $name != google-cloud-cli-gke-gcloud-auth-plugin ]]; then
                deb_packages+=("/downloads/$name")
            fi
            ;;
        license)
            install -Dm 0644 "/downloads/$name" "$license_directory/$member"
            ;;
        wheel|source)
            # The locked wheels are installed below. Go clients are built from source.
            ;;
        *)
            echo "Unknown archive format for $name $version ($url, $checksum)" >&2
            exit 1
            ;;
    esac
done < /build/image/artifacts.tsv

dpkg --path-include='/usr/share/doc/*' --install "${deb_packages[@]}"
bash /build/image/azure/install.sh /azure-downloads "$temporary/azure-pip"
bash /build/image/google/repack.sh /downloads /google-build \
    "$temporary/azure-pip/pip-26.3+toolbox.1-py3-none-any.whl" "$temporary/google-debs" /google-downloads
dpkg --path-include='/usr/share/doc/*' --install "$temporary/google-debs/google-cloud-cli" \
    "$temporary/google-debs/google-cloud-cli-gke-gcloud-auth-plugin"
cp -R /google-build/licenses/. "$license_directory/"
install -Dm 0644 /google-build/gke-gcloud-auth-plugin-build.txt \
    /usr/local/share/multicloud-toolbox/gke-gcloud-auth-plugin-build.txt
python3 -m venv /opt/ansible
/opt/ansible/bin/python -m pip --disable-pip-version-check install --no-index \
    --only-binary=:all: --require-hashes --find-links=/downloads \
    --requirement /build/image/ansible-requirements.txt
/opt/ansible/bin/python -m pip --disable-pip-version-check check
for command in /opt/ansible/bin/ansible /opt/ansible/bin/ansible-*; do
    ln -s "$command" /usr/local/bin/
done

for lockfile in artifacts.tsv ansible-requirements.txt aws-artifacts.tsv aws-requirements.txt aws-build-requirements.txt; do
    install -Dm 0644 "/build/image/$lockfile" "/usr/local/share/multicloud-toolbox/$lockfile"
done

share=/usr/local/share/multicloud-toolbox
install -Dm 0755 /build/image/bicep/bicep "$share/bicep/bicep"
install -Dm 0644 /build/image/bicep/artifacts.tsv "$share/bicep/artifacts.tsv"
ln -s "$share/bicep/bicep" /usr/local/bin/bicep
for file in google/NOTICE.md google/artifacts.tsv google/gke-dependencies.patch google/crc32c.go \
    azure/prepare-pip.py aws/urllib3-2.8.0.patch aws/DOWNSTREAM-CHANGES.txt; do
    install -Dm 0644 "/build/image/$file" "$share/$file"
done
