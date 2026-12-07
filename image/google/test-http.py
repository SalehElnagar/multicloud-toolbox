#!/usr/bin/env python3
"""Exercise bq and gsutil against a certificate-verified loopback API."""

import json
import os
import ssl
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import urlsplit


SDK = Path("/usr/lib/google-cloud-sdk")
TOKEN = "offline-example-token"
DATASETS = "/bigquery/v2/projects/fixture-project/datasets"
OBJECTS = "/storage/v1/b/fixture-bucket/o"


class FixtureAPI(BaseHTTPRequestHandler):
    def log_message(self, *_):
        # The SDK's request URL may contain its built-in public API identifier.
        pass

    def do_GET(self):
        request_path = urlsplit(self.path).path
        if request_path == "/$discovery/rest":
            discovery_file = SDK / "platform/bq/discovery_next/bigquery.json"
            payload = json.loads(discovery_file.read_bytes())
            payload["rootUrl"] = f"https://localhost:{self.server.server_port}/"
        elif request_path == DATASETS and self.headers.get("Authorization") == f"Bearer {TOKEN}":
            dataset = {"datasetId": "fixture_ds", "projectId": "fixture-project"}
            payload = {"kind": "bigquery#datasetList", "datasets": [{"datasetReference": dataset}]}
        elif request_path == OBJECTS:
            payload = {"kind": "storage#objects", "items": [{"name": "fixture.txt"}]}
        else:
            self.send_error(404)
            return

        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def make_server_tls(directory):
    certificate = directory / "certificate.pem"
    key = directory / "key.pem"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-out", certificate, "-keyout", key, "-subj", "/CN=localhost",
            "-addext", "subjectAltName=DNS:localhost",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    return certificate, context


def sdk_environment(directory, certificate, port):
    boto_config = directory / "boto"
    boto_config.write_text(
        f"[Credentials]\ngs_json_host = localhost\ngs_json_port = {port}\n"
        f"[Boto]\nca_certificates_file = {certificate}\nhttps_validate_certificates = True\n"
        "[GSUtil]\nprefer_api = json\n",
        encoding="utf-8",
    )
    return os.environ | {
        "BOTO_CONFIG": str(boto_config),
        "BOTO_PATH": str(boto_config),
        "CLOUDSDK_AUTH_ACCESS_TOKEN": TOKEN,
        "CLOUDSDK_CONFIG": str(directory / "gcloud"),
        "CLOUDSDK_CORE_CUSTOM_CA_CERTS_FILE": str(certificate),
        "NO_PROXY": "localhost,127.0.0.1",
        "REQUESTS_CA_BUNDLE": str(certificate),
        "SSL_CERT_FILE": str(certificate),
        "no_proxy": "localhost,127.0.0.1",
    }


def check_commands(environment, port):
    cases = (
        (["bq", f"--api=https://localhost:{port}", "--project_id=fixture-project", "ls"], "fixture_ds"),
        (["gsutil", "ls", "gs://fixture-bucket"], "gs://fixture-bucket/fixture.txt"),
    )
    for command, expected in cases:
        response = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=30)
        if response.returncode or expected not in response.stdout:
            sys.stderr.write(f"{command[0]} fixture failed (exit {response.returncode})\n")
            raise SystemExit(1)
        print(f"{command[0]} returned the expected object from its loopback API")


def main():
    with TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1", 0), FixtureAPI) as server:
        sandbox = Path(directory)
        certificate, context = make_server_tls(sandbox)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            check_commands(sdk_environment(sandbox, certificate, server.server_port), server.server_port)
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
