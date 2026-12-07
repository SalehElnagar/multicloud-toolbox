#!/usr/bin/env python3
"""Collect Go source and notices for a local toolbox platform image."""

import argparse
import base64
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.parse
import urllib.request
import zipfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath


IMAGE_BIN_DIRS = ("/usr/local/bin", "/usr/lib/google-cloud-sdk/bin")
IMAGE_METADATA = "/usr/local/share/multicloud-toolbox"
GO_DOWNLOADS = "https://go.dev/dl/?mode=json&include=all"
GO_PROXY = "https://proxy.golang.org"
GO_SUMDB = "sum.golang.org"
APACHE_LICENSE = "https://www.apache.org/licenses/LICENSE-2.0.txt"
APACHE_SHA256 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
HASHICORP_KEY = "https://www.hashicorp.com/.well-known/pgp-key.txt"
HASHICORP_FINGERPRINT = "C874011F0AB405110D02105534365D9472D7468F"
CRC32C_EVIDENCE = {
    "crc32c-license": "/usr/lib/google-cloud-sdk/platform/gcloud-crc32c_licenses/LICENSES.txt",
    "crc32c-snapshot": "/usr/lib/google-cloud-sdk/.install/gcloud-crc32c.snapshot.json",
    "gcloud-copyright": "/usr/share/doc/google-cloud-cli/copyright",
}
MAIN_REPOSITORIES = {
    "cosign": "sigstore/cosign",
    "gh": "cli/cli",
    "gitleaks": "gitleaks/gitleaks",
    "gke-gcloud-auth-plugin": "kubernetes/cloud-provider-gcp",
    "helm": "helm/helm",
    "kubectl": "kubernetes/kubernetes",
    "kubelogin": "Azure/kubelogin",
    "terraform": "hashicorp/terraform",
    "tofu": "opentofu/opentofu",
    "trivy": "aquasecurity/trivy",
    "yq": "mikefarah/yq",
}
MODULE_PATH = re.compile(r"[A-Za-z0-9_.~-]+\.[A-Za-z0-9_.~-]+(?:/[A-Za-z0-9_.~-]+)*")
MODULE_VERSION = re.compile(r"v\d+\.\d+\.\d+(?:-[A-Za-z0-9.\-]+)?(?:\+incompatible)?")
SHA256 = re.compile(r"[0-9a-f]{64}")
GIT_REVISION = re.compile(r"[0-9a-f]{40}")
GO_VERSION = re.compile(r"go\d+\.\d+(?:\.\d+|(?:rc|beta)\d+)?")
COPYLEFT = {"MPL", "GPL", "LGPL", "AGPL", "EPL", "CDDL", "EUPL"}
LICENSE_REFERENCE_CORPORA = {
    ("github.com/google/licenseclassifier/v2", "v2.0.0"): PurePosixPath("assets"),
}
NOTICE = re.compile(
    r"^(?:(?:third[-_ .]*party[-_ .]*)?(?:licen[cs]es?|notices?|copyrights?)"
    r"|copying(?:[23])?|patents?|authors|contributors|third[-_ .]*party)"
    r"(?:$|[-_. ].*)", re.IGNORECASE,
)
PRIMARY_NOTICE = re.compile(r"^(?:licen[cs]es?|copying[23]?)(?:$|[-_. ].*)", re.IGNORECASE)
SPDX = re.compile(rb"SPDX-License-Identifier:\s*([^\r\n*]+)")
APACHE_README = re.compile(
    rb"(?m)^#{1,4}[ \t]+License[ \t]*\r?\n\s*"
    rb"\[Apache-2\.0\]\(https?://www\.apache\.org/licenses/LICENSE-2\.0(?:\.txt)?\)",
    re.IGNORECASE,
)
SOURCE_SUFFIXES = {".go", ".c", ".h", ".cc", ".cpp", ".rs", ".s", ".asm"}
TEST_PATHS = {".github", "test", "tests", "testdata", "fixtures", "examples", "samples"}
NOTICE_LIMIT = 8 * 1024 * 1024
ARCHIVE_LIMIT = 550 * 1024 * 1024


def digest(stream):
    result = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        result.update(block)
    return result.hexdigest()


def file_digest(path):
    with path.open("rb") as stream:
        return digest(stream)


def record_issue(report, component, code, detail, *, severity="error", **evidence):
    report["issues"].append({
        "component": component, "code": code, "detail": detail, "severity": severity, **evidence,
    })


def safe_relative(name):
    relative = PurePosixPath(name)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts or "\\" in name:
        raise ValueError(f"Unsafe archive path {name!r}")
    return relative


def notice_path(path):
    return (
        not TEST_PATHS.intersection(part.lower() for part in path.parts[:-1])
        and path.suffix.lower() not in SOURCE_SUFFIXES | {".py", ".js", ".sh", ".png", ".svg"}
        and NOTICE.match(path.name)
    )


