#!/usr/bin/env python3
"""Collect signed Ubuntu source metadata and matching source files for a toolbox image."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request

SNAPSHOT_URL = "https://snapshot.ubuntu.com/ubuntu/"
SNAPSHOT_PATTERN = r"[0-9]{8}T[0-9]{6}Z"
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+~_:-]*")
SAFE_POOL_PATH = re.compile(r"pool/[a-z]+/[a-z0-9+.-]+/[a-z0-9+.-]+")
NOTICE_NAME = re.compile(r"(?:licen[cs]es?|notices?|copying|copyright|third[-_ ]?party[-_ ]?(?:licen[cs]es?|notices?))(?:[-_.][\w.-]+)?", re.I)
VENDOR_PACKAGES = {
    "azure-cli",
    "google-cloud-cli",
    "google-cloud-cli-gke-gcloud-auth-plugin",
}
DPKG_FORMAT = "${binary:Package}\t${Version}\t${Architecture}\t${source:Package}\t${source:Version}\t${db:Status-Status}\n"
BASE_INVENTORY = """
dpkg --print-architecture > /source-evidence/base-architecture.txt
dpkg-query -W -f "$1" > /source-evidence/base-dpkg.tsv
while IFS=$'\t' read -r package version architecture source source_version status; do
    [[ $status == installed ]] || continue
    notice=/usr/share/doc/${package%%:*}/copyright
    if [[ -f $notice ]]; then
        install -D -m 0644 "$notice" "/source-evidence/notices/base/$package/copyright"
    fi
