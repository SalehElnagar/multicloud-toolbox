# Image smoke tests

Run `bash tests/run.sh IMAGE` on macOS or Linux after building or pulling the image into the local Docker daemon. On Windows with Docker Desktop in Linux container mode, run `./tests/smoke.ps1 -Image IMAGE` from PowerShell to check direct invocation and bind mounts.

The Bash suite first checks an empty Bicep cache offline. A single network-enabled invocation warms a temporary user cache from the pinned Microsoft release. The remaining runtime checks disable container networking, including both Bicep entry points. It uses local fixtures with no external providers, modules, charts, logins, or Kubernetes clusters. It checks the image's default user and uses the caller's numeric UID and GID to verify writable bind mounts and host ownership. The mount check assumes a local daemon without Linux user-namespace remapping.

The scanner tests cover an Azure Storage network-rule regression and a generated synthetic token. They discard reports with the temporary workspace. Trivy uses the checks embedded in the image's pinned scanner and gates the storage example at Critical severity.

The Cosign fixture contains a public test key and a fixed signature bundle over a local text file. Its one-time private key was discarded after signing. The test checks the known signature and rejects changed data with the same bundle. It uses local-key verification with the transparency log disabled for the test blob. The release uses its own image-signature policy.