def license_families(content):
    decoded = content.decode("utf-8", "replace").lower()
    text = " ".join(decoded.split())
    headings = {
        "MPL": r"mozilla public license",
        "AGPL": r"gnu affero general public license",
        "LGPL": r"gnu (?:lesser|library) general public license",
        "GPL": r"gnu general public license",
        "EPL": r"eclipse public license",
        "CDDL": r"common development and distribution license",
        "EUPL": r"european union public licence",
        "BSL": r"business source license",
    }
    identifiers = {
        "MPL": r"mpl-2\.0",
        "AGPL": r"agpl-[123]\.\d",
        "LGPL": r"lgpl-[123]\.\d",
        "GPL": r"gpl-[123]\.\d",
        "EPL": r"epl-[12]\.0",
        "CDDL": r"cddl-1\.\d",
        "EUPL": r"eupl-1\.\d",
        "BSL": r"busl-1\.1",
        "MIT-like": r"mit",
        "BSD-like": r"bsd-[234]-clause",
        "ISC": r"isc",
    }
    signals = {
        "Apache": ("apache license", "apache-2.0"),
        "MIT-like": ("permission is hereby granted, free of charge", "mit license", "the mit license"),
        "BSD-like": ("redistribution and use in source and binary forms", "bsd-"),
        "ISC": ("permission to use, copy, modify, and/or distribute this software",),
        "CC": ("creative commons", "cc0-", "cc-by-"),
        "Unlicense": ("this is free and unencumbered software released into the public domain", "the unlicense"),
        "zlib": ("the origin of this software must not be misrepresented",),
        "Boost": ("boost software license", "bsl-1.0"),
        "Unicode": ("unicode license", "unicode-dfs", "unicode-3.0"),
        "PSF": ("python software foundation license version 2",),
        "Public-domain declaration": ("sqlite is public domain", "have been put into the public domain."),
    }
    families = {name for name, phrases in signals.items() if any(phrase in text for phrase in phrases)}
    families.update(name for name, pattern in headings.items()
                    if re.search(rf"^\s*{pattern}(?:\s*[,\d]|\s+version|\s*$)", decoded, re.MULTILINE))
    # Match SPDX expressions from source headers or short standalone texts. Full legal texts can
    # refer to other licenses by name without licensing the software under those terms.
    if len(text) < 100 and re.fullmatch(r"[a-z0-9 .+()\-]+", text):
        families.update(name for name, pattern in identifiers.items()
                        if re.search(rf"(?<![\w-]){pattern}(?![\w.])", text))
    return sorted(families)


def parse_build_info(text):
    lines = text.splitlines()
    if not lines or ": " not in lines[0]:
        raise ValueError("Go build info has no toolchain version")
    version = lines[0].split(": ", 1)[1]
    result = {"go_version": version, "command": None, "modules": [], "settings": {}}
    current = None
    for line in lines[1:]:
        fields = line.strip("\t").split("\t")
        kind = fields[0]
        if kind == "path":
            result["command"] = fields[1]
        elif kind in ("mod", "dep", "=>"):
            fields += [""] * (4 - len(fields))
            module = {"path": fields[1], "version": fields[2], "sum": fields[3] or None}
            if kind == "=>":
                if current is None or "replacement" in current:
                    raise ValueError("Go build info has an orphan or duplicate replacement")
                current["replacement"] = module
            else:
                current = {"kind": "main" if kind == "mod" else "dependency", **module}
                result["modules"].append(current)
        elif kind == "build" and len(fields) > 1:
            key, _, value = fields[1].partition("=")
            result["settings"][key] = value
    return result


def run(args, **kwargs):
    return subprocess.run(args, text=True, capture_output=True, check=True, **kwargs).stdout


def docker_copy(container, path, target, required=False):
    result = subprocess.run(["docker", "cp", f"{container}:{path}", str(target)],
                            text=True, capture_output=True)
    if result.returncode and (required or "Could not find the file" not in result.stderr):
        raise RuntimeError(f"Could not copy {path} from the inspected image: {result.stderr.strip()}")
    return result.returncode == 0


def read_image(image, directory, go, report):
    inspect = json.loads(run(["docker", "image", "inspect", image]))[0]
    report["image_id"] = inspect["Id"]
    report["platform"] = f'{inspect["Os"]}/{inspect["Architecture"]}'
    report["repository_digests"] = sorted(inspect.get("RepoDigests") or [])
    container = run(["docker", "create", "--platform", report["platform"], "--pull", "never",
                     inspect["Id"]]).strip()
    metadata = directory / "metadata"
    try:
        docker_copy(container, IMAGE_METADATA, metadata)
        metadata.mkdir(exist_ok=True)
        for index, image_path in enumerate(IMAGE_BIN_DIRS):
            binaries = directory / f"bin-{index}"
            if not docker_copy(container, image_path, binaries, required=index == 0):
                continue
            for binary in sorted(binaries.iterdir()):
                if binary.is_symlink() or not binary.is_file():
                    continue
                with binary.open("rb") as stream:
                    if stream.read(4) != b"\x7fELF":
                        continue
                probe = subprocess.run([go, "version", "-m", str(binary)], check=False,
                                       text=True, capture_output=True, env=go_env(directory))
                image_binary = f"{image_path}/{binary.name}"
                if probe.returncode:
                    if binary.name in MAIN_REPOSITORIES:
                        record_issue(report, image_binary, "missing-go-build-info", probe.stderr.strip()
                                     .replace(str(binary), image_binary))
                    continue
                info = parse_build_info(probe.stdout)
                report["binaries"].append({
                    "name": binary.name, "image_path": image_binary, "sha256": file_digest(binary), **info,
                })
        if any(binary["name"] == "gcloud-crc32c" for binary in report["binaries"]):
            for name, path in CRC32C_EVIDENCE.items():
                docker_copy(container, path, metadata / name)
            docker_copy(container, "/usr/local/share/licenses/multicloud-toolbox/project/LICENSE",
                        metadata / "project-license")
    finally:
        run(["docker", "rm", container])
    lockfile = metadata / "artifacts.tsv"
    if lockfile.is_file():
        with lockfile.open() as stream:
            rows = list(csv.DictReader(stream, delimiter="\t"))
        artifact_locks = {
            row["name"]: row for row in rows
            if row["architecture"] in (inspect["Architecture"], "all")
            and row["kind"] not in ("wheel", "license")
        }
        for name in sorted(set(artifact_locks) & MAIN_REPOSITORIES.keys() - {"gke-gcloud-auth-plugin"}):
            if not any(binary["name"] == name for binary in report["binaries"]):
                record_issue(report, name, "locked-go-binary-missing",
                             "The image artifact lock identifies this tool but no Go build info was collected.")
        google_lock = metadata / "google/artifacts.tsv"
        if google_lock.is_file():
            with google_lock.open() as stream:
                replacements = [row for row in csv.DictReader(stream, delimiter="\t")
                                if row["name"] == "gke-plugin-source" and row["kind"] == "source"
                                and row["architecture"] in (inspect["Architecture"], "all")]
            if len(replacements) == 1:
                artifact_locks["gke-gcloud-auth-plugin"] = replacements[0]
            else:
                record_issue(report, "gke-gcloud-auth-plugin", "vendor-source-lock-missing",
                             "The image Google artifact lock does not identify exactly one plugin source.")
        return artifact_locks
    record_issue(report, "image", "artifact-lock-missing", f"{IMAGE_METADATA}/artifacts.tsv is unavailable.")
    return {}