done < /source-evidence/base-dpkg.tsv
cp -aL /usr/share/common-licenses /source-evidence/notices/base-common-licenses
"""


def capture(*command):
    return subprocess.check_output(command, text=True)


def apt_inventory(output, *, base=False):
    if base:
        rows = (output / "base-dpkg.tsv").read_text(encoding="utf-8")
    else:
        rows = capture("dpkg-query", "-W", "-f", DPKG_FORMAT)
    records = []
    for row in rows.splitlines():
        package, version, architecture, source, source_version, status = row.split("\t")
        if status != "installed":
            continue
        for field in (package, version, architecture, source, source_version):
            if not SAFE_NAME.fullmatch(field):
                raise ValueError(f"Unexpected dpkg field in {row!r}")
        notice_path = f"notices/{'base' if base else 'apt'}/{package}/copyright"
        notice = output / notice_path if base else Path("/usr/share/doc") / package.split(":", 1)[0] / "copyright"
        relative_notice = None
        if notice.is_file():
            relative_notice = notice_path
            if not base:
                target = output / relative_notice
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(notice, target)
        records.append({
            "package": package, "version": version, "architecture": architecture,
            "source": source, "source_version": source_version, "copyright": relative_notice,
            "archive": "vendor-review-required" if package.split(":", 1)[0] in VENDOR_PACKAGES else "ubuntu",
        })
    return records


def deb822_stanzas(text):
    for stanza in text.strip().split("\n\n"):
        fields = {}
        current = None
        for line in stanza.splitlines():
            if line.startswith((" ", "\t")) and current:
                fields[current] += "\n" + line.strip()
            elif ":" in line:
                current, value = line.split(":", 1)
                fields[current] = value.strip()
        yield fields


def source_metadata(snapshot, wanted):
    # Use an isolated source list. Vendor repositories and installed APT state cannot
    # supply an Ubuntu source record. APT verifies the signed indexes.
    source_list = Path("/tmp/toolbox-ubuntu-source.sources")
    source_list.write_text(
        "Types: deb-src\n"
        f"URIs: {SNAPSHOT_URL}{snapshot}/\n"
        "Suites: noble noble-updates noble-security\n"
        "Components: main universe\n"
        "Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n"
        "Check-Valid-Until: no\n",
        encoding="utf-8",
    )
    lists = Path("/tmp/toolbox-source-apt-lists")
    lists.mkdir(exist_ok=True)
    config = [
        "-o", f"Dir::Etc::sourcelist={source_list}",
        "-o", "Dir::Etc::sourceparts=-",
        "-o", f"Dir::State::lists={lists}",
    ]
    subprocess.run(
        ["apt-get", *config, "-o", "Acquire::Retries=2", "-o", "APT::Update::Error-Mode=any", "update"],
        check=True,
    )
    packages = sorted({package for package, _ in wanted})
    found = {}
    for record in deb822_stanzas(capture("apt-cache", *config, "showsrc", "--only-source", *packages)):
        key = (record.get("Package"), record.get("Version"))
        if key not in wanted:
            continue
        pool = record["Directory"]
        if not SAFE_POOL_PATH.fullmatch(pool):
            raise ValueError(f"Unexpected Ubuntu source path for {key}: {pool}")
        files = []
        for line in record["Checksums-Sha256"].strip().splitlines():
            digest, size, name = line.split()
            if not re.fullmatch(r"[a-f0-9]{64}", digest) or not SAFE_NAME.fullmatch(name):
                raise ValueError(f"Unexpected Ubuntu source file metadata for {key}: {line}")
            files.append({
                "path": f"sources/{key[0]}/{key[1]}/{name}",
                "url": f"{SNAPSHOT_URL}{snapshot}/{pool}/{name}",
                "sha256": digest,
                "size": int(size),
            })
        if sum(item["path"].endswith(".dsc") for item in files) != 1:
            raise ValueError(f"Expected exactly one .dsc for {key}")
        files.sort(key=lambda item: item["path"])
        if key in found and found[key] != files:
            raise ValueError(f"Conflicting Ubuntu source metadata for {key}")
        found[key] = files
    return found


def copy_bundled_notices(output):
    # These roots hold vendor and Python bundles. Keep available notices and Python
    # metadata with their original paths so they can be matched to the inventory.
    for root in map(Path, ("/opt/az", "/opt/aws", "/opt/aws-cli", "/opt/ansible", "/usr/lib/google-cloud-sdk", "/usr/share/google-cloud-sdk")):
        for directory, _, filenames in os.walk(root):
            for name in filenames:
                source = Path(directory) / name
                is_metadata = name == "METADATA" and source.parent.name.endswith(".dist-info")
                is_notice = NOTICE_NAME.fullmatch(name) and source.suffix.lower() not in {".py", ".json", ".go", ".exe", ".dll", ".so"}
                if (is_metadata or is_notice) and source.is_file():
                    target = output / "notices" / "bundled" / source.relative_to("/")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, target)


def download(file_record, output):
    target = output / file_record["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    size = 0
    with urllib.request.urlopen(file_record["url"], timeout=60) as response, target.open("xb") as stream:
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            if size > file_record["size"]:
                break
            digest.update(chunk)
            stream.write(chunk)
    if size != file_record["size"] or digest.hexdigest() != file_record["sha256"]:
        target.unlink()
        raise ValueError(f"Source download did not match signed Ubuntu metadata: {file_record['url']}")


def collect(output, image_id, args):
    inventory = apt_inventory(output)
    architecture = capture("dpkg", "--print-architecture").strip()
    base_inventory = []
    if args.base_image_id:
        base_architecture = (output / "base-architecture.txt").read_text(encoding="utf-8").strip()
        if base_architecture != architecture:
            raise ValueError(f"Base image {base_architecture} does not match toolbox image {architecture}")
        base_inventory = apt_inventory(output, base=True)
    config = Path("/etc/apt/sources.list.d/ubuntu.sources").read_text(encoding="utf-8")
    primary = re.search(rf"^URIs: {re.escape(SNAPSHOT_URL)}({SNAPSHOT_PATTERN})/$", config, re.M)
    if not primary:
        raise ValueError("The image does not declare a pinned Ubuntu snapshot in ubuntu.sources")
    snapshots = list(dict.fromkeys([primary[1], *args.fallback_snapshot]))
    common_notices = Path("/usr/share/common-licenses")
    if common_notices.is_dir():
        shutil.copytree(common_notices, output / "notices" / "common-licenses")
    tool_notices = Path("/usr/local/share/licenses/multicloud-toolbox")
    if tool_notices.is_dir():
        shutil.copytree(tool_notices, output / "notices" / "multicloud-toolbox")
    copy_bundled_notices(output)
    wanted = {
        (item["source"], item["source_version"])
        for item in inventory + base_inventory if item["archive"] == "ubuntu"
    }
    files = {}
    for snapshot in snapshots:
        if not wanted - files.keys():
            break
        files.update(source_metadata(snapshot, wanted - files.keys()))
    missing = sorted(wanted - files.keys())
    missing_notices = sorted(
        f"{inventory_name}:{item['package']}"
        for inventory_name, items in (("image", inventory), ("base", base_inventory))
        for item in items if item["copyright"] is None
    )
    manifest = {
        "image_id": image_id,
        "base_image_id": args.base_image_id,
        "architecture": architecture,
        "snapshots": snapshots,
        "packages": inventory,
        "base_packages": base_inventory,
        "ubuntu_source_files": [
            {"name": name, "version": version, "files": files[(name, version)]}
            for name, version in sorted(files)
        ],
        "missing_ubuntu_sources": [f"{name}={version}" for name, version in missing],
        "missing_package_copyright": missing_notices,
        "mode": "manifest-only" if args.manifest_only else "download",
        "downloads_verified": False,
    }
    manifest_path = output / "ubuntu-source.json"

    def write_manifest():
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    write_manifest()
    if missing or missing_notices:
        raise ValueError(f"{len(missing)} exact sources and {len(missing_notices)} package notices missing. See ubuntu-source.json.")
    total_files = sum(len(package_files) for package_files in files.values())
    total_bytes = sum(item["size"] for package_files in files.values() for item in package_files)
    print(f"{len(inventory)} installed and {len(base_inventory)} base Debian packages, "
          f"{len(files)} exact Ubuntu sources, {total_files} files, {total_bytes} source bytes.")
    if not args.manifest_only:
        for key in sorted(files):
            for record in files[key]:
                download(record, output)
        manifest["downloads_verified"] = True
        write_manifest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="Locally built toolbox image")
    parser.add_argument("output", type=Path, help="New directory for the manifest, notices and sources")
    parser.add_argument("--base-image", help="Locally pulled, matching Ubuntu base image")
    parser.add_argument("--fallback-snapshot", action="append", default=[], metavar="YYYYMMDDTHHMMSSZ")
    parser.add_argument("--manifest-only", action="store_true", help="Resolve source metadata without downloading source files")
    parser.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--base-image-id", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if any(not re.fullmatch(SNAPSHOT_PATTERN, snapshot) for snapshot in args.fallback_snapshot):
        parser.error("Fallback snapshots must use YYYYMMDDTHHMMSSZ")
    if args.inside:
        collect(args.output, args.image, args)
        return
    image_id = capture("docker", "image", "inspect", "--format", "{{.Id}}", args.image).strip()
    output = args.output.resolve()
    output.mkdir()
    script = Path(__file__).resolve()
    base_options = []
    if args.base_image:
        base_id = capture("docker", "image", "inspect", "--format", "{{.Id}}", args.base_image).strip()
        subprocess.run([
            "docker", "run", "--pull=never", "--rm", "--user", f"0:{os.getgid()}",
            "--network=none", "--entrypoint", "/bin/bash",
            "--mount", f"type=bind,source={output},target=/source-evidence",
            base_id, "-euc", BASE_INVENTORY, "base-inventory", DPKG_FORMAT,
        ], check=True)
        base_options = ["--base-image-id", base_id]
    subprocess.run([
        "docker", "run", "--pull=never", "--rm", "--user", f"0:{os.getgid()}",
        "--entrypoint", "/usr/bin/python3",
        "--mount", f"type=bind,source={script},target=/collector.py,readonly",
        "--mount", f"type=bind,source={output},target=/source-evidence",
        image_id, "/collector.py", image_id, "/source-evidence", "--inside",
        *base_options,
        *(["--manifest-only"] if args.manifest_only else []),
        *(argument for snapshot in args.fallback_snapshot for argument in ("--fallback-snapshot", snapshot)),
    ], check=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
