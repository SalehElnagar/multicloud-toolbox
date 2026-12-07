#!/usr/bin/env python3
"""Re-vendor pkg_resources and refresh the bundled ensurepip wheel."""

import base64
import csv
import ensurepip
import hashlib
import io
import json
import re
import shutil
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

PIP_VERSION = "26.3"
LOCAL_PIP_VERSION = f"{PIP_VERSION}+toolbox.1"
PIP_WHEEL = f"pip-{LOCAL_PIP_VERSION}-py3-none-any.whl"
ORIGINAL_SETUPTOOLS_VERSION = "70.3.0"
SETUPTOOLS_VERSION = "81.0.0"


def replace_once(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"Expected exactly one {before!r}")
    return source.replace(before, after)


def vendored_pkg_resources(setuptools_wheel):
    source = setuptools_wheel.read("pkg_resources/__init__.py").decode()
    source = re.sub(r"(?<![\w.])packaging\.", "pip._vendor.packaging.", source)
    source = replace_once(
        source,
        "from jaraco.text import drop_comment, join_continuation, yield_lines",
        "from pip._internal.utils._jaraco_text import drop_comment, join_continuation, yield_lines",
    )
    source = replace_once(
        source,
        "from platformdirs import user_cache_dir as _user_cache_dir",
        "from pip._vendor.platformdirs import user_cache_dir as _user_cache_dir",
    )
    # Match pip's upstream vendoring policy for this private copy.
    source, warnings_removed = re.subn(
        r'\nwarnings\.warn\(\n    "pkg_resources is deprecated as an API\. "\n.*?\n\)\n',
        "\n",
        source,
        flags=re.DOTALL,
    )
    if warnings_removed != 1:
        raise ValueError("Expected the setuptools pkg_resources import warning")
    return source.encode()


def updated_vendor_bom(source):
    bom = json.loads(source)
    original_ref = f"pkg:pypi/setuptools@{ORIGINAL_SETUPTOOLS_VERSION}"
    updated_ref = f"pkg:pypi/setuptools@{SETUPTOOLS_VERSION}"
    setuptools, = (entry for entry in bom["components"] if entry["bom-ref"] == original_ref)
    setuptools.update({
        "bom-ref": updated_ref,
        "description": "Source of the vendored pkg_resources module.",
        "purl": updated_ref,
        "version": SETUPTOOLS_VERSION,
    })
    for dependency in bom["dependencies"]:
        if dependency["ref"] == original_ref:
            dependency["ref"] = updated_ref
        if "dependsOn" in dependency:
            dependency["dependsOn"] = [
                updated_ref if name == original_ref else name for name in dependency["dependsOn"]
            ]
    return (json.dumps(bom, indent=2, sort_keys=True) + "\n").encode()


def build_pip_wheel(downloads, destination):
    original_info = f"pip-{PIP_VERSION}.dist-info/"
    local_info = f"pip-{LOCAL_PIP_VERSION}.dist-info/"
    vendor = "pip/_vendor/"
    resource_license = vendor + "pkg_resources/LICENSE"
    record = io.StringIO(newline="")
    rows = csv.writer(record, lineterminator="\n")

    with (
        ZipFile(downloads / f"pip-{PIP_VERSION}-py3-none-any.whl") as original,
        ZipFile(downloads / f"setuptools-{SETUPTOOLS_VERSION}-py3-none-any.whl") as setuptools,
        ZipFile(destination, "w", compression=ZIP_DEFLATED) as wheel,
    ):
        license_bytes = setuptools.read(f"setuptools-{SETUPTOOLS_VERSION}.dist-info/licenses/LICENSE")
        replacements = {
            "pip/__init__.py": replace_once(
                original.read("pip/__init__.py"),
                f'__version__ = "{PIP_VERSION}"'.encode(),
                f'__version__ = "{LOCAL_PIP_VERSION}"'.encode(),
            ),
            original_info + "METADATA": replace_once(
                original.read(original_info + "METADATA"),
                f"\nVersion: {PIP_VERSION}\n".encode(),
                f"\nVersion: {LOCAL_PIP_VERSION}\n".encode(),
            ),
            vendor + "vendor.txt": replace_once(
                original.read(vendor + "vendor.txt"),
                f"\nsetuptools=={ORIGINAL_SETUPTOOLS_VERSION}\n".encode(),
                f"\nsetuptools=={SETUPTOOLS_VERSION}\n".encode(),
            ),
            vendor + "bom.cdx.json": updated_vendor_bom(original.read(vendor + "bom.cdx.json")),
            vendor + "pkg_resources/__init__.py": vendored_pkg_resources(setuptools),
            resource_license: license_bytes,
            original_info + "licenses/src/" + resource_license: license_bytes,
        }
        if replacements.keys() - set(original.namelist()):
            raise ValueError("The pinned upstream pip wheel layout changed")

        for member in original.infolist():
            if member.is_dir() or member.filename == original_info + "RECORD":
                continue
            content = replacements.get(member.filename)
            if content is None:
                content = original.read(member)
            name = member.filename
            if name.startswith(original_info):
                name = local_info + name.removeprefix(original_info)
            entry = ZipInfo(name)
            entry.create_system = 3  # Unix permissions
            entry.external_attr = member.external_attr
            wheel.writestr(entry, content, compress_type=ZIP_DEFLATED)
            digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
            rows.writerow((name, f"sha256={digest}", len(content)))

        record_name = local_info + "RECORD"
        rows.writerow((record_name, "", ""))
        wheel.writestr(ZipInfo(record_name), record.getvalue(), compress_type=ZIP_DEFLATED)


def refresh_ensurepip(wheel, expected_version):
    init = Path(ensurepip.__file__)
    old_wheel = init.parent / "_bundled" / f"pip-{expected_version}-py3-none-any.whl"
    if wheel.name != PIP_WHEEL:
        raise ValueError(f"Expected the rebuilt pip wheel {PIP_WHEEL}")
    if ensurepip.version() != expected_version or not old_wheel.is_file():
        raise ValueError(f"Expected the ensurepip bootstrap wheel {old_wheel}")
    source = replace_once(
        init.read_text(),
        f'_PIP_VERSION = "{expected_version}"',
        f'_PIP_VERSION = "{LOCAL_PIP_VERSION}"',
    )
    shutil.copyfile(wheel, old_wheel.with_name(wheel.name))
    init.write_text(source)
    old_wheel.unlink()
    for cache in (init.parent / "__pycache__").glob("__init__.*.pyc"):
        cache.unlink()


if __name__ == "__main__":
    operation, source, target = sys.argv[1:]
    if operation == "build":
        wheel_path = Path(target) / PIP_WHEEL
        build_pip_wheel(Path(source), wheel_path)
        print(wheel_path)
    elif operation == "refresh-ensurepip":
        refresh_ensurepip(Path(source), target)
    else:
        raise ValueError(f"Unknown operation: {operation}")
