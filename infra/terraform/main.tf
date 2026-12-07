locals {
  project_description    = "Multi-architecture container with Azure, AWS, Google Cloud and infrastructure tooling"
  release_tag_pattern    = "v*"
  required_status_checks = ["Build and test (amd64)", "Build and test (arm64)"]
  github_actions_app_id  = 15368

  release_reviewers    = coalesce(var.release_reviewer_logins, toset([var.github_owner]))
  release_taggers      = coalesce(var.release_tagger_logins, toset([var.github_owner]))
  release_reviewer_ids = [for login in local.release_reviewers : tonumber(data.github_user.release_maintainer[login].id)]
}

data "github_user" "release_maintainer" {
  for_each = setunion(local.release_reviewers, local.release_taggers)

  username = each.key
}

data "github_user" "operator" {
  count = var.github_owner_is_organization ? 0 : 1

  username = ""
}

data "github_organization" "owner" {
  count = var.github_owner_is_organization ? 1 : 0

  name         = var.github_owner
  summary_only = true
}

resource "github_repository" "toolbox" {
  name                   = var.github_repository_name
  description            = local.project_description
  visibility             = "public"
  has_issues             = true
  allow_merge_commit     = false
  allow_rebase_merge     = false
  allow_squash_merge     = true
  delete_branch_on_merge = true
  auto_init              = false

  lifecycle {
    prevent_destroy = true

    # GitHub's personal repository create API uses the authenticated account.
    precondition {
      condition = var.github_owner_is_organization ? (
        lower(data.github_organization.owner[0].login) == lower(var.github_owner)
        ) : (
        lower(data.github_user.operator[0].login) == lower(var.github_owner)
      )
      error_message = "The current credentials must match the configured personal repository owner, or the configured owner must be an existing GitHub organization."
    }
  }
}

resource "github_branch_default" "main" {
  count = var.bootstrap_empty_repository ? 0 : 1

  repository = github_repository.toolbox.name
  branch     = "main"
}

resource "github_repository_ruleset" "main" {
  count = var.bootstrap_empty_repository ? 0 : 1

  repository  = github_repository.toolbox.name
  name        = "Protect main"
  target      = "branch"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["refs/heads/${github_branch_default.main[0].branch}"]
      exclude = []
    }
  }

  rules {
    deletion                = true
    non_fast_forward        = true
    required_linear_history = true

    pull_request {
      allowed_merge_methods             = ["squash"]
      dismiss_stale_reviews_on_push     = var.require_independent_review
      require_last_push_approval        = var.require_independent_review
      required_approving_review_count   = var.require_independent_review ? 1 : 0
      required_review_thread_resolution = true
    }

    required_status_checks {
      strict_required_status_checks_policy = true

      dynamic "required_check" {
        for_each = toset(local.required_status_checks)
        content {
          context        = required_check.value
          integration_id = local.github_actions_app_id
        }
      }
    }
  }
}

resource "github_repository_ruleset" "release_tag_creation" {
  repository  = github_repository.toolbox.name
  name        = "Restrict version tag creation"
  target      = "tag"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["refs/tags/${local.release_tag_pattern}"]
      exclude = []
    }
  }

  dynamic "bypass_actors" {
    for_each = local.release_taggers
    content {
      actor_id    = tonumber(data.github_user.release_maintainer[bypass_actors.value].id)
      actor_type  = "User"
      bypass_mode = "always"
    }
  }

  rules {
    creation = true
  }
}

resource "github_repository_ruleset" "release_tag_immutability" {
  repository  = github_repository.toolbox.name
  name        = "Protect published version tags"
  target      = "tag"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["refs/tags/${local.release_tag_pattern}"]
      exclude = []
    }
  }

  rules {
    update   = true
    deletion = true
  }
}

resource "docker_hub_repository" "toolbox" {
  namespace   = var.dockerhub_namespace
  name        = var.dockerhub_repository_name
  description = local.project_description
  private     = false

  immutable_tags_settings = {
    enabled = true
    rules = [
      "^(candidate-)?v(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$",
      "^stage-[0-9a-f]{64}$",
    ]
  }

  lifecycle {
    prevent_destroy = true
  }
}
