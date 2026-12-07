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
            deb_packages+=("/downloads/$name")
            ;;
        license)
            install -Dm 0644 "/downloads/$name" "$license_directory/$member"
            ;;
        wheel|source)
            # Python wheels are installed below, and Gitleaks is built separately.
            ;;
        *)
            echo "Unknown archive format for $name $version ($url, $checksum)" >&2
            exit 1
            ;;
    esac
done < /build/image/artifacts.tsv

dpkg --path-include='/usr/share/doc/*' --install "${deb_packages[@]}"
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
