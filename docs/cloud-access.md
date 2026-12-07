# Cloud access

Start local review from a fresh container with only the checkout mounted. Project code, plugins, Terraform providers, and Ansible playbooks can execute with the permissions you provide. Review untrusted contributions in a separate session from authenticated work.

For interactive use, keep a separate named volume for each provider. Each volume contains that provider's CLI home, including cached sessions. Mount only the one needed. Docker volumes are local persistent storage and can be read by a person or process controlling the Docker engine. A plain `docker run --rm` without these mounts starts with fresh configuration. The examples assume a trusted local image; replace it with a verified release digest when using Docker Hub.

| Provider | Start the session from the host | Sign in, then inspect identity inside the container |
| --- | --- | --- |
| Azure | `docker run --rm -it --mount type=volume,src=mct-azure-home,dst=/home/toolbox multicloud-toolbox:dev` | `az login --use-device-code`, then `az account show --query '{subscription:name,user:user.name}'` |
| AWS | `docker run --rm -it --mount type=volume,src=mct-aws-home,dst=/home/toolbox multicloud-toolbox:dev` | Use `aws configure sso --profile work --use-device-code --no-browser` with your organization's IAM Identity Center details, then `aws sts get-caller-identity --profile work`. For a returning session use `aws sso login --profile work --use-device-code --no-browser`. |
| Google Cloud | `docker run --rm -it --mount type=volume,src=mct-gcp-home,dst=/home/toolbox multicloud-toolbox:dev` | `gcloud auth login --no-launch-browser`, then `gcloud auth list --filter=status:ACTIVE --format='value(account)'`. This lists the configured active account. An authorized `gcloud projects describe PROJECT_ID` additionally checks service access. |

Follow your organization's sign-in policy. Cloud account identifiers and identity output belong in your session. Keep them out of issues and pilot evidence.

For CI, use your platform's short-lived identity for the specific provider, expose its credentials only to trusted jobs, and destroy ephemeral workspaces afterward. The toolbox accepts standard CLI configuration. Publishing a toolbox image requires only registry authority; the local image tests run without cloud identities. Refer to the upstream instructions for sign-in requirements. [Azure CLI](https://learn.microsoft.com/cli/azure/authenticate-azure-cli-interactively) · [AWS IAM Identity Center](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html) · [Google Cloud CLI](https://cloud.google.com/sdk/docs/authorizing)
