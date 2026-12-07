#!/usr/bin/env python3
"""Fetch and verify the exact release assets for one target architecture."""

import csv
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import run
from sys import argv
from urllib.parse import urlsplit


def download(asset, destination):
    url = asset["url"]
    name = asset["name"]
    filename = Path(urlsplit(url).path).name
    if asset["kind"] != "wheel":
        filename = name
    output = destination / filename
    print(f"Downloading {name} {asset['version']} ({asset['architecture']})", flush=True)
    run(
        [
            "curl",
            "--disable",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--connect-timeout",
            "20",
            "--max-time",
            "180",
            "--retry",
            "2",
            "--retry-all-errors",
            "--output",
            str(output),
            url,
        ],
        check=True,
    )
    with output.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != asset["sha256"]:
        raise ValueError(f"{name}: expected {asset['sha256']}, downloaded {digest}")


def main(architecture, lockfile, output_directory):
    if architecture not in {"amd64", "arm64"}:
        raise ValueError(f"Unsupported architecture: {architecture}")
    destination = Path(output_directory)
    destination.mkdir()
    with Path(lockfile).open(newline="") as lock:
        assets = [
            row for row in csv.DictReader(lock, delimiter="\t")
            if row["architecture"] in {architecture, "all"}
        ]
    with ThreadPoolExecutor(max_workers=8) as workers:
        list(workers.map(lambda asset: download(asset, destination), assets))


if __name__ == "__main__":
    main(*argv[1:])
