# Field pilot

**Decision:** continue broadening this image if engineers can independently reproduce a CI finding within ten minutes of a cold pull and teams reuse it on real work. Record actual results before promoting 1.0.

## Two tasks

1. **Reproduce a CI finding.** Use the release candidate to scan the deliberately unsafe [storage template](pilot-case/storage.json). Submit the rule ID, target filename and offending property. After changing the property in a temporary copy, run the check again. The target finding must disappear. This is a file scan. The template stays local.
2. **Check a missing cluster helper.** A public database-restore workflow required an extra kubelogin setup step after an RBAC change. Inspect a fresh environment for the AKS credential helper and show that it can start without logging in. The pilot tests this prerequisite only. The historical PR is evidence of a missing-dependency problem and provides no measurement of time saved by this toolbox. [Original PR and diff](https://github.com/DFE-Digital/publish-teacher-training/pull/4033/files)

## Run the comparison

- Recruit six volunteers covering Linux, macOS and Windows with Docker already installed. Ask for a recent example of a tool-version or missing-CLI incident. Use random participant IDs and keep company names and account outputs private.
- Freeze the toolbox commit, candidate index digest, native architecture and scanner rules before runs. Compare the same checkout and task with the participant's usual setup and the [AWS Labs dev container at its comparison revision](https://github.com/awslabs/aws-terraform-dev-container/tree/188ae14c638925c53539e8f49bced75930ab2243). Where an alternative needs additional tools, count the setup time. Use clean disposable environments with no personal cloud or SSH credentials for the comparison.
- Rotate the starting environment across participants. Time from the first pull or setup action until the participant submits the finding. Separately record pull-only time, cached rerun time, any instructions from a facilitator and the compressed native image size. For the alternatives, accept a scanner’s equivalent rule if it identifies the same property and file. Record its native rule ID. Mark a missing tool, timeout or failed task as an outcome.
- Record one row per attempt. Fields are participant ID, host OS/version, CPU, environment and revision, cold/warm, minutes to finding, rule, file, correction confirmed, assistance, and second real-world use. A digest pinned by two different teams on subsequent real changes satisfies the reuse criterion.
- Continue to 1.0 when at least five of six independently finish the primary task in ten minutes including cold pull, two teams repeat use, all supported hosts pass, and a dependency update and rollback rehearsal succeeds. If the existing environment performs as well and teams do not reuse this image, improve the existing project or narrow the toolbox.

## Engineering dry run

On December 6, 2026 (Toronto), both images scanned the same template from a read-only checkout on macOS ARM64 using Docker Desktop, networking disabled and local image layers already present. Trivy in the toolbox reported `AZU-0012`. Checkov in the AWS Labs base dev-container image reported the equivalent `CKV_AZURE_35`. Both detected the defect. The toolbox started `kubelogin --version`; the AWS Labs image returned exit 127 for that command. The comparison used the upstream Dockerfile at the revision above, before optional VS Code features or user customizations.

These results identify a specific convenience for AKS users. They do not measure installation effort, a cold pull, engineer task time or repeat adoption. The six-person pilot remains open.

<details>
<summary>Facilitator check and expected result</summary>

From the project root with the local candidate, or substitute a verified digest:

```sh
docker run --rm --network none --mount "type=bind,source=$PWD,target=/workspace,readonly" multicloud-toolbox:dev trivy config --skip-check-update --skip-version-check --disable-telemetry /workspace/docs/pilot-case
docker run --rm --network none multicloud-toolbox:dev kubelogin --version
```

The storage network ACL rule is `AZU-0012` (also displayed as `AVD-AZU-0012` by some scanners) and the input file is `storage.json`. The offending property is `networkAcls.defaultAction`. Change `Allow` to `Deny` in a temporary copy. Grade the presence or absence of the specified rule; other rules can evolve. A working `kubelogin --version` demonstrates that the expected executable starts, without contacting an Azure service.

</details>