def go_env(cache):
    return {
        **os.environ, "GOENV": "off", "GOPATH": str(cache / "gopath"),
        "GOMODCACHE": str(cache / "mod"), "GOPROXY": GO_PROXY, "GOSUMDB": GO_SUMDB,
        "GOPRIVATE": "", "GONOPROXY": "", "GONOSUMDB": "", "GOINSECURE": "",
        "GOVCS": "*:off", "GOAUTH": "off", "GOWORK": "off", "GO111MODULE": "on",
        "GOTOOLCHAIN": "local", "GOTELEMETRY": "off", "GOFLAGS": "-modcacherw", "GOMAXPROCS": "8",
    }


def module_downloads(go, cache, working_directory, coordinates):
    decoder = json.JSONDecoder()
    names = sorted({f"{path}@{version}" for path, version in coordinates})
    for offset in range(0, len(names), 100):
        try:
            result = subprocess.run([go, "mod", "download", "-json", *names[offset:offset + 100]],
                                    text=True, capture_output=True, cwd=working_directory,
                                    env=go_env(cache), timeout=600)
        except subprocess.TimeoutExpired:
            for name in names[offset:offset + 100]:
                yield (*name.rsplit("@", 1), {"Error": "Go module download batch timed out."})
            continue
        payload = result.stdout.lstrip()
        while payload:
            entry, length = decoder.raw_decode(payload)
            yield entry["Path"], entry.get("Version"), entry
            payload = payload[length:].lstrip()


def archive_download(url, cache, expected=None, upstream_size=None, suffix=".tar.gz"):
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.netloc not in {
        "codeload.github.com", "go.dev", "proxy.golang.org", "www.apache.org",
        "www.hashicorp.com", "releases.hashicorp.com",
    }:
        raise ValueError(f"Unsupported upstream archive source {url}")
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / (hashlib.sha256(url.encode()).hexdigest() + suffix)
    if target.is_file() and (upstream_size is None or target.stat().st_size == upstream_size):
        if expected is None or file_digest(target) == expected:
            return target
    with tempfile.NamedTemporaryFile(dir=cache, delete=False) as temporary:
        partial = Path(temporary.name)
        try:
            with urllib.request.urlopen(url, timeout=45) as response:
                size = 0
                for block in iter(lambda: response.read(1024 * 1024), b""):
                    size += len(block)
                    if size > ARCHIVE_LIMIT:
                        raise ValueError(f"Archive exceeds the {ARCHIVE_LIMIT}-byte collection limit")
                    temporary.write(block)
            temporary.close()
            if (upstream_size is not None and size != upstream_size) or (
                expected is not None and file_digest(partial) != expected
            ):
                raise ValueError(f"Upstream size or SHA-256 does not match {url}")
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
    return target


def read_git_source(binary, lock, cache, bundle):
    name = binary["name"]
    prefix = None
    expected = None
    settings = binary["settings"]
    revision = settings.get("vcs.revision")
    if lock and lock["kind"] == "source":
        url = lock["url"]
        expected = lock["sha256"]
        if not SHA256.fullmatch(expected):
            raise ValueError("Invalid source SHA-256 in image artifact lock")
        version = lock["version"]
        if not re.fullmatch(r"[A-Za-z0-9_.+-]+", version):
            raise ValueError("Invalid source version in image artifact lock")
        candidate = bundle / "bundled" / "sources" / "tool" / f'{lock["name"]}-{version}.tar.gz'
        if candidate.is_file():
            if file_digest(candidate) != expected:
                raise ValueError(f"Bundled source SHA-256 mismatch: {candidate.name}")
            return candidate, {"url": url, "sha256": expected, "binding": "image-artifact-lock",
                               "release_version": version}
        binding = "image-artifact-lock"
    elif name in MAIN_REPOSITORIES and revision and GIT_REVISION.fullmatch(revision):
        if settings.get("vcs.modified") != "false":
            raise ValueError("Build metadata does not establish a clean upstream commit")
        prefix = revision
        url = f"https://codeload.github.com/{MAIN_REPOSITORIES[name]}/tar.gz/{prefix}"
        binding = "binary-vcs-revision"
    else:
        return None, {}
    archive = archive_download(url, cache / "archive", expected)
    return archive, {"url": url, "sha256": expected or file_digest(archive), "binding": binding,
                     **({"revision": revision} if prefix else {"release_version": version})}


