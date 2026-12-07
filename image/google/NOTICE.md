# Google Cloud CLI downstream build

The image installs Google Cloud CLI and the GKE authentication plugin packages at
upstream version 594.0.1-0 with the Debian revision suffix `+toolbox.1`. The
upstream archive hashes are in the main image artifact lock. The packages keep
their upstream copyright files, component metadata, and normal executable paths.
The build recalculates the Debian file checksums for the repacked payloads.

- The GKE plugin uses the [cloud-provider-gcp revision recorded by the original binary](https://github.com/kubernetes/cloud-provider-gcp/tree/b501ae55ece88511bfb26bc0cd4fe828a857fa8d).
  The source archive is listed in the accompanying artifact lock. The dependency patch and public build recipe identify the changes. The patch updates `golang.org/x/net` to v0.63.0
  and the Go modules required by that version.
- The Google Cloud CLI retains its bundled Python and compiled CRC extensions.
  It uses the same rebuilt pip wheel as Azure CLI for its installed copy and
  `ensurepip`. See [the pip source and changes](../azure/NOTICE.md).
- The image replaces the vendor's `gcloud-crc32c` executable with a small
  downstream implementation using Go's standard-library Castagnoli CRC32C.
  It supports the upstream subprocess interface used by
  [Google Cloud Storage integrity checks](https://docs.cloud.google.com/storage/docs/streaming-reads)
  and retains the vendor's BSD attribution. The Google Cloud CLI retains the
  Python fast path and can invoke the replacement through the
  `storage/use_gcloud_crc32c` property.

From the source checkout, `bash tests/run.sh IMAGE` runs the Google smoke fixture with networking disabled. It checks local Google Cloud Storage and gsutil hashes,
BigQuery CLI startup, GKE exec-credential output using a synthetic token, pip
bootstrap, and Debian package checksums. It does not authenticate to Google Cloud.

The separate `test-crc32c.py` comparison takes absolute paths to the vendor and
replacement binaries on the same platform. It compares both output streams and
exit codes across file, byte range, inline data, stdin, and argument error cases.
Use the binaries extracted from the locked upstream package for the matching
architecture.

The repack also updates the independently imported urllib3 bundles in BigQuery
and gsutil to 2.8.0, which addresses the package versions affected by
[CVE-2026-97687](https://github.com/advisories/GHSA-8988-9cw3-xx77)
and [CVE-2026-97689](https://github.com/advisories/GHSA-vxq7-64xx-v4gw).
BigQuery's Requests 2.27.1 requires urllib3 1.x, so this build uses Requests
2.34.2 in the BigQuery bundle. The wheel metadata and current notices accompany
the new bundles. The original notices are retained in their upstream locations.
The other SDK components keep their own dependency lifecycles.

The repository fixture `image/google/test-http.py` verifies
BigQuery dataset listing and gsutil object listing with an ephemeral loopback
TLS server, a synthetic token, and a trusted fixture certificate.
