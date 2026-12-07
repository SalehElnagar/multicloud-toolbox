# Multi-cloud toolbox

Run Azure, AWS, Google Cloud, infrastructure, Kubernetes, and security commands from the same Linux container on your laptop and in CI. Start an interactive Bash session or pass a tool and its arguments directly to Docker. The default user is unprivileged. Local review needs a Docker runtime and a checkout. Cloud sign-in is optional.

**Release status.** The source is available for evaluation. The first Docker Hub candidate is held by the [security scan](SECURITY.md#initial-candidate-scan) and [component distribution review](docs/distribution.md).

## Run from source

From this repository, build the local image once. Docker Engine on Linux and Docker Desktop in **Linux containers** mode on macOS or Windows can build it. The release targets are Linux AMD64 and ARM64.

```sh
docker build -t multicloud-toolbox:dev .
docker run --rm multicloud-toolbox:dev terraform version
```

Open a shell with the current checkout mounted **read-only** at `/workspace`. On Linux, if your checkout is private to a user with a UID other than 1000, add `--user "$(id -u):$(id -g)" --env HOME=/tmp` before the image name so the process can read it. Choose the command for your host shell.

**Bash or zsh**

```sh
docker run --rm -it --mount "type=bind,source=$PWD,target=/workspace,readonly" multicloud-toolbox:dev
```

**PowerShell**

```powershell
docker run --rm -it --mount "type=bind,source=$((Get-Location).Path),target=/workspace,readonly" multicloud-toolbox:dev
```

For a one-shot check from the toolbox checkout, replace the interactive shell with a tool. This example renders a Helm chart, writes the manifest to standard output, and passes the tool's exit status to Docker.

```sh
docker run --rm --network none --mount "type=bind,source=$PWD,target=/workspace,readonly" multicloud-toolbox:dev helm template demo /workspace/examples/helm
```

On Linux, when a tool needs to write files, grant write access only to the intended directory. This example gives the process the host user's file ownership and a temporary home.

```sh
mkdir -p output
docker run --rm --user "$(id -u):$(id -g)" --env HOME=/tmp \
  --mount "type=bind,source=$PWD/output,target=/output" \
  --mount "type=bind,source=$PWD,target=/workspace,readonly" \
  multicloud-toolbox:dev bash -c 'helm template demo /workspace/examples/helm > /output/rendered.yaml'
```

## Choose a workflow

| Job | Commands available |
| --- | --- |
| Inspect provider settings and identity | `az`, `aws`, `gcloud` |
| Review infrastructure or run a playbook | `terraform`, `tofu`, `ansible-playbook`, `bicep` |
| Render or inspect workloads | `helm`, `kubectl`, Azure `kubelogin`, `gke-gcloud-auth-plugin`, `aws eks get-token` |
| Review a change or verify an artifact | `trivy`, `gitleaks`, `cosign` |
| Use a shell, repository or network client | Bash, Git, GitHub CLI, curl, jq, yq, dig, OpenSSL |

Run `make validate` to build the image for the current Docker engine and exercise the local workflow fixtures. The release workflow additionally targets both architectures. Project-specific Terraform providers, Ansible collections, Bicep registry modules, Helm dependencies, or fresh vulnerability databases can require separate downloads. Pin them with the project that uses them.

The release destination is `docker.io/saleh90/multicloud-toolbox`. After publication, use `docker.io/saleh90/multicloud-toolbox@sha256:<published-index-digest>` in place of the local tag. The same digest selects the appropriate architecture on each machine. The maintainer's release procedure includes publisher verification; see the [release directory](release/).

[Cloud sign-in](docs/cloud-access.md) · [Pilot benchmark](docs/pilot.md) · [Infrastructure](infra/) · [Distribution terms](docs/distribution.md) · [Contribution guide](CONTRIBUTING.md) · [Security policy](SECURITY.md)

The Apache-2.0 [license](LICENSE) covers the project's own files. The packaged software retains its upstream licenses.
