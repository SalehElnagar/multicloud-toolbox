# Rebuilding the Go commands

The four source rows in `image/artifacts.tsv` pin the upstream commit archive and its SHA-256. Each patch here changes only the upstream `go.mod` and `go.sum`. Its sibling `.sha256` file pins the resulting files. The patches ship in the image alongside the artifact manifest and each binary’s Go build information under `/usr/local/share/multicloud-toolbox/`. The image also includes notices collected from the linked module directories.

| Command | Upstream version | Patched dependencies |
| --- | --- | --- |
| Gitleaks | 8.30.1 | klauspost/compress 1.19.2, x/crypto 0.58.0, x/text 0.43.0 |
| kubectl | 1.37.3 | x/net 0.62.0, x/text 0.43.0 |
| Azure kubelogin | 0.2.22 | x/net 0.62.0 |
| OpenTofu | 1.13.11 | go-jose/v4 4.1.6, x/mod 0.41.0, x/net 0.62.0, gRPC 1.83.2 |

The build authenticates modules against the patched sums, checks the module cache and compiles with networking disabled. The Kubernetes build uses the tagged local staging modules from its source tree and sets the reported Git tree state to `dirty`. Gitleaks retains its release regex engine and built-in rules. OpenTofu retains the release version and the upstream default for third-party builds.

When upgrading a command, check the new upstream dependency versions first. Refresh the patch against its exact archive with the pinned Go toolchain, then regenerate the hashes of `go.mod` and `go.sum`. Run the toolbox smoke suite and a fresh image vulnerability scan for each target architecture.
