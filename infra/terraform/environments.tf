resource "github_repository_environment" "release" {
  repository          = github_repository.toolbox.name
  environment         = "release"
  can_admins_bypass   = false
  prevent_self_review = var.require_independent_review

  reviewers {
    users = local.release_reviewer_ids
  }

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }
}

resource "github_repository_environment_deployment_policy" "release_tags" {
  repository  = github_repository.toolbox.name
  environment = github_repository_environment.release.environment
  tag_pattern = local.release_tag_pattern
}

resource "github_actions_environment_variable" "release" {
  for_each = {
    DOCKERHUB_NAMESPACE  = var.dockerhub_namespace
    DOCKERHUB_REPOSITORY = var.dockerhub_repository_name
    DOCKERHUB_USERNAME   = coalesce(var.dockerhub_publish_username, var.dockerhub_namespace)
  }

  repository    = github_repository.toolbox.name
  environment   = github_repository_environment.release.environment
  variable_name = each.key
  value         = each.value
}

resource "github_repository_environment" "terraform_state" {
  count = var.enable_azure_state_environment ? 1 : 0

  repository          = github_repository.toolbox.name
  environment         = "terraform-state"
  can_admins_bypass   = false
  prevent_self_review = var.require_independent_review

  reviewers {
    users = local.release_reviewer_ids
  }

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }
}

resource "github_repository_environment_deployment_policy" "terraform_state_main" {
  count = var.enable_azure_state_environment ? 1 : 0

  repository     = github_repository.toolbox.name
  environment    = github_repository_environment.terraform_state[0].environment
  branch_pattern = "main"
}
