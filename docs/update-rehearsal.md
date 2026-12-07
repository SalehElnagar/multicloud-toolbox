# Local update and rollback rehearsal

The toolbox smoke suite passed on yq v4.54.2, after switching to v4.54.3, and after switching back to v4.54.2. A YAML stream that references an anchor from an earlier document returned its value twice on v4.54.3, which confirmed the update. Switching back restored the original parser error.

## Images tested

Observed from 2026-12-07T03:43:39Z to 2026-12-07T03:43:56Z on Docker Desktop for macOS with Docker client 29.4.3, Engine 29.6.2 and Buildx v0.35.0-desktop.2. Both images ran natively as `linux/arm64`.

| Phase | yq | Immutable local Docker reference | Docker-reported image bytes | Smoke suite | YAML alias probe |
| --- | --- | --- | ---: | --- | --- |
| Prior candidate | v4.54.2 | `sha256:9e5fd38557385271aed6bad484c119611a316f8e114e26095b617ec77d37db71` | 827,652,127 | Pass | Exit 1, unknown anchor after first value |
| Update candidate | v4.54.3 | `sha256:eadd341b5fc71403427926d091d91eb5009dddf3e8e352b1d14bfa5afaa7cd23` | 821,931,748 | Pass | Exit 0, both values resolved |
| Rollback | v4.54.2 | Prior candidate ID, reused | 827,652,127 | Pass | Exit 1, same output as the initial prior run |

The prior candidate is a rehearsal-only derivative of the update candidate. Its image layers include the current version of every other tool. A scratch Dockerfile pinned the local candidate index and added one `COPY` layer at `/usr/local/bin/yq`. Docker inspection confirmed identical runtime configuration and underlying layers. The prior candidate therefore retains the original binary in a lower layer, so the size difference describes the rehearsal overlay. The installed v4.54.2 binary matched the SHA-256 `bd44211dcd29a5f0eb701d4b7eb5ccd0cfff3bd3966cb4f7f9bd5b13701d997e`. The installed v4.54.3 binary matched the pinned artifact hash. [Artifact lock](../image/artifacts.tsv) · [Upstream v4.54.2 release metadata](https://api.github.com/repos/mikefarah/yq/releases/tags/v4.54.2)

The updated ARM64 manifest was `sha256:873090aa4a302ca904cfaf4a16798a0e16287df3a1e96997963c2546bb31797f`. Docker resolved that platform through the locally loaded index shown in the table. A published multi-platform index digest is a separate release value that requires registry readback. The checkout fingerprint was `19a9c9686e4ef2692c981407c07d225fce9e7749189f3edc0d79d851b6c5e012`, the SHA-256 of a path-sorted list of file hashes covering `Dockerfile`, `image/`, `tests/` and `examples/`. Each line lists the file SHA-256, two spaces and its repository-relative path, followed by a newline. The fingerprint and ARM64 manifest matched before and after the run.

## Repeat the switch locally

Use the two immutable references from the table in a Docker context that still has the rehearsal images. Run the same smoke suite from the repository root in all three phases. [Smoke suite](../tests/run.sh)

```bash
prior='sha256:9e5fd38557385271aed6bad484c119611a316f8e114e26095b617ec77d37db71'
current='sha256:eadd341b5fc71403427926d091d91eb5009dddf3e8e352b1d14bfa5afaa7cd23'
for image in "$prior" "$current" "$prior"; do
  bash tests/run.sh "$image" || break
  probe_status=0
  printf '%s\n' 'profile: &profile staging' '---' 'profile: *profile' |
    docker run --rm --pull=never --network=none -i "$image" yq 'explode(.) | .profile' - ||
    probe_status=$?
  printf 'Alias probe exit %s\n' "$probe_status"
done
```

The first and third probes should print `staging` once, emit an unknown-anchor error and return exit 1. The middle probe should print `staging`, `---` and `staging` on separate lines and return exit 0. [Upstream alias fix](https://github.com/mikefarah/yq/pull/2956)

## Scope

This run covers local ARM64 execution with networking disabled and repository fixtures. It used no cloud credentials. AMD64 rollback, cloud state recovery, and publishing and pulling a registry release still require separate evidence.