def tar_notices(archive, scopes=(), *, standard_library=False):
    collected = defaultdict(dict)
    manifests = defaultdict(dict)
    with tarfile.open(archive) as tar:
        root = None
        for member in tar:
            path = safe_relative(member.name)
            if root is None:
                root = path.parts[0]
            if not member.isfile() or len(path.parts) < 2:
                continue
            if path.parts[0] != root:
                raise ValueError("Upstream tar has more than one root")
            relative = PurePosixPath(*path.parts[1:])
            scope = next((scope for scope in scopes if relative.is_relative_to(scope)), None)
            if scope:
                relative = relative.relative_to(scope)
            elif (not standard_library and relative.parts[0] in {"vendor", "staging"}
                  and str(relative) != "vendor/modules.txt"):
                continue
            if relative.name in {"go.mod", "go.sum", "modules.txt"}:
                if str(relative) in {"go.mod", "go.sum", "vendor/modules.txt"}:
                    manifests[scope][str(relative)] = tar.extractfile(member).read(NOTICE_LIMIT)
            if notice_path(relative):
                if member.size > NOTICE_LIMIT:
                    raise ValueError(f"Notice too large to collect: {relative}")
                collected[scope][relative] = tar.extractfile(member).read()
    return collected, manifests


def zip_notices(zip_path, module, version):
    notices = {}
    headers = set()
    aggregate = hashlib.sha256()
    prefix = f"{module}@{version}/"
    upstream_readme = None
    with zipfile.ZipFile(zip_path) as source:
        names = sorted(source.namelist())
        if len(names) != len(set(names)):
            raise ValueError("Module zip contains duplicate paths")
        for name in names:
            if not name.startswith(prefix) or "\n" in name:
                raise ValueError(f"Unexpected module zip member {name!r}")
            relative = safe_relative(name[len(prefix):]) if name != prefix else None
            is_notice = relative and notice_path(relative)
            is_source = relative and relative.suffix.lower() in SOURCE_SUFFIXES and (
                not TEST_PATHS.intersection(part.lower() for part in relative.parts[:-1])
                and not relative.name.endswith("_test.go")
            )
            individual = hashlib.sha256()
            with source.open(name) as stream:
                if is_notice:
                    content = stream.read(NOTICE_LIMIT + 1)
                    if len(content) > NOTICE_LIMIT:
                        raise ValueError(f"Notice too large to collect: {relative}")
                    notices[relative] = content
                    individual.update(content)
                elif relative and str(relative).lower() == "readme.md":
                    content = stream.read(NOTICE_LIMIT + 1)
                    individual.update(content)
                    if len(content) <= NOTICE_LIMIT and APACHE_README.search(content):
                        upstream_readme = (relative, content)
                elif is_source:
                    header = stream.read(8192)
                    individual.update(header)
                    headers.update(family for match in SPDX.findall(header)
                                   for family in license_families(match))
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    individual.update(block)
            aggregate.update(f"{individual.hexdigest()}  {name}\n".encode())
    actual = "h1:" + base64.b64encode(aggregate.digest()).decode("ascii")
    return notices, headers, actual, upstream_readme


def save_notices(output, relative, notices, families, component, report, *, reference_corpus=None):
    paths = []
    primary = False
    for path, content in sorted(notices.items()):
        if not content.strip():
            continue
        filename = relative / path
        destination = output / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        detected = license_families(content)
        entry = {"path": filename.as_posix(), "sha256": hashlib.sha256(content).hexdigest(),
                 "family_indicators": detected}
        paths.append(entry)
        if reference_corpus and path.is_relative_to(reference_corpus):
            entry["scope"] = "embedded-license-reference"
            continue
        families.update(detected)
        if len(path.parts) == 1 and (PRIMARY_NOTICE.match(path.name) or (
            path.name.lower().startswith("copyright") and detected
        )):
            primary = True
        if (PRIMARY_NOTICE.match(path.name) and not detected
                and path.name != "license-compliance.md" and not content.startswith(b"#!")):
            record_issue(report, component, "unclassified-license-text",
                         f"Review the terms in {filename.as_posix()}.", severity="review")
    if not primary:
        record_issue(report, component, "root-license-text-missing",
                     "No nonempty root LICENSE or COPYING text was found in the published source scope.")
    if "BSL" in families:
        record_issue(report, component, "business-source-license-review",
                     "Review the version-specific Business Source License grant.", severity="review")
    return paths


def package_source(archive, output, dst):
    try:
        existing = archive.relative_to(output.parent)
    except ValueError:
        existing = None
    if existing is not None and existing.parts[:2] == ("bundled", "sources"):
        return {"path": f"../{existing.as_posix()}", "sha256": file_digest(archive)}
    destination = output / dst
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(archive, destination)
    return {"path": dst.as_posix(), "sha256": file_digest(destination)}


def module_sums(payload):
    sums = {}
    for line in payload.decode().splitlines():
        fields = line.split()
        if len(fields) == 3 and not fields[1].endswith("/go.mod"):
            sums[tuple(fields[:2])] = fields[2]
    return sums


def local_scope(binary, module):
    replaced = module.get("replacement", {})
    if replaced.get("path", "").startswith("./"):
        return safe_relative(replaced["path"])
    if (binary["name"] == "kubectl" and module["version"] == "(devel)"
            and re.fullmatch(r"k8s\.io/[a-z0-9-]+", module["path"])):
        return PurePosixPath("staging/src") / module["path"]
    return None


