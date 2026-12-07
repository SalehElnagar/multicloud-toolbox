# Security policy

Security fixes target the newest released version. Older images are addressable by digest for reproducibility and rollback. Check release notes and advisories before reverting. During the candidate phase, use the newest reviewed candidate.

Use the source repository's **Security → Report a vulnerability** option when enabled. If private reporting is unavailable, use a public issue only to request a private contact channel. Include the affected digest, architecture, tool version, and a minimal synthetic example in the private report. Remove cloud account details, tokens, state, kubeconfigs, and personal information.

Maintainers review dependency and base-image updates weekly. For a vulnerable or compromised artifact, identify affected image digests and architectures, stop promoting them, publish an advisory, rebuild on reviewed inputs and issue a new version. A signature establishes the publisher and artifact identity. Findings can change as new advisories become available.

Before opening an authenticated session, verify the published release with an independent Cosign installation and the release workflow's issuer and identity. Give the container only the workspace and identity required. Access to a host container-engine socket confers substantial host authority. None of the built-in review workflows requires it.

## Initial candidate scan

On December 6, 2026 (Toronto), Trivy 0.77.0 scanned the assembled Linux ARM64 and AMD64 images against the database updated at 2026-12-07 01:06 UTC, filtering for High or Critical findings with a listed upstream fix. Each architecture reported **41 High findings, 0 Critical**. On ARM64 these span 31 distinct advisory IDs. A dependency-level fix can precede a compatible release from the CLI publisher. The release check requires zero findings under this filter.

| Reported component | High findings per architecture |
| --- | ---: |
| Python packages bundled with cloud tooling | 15 |
| Gitleaks | 13 |
| OpenTofu | 6 |
| kubectl and Azure kubelogin | 5 |
| Google Cloud CRC helper and GKE auth plugin | 2 |

The initial ARM64 image had one Critical and 66 High findings. Rebuilding Gitleaks 8.30.1 with Go 1.27.4 and adopting Helm 4.3.3 removed the Critical and 25 High rows. Both architectures passed the functional suite after the changes. The current image remains a source-build candidate for evaluation. Re-run the assembled-image scan when vendor packages or advisory data change. No findings were suppressed.
