# Image release

The `Toolbox release` workflow builds a candidate from a protected `vX.Y.Z` Git tag. The first `release` environment approval authorizes publication of source and the signed candidate. The second approval promotes that digest to the immutable Docker Hub version tag after the host checks and field pilot.

## Configure release access

1. Verify the GitHub `main` and `v*` rules, required `release` reviewers, disabled administrative bypass, and the environment's tag-only policy. The sole maintainer can approve each job for a solo repository. A repository with a second maintainer can enable prevention of self-review. Confirm both architecture checks pass for the reviewed commit. [Repository setup](../infra/README.md)
2. Verify Docker Hub immutability for `vX.Y.Z`, `candidate-vX.Y.Z`, and content-addressed `stage-*` tags. Keep Cosign's registry metadata tags outside those patterns. Set `DOCKERHUB_NAMESPACE=saleh90`, `DOCKERHUB_REPOSITORY=multicloud-toolbox`, and `DOCKERHUB_USERNAME` to the credential owner. Add `DOCKERHUB_TOKEN` as an environment secret with read and write access. A personal PAT has its account's repository access, so the environment reviewers also govern when that credential can run. [Docker Hub immutable tags](https://docs.docker.com/docker-hub/repos/manage/hub-images/immutable-tags/)
3. Have the maintainer record redistribution decisions for the exact Git tag and revision in a public GitHub issue or discussion. Include the upstream terms and authority for Azure CLI, Google Cloud CLI, and every other component, and publish additional required notices and corresponding source before approval. Set the environment variable `REDISTRIBUTION_REVIEW_URL` to the public record. The workflow checks that the review is publicly reachable. Reviewers check the substance, version, and coverage themselves.

## Publish the candidate

1. A designated tagger pushes an approved stable SemVer Git tag for a reviewed `main` commit. `Build, test and scan` uses native `ubuntu-24.04` and `ubuntu-24.04-arm` runners. It builds and tests each archive's exact platform manifest, checks its SPDX SBOM and SLSA provenance descriptors, scans the image, and collects exact Ubuntu sources and notices for the shipped base and final image. The scan blocks a fixable HIGH or CRITICAL vulnerability and an end-of-life base. The full Trivy report retains unfixed findings for reviewer judgment.
2. Review the Git tag and commit, each architecture receipt and full scan report, and the redistribution record. Approve **Publish tested candidate** when those checks pass. The job uploads the Ubuntu archives and receipts to a public GitHub prerelease, verifies their SHA-256 values and anonymous access, then pushes the tested OCI archives. It combines the platform manifests and attestation descriptors, signs the index by digest, verifies the signature, and publishes `candidate-vX.Y.Z`.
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
2. Give the `release` reviewer the exact candidate digest, host checks, pilot results, and links to the workflow evidence and source archives. Approve **Promote after pilot approval** after the evidence passes. It verifies the public Ubuntu assets and candidate signature, adds `vX.Y.Z` to the exact candidate index, and checks the stable tag's digest. The GitHub prerelease remains the source archive location.
3. Distribute the verified index digest and version from the stable job summary. Consumers can use the same verification command with that digest. Keep the source archives available alongside the released images.

## Recover a failed run

- Use **Re-run failed jobs** on the original run. This preserves completed build jobs and uses the recorded candidate. Existing stage, candidate, and stable tags are accepted when their digests match, and a verified signature is reused. Preserve the original run and source assets while diagnosing a failure. The OCI artifacts are retained for 14 days.
- If a registry tag or published source asset resolves to different content, stop and investigate the recorded tag, commit, run, and digests. For changed binaries, start with a reviewed new Git version and repeat the checks. A recovery pull uses the previous verified version's digest and its corresponding Git tag identity.