def module_row(path, version, kind, used_by):
    return {"path": path, "version": version, "kind": kind, "used_by": used_by,
            "notices": [], "source": None, "family_indicators": []}


def go_escape(value):
    return "".join(f"!{character.lower()}" if character.isupper() else character for character in value)


def module_url(path, version):
    return f"{GO_PROXY}/{go_escape(path)}/@v/{go_escape(version)}.zip"


def module_archives(go, cache, working_directory, coordinates):
    def archive_for(key):
        path, version = key
        try:
            return {"Zip": archive_download(module_url(path, version), cache / "module-zips", suffix=".zip")}
        except (OSError, ValueError) as error:
            return {"Error": str(error)}

    known_sums = sorted(key for key, uses in coordinates.items() if any(use["expected_sum"] for use in uses))
    with ThreadPoolExecutor(max_workers=12) as pool:
        for (path, version), entry in zip(known_sums, pool.map(archive_for, known_sums)):
            yield path, version, entry
    yield from module_downloads(go, cache, working_directory, coordinates.keys() - set(known_sums))


def collect_module(go_entry, path, version, usage, output, cache, report):
    component = f"{path}@{version}"
    row = module_row(path, version, "module", usage)
    report["components"].append(row)
    if not go_entry.get("Zip"):
        record_issue(report, component, "module-download-unverified",
                     go_entry.get("Error", "Go did not return a checksum-verified source ZIP."))
        return
    archive = Path(go_entry["Zip"])
    notices, families, upstream_sum, upstream_readme = zip_notices(archive, path, version)
    trusted_sums = {use["expected_sum"] for use in usage} - {None}
    if go_entry.get("Sum"):
        trusted_sums.add(go_entry["Sum"])
    if upstream_sum not in trusted_sums:
        record_issue(report, component, "module-source-checksum-mismatch",
                     f"The downloaded module has Go checksum {upstream_sum}.",
                     expected=sorted(trusted_sums))
        return
    for use in usage:
        if not use["expected_sum"]:
            record_issue(report, component, "module-build-checksum-missing",
                         "The binary and matching upstream go.sum have no effective-module checksum.",
                         binary=use["binary"])
        elif use["expected_sum"] != upstream_sum:
            record_issue(report, component, "module-build-checksum-mismatch",
                         "The verified public module does not match the recorded build checksum.",
                         binary=use["binary"], expected=use["expected_sum"], actual=upstream_sum)
    row["verification"] = {"module_sum": upstream_sum,
                           "checksum_database": GO_SUMDB if go_entry.get("Sum") else None,
                           "zip_url": module_url(path, version),
                           "origin": go_entry.get("Origin")}
    if upstream_readme and not any(len(path.parts) == 1 and PRIMARY_NOTICE.match(path.name) for path in notices):
        readme_path, readme = upstream_readme
        notices[readme_path] = readme
        apache = archive_download(APACHE_LICENSE, cache / "archive", APACHE_SHA256, suffix=".txt")
        notices[PurePosixPath("LICENSE-Apache-2.0.txt")] = apache.read_bytes()
        row["verification"]["declared_license_text"] = {"url": APACHE_LICENSE, "sha256": APACHE_SHA256,
                                                        "declared_by": readme_path.as_posix()}
    relative = PurePosixPath(component)
    corpus = LICENSE_REFERENCE_CORPORA.get((path, version))
    row["notices"] = save_notices(output, "notices/modules" / relative, notices, families, component, report,
                                 reference_corpus=corpus)
    row["family_indicators"] = sorted(families)
    if corpus:
        record_issue(report, component, "embedded-license-corpus-review",
                     "The module embeds license texts as classifier reference data. The corpus notices "
                     "are retained separately from the license governing the classifier code.", severity="review")
    if families & COPYLEFT:
        row["source"] = package_source(archive, output, PurePosixPath(f"sources/modules/{component}.zip"))
        if (
            path == "github.com/spdx/tools-golang" and version == "v0.5.7"
            and b"under either:" in notices.get(PurePosixPath("LICENSE.code"), b"")
        ):
            record_issue(report, component, "dual-license-option-review",
                         "The exact LICENSE.code offers Apache-2.0 or GPL-2.0-or-later for the Go code. "
                         "Record the selected option and preserve the separate documentation terms.",
                         severity="review")
        elif families & {"GPL", "LGPL", "AGPL"}:
            record_issue(report, component, "copyleft-linked-build-review",
                         "The module source is included. Review package applicability and the linked "
                         "build, installation, and relinking materials required by the applicable terms.",
                         severity="review")


