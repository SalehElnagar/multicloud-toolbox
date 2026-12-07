# Image release

The `Toolbox release` workflow builds a candidate from a protected `vX.Y.Z` Git tag. The first `release` environment approval authorizes publication of source and the signed candidate. The second approval promotes that digest to the immutable Docker Hub version tag after the host checks and field pilot.

Changes to the release scripts or this workflow run a read-only pull request rehearsal on both native architectures. It exercises the same build, scan, source collection and receipt generation as a tag. The pull request retains audit evidence and skips registry publishing, signing, and uploading the image archive. Check both rehearsal jobs before creating a protected version tag.

## Configure release access

1. Verify the GitHub `main` and `v*` rules, required `release` reviewers, disabled administrative bypass, and the environment's tag-only policy. The sole maintainer can approve each job for a solo repository. A repository with a second maintainer can enable prevention of self-review. Confirm both architecture checks pass for the reviewed commit. [Repository setup](../infra/README.md)
2. Verify Docker Hub immutability for `vX.Y.Z`, `candidate-vX.Y.Z`, and content-addressed `stage-*` tags. Keep Cosign's registry metadata tags outside those patterns. Set `DOCKERHUB_NAMESPACE=saleh90`, `DOCKERHUB_REPOSITORY=multicloud-toolbox`, and `DOCKERHUB_USERNAME` to the credential owner. Add `DOCKERHUB_TOKEN` as an environment secret with read and write access. A personal PAT has its account's repository access, so the environment reviewers also govern when that credential can run. [Docker Hub immutable tags](https://docs.docker.com/docker-hub/repos/manage/hub-images/immutable-tags/)
3. Set the environment variable `REDISTRIBUTION_REVIEW_URL` to the public redistribution issue in this repository. Fill in the release-specific record after both build jobs finish. The issue and the protected environment approval serve separate purposes. The issue records the evidence and decision. The environment approval authorizes publication.

## Publish the candidate

1. A designated tagger pushes an approved stable SemVer Git tag for a reviewed `main` commit. `Build, test and scan` uses native `ubuntu-24.04` and `ubuntu-24.04-arm` runners. It tests each archive's exact platform manifest, verifies the SHA-256 and platform subject of its BuildKit SPDX statement, and checks for SLSA provenance. The job inventories the tested image and collects exact Ubuntu sources for the base and final layers, bundled vendor source and notices, and Go component evidence. It verifies the Bicep launcher and checks for absence of the compiled payload without invoking the first-use download. The Trivy gate blocks fixable HIGH or CRITICAL findings and an end-of-life base. The full scan report and redistribution evidence are uploaded even when a gate fails.
2. Review the full scan and redistribution evidence for both architectures. Complete the redistribution record below, then approve **Publish tested candidate** after the evidence supports publication. The job checks the review, verifies each source archive and part by SHA-256, publishes the source and notices to a GitHub prerelease, and checks anonymous download access for every part. It then pushes the tested OCI archives, combines the platform manifests and attestations, signs the index by digest, verifies the signature, and publishes `candidate-vX.Y.Z`.
3. Copy the `Pilot image` reference from the candidate job summary. Verify it by digest before running it. Use the actual Git version and reported digest in the example below.

```bash
VERSION=v1.2.3
TOOLBOX='docker.io/saleh90/multicloud-toolbox@sha256:REPLACE_WITH_VERIFIED_INDEX_DIGEST'
cosign verify \
  --certificate-identity "https://github.com/SalehElnagar/multicloud-toolbox/.github/workflows/release.yml@refs/tags/$VERSION" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  "$TOOLBOX" && docker pull "$TOOLBOX"
```

Use Cosign v3 and retain normal Sigstore verification of the certificate, signature, and transparency-log evidence. This signature verifies the release workflow's identity and the digest. The GitHub approval and stable tag record the pilot promotion separately. [Sigstore image verification](https://docs.sigstore.dev/cosign/verifying/verify/)

## Promote the verified digest

1. Run the published digest on Linux and macOS with `bash tests/run.sh "$TOOLBOX"`, and on Windows with Docker Desktop in Linux container mode using `./tests/smoke.ps1 -Image $env:TOOLBOX`. Record the actual host version, architecture, and result. Complete the field pilot and its acceptance checks against the same digest. [Host tests](../tests/README.md) · [Field pilot](../docs/pilot.md)
2. Give the `release` reviewer the exact candidate digest, host checks, pilot results, and links to the workflow evidence and source archives. Approve **Promote after pilot approval** after the evidence passes. It verifies the public source and notice assets and candidate signature, adds `vX.Y.Z` to the exact candidate index, and checks the stable tag's digest. The GitHub prerelease remains the source archive location.
3. Distribute the verified index digest and version from the stable job summary. Consumers can use the same verification command with that digest. Keep the source archives available alongside the released images.

## Record the redistribution decision

Download the `redistribution-evidence-*` artifacts from the release run. Review both platform receipts and the collector reports for component coverage, applicable terms, and exact source and notice obligations. A failed Trivy check, a collector error, an identity mismatch, or missing required source material blocks the build. An environment approval cannot clear those failures.

A maintainer writes the decision in a public issue in this repository. Link upstream terms and any additional source, notice, or permission evidence for this release. Include one JSON code block in the issue body with the exact values from the build. This example shows the format. Replace all example values with observed evidence.

```json
{
  "decision": "approve-redistribution",
  "tag": "v1.2.3",
  "commit": "FULL_COMMIT_SHA_FROM_RECEIPTS",
  "reports": "https://github.com/OWNER/REPOSITORY/actions/runs/RUN_ID",
  "platforms": {
    "amd64": "sha256:AMD64_PLATFORM_DIGEST_FROM_RECEIPT",
    "arm64": "sha256:ARM64_PLATFORM_DIGEST_FROM_RECEIPT"
  },
  "receipt_digests": {
    "amd64": "sha256:AMD64_HASH_FROM_RECEIPT_DIGEST_TXT",
    "arm64": "sha256:ARM64_HASH_FROM_RECEIPT_DIGEST_TXT"
  },
  "resolutions": [
    {
      "ids": ["ID_FROM_REVIEW_ISSUES_JSON"],
      "disposition": "fulfilled",
      "rationale": "Describe how the evidence fulfills this exact obligation.",
      "evidence": "https://example.com/EXACT_PUBLIC_EVIDENCE"
    }
  ]
}
```

Copy both hashes from `receipt-digest.txt` for the exact build artifacts you reviewed. Use `fulfilled` for an obligation supported by the linked evidence, or `not-applicable` with the reason and supporting terms for this distribution. Include every unique ID from both `review-issues.json` files once. One decision can cover several IDs when the same rationale and evidence apply. Use `"resolutions": []` when there are no review items. Leave the candidate pending when the evidence remains incomplete. The workflow checks the record and link reachability. The reviewer is responsible for deciding whether the evidence satisfies the component terms.

## Retrieve source and notices

Download `source-receipt.json` and the parts for the target architecture from the release page. The receipt records the Git revision, OCI index and platform manifests, SPDX checksum, archive SHA-256, and each part's name, size, and SHA-256. Parts are at most 1 GiB. [GitHub release asset limits](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases#storage-and-bandwidth-quotas)

From the download directory, use Bash and jq to check the parts and join them in receipt order. This example uses GNU `sha256sum`. On macOS, substitute `shasum -a 256`.

```bash
set -euo pipefail
ARCH=amd64
archive=$(jq -er --arg arch "$ARCH" '.images[] | select(.arch == $arch) | .source_archive.name' source-receipt.json)
jq -er --arg arch "$ARCH" '
  .images[] | select(.arch == $arch) | .source_archive.parts[] | "\(.sha256)  \(.name)"
' source-receipt.json | sha256sum --check
jq -er --arg arch "$ARCH" '
  .images[] | select(.arch == $arch) | .source_archive.parts[].name
' source-receipt.json | while IFS= read -r part; do cat "$part"; done > "$archive"
jq -er --arg arch "$ARCH" '
  .images[] | select(.arch == $arch) | .source_archive | "\(.sha256)  \(.name)"
' source-receipt.json | sha256sum --check
```

## Recover a failed run

- Use **Re-run failed jobs** on the original run. This preserves completed build jobs and uses the recorded candidate. Existing stage, candidate, and stable tags are accepted when their digests match, and a verified signature is reused. A draft created by that run can resume uploading its missing assets if the metadata and existing asset digests still match. Preserve the original run and source assets while diagnosing a failure. The OCI archives and source parts are retained for 14 days. Redistribution and scan evidence is retained for 30 days.
- If a registry tag or published source asset resolves to different content, stop and investigate the recorded tag, commit, run, and digests. For changed binaries, start with a reviewed new Git version and repeat the checks. A recovery pull uses the previous verified version's digest and its corresponding Git tag identity.
