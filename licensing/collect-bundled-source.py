#!/usr/bin/env python3
"""Package exact-version Python, runtime and locked tool sources for a tested image."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
import zipfile

HERE = Path(__file__).resolve().parent
NOTICE = re.compile(r"^(licen[cs]es?|copying|copyright|notices?|third[-_. ]?party|patents)(?:$|[-_. ])", re.I)


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(1024 * 1024), b""):
            h.update(part)
    return h.hexdigest()


def canonical(name):
    return re.sub("[-_.]+", "-", name).lower()


def tsv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t"))


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def fetch(source, output, cache):
    checksum = source["sha256"]
    if not re.fullmatch(r"[a-f0-9]{64}", checksum):
        raise ValueError(f"Invalid source digest for {source['name']}")
    path = output / source["path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    cached = cache / checksum
    if not cached.exists():
        # Private temporary file permits concurrent architecture runs to share a cache.
        with NamedTemporaryFile(dir=cache, delete=False) as tmp:
            temporary = Path(tmp.name)
            try:
                with urlopen(source["url"], timeout=90) as response:
                    shutil.copyfileobj(response, tmp)
                tmp.flush()
                if sha256(temporary) != checksum:
                    raise ValueError(f"Source digest mismatch for {source['url']}")
                os.replace(temporary, cached)
            finally:
                temporary.unlink(missing_ok=True)
    if sha256(cached) != checksum:
        raise ValueError(f"Cached source digest mismatch for {source['url']}")
    shutil.copyfile(cached, path)
    source["size"] = path.stat().st_size


def source_record(group, row):
    name, version, url = row["name"], row["version"], row["url"]
    for value in (name, version):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9+.~_-]*", value):
            raise ValueError(f"Unexpected source name/version {value!r}")
    if not url.startswith(("https://files.pythonhosted.org/", "https://codeload.github.com/", "https://www.python.org/", "https://static.crates.io/crates/",
                           "https://github.com/openssl/openssl/releases/download/", "https://www.bytereef.org/software/mpdecimal/releases/",
                           "https://invisible-mirror.net/archives/ncurses/")):
        raise ValueError(f"Unexpected source origin {url}")
    extension = next((s for s in (".tar.xz", ".tar.bz2", ".zip") if url.endswith(s)), ".tar.gz")
    return {"name": name, "version": version, "url": url, "sha256": row["sha256"],
            "path": f"sources/{group}/{name}-{version}{extension}"}


def source_notices(path):
    # Index notices in place so packages do not lose nested vendor copyright files.
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            names = [x.filename for x in archive.infolist() if not x.is_dir()]
    else:
        with tarfile.open(path) as archive:
            names = [member.name for member in archive if member.isfile()]
    return sorted(n for n in names if NOTICE.search(PurePosixPath(n).name)
                  or "licenses" in (p.lower() for p in PurePosixPath(n).parts))


def copy_build_inputs(repo, output):
    build = output / "build"
    build.mkdir()
    # Include reviewed, tracked build materials only. Ignored/private local files
    # must never enter a public source pack via a recursive copy of the checkout.
    tracked = subprocess.check_output(
        ["git", "-C", str(repo), "ls-files", "-z", "--", "Dockerfile", ".dockerignore", "LICENSE", "image"]
    ).decode().strip("\0").split("\0")
    for name in tracked:
        path = repo / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing regular tracked build input {name}")
        target = build / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    for name in ("artifacts.tsv", "aws-artifacts.tsv", "ansible-requirements.txt", "aws-requirements.txt", "aws-build-requirements.txt"):
        if sha256(build / "image" / name) != sha256(output / "image-locks" / name):
            raise ValueError(f"Checkout does not match image lock {name}")
    for embedded in sorted((output / "image-locks").rglob("*")):
        if not embedded.is_file():
            continue
        relative = embedded.relative_to(output / "image-locks")
        checkout = build / "image" / relative
        if checkout.is_file() and sha256(embedded) != sha256(checkout):
            raise ValueError(f"Checkout differs from installed material {relative}")
        if relative.name == "artifacts.tsv" and not checkout.is_file():
            raise ValueError(f"Missing tracked build input {relative}")
    if (build / "image/bicep/bicep").is_file() and sha256(build / "image/bicep/bicep") != sha256(output / "bicep-launcher"):
        raise ValueError("Final Bicep launcher differs from the reviewed implementation")
    return build


def compact_sbom(sbom, installed, output):
    spdx = json.loads(sbom.read_bytes())
    if not spdx.get("spdxVersion", "").startswith("SPDX-2."):
        raise ValueError("Expected an SPDX 2 document from the platform SBOM attestation")
    checksums = {
        (f["fileName"].lstrip("/"), c["checksumValue"])
        for f in spdx.get("files", []) for c in f.get("checksums", []) if c["algorithm"] == "SHA256"
    }
    for path, digest in installed["anchors"].items():
        if (path.lstrip("/"), digest) not in checksums:
            raise ValueError(f"Platform SBOM is missing the matching SHA-256 of {path}")
    if not installed["bicep_launcher"]["script"]:
        raise ValueError("Bicep executable is bundled at /usr/local/bin/bicep; expected the consumer download launcher")
    if any(p["name"].lower().startswith("azure.bicep.") or
           ("dotnet" in p.get("SPDXID", "").lower() and "/usr/local/bin/bicep" in p.get("sourceInfo", ""))
           for p in spdx["packages"]):
        raise ValueError("Bicep .NET assemblies remain in the platform SBOM")
    with (output / "components.tsv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, delimiter="\t", lineterminator="\n")
        writer.writerow(("name", "version", "purl", "sourceInfo", "licenseDeclared", "licenseConcluded"))
        for package in spdx["packages"]:
            refs = [r["referenceLocator"] for r in package.get("externalRefs", []) if r["referenceType"] == "purl"]
            writer.writerow((package["name"], package.get("versionInfo"), ",".join(refs), package.get("sourceInfo"),
                             package.get("licenseDeclared"), package.get("licenseConcluded")))


def resolve_sources(installed, build, output, issues):
    locked = {(r["name"], r["version"]): r for r in tsv(HERE / "bundled-sources.tsv")}
    sources = {}
    tools = {}
    for lock in sorted((build / "image").rglob("*artifacts.tsv")):
        if lock.relative_to(build).as_posix() == "image/bicep/artifacts.tsv":
            # Recipient download checksums. No executable from this lock ships in the image.
            continue
        for row in tsv(lock):
            if row["kind"] != "source" or row["architecture"] not in ("all", installed["architecture"]):
                continue
            record = source_record("tool", row)
            tools[row["name"]] = record
            sources[record["path"]] = record
    for package in installed["python_packages"] + installed["vendored_python"]:
        name, version = canonical(package["name"]), package["version"]
        if (name, version) == ("pip", "26.3+toolbox.1"):
            recipe = build / "image/azure/prepare-pip.py"
            if not recipe.is_file():
                raise ValueError("Downstream pip version requires its build recipe")
            package["modification_recipe"] = str(recipe.relative_to(output))
            # The recipe replaces pip's vendored pkg_resources with setuptools 81.0.0.
            extra = source_record("python", locked["setuptools", "81.0.0"])
            package["additional_source"] = extra["path"]
            sources[extra["path"]] = extra
            version = "26.3"
        if name == "awscli":
            record = tools["aws-source"]
            if record["version"] != version:
                raise ValueError("AWS CLI installed version differs from the source lock")
        else:
            row = locked.get((name, version))
            if not row:
                issues.append({"severity": "error", "component": f"{name}=={version}", "detail": "Missing matching Python source lock"})
                continue
            record = source_record("python", row)
        package["source"] = record["path"]
        sources.setdefault(record["path"], record)
    for runtime in installed["python_runtimes"]:
        record = source_record("runtime", locked["cpython", runtime["version"]])
        runtime["source"] = record["path"]
        if "observed_components" in runtime:
            observations = runtime["observed_components"]
            native_locks = {(row["name"], row["version"]): row for row in tsv(HERE / "runtime-native-sources.tsv")}
            runtime["native_sources"] = []
            for name, version in observations["versions"].items():
                matching = native_locks.get((name, version))
                if not matching:
                    issues.append({"severity": "error", "component": f"{name}={version}", "detail": "Runtime source lock missing"})
                    continue
                native_record = source_record("native", matching)
                sources[native_record["path"]] = native_record
                runtime["native_sources"].append(native_record["path"])
            if observations["readline_backend"] == "editline" and "readline" in observations["builtin_modules"]:
                issues.append({"severity": "review", "component": runtime["path"],
                               "detail": "Vendor Python statically includes editline and other native libraries. See observed_components, "
                                         "the interpreter hash, and the captured build configuration. Vendor build patches and a "
                                         "release-matched manifest of all compiled third-party notices have not been established."})
        sources[record["path"]] = record
    for row in tsv(HERE / "python-native-sources.tsv"):
        parents = [p for p in installed["python_packages"]
                   if (canonical(p["name"]), p["version"]) == (row["parent"], row["parent_version"])]
        if not parents:
            continue
        record = source_record("native", row)
        sources[record["path"]] = record
        for parent in parents:
            parent.setdefault("native_sources", []).append({"path": record["path"], "upstream_build_evidence": row["evidence"]})
    for bom_path, components in installed["native_sboms"].items():
        for component in components:
            purl = component.get("purl", "")
            name, version = component["name"], component["version"]
            digests = [h["content"] for h in component.get("hashes", []) if h["alg"] == "SHA-256"]
            if purl.startswith("pkg:cargo/") and "download_url=file://" in purl:
                # These workspace members are in the parent cryptography sdist.
                component["source"] = next(pkg["source"] for pkg in installed["python_packages"]
                                           if str(Path(pkg["metadata"]).parent) == str(Path(bom_path).parent.parent))
                continue
            if purl == f"pkg:cargo/{name}@{version}":
                url = f"https://static.crates.io/crates/{name}/{name}-{version}.crate"
            elif name == "openssl" and purl.startswith("pkg:generic/openssl@"):
                url = f"https://github.com/openssl/openssl/releases/download/openssl-{version}/openssl-{version}.tar.gz"
                if url not in [ref["url"] for ref in component.get("externalReferences", []) if ref["type"] == "distribution"]:
                    raise ValueError(f"Unexpected OpenSSL source reference in {bom_path}")
            else:
                issues.append({"severity": "error", "component": name, "detail": f"Unresolved component source {purl} in {bom_path}"})
                continue
            if len(digests) != 1:
                raise ValueError(f"Missing source digest for {purl} in {bom_path}")
            record = source_record("native", {"name": name, "version": version, "url": url, "sha256": digests[0]})
            if record["path"] in sources and record != sources[record["path"]]:
                raise ValueError(f"Conflicting source claims for {purl}")
            component["source"] = record["path"]
            sources[record["path"]] = record
    if "tofu" not in tools:  # Original images installed a prebuilt upstream OpenTofu archive.
        versions = {x["version"] for x in tsv(output / "image-locks/artifacts.tsv") if x["name"] == "tofu"}
        if len(versions) != 1:
            raise ValueError("Expected one OpenTofu version in the image lock")
        record = source_record("tool", locked["tofu", versions.pop()])
        sources[record["path"]] = record
    return sorted(sources.values(), key=lambda r: r["path"])


def collect(args, report):
    output = args.output.resolve()
    image_id, platform = subprocess.check_output(
        ["docker", "image", "inspect", "--format", "{{.Id}} {{.Os}}/{{.Architecture}}", args.image], text=True
    ).strip().split()
    report.update(image_id=image_id, architecture=platform.split("/")[1], sbom_sha256=sha256(args.sbom))
    subprocess.run(["docker", "run", "--platform", platform, "--rm", "--pull=never", "--read-only",
                    "--network=none", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                    "--user", f"{os.getuid()}:{os.getgid()}", "--entrypoint", "/usr/bin/python3",
                    "--mount", f"type=bind,source={HERE / 'inspect-bundles.py'},target=/inspect.py,readonly",
                    "--mount", f"type=bind,source={output},target=/evidence",
                    image_id, "/inspect.py", "/evidence"], check=True)
    installed = json.loads((output / "installed.json").read_text())
    if report["architecture"] != installed["architecture"]:
        raise ValueError("Installed dpkg architecture differs from image platform")
    compact_sbom(args.sbom, installed, output)
    build = copy_build_inputs(args.build_root, output)
    sources = resolve_sources(installed, build, output, report["issues"])
    write_json(output / "installed.json", installed)
    cache = args.cache.resolve() if args.cache else output / ".download-cache"
    cache.mkdir(parents=True, exist_ok=True)

    def acquire(source):
        try:
            fetch(source, output, cache)
            source["notices"] = source_notices(output / source["path"])
        except Exception as exc:
            return {"severity": "error", "component": source["path"], "detail": str(exc)}

    try:
        with ThreadPoolExecutor(max_workers=6) as executor:
            report["issues"].extend(issue for issue in executor.map(acquire, sources) if issue)
    finally:
        if not args.cache:
            shutil.rmtree(cache)
    report["sources"] = sources
    by_path = {s["path"]: s for s in sources}
    installed_notices = installed["installed_notices"]
    supplements = {(r["name"], r["version"]): r for r in tsv(HERE / "supplemental-notices.tsv")}
    for package in installed["python_packages"]:
        if "source" not in package:
            continue
        metadata_dir = str(Path(package["metadata"]).parent)
        artifact = by_path[package["source"]]
        wheel_notices = [p for p in installed_notices if p.startswith(metadata_dir + "/")]
        for declared in package["license_files"]:
            if not any(p.endswith("/" + declared) for p in wheel_notices + artifact.get("notices", [])):
                report["issues"].append({"severity": "error", "component": metadata_dir,
                                         "detail": f"Declared license file {declared} missing from wheel and indexed source notices"})
        if not wheel_notices and not artifact.get("notices"):
            supplement = supplements.get((canonical(package["name"]), package["version"]))
            if not supplement:
                report["issues"].append({"severity": "error", "component": metadata_dir,
                                         "detail": "No license file indexed in wheel or source and no verified supplemental notice"})
                continue
            source = HERE / supplement["file"]
            if sha256(source) != supplement["sha256"]:
                raise ValueError(f"Supplemental notice checksum mismatch for {metadata_dir}")
            target = output / supplement["file"]
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(source, target)
            package["supplemental_notice"] = supplement
    write_json(output / "installed.json", installed)
    report["downloads_verified"] = not any(i["severity"] == "error" for i in report["issues"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("output", type=Path, help="New output directory")
    parser.add_argument("--sbom", type=Path, required=True)
    parser.add_argument("--build-root", type=Path, default=HERE.parent)
    parser.add_argument("--cache", type=Path, help="Optional shared source cache, outside the release pack")
    args = parser.parse_args()
    if args.cache and (args.cache.resolve() == args.output.resolve() or args.output.resolve() in args.cache.resolve().parents):
        parser.error("--cache must be outside the output directory")
    args.output.mkdir(parents=True)
    report = {"downloads_verified": False, "issues": []}
    try:
        collect(args, report)
    except Exception as error:
        report["issues"].append({"severity": "error", "component": "collector", "detail": str(error)})
    write_json(args.output / "manifest.json", report)
    print(f"{len(report.get('sources', []))} bundled source archives, {len(report['issues'])} issues. See {args.output}/manifest.json")
    if not report["downloads_verified"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