def collect_main(binary, main, local_modules, lock, cache, output, report):
    name = binary["name"]
    version = main["version"]
    archive, evidence = read_git_source(binary, lock, cache, output.parent)
    if archive is None:
        if version == "(devel)" and lock and name in MAIN_REPOSITORIES:
            reference = f'v{lock["version"]}'
            if not MODULE_VERSION.fullmatch(reference):
                raise ValueError(f"Invalid version in the image artifact lock for {name}")
            url = f"https://codeload.github.com/{MAIN_REPOSITORIES[name]}/tar.gz/{reference}"
            archive = archive_download(url, cache / "archive")
            evidence = {"url": url, "sha256": file_digest(archive), "binding": "matching-release-tag"}
            record_issue(report, name, "main-source-commit-unverified",
                         "The binary lacks an upstream revision. Its release version identifies the matching "
                         "upstream tag; review the vendor's build process for binary to commit attribution.",
                         severity="review")
        else:
            return {}, archive
    row = module_row(main["path"], version, "main", [binary["image_path"]])
    row["release_version"] = lock.get("version") if lock else None
    report["components"].append(row)
    if name == "terraform" and lock and lock["kind"] == "zip":
        evidence["vendor_binary"] = verify_terraform_binary(binary, lock, cache, output)
    scopes = sorted(local_modules, key=lambda path: (-len(path.parts), path))
    notices, manifests = tar_notices(archive, scopes)
    families = set()
    row["verification"] = evidence
    row["notices"] = save_notices(output, PurePosixPath("notices/main") / name, notices[None], families, name, report)
    row["family_indicators"] = sorted(families)
    if families & COPYLEFT or (name == "terraform" and evidence.get("vendor_binary")):
        row["source"] = package_source(archive, output, PurePosixPath("sources/main") / f"{name}.tar.gz")
    for scope, module in local_modules.items():
        component = f'{module["path"]} in {name}'
        subrow = module_row(module["path"], module["version"], "local", [binary["image_path"]])
        subrow["verification"] = {**evidence, "relative_source_path": scope.as_posix()}
        report["components"].append(subrow)
        local_mod = manifests[scope].get("go.mod", b"")
        match = re.search(rb'^module\s+"?([^\s"]+)', local_mod, re.MULTILINE)
        if match is None or match.group(1).decode() != module["path"]:
            record_issue(report, component, "local-module-source-unverified",
                         f"Could not confirm its module declaration under {scope}.")
            continue
        nested = {**notices[scope]}
        inherited = False
        if not any(len(path.parts) == 1 and PRIMARY_NOTICE.match(path.name) for path in nested):
            nested.update({path: content for path, content in notices[None].items() if len(path.parts) == 1})
            inherited = True
        subrow["inherits_repository_notices"] = inherited
        families = set()
        subrow["notices"] = save_notices(output, PurePosixPath("notices/local") / name / scope, nested,
                                         families, component, report)
        subrow["family_indicators"] = sorted(families)
        if families & COPYLEFT:
            if row["source"] is None:
                row["source"] = package_source(archive, output, PurePosixPath("sources/main") / f"{name}.tar.gz")
            subrow["source"] = row["source"]
    return module_sums(manifests[None].get("go.sum", b"")), archive


