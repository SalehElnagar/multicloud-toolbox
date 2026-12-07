#!/bin/bash
set -euo pipefail

work_directory=$(mktemp -d)
trap 'rm -rf "$work_directory"' EXIT
export HOME="$work_directory"
export AZURE_CONFIG_DIR="$HOME/.azure"
export AZURE_CORE_COLLECT_TELEMETRY=no
export AZURE_EXTENSION_USE_DYNAMIC_INSTALL=no
az_python=/opt/az/bin/python3

az version --output json | jq -e '."azure-cli" == "2.94.0"' >/dev/null
az cloud show --name AzureCloud --output json | jq -e '.endpoints.activeDirectory == "https://login.microsoftonline.com"' >/dev/null
if az account show >"$work_directory/account.log" 2>&1; then
    echo 'Expected an empty Azure CLI profile to require login' >&2
    exit 1
fi
grep -q "az login" "$work_directory/account.log"

"$az_python" -IB - <<'PY'
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.metadata import version
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import requests
from azure.cli.command_modules.resource._bicep import _extract_version
from azure.cli.command_modules.role.custom import _create_self_signed_cert
from azure.cli.core.auth.identity import ServicePrincipalAuth
from cryptography import x509
from knack.util import CLIError
from requests_oauthlib import OAuth2Session

assert version("cryptography") == "50.0.2"
assert version("oauthlib") == "4.0.1"
assert version("pyOpenSSL") == "26.5.1"
assert version("semver") == "3.1.3"
assert version("urllib3") == "2.8.0"

assert str(_extract_version("Bicep CLI version 0.45.1 (build)")) == "0.45.1"
assert _extract_version("Bicep CLI version unknown") is None

now = datetime.now(timezone.utc)
_, certificate_path, _, _ = _create_self_signed_cert(now, now + timedelta(days=1))
credential = ServicePrincipalAuth({"certificate": certificate_path}).get_msal_client_credential()
certificates = x509.load_pem_x509_certificates(credential["private_key"].encode())
assert certificates[0].subject == certificates[0].issuer
assert len(credential["thumbprint"]) == 40

invalid_certificate = Path.home() / "invalid.pem"
invalid_certificate.write_text("malformed PEM")
try:
    ServicePrincipalAuth({"certificate": str(invalid_certificate)})
except CLIError as error:
    assert "Invalid certificate" in str(error)
else:
    raise AssertionError("Expected the Azure CLI credential parser to reject malformed PEM")

session = OAuth2Session("local-smoke", redirect_uri="https://example.invalid/callback")
url, state = session.authorization_url("https://example.invalid/authorize")
assert parse_qs(urlsplit(url).query) == {
    "response_type": ["code"],
    "client_id": ["local-smoke"],
    "redirect_uri": ["https://example.invalid/callback"],
    "state": [state],
}


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"toolbox-azure")


with HTTPServer(("127.0.0.1", 0), HealthHandler) as server:
    worker = Thread(target=server.handle_request, daemon=True)
    worker.start()
    with requests.Session() as transport:
        transport.trust_env = False
        response = transport.get(f"http://127.0.0.1:{server.server_port}/", timeout=5)
        response.raise_for_status()
        assert response.content == b"toolbox-azure"
    worker.join(timeout=5)
    assert not worker.is_alive()
PY

"$az_python" -I -m pip --isolated --disable-pip-version-check check
"$az_python" -I -m venv "$work_directory/venv"
"$work_directory/venv/bin/python" -IB - <<'PY'
import json
from importlib.metadata import version
from importlib.resources import files

from pip._vendor import pkg_resources, urllib3

assert version("pip") == "26.3+toolbox.1"
assert urllib3.__version__ == "2.8.0"
vendor = files("pip._vendor")
assert "setuptools==81.0.0" in vendor.joinpath("vendor.txt").read_text().splitlines()
bom = json.loads(vendor.joinpath("bom.cdx.json").read_text())
assert [package["version"] for package in bom["components"] if package["name"] == "setuptools"] == ["81.0.0"]
assert pkg_resources.get_distribution("pip").version == version("pip")
PY

echo 'Azure CLI offline smoke checks passed'
