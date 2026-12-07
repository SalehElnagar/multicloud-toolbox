# Contributing

1. Open an issue describing a repeatable engineering job, a sample input, the expected output and why an existing bundled tool does not cover it. For a version bump, link the upstream release, security advisory or integration breakage.
2. Check upstream binaries or packages on Linux AMD64 and ARM64, verify their provenance and record the applicable notices and source obligations. Update the lock data for both architectures. Keep the base image, package versions and external action references pinned.
3. Add a small public fixture and one behavioral check with a useful failure message. Use synthetic values. A static check should run with the network disabled when its necessary inputs are present. Avoid ambient host credentials or a Docker engine socket inside the toolbox.
4. Run `make validate`. Record the engine architecture and version and the commands actually exercised. For a tool update, compare the old and new outputs on the same fixture. Cross-platform CI and host-specific checks are recorded separately.
5. Submit a pull request with the size impact, dependency/license changes, test results and any changes a consumer must make. Releases use new version tags. A consumer can return to the previous reviewed digest without changing their workspace configuration.