def verify_hashicorp_signature(checksums, signature, cache):
    key = archive_download(HASHICORP_KEY, cache, suffix=".asc")
    with tempfile.TemporaryDirectory(prefix="toolbox-hashicorp-gpg-") as home:
        gpg = ["gpg", "--no-options", "--homedir", home, "--batch", "--no-auto-key-retrieve"]
        try:
            run([*gpg, "--import", str(key)])
            status = run([*gpg, "--status-fd", "1", "--verify", str(signature), str(checksums)])
        except (OSError, subprocess.CalledProcessError) as error:
            raise ValueError("Could not verify the official HashiCorp checksum signature with GnuPG.") from error
    valid = [line.split() for line in status.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
    if len(valid) != 1 or valid[0][-1] != HASHICORP_FINGERPRINT:
        raise ValueError("Terraform checksum signature does not match the published HashiCorp fingerprint.")
    return {"signing_key": valid[0][2], "primary_key": HASHICORP_FINGERPRINT, "public_key_url": HASHICORP_KEY}


def verify_terraform_binary(binary, lock, cache, output):
    version = lock["version"]
    os_name, architecture = (binary["settings"].get(key) for key in ("GOOS", "GOARCH"))
    if (not MODULE_VERSION.fullmatch(f"v{version}") or os_name != "linux"
            or architecture not in {"amd64", "arm64"}):
        raise ValueError("Unexpected Terraform release version or build target.")
    origin = f"https://releases.hashicorp.com/terraform/{version}"
    stem = f"terraform_{version}"
    filename = f"{stem}_{os_name}_{architecture}.zip"
    if lock["url"] != f"{origin}/{filename}" or not SHA256.fullmatch(lock["sha256"]):
        raise ValueError("Terraform artifact lock does not identify the official release archive.")
    cache = cache / "archive"
    checksum_url = f"{origin}/{stem}_SHA256SUMS"
    signature_url = checksum_url + ".72D7468F.sig"
    checksums = archive_download(checksum_url, cache, suffix=".txt")
    signature = archive_download(signature_url, cache, suffix=".sig")
    evidence = verify_hashicorp_signature(checksums, signature, cache)
    signed = {line.split()[1]: line.split()[0] for line in checksums.read_text().splitlines() if line.strip()}
    if signed.get(filename) != lock["sha256"]:
        raise ValueError("Terraform artifact lock differs from the signed release checksum.")
    archive = archive_download(lock["url"], cache, lock["sha256"], suffix=".zip")
    with zipfile.ZipFile(archive) as vendor:
        with vendor.open(lock["member"]) as executable:
            if digest(executable) != binary["sha256"]:
                raise ValueError("Installed Terraform binary differs from the signed release archive member.")
    evidence.update({
        "archive_url": lock["url"], "archive_sha256": lock["sha256"], "binary_sha256": binary["sha256"],
        "checksum_url": checksum_url, "signature_url": signature_url,
        "checksums": package_source(checksums, output, PurePosixPath("notices/main/terraform") / f"{stem}_SHA256SUMS"),
        "signature": package_source(signature, output, PurePosixPath("notices/main/terraform") / f"{stem}_SHA256SUMS.sig"),
    })
    return evidence


def collect_standard_library(binaries, output, cache, report):
    versions = defaultdict(list)
    for binary in binaries:
        versions[binary["go_version"]].append(binary["image_path"])
    try:
        with urllib.request.urlopen(GO_DOWNLOADS, timeout=30) as response:
            releases = json.load(response)
    except (OSError, ValueError) as error:
        record_issue(report, "go", "go-release-index-unavailable", str(error))
        return
    archives = {
        file["version"]: file for release in releases for file in release["files"] if file["kind"] == "source"
    }
    for version, usage in sorted(versions.items()):
        component = f"go@{version}"
        row = module_row("go", version, "standard-library", usage)
        report["components"].append(row)
        release = archives.get(version)
        if not GO_VERSION.fullmatch(version) or release is None:
            record_issue(report, component, "go-toolchain-source-unresolved",
                         "No matching official source release exists for the recorded Go toolchain.")
            continue
        try:
            url = f'https://go.dev/dl/{version}.src.tar.gz'
            archive = archive_download(url, cache / "archive", release["sha256"], release["size"])
            notices, _ = tar_notices(archive, standard_library=True)
            families = set()
            row["verification"] = {"url": url, "sha256": release["sha256"], "checksum_index": GO_DOWNLOADS}
            row["notices"] = save_notices(output, PurePosixPath("notices/stdlib") / version, notices[None],
                                           families, component, report)
            row["family_indicators"] = sorted(families)
            if families & COPYLEFT:
                row["source"] = package_source(archive, output, PurePosixPath(f"sources/stdlib/{version}.tar.gz"))
        except (OSError, ValueError, tarfile.TarError) as error:
            record_issue(report, component, "go-toolchain-source-unverified", str(error))


def collect_crc32c(binary, metadata, output, report):
    name = binary["name"]
    evidence = {}
    for key, image_path in CRC32C_EVIDENCE.items():
        path = metadata / key
        if not path.is_file():
            record_issue(report, name, "vendor-go-evidence-missing", f"Image file {image_path} is missing.")
            return
        evidence[key] = path.read_bytes()
    snapshot = json.loads(evidence["crc32c-snapshot"])
    version = next((item["version"]["version_string"] for item in snapshot["components"]
                    if item["id"] == name), None)
    if not version:
        record_issue(report, name, "vendor-go-version-unresolved", "The installed component snapshot has no version.")
        return
    downstream_source = metadata / "google/crc32c.go"
    downstream = downstream_source.is_file()
    row = module_row(name, version, "downstream-executable" if downstream else "vendor-executable",
                     [binary["image_path"]])
    report["components"].append(row)
    row["verification"] = {"binding": "installed-vendor-component-snapshot", "sdk_version": snapshot["version"],
                           "revision": snapshot["revision"], "image_paths": CRC32C_EVIDENCE}
    families = set()
    row["notices"] = save_notices(output, PurePosixPath("notices/main") / name, {
        PurePosixPath("LICENSES.txt"): evidence["crc32c-license"],
        PurePosixPath("google-cloud-cli-copyright"): evidence["gcloud-copyright"],
    }, families, name, report)
    row["family_indicators"] = sorted(families)
    revision = PurePosixPath("notices/main") / name / "installed-snapshot.json"
    (output / revision).write_bytes(evidence["crc32c-snapshot"])
    row["verification"]["snapshot"] = {
        "path": revision.as_posix(), "sha256": hashlib.sha256(evidence["crc32c-snapshot"]).hexdigest(),
    }
    if downstream:
        recipe = metadata / "google/build-gke.sh"
        project_license = metadata / "project-license"
        if not recipe.is_file() or not project_license.is_file():
            record_issue(report, name, "downstream-build-material-missing",
                         "The installed replacement is missing its build recipe or project license.")
            return
        row["source"] = package_source(downstream_source, output, PurePosixPath("sources/main/gcloud-crc32c.go"))
        row["verification"]["binding"] = "installed-downstream-build-inputs"
        row["verification"]["build_recipe"] = package_source(
            recipe, output, PurePosixPath("sources/main/gcloud-crc32c-build.sh"))
        row["notices"].extend(save_notices(output, PurePosixPath("notices/main") / name, {
            PurePosixPath("LICENSE.toolbox"): project_license.read_bytes(),
        }, families, name, report))
        row["family_indicators"] = sorted(families)
    else:
        record_issue(report, name, "vendor-go-standalone-source-review",
                     "The Google package records its standalone component version and carries its notices. "
                     "Go reports a file-built command with no module or source revision.", severity="review")


def collect_go_components(image, output, cache, *, go="go"):
    run([go, "version"], env=go_env(cache.resolve()))
    report = {"schema_version": 1, "image": image, "binaries": [], "components": [], "issues": [],
              "scope": {"binary_directories": IMAGE_BIN_DIRS,
                        "license_analysis": "Published notice and header indicators. Review applicability to "
                                            "the shipped packages, including native and vendored files."}}
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError(f"Output directory must be empty: {output}")
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="toolbox-go-") as directory:
        working_directory = Path(directory)
        locks = read_image(image, working_directory, go, report)
        cache = cache.resolve()
        coordinates = defaultdict(list)
        for binary in report["binaries"]:
            check_build_inputs(binary, working_directory / "metadata", output, report)
            main = next((module for module in binary["modules"] if module["kind"] == "main"), None)
            if main is None:
                if binary["name"] == "gcloud-crc32c" and not binary["modules"]:
                    collect_crc32c(binary, working_directory / "metadata", output, report)
                else:
                    record_issue(report, binary["image_path"], "main-module-missing", "Go metadata has no main module.")
                continue
            local_modules = {}
            dependencies = []
            for module in binary["modules"]:
                if module["kind"] == "main":
                    continue
                try:
                    scope = local_scope(binary, module)
                except ValueError as error:
                    record_issue(report, module["path"], "local-module-source-unverified", str(error),
                                 binary=binary["image_path"])
                    continue
                if scope is None:
                    dependencies.append(module)
                else:
                    local_modules[scope] = module
            name = binary["name"]
            sums = {}
            try:
                sums, archive = collect_main(binary, main, local_modules, locks.get(name), cache, output, report)
                if archive is None and MODULE_PATH.fullmatch(main["path"]) and MODULE_VERSION.fullmatch(main["version"]):
                    dependencies.append(main)
                elif archive is None:
                    record_issue(report, name, "main-source-unresolved",
                                 "No trusted source URL or published module version is available.")
            except (OSError, ValueError, tarfile.TarError) as error:
                record_issue(report, name, "main-source-unverified", str(error))
            if binary["settings"].get("CGO_ENABLED") == "1" or "GOEXPERIMENT" in binary["settings"]:
                record_issue(report, name, "go-native-build-review",
                             "Check compiled C dependencies and alternate runtime parts outside Go module metadata.",
                             severity="review")
            for module in dependencies:
                effective = module.get("replacement", module)
                path, version = effective["path"], effective["version"]
                if (not MODULE_PATH.fullmatch(path) or ".." in PurePosixPath(path).parts
                        or not MODULE_VERSION.fullmatch(version)):
                    record_issue(report, f'{module["path"]}@{module["version"]}', "effective-module-unresolved",
                                 f"Unsupported or unavailable source coordinate {path}@{version}.",
                                 binary=binary["image_path"])
                    continue
                expected = effective["sum"] or sums.get((path, version))
                coordinates[(path, version)].append({
                    "binary": binary["image_path"], "declared_path": module["path"],
                    "declared_version": module["version"], "expected_sum": expected,
                    "checksum_binding": "binary" if effective["sum"] else "upstream-go.sum" if expected else None,
                })
        resolved = set()
        for path, version, evidence in module_archives(go, cache, working_directory, coordinates):
            key = (path, version)
            if key not in coordinates or key in resolved:
                continue
            resolved.add(key)
            try:
                collect_module(evidence, path, version, coordinates[key], output, cache, report)
            except (OSError, ValueError, zipfile.BadZipFile) as error:
                record_issue(report, f"{path}@{version}", "module-source-unverified", str(error))
        for path, version in sorted(coordinates.keys() - resolved):
            collect_module({}, path, version, coordinates[(path, version)], output, cache, report)
        collect_standard_library(report["binaries"], output, cache, report)
    if not report["binaries"]:
        record_issue(report, "image", "go-binaries-missing", "No Go build metadata was found in the scanned paths.")
    report["components"].sort(key=lambda component: (component["path"], component["version"], component["kind"]))
    report["issues"].sort(key=lambda error: (error["component"], error["code"], error["detail"]))
    report["technical_complete"] = not any(error["severity"] == "error" for error in report["issues"])
    report["complete"] = not report["issues"]
    (output / "manifest.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def check_build_inputs(binary, metadata, output, report):
    name = binary["name"]
    receipt = metadata / f"{name}-build.txt"
    if not receipt.is_file():
        return
    lines = receipt.read_text().splitlines()
    heading = next((index for index, line in enumerate(lines)
                    if line.partition(": ")[2] == binary["go_version"]), None)
    if heading is None or any(binary[key] != observed for key, observed in
                              parse_build_info("\n".join(lines[heading:])).items()):
        record_issue(report, name, "installed-build-receipt-mismatch",
                     "The installed build receipt differs from the actual binary's Go build metadata.")
        return
    evidence = PurePosixPath("build") / name
    binary["installed_build_receipt"] = package_source(receipt, output, evidence / receipt.name)
    patch = metadata / ("google/gke-dependencies.patch" if name == "gke-gcloud-auth-plugin"
                        else f"go-tools/{name}.patch")
    if patch.is_file():
        binary["installed_dependency_patch"] = package_source(patch, output, evidence / patch.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="Existing local Docker platform image ID or digest")
    parser.add_argument("output", type=Path)
    parser.add_argument("--cache", type=Path, required=True, help="Reusable cache outside the source bundle")
    parser.add_argument("--go", default="go", help="Go executable used to read metadata and verify public modules")
    parser.add_argument("--require-complete", action="store_true", help="Exit 1 after writing a report with gaps")
    args = parser.parse_args()
    try:
        report = collect_go_components(args.image, args.output.resolve(), args.cache, go=args.go)
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError) as error:
        detail = error.stderr.strip() if isinstance(error, subprocess.CalledProcessError) and error.stderr else str(error)
        failed = {"schema_version": 1, "image": args.image, "binaries": [], "components": [],
                  "issues": [], "technical_complete": False, "complete": False}
        record_issue(failed, "collector", "go-collection-failed", detail)
        try:
            args.output.mkdir(parents=True, exist_ok=True)
            with (args.output / "manifest.json").open("x") as manifest:
                json.dump(failed, manifest, indent=2)
                manifest.write("\n")
        except FileExistsError:
            pass
        except OSError as write_error:
            parser.exit(1, f"Go collection failed: {detail}\nCould not write the failure report: {write_error}\n")
        parser.exit(1, f"Go source and notices collection failed: {detail}\n")
    print(f'{len(report["binaries"])} Go binaries, {len(report["components"])} components, '
          f'{len(report["issues"])} unresolved results in {args.output / "manifest.json"}')
    return int(args.require_complete and not report["complete"])


if __name__ == "__main__":
    raise SystemExit(main())
