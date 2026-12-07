#!/usr/bin/env python3
"""Run inside the final image, offline. Retain installed source text as supplied."""
import csv
from email import message_from_bytes
from functools import lru_cache
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

ROOTS = tuple(map(Path, ("/opt/ansible", "/opt/aws-cli", "/opt/az", "/usr/lib/google-cloud-sdk")))
NOTICE = re.compile(r"^(licen[cs]es?|notices?|copying|copyright|authors|patents|third[-_ .]?party)(?:$|[-_. ])", re.I)
SOURCE_SUFFIXES = {".py", ".pyi", ".c", ".h", ".cpp", ".hpp", ".pyx", ".pxd", ".rs", ".sh", ".toml", ".cfg"}
GOOGLE = ROOTS[-1]
SDK_TREES = (GOOGLE / "lib/third_party", GOOGLE / "platform/gsutil", GOOGLE / "platform/bq")


def capture(*args):
    return subprocess.check_output(args, text=True).strip()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def regular_files():
    for root in ROOTS:
        if not root.is_dir():
            raise ValueError(f"Missing installed bundle {root}")
        for directory, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for name in sorted(files):
                path = Path(directory) / name
                if not path.is_symlink() and path.is_file():
                    yield path


def python_package(path):
    metadata = message_from_bytes(path.read_bytes())
    files = []
    record = path.parent / "RECORD"
    if record.is_file():
        with record.open(newline="", encoding="utf-8") as stream:
            files = [name for name, _, _ in csv.reader(stream)]
    return {
        "name": metadata["Name"], "version": metadata["Version"], "metadata": str(path),
        "license_expression": metadata.get("License-Expression"),
        "license_classifiers": [c for c in metadata.get_all("Classifier", []) if c.startswith("License ::")],
        "license_files": metadata.get_all("License-File", []),
    }, files


@lru_cache(maxsize=None)
def dpkg_owner(path):
    result = subprocess.run(["dpkg-query", "-S", os.path.realpath(path)], capture_output=True, text=True)
    return result.stdout.partition(": ")[0].strip() or None


def linked_libraries(loader, path):
    # Invoke the system loader in trace mode. Upstream binaries never receive control.
    result = subprocess.run([str(loader), "--list", str(path)], capture_output=True, text=True)
    libraries = []
    if result.returncode:
        return libraries, (result.stderr or result.stdout).strip()
    for line in result.stdout.splitlines():
        line = re.sub(r"\s+\(0x[0-9a-f]+\)\s*$", "", line.strip())
        if not line or line.startswith(("linux-vdso", "(0x")) or line == "statically linked":
            continue
        library, sep, location = line.partition(" => ")
        resolved = location if sep else library
        libraries.append({"soname": library, "path": resolved, "dpkg": dpkg_owner(resolved) if resolved.startswith("/") else None})
    return libraries, None


