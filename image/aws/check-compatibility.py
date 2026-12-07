"""Exercise the installed AWS CLI against loopback services in a network-disabled container."""

import contextlib
import json
import os
import select
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


BUCKET_NAME = "toolbox-test-bucket"
QUEUE_URL = "http://queue.test/123/toolbox-test-queue"
BUCKETS_XML = (
    '<ListAllMyBucketsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
    f"<Buckets><Bucket><Name>{BUCKET_NAME}</Name></Bucket></Buckets>"
    "</ListAllMyBucketsResult>"
).encode()


class ServiceFixture(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if (
            self.path != "/"
            or self.headers.get("X-Amz-Target") != "AmazonSQS.ListQueues"
            or json.loads(body) != {}
        ):
            self.send_error(400, "Expected a ListQueues request")
            return
        response = json.dumps({"QueueUrls": [QUEUE_URL]}).encode()
        self.respond("application/x-amz-json-1.0", response)

    def do_GET(self):
        if self.path != "/":
            self.send_error(404, "Expected a ListBuckets request")
            return
        self.respond("application/xml", BUCKETS_XML)

    def respond(self, content_type, payload):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class ConnectFixture(BaseHTTPRequestHandler):
    def do_CONNECT(self):
        if self.path != f"127.0.0.1:{self.server.destination_port}":
            self.send_error(403, "The proxy fixture only connects to the test endpoint")
            return

        with socket.create_connection(
            ("127.0.0.1", self.server.destination_port), timeout=5
        ) as upstream:
            self.send_response(200)
            self.end_headers()
            self.server.connected.set()
            peers = {self.connection: upstream, upstream: self.connection}
            while readable := select.select(peers, [], [], 5)[0]:
                for sender in readable:
                    payload = sender.recv(65536)
                    if not payload:
                        return
                    peers[sender].sendall(payload)

    def log_message(self, *args):
        pass


@contextlib.contextmanager
def serve_loopback(handler, tls_context=None):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as httpd:
        if tls_context is not None:
            httpd.socket = tls_context.wrap_socket(httpd.socket, server_side=True)
        worker = threading.Thread(target=httpd.serve_forever, daemon=True)
        worker.start()
        try:
            yield httpd
        finally:
            httpd.shutdown()
            worker.join()


def new_tls_certificate(directory, name):
    certificate = directory / f"{name}.pem"
    key = directory / f"{name}-key.pem"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-days", "1", "-subj", f"/CN={name}",
            "-addext", "subjectAltName=IP:127.0.0.1",
            "-keyout", key, "-out", certificate,
        ],
        check=True,
        capture_output=True,
        timeout=10,
    )
    tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls_context.load_cert_chain(certificate, key)
    return certificate, tls_context


def call_aws(endpoint, operation, home, *, ca_bundle=None, https_proxy=None):
    env = {
        "HOME": str(home),
        "PATH": os.defpath,
        "AWS_CLI_AUTO_PROMPT": "off",
        "AWS_CONFIG_FILE": "/dev/null",
        "AWS_SHARED_CREDENTIALS_FILE": "/dev/null",
        "AWS_EC2_METADATA_DISABLED": "true",
        "AWS_MAX_ATTEMPTS": "1",
        "AWS_PAGER": "",
    }
    if https_proxy is not None:
        env["HTTPS_PROXY"] = https_proxy
    command = [
        Path(sys.executable).with_name("aws"), "--region", "us-east-1",
        "--no-sign-request", "--endpoint-url", endpoint, "--output", "json",
        "--cli-connect-timeout", "3", "--cli-read-timeout", "3",
    ]
    if ca_bundle is not None:
        command.extend(["--ca-bundle", ca_bundle])
    return subprocess.run(
        command + list(operation), env=env, text=True, capture_output=True, timeout=20
    )


def parsed_response(cli_process):
    assert cli_process.returncode == 0, cli_process.stderr
    return json.loads(cli_process.stdout)


def check_sqs_http(home):
    with serve_loopback(ServiceFixture) as service:
        endpoint = f"http://127.0.0.1:{service.server_port}"
        sqs = parsed_response(call_aws(endpoint, ("sqs", "list-queues"), home))
        assert sqs["QueueUrls"] == [QUEUE_URL], sqs
    print("AWS CLI SQS HTTP/JSON verified")


def check_s3_https(home):
    destination_ca, destination_tls = new_tls_certificate(home, "destination")
    proxy_ca, proxy_tls = new_tls_certificate(home, "proxy")
    proxy_bundle = home / "destination-and-proxy.pem"
    proxy_bundle.write_bytes(destination_ca.read_bytes() + proxy_ca.read_bytes())
    operation = ("s3api", "list-buckets")

    with serve_loopback(ServiceFixture, destination_tls) as service:
        endpoint = f"https://127.0.0.1:{service.server_port}"
        direct = parsed_response(call_aws(endpoint, operation, home, ca_bundle=destination_ca))
        assert direct["Buckets"][0]["Name"] == BUCKET_NAME, direct
        untrusted = call_aws(endpoint, operation, home)
        assert untrusted.returncode != 0, "AWS CLI accepted an untrusted certificate"
        assert "CERTIFICATE_VERIFY_FAILED" in untrusted.stderr, untrusted.stderr
        print("AWS CLI S3 HTTPS/REST-XML and untrusted certificate rejection verified")

        for scheme, tls, ca_bundle in (
            ("http", None, destination_ca),
            ("https", proxy_tls, proxy_bundle),
        ):
            with serve_loopback(ConnectFixture, tls) as proxy:
                proxy.destination_port = service.server_port
                proxy.connected = threading.Event()
                response = call_aws(
                    endpoint,
                    operation,
                    home,
                    ca_bundle=ca_bundle,
                    https_proxy=f"{scheme}://127.0.0.1:{proxy.server_port}",
                )
                proxied = parsed_response(response)
                assert proxied["Buckets"][0]["Name"] == BUCKET_NAME, proxied
                assert proxy.connected.is_set(), f"AWS CLI bypassed the {scheme} proxy"
                print(f"AWS CLI S3 HTTPS via {scheme.upper()} CONNECT proxy verified")


def main():
    with tempfile.TemporaryDirectory(prefix="toolbox-aws-") as temporary:
        home = Path(temporary)
        check_sqs_http(home)
        check_s3_https(home)


if __name__ == "__main__":
    main()
