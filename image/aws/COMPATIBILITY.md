# AWS CLI dependency compatibility

AWS CLI 2.43.3 declares `urllib3<=2.6.3`. The image applies
[the downstream patch](urllib3-2.8.0.patch) to its tagged source before
building the wheel. The patch pins urllib3 2.8.0 and raises the wheel's
minimum Python version to 3.10, matching the dependency. The image uses
Python 3.12. [Tagged AWS CLI source](https://github.com/aws/aws-cli/tree/2.43.3) ·
[urllib3 2.8.0 release notes](https://github.com/urllib3/urllib3/releases/tag/2.8.0)

Set `IMAGE` to the built image tag and run the loopback test from the
repository root.

```bash
docker run --rm --pull=never --network=none \
  --mount "type=bind,source=$PWD/image/aws/check-compatibility.py,target=/tmp/check-aws-compatibility.py,readonly" \
  "$IMAGE" /opt/aws-cli/bin/python /tmp/check-aws-compatibility.py
```

The test invokes the installed CLI for SQS HTTP/JSON and S3 HTTPS/REST-XML.
It checks that the CLI rejects an untrusted certificate and that both HTTP
and HTTPS proxies accept a CONNECT tunnel for the S3 request.

## Upstream checks

On 2026-12-07 UTC, Linux arm64 and amd64 containers each passed 799 selected
upstream tests with Python 3.12.3, OpenSSL 3.0.13, the patched AWS CLI 2.43.3
wheel, urllib3 2.8.0, and aws-crt-python 0.38.1. Both runs used Docker Engine
29.6.2 with `--network=none`. Each emitted nine upstream warnings about Python's
`datetime.utcnow()` deprecation and the `xdist_group` marker outside xdist.
The AWS CLI source commit was `791486c8fb8e8e9f4d6b166cad5d17f28a55dce4`.
The test environment used the hashed pytest, iniconfig, pluggy, packaging,
attrs, jsonschema, and pyrsistent entries from the upstream test lock.

Run these tests from the unpacked AWS CLI source using a local test container
with the AWS CLI runtime and the test dependencies installed.

```bash
/opt/aws-cli/bin/python -m pytest -q -p no:cacheprovider --tb=short \
  tests/unit/botocore/test_http_session.py \
  tests/unit/botocore/test_http_client_exception_mapping.py \
  tests/unit/botocore/test_credentials.py \
  tests/unit/botocore/test_endpoint.py \
  tests/unit/botocore/test_utils.py \
  tests/unit/botocore/test_config_provider.py \
  tests/unit/botocore/test_httpchecksum.py \
  tests/unit/botocore/test_response.py \
  tests/integration/botocore/test_client_http.py::TestClientHTTPBehavior::test_read_timeout_exception \
  tests/integration/botocore/test_client_http.py::TestClientHTTPBehavior::test_bad_status_line
```

The checks cover selected transport, proxy, TLS, credential refresh and
expiration, and service model behavior. AWS service calls and real credential
providers remain outside this local test scope.
