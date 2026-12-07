# Public distribution

The project’s Apache 2.0 license covers its own code. The container also distributes programs under other terms, including the Business Source License for Terraform. The public source pack for each platform lets recipients retrieve the sources, patches, installation scripts, and notices that go with their image. Use the release receipt to select the pack for the platform manifest digest you pulled. [Project license](../LICENSE) · [Release procedure](../release/README.md)

## What the pack contains

| Component | Evidence and recipient instructions |
| --- | --- |
| Ubuntu base and APT packages | `ubuntu-source.json` maps binary package versions in the original base and final image to signed Ubuntu snapshot records. The source directory contains exact source packages, distribution patches and build scripts. The notices directory contains Debian copyright files and common license texts. The two inventories account for base layers that still contain files replaced during the build. [Ubuntu snapshot service](https://snapshot.ubuntu.com/) · [Canonical policy](https://canonical.com/legal/intellectual-property-policy) |
| Ansible Core and Python packages | Locate the installed distribution by its exact `METADATA` path in `installed.json`. Follow its `source` to the verified sdist. Ansible Core 2.20.11 declares GPLv3-or-later in its wheel metadata. Its distribution also contains other licenses, indexed in the source manifest. The pack retains its `COPYING`, wheel metadata, installed Python code and installation recipe. [Ansible source release](https://pypi.org/project/ansible-core/2.20.11/) |
| OpenTofu and Terraform | OpenTofu 1.13.11 uses MPL 2.0. The source pack includes the original source at commit `6658f545663281227105d6de888dacedc2010bd2` and the toolbox’s patch and build recipe under `build/image/go-tools/`. Terraform 1.17.3 ships under its version-specific BSL 1.1 terms. Read its additional production-use grant when assessing downstream uses. [OpenTofu source](https://github.com/opentofu/opentofu/tree/6658f545663281227105d6de888dacedc2010bd2) · [MPL 2.0](https://www.mozilla.org/en-US/MPL/2.0/) · [Terraform license](https://github.com/hashicorp/terraform/blob/v1.17.3/LICENSE) |
| Azure CLI and Google Cloud CLI | Preserve the vendor Debian copyright alongside each bundle's license files. The pack supplies the actual shipped Python text, wheel metadata, source distributions, CPython source for both vendor runtimes, and toolbox modifications. It records each Google vendored directory under the exact CLI package version, including the two independently vendored copies of chardet. Native file records include binary hashes, wheel metadata owners when available, and Linux loader results with Ubuntu package owners. [Azure build inputs](../image/azure/) · [Google build inputs](../image/google/) |
| AWS CLI and native Python wheels | AWS CLI 2.43.3 comes from the source archive in the AWS lock. The pack carries the original archive and the downstream dependency patch. For AWS CRT, the matching `awscrt-0.38.1` sdist contains native dependency sources and their nested notices, including AWS-LC, s2n, and aws-c-common. Follow the archive member list in `manifest.json`. For cryptography wheels, the collector retains their shipped CycloneDX data and the exact OpenSSL and public Rust crate archives identified by its SHA-256 entries. [AWS source lock](../image/aws-artifacts.tsv) · [AWS modifications](../image/aws/) · [AWS CRT source release](https://pypi.org/project/awscrt/0.38.1/) |

For the compiled Go tools, use the per-binary module inventory and notice/source records in the Go pack. `components.tsv` gives the SPDX scanner’s package names, versions, paths and license expressions for cross-reference. Source archives and shipped notices preserve the publishers’ actual terms. [Go evidence collector](../licensing/go_components.py)

The image supplies a Bicep download launcher. On first use the consumer downloads the pinned upstream executable. Source collection only reads the launcher. It rejects a native executable at its installed path or Bicep .NET assemblies reported by the platform SBOM. Providers, collections, extensions and other components installed later have their own distribution terms.

## Reproduce collection

Run the collectors on the final locally loaded image for each platform. For Ubuntu, pull the pinned base for that specific architecture; a local tag may point to the other architecture on a multi-platform host. For the bundled-source collector supply the original platform SPDX document extracted from the image attestation, a Git checkout containing the image build inputs, and a new output directory.

```sh
mkdir -p .work
base=ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391
docker pull --platform linux/arm64 "$base"
python3 licensing/collect-ubuntu-source.py multicloud-toolbox:arm64 .work/ubuntu-arm64 \
  --base-image "$base" --fallback-snapshot 20261120T000000Z
python3 licensing/collect-bundled-source.py multicloud-toolbox:arm64 .work/bundled-arm64 \
  --sbom .work/attestations/arm64.spdx.json --cache .work/source-cache
```

`installed-sources.tar.gz` uses paths relative to the image root. It includes the shipped Python sources, distribution metadata, upstream notices and Google vendored source trees. Open `manifest.json` to find the source URL, digest, size and notice paths for each downloaded archive. `installed.json` maps installed packages to those archives, including additional source and recipe references for downstream pip. `build/` preserves tracked Dockerfile and image inputs. `image-locks/` and `tool-notices/` come directly from the image.

When updating a Python package, obtain its exact sdist URL and SHA-256 from the version-specific PyPI JSON release and update the [source lock](../licensing/bundled-sources.tsv). Some upstream sdists omit a license file even though their source headers name a license. The [supplemental notice index](../licensing/supplemental-notices.tsv) maps those releases to the license from their own upstream tag or to a copyright and license header in their source.

`downloads_verified` reports source archive integrity and the collector’s explicit checks. For the Google vendor runtime, the collector asks the interpreter for its linked OpenSSL, SQLite, Expat, zlib, Zstandard, mpdecimal and ncurses versions and packages those exact upstream source releases. It records the runtime’s configure flags and editline backend for the remaining vendor-build review. ELF dynamic library records cover libraries resolved by the image loader. Statically linked inputs require their own evidence from build recipes, wheel component manifests or the vendor’s source distribution. An opaque vendor build, a scanner’s `NOASSERTION` and a missing source archive are distinct findings. Retain and review unresolved component records for the actual image.

## Supply source with a release

1. Collect the Ubuntu, bundled and Go materials against the tested platform manifests and their matching SPDX attestations. Preserve all build inputs and component notices. Verify both architecture receipts and inspect unresolved evidence before publishing.
2. Publish the corresponding source with equivalent network access alongside the image and link it from the image description. Provide the covered source with patches and installation/build materials. Keep the materials accessible for the applicable distribution period. [GPLv3 §6](https://www.gnu.org/licenses/gpl-3.0.html) · [LGPLv2.1 §6](https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html) · [MPL 2.0 §3.2](https://www.mozilla.org/en-US/MPL/2.0/)
3. Use the receipt’s ordered archive parts and individual SHA-256 values for large releases. Concatenate the parts in that order, verify the full archive digest, and extract the pack. Each GitHub release asset must be smaller than 2 GiB. Verify anonymous access to every part for both platforms. [GitHub release limits](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases#storage-and-bandwidth-quotas)
