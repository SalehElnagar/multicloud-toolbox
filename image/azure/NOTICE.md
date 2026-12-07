# Azure CLI dependency updates

The image starts from Microsoft's Azure CLI 2.94.0 Ubuntu 24.04 package. The
following changes apply to its Python environment at `/opt/az`. The Microsoft
package version remains 2.94.0. These downstream changes satisfy the Python
packages' declared dependency ranges.

| Package | Pinned release | Reason |
| --- | --- | --- |
| [cryptography](https://pypi.org/project/cryptography/50.0.2/) | 50.0.2 | Covers CVE-2026-69247 and CVE-2026-69249. Azure CLI core allows this version and MSAL 1.39.0 requires `cryptography>=2.5,<51`. |
| [pyOpenSSL](https://pypi.org/project/pyOpenSSL/26.5.1/) | 26.5.1 | Allows `cryptography>=49,<52`. Azure CLI core requires `pyOpenSSL>=17.1.0`. |
| [OAuthLib](https://pypi.org/project/oauthlib/4.0.1/) | 4.0.1 | Covers CVE-2026-118669. The installed Requests-OAuthlib declares `oauthlib>=3.0.0`. |
| [semver](https://pypi.org/project/semver/3.1.3/) | 3.1.3 | Covers CVE-2026-140095. Azure CLI requires `semver~=3.0`. |
| [urllib3](https://pypi.org/project/urllib3/2.8.0/) | 2.8.0 | Covers CVE-2026-97687 and CVE-2026-97689. Azure CLI leaves the dependency open and Requests requires `urllib3>=1.26,<3`. |

The installed and bootstrap copies of pip use `26.3+toolbox.1`, a downstream
build from the [official pip 26.3 wheel](https://pypi.org/project/pip/26.3/).
This refreshes the original bootstrap pip 26.2.2 and its vendored urllib3.
The downstream wheel replaces pip's private `pkg_resources` copy with the
implementation from [setuptools 81.0.0](https://pypi.org/project/setuptools/81.0.0/),
which is above the fixed release for [CVE-2025-47273](https://github.com/pypa/setuptools/security/advisories/GHSA-5rjg-fvgr-3xxf).
The advisory concerns `setuptools.package_index`, absent from upstream pip's
vendor bundle. The updated private copy uses pip's vendored packaging,
platformdirs, and jaraco compatibility functions, retaining upstream pip's
import-warning behavior. The wheel includes the updated source license and
records the actual vendored version in `vendor.txt` and the CycloneDX SBOM.
Azure CLI's bundled Python can still create environments with `venv` and
`ensurepip`.

`artifacts.tsv` identifies each upstream wheel by URL and SHA-256, including the
architecture-specific cryptography wheel. `requirements.txt` pins the wheels
installed into `/opt/az`. License files from the Python wheels remain alongside
their distributions.