def inspect(output):
    files = list(regular_files())
    packages = []
    native_owners = {}
    for path in files:
        if path.name == "METADATA" and path.parent.name.endswith(".dist-info"):
            package, installed = python_package(path)
            packages.append(package)
            for name in installed:
                if ".so" in name or name.endswith(".a"):
                    native_owners[(path.parent.parent / name).resolve()] = package["metadata"]
    runtimes = []
    for root in (ROOTS[2], GOOGLE / "platform/bundledpythonunix"):
        interpreter = root / "bin/python3"
        version = capture(interpreter, "-I", "-S", "-c", "import sys; print(sys.version.split()[0])")
        runtime = {"path": str(interpreter.resolve()), "version": version}
        if root == GOOGLE / "platform/bundledpythonunix":
            probe = """
import _decimal, compression.zstd, curses, json, pyexpat, readline, sqlite3, ssl, sys, sysconfig, zlib
ncurses = curses.ncurses_version
print(json.dumps({
    "versions": {"openssl": ssl.OPENSSL_VERSION.split()[1], "sqlite": sqlite3.sqlite_version,
                 "expat": pyexpat.EXPAT_VERSION.removeprefix("expat_"), "zlib": zlib.ZLIB_RUNTIME_VERSION,
                 "zstd": compression.zstd.zstd_version, "mpdecimal": _decimal.__libmpdec_version__,
                 "ncurses": ".".join(map(str, ncurses))},
    "readline_backend": readline.backend, "readline_compat_version": readline._READLINE_RUNTIME_VERSION,
    "builtin_modules": sys.builtin_module_names, "configure_args": sysconfig.get_config_var("CONFIG_ARGS")
}))
"""
            runtime["observed_components"] = json.loads(capture(interpreter, "-I", "-S", "-B", "-c", probe))
        runtimes.append(runtime)
    loaders = [p for root in (Path("/lib"), Path("/lib64")) for p in root.glob("ld-linux*.so.*")]
    if not loaders:
        raise ValueError("Unable to locate the system ELF loader")
    loaders = sorted(loaders)
    native = []
    vendor_dirs = {}
    notice_paths = []
    component_boms = {}
    for path in files:
        if path.suffix == ".json" and path.parent.name == "sboms" and path.parent.parent.name.endswith(".dist-info"):
            bom = json.loads(path.read_bytes())
            if bom.get("bomFormat") == "CycloneDX":
                component_boms[str(path)] = bom.get("components", [])
    google_chardet = []
    for path in (GOOGLE / "lib/third_party/chardet/version.py", GOOGLE / "platform/gsutil/third_party/chardet/chardet/version.py"):
        version = re.search(r"""^__version__ = ["']([^"']+)["']""", path.read_text(), re.M)
        if not version:
            raise ValueError(f"Missing chardet version in {path}")
        google_chardet.append({"name": "chardet", "version": version[1], "path": str(path.parent), "version_file": str(path)})
    shipped_path = output / "installed-sources.tar.gz"
    with gzip.GzipFile(filename=str(shipped_path), mode="wb", compresslevel=3, mtime=0) as compressed, \
            tarfile.open(fileobj=compressed, mode="w|") as archive:
        for path in files:
            name = path.name
            is_notice = NOTICE.search(name) or any(p.lower() == "licenses" for p in path.parts)
            is_metadata = any(p.endswith(".dist-info") for p in path.parts)
            if is_notice:
                notice_paths.append(str(path))
            looks_native = ".so" in name or name.endswith(".a") or (path.stat().st_mode & 0o111)
            is_binary = False
            if looks_native:
                with path.open("rb") as stream:
                    magic = stream.read(8)
                is_elf = magic.startswith(b"\x7fELF")
                is_binary = is_elf or magic in (b"!<arch>\n",) or magic[:4] in (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
                if is_binary:
                    libs, error = linked_libraries(loaders[0], path) if is_elf else ([], None)
                    native.append({"path": str(path), "sha256": digest(path), "format": "ELF" if is_elf else "archive or foreign native",
                                   "wheel_metadata": native_owners.get(path), "linked_libraries": libs, "loader_message": error})
            # Keep complete vendored third-party trees (including build files and data);
            # discard generated bytecode and native binaries provided in the image.
            if is_binary or path.suffix in (".pyc", ".pyo"):
                continue
            if (is_metadata or is_notice or path.suffix in SOURCE_SUFFIXES
                    or name in ("Makefile", "Setup", "Setup.local", "VERSION", "CHECKSUM")
                    or any(path.is_relative_to(root) for root in SDK_TREES)):
                info = archive.gettarinfo(str(path), arcname=str(path.relative_to("/")))
                info.uid = info.gid = info.mtime = 0
                info.uname = info.gname = ""
                with path.open("rb") as content:
                    archive.addfile(info, content)
    for root in (GOOGLE / "lib/third_party", GOOGLE / "platform/gsutil/third_party", GOOGLE / "platform/bq"):
        vendor_dirs[str(root)] = sorted(p.name for p in root.iterdir() if p.is_dir() and p.name != "__pycache__")
    # Match each image's locks rather than assuming the checkout was its input.
    locks = output / "image-locks"
    shutil.copytree("/usr/local/share/multicloud-toolbox", locks)
    shutil.copytree("/usr/local/share/licenses/multicloud-toolbox", output / "tool-notices")
    bicep = Path("/usr/local/bin/bicep")
    with bicep.open("rb") as f:
        launcher = f.read(2) == b"#!"
    if launcher:
        shutil.copyfile(bicep, output / "bicep-launcher")
    result = {"anchors": {"/usr/local/bin/gh": digest(Path("/usr/local/bin/gh"))},
              "bicep_launcher": {"path": str(bicep), "sha256": digest(bicep), "script": launcher},
              "architecture": capture("dpkg", "--print-architecture"), "python_packages": packages,
              "python_runtimes": runtimes, "vendored_python": google_chardet, "native_sboms": component_boms, "native_files": native, "vendor_directories": vendor_dirs,
              "installed_notices": notice_paths, "installed_sources_sha256": digest(shipped_path)}
    (output / "installed.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    inspect(Path(sys.argv[1]))
