mock_provider "github" {
  override_during = plan

  mock_data "github_user" {
    defaults = {
      id    = "1001"
      login = "SalehElnagar"
    }
  }
}

mock_provider "docker" {}

run "reject_personal_repository_creation_under_other_login" {
  command = plan

  override_data {
    target = data.github_user.operator[0]
    values = { login = "different-personal-owner" }
  }

  expect_failures = [github_repository.toolbox]
}

run "solo_owner_can_approve_protected_releases" {
  command = plan

  assert {
    condition = (
      !github_repository_environment.release.can_admins_bypass &&
      !github_repository_environment.release.prevent_self_review &&
      contains(one(github_repository_environment.release.reviewers).users, 1001) &&
      github_repository_environment_deployment_policy.release_tags.tag_pattern == "v*"
    )
    error_message = "The sole owner must be able to approve tag deployments without an admin bypass."
  }

  assert {
    condition = (
      one(one(one(github_repository_ruleset.main).rules).pull_request).required_approving_review_count == 0 &&
      !one(one(one(github_repository_ruleset.main).rules).pull_request).require_last_push_approval &&
      length(one(one(one(github_repository_ruleset.main).rules).required_status_checks).required_check) == 2
    )
    error_message = "A solo maintainer must be able to squash a pull request once both required architecture checks pass."
  }
}

run "bootstrap_leaves_publication_gated" {
  command = plan

  variables {
    bootstrap_empty_repository = true
  }

  assert {
    condition = (
      length(github_branch_default.main) == 0 &&
      length(github_repository_ruleset.main) == 0 &&
      github_repository_ruleset.release_tag_immutability.enforcement == "active" &&
      length(one(github_repository_environment.release.reviewers).users) > 0
    )
    error_message = "Seeding an empty repository may defer main settings while keeping tag immutability and release approval active."
  }
}

run "additional_maintainer_can_enforce_independent_review" {
  command = plan

  variables {
    require_independent_review = true
    release_reviewer_logins    = ["other-maintainer"]
  }

  assert {
    condition = (
      github_repository_environment.release.prevent_self_review &&
      one(one(one(github_repository_ruleset.main).rules).pull_request).required_approving_review_count == 1
    )
    error_message = "Enabling independent review must require a separate reviewer for pull requests and releases."
  }
}

run "immutable_image_tags_leave_signature_metadata_writable" {
  command = plan

  assert {
    condition = docker_hub_repository.toolbox.immutable_tags_settings.enabled && alltrue([
      for tag in ["v1.2.3", "candidate-v1.2.3", format("stage-%064x", 0)] : anytrue([
        for rule in docker_hub_repository.toolbox.immutable_tags_settings.rules : can(regex(rule, tag))
      ])
      ]) && !anytrue([
      for rule in docker_hub_repository.toolbox.immutable_tags_settings.rules : can(regex(rule, format("sha256-%064x.sig", 0)))
    ])
    error_message = "Require immutable tested content and leave Cosign signature metadata writable."
  }
}
