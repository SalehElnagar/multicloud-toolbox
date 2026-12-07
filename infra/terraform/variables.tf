variable "github_owner" {
  description = "Existing GitHub user or organization that will own the public repository."
  type        = string
  default     = "SalehElnagar"
}

variable "github_owner_is_organization" {
  description = "Set true only when managing the repository under a GitHub organization."
  type        = bool
  default     = false
}

variable "github_repository_name" {
  description = "Name of the public GitHub repository."
  type        = string
  default     = "multicloud-toolbox"
}

variable "bootstrap_empty_repository" {
  description = "Temporarily skip the main branch settings while seeding a new empty repository."
  type        = bool
  default     = false
}

variable "release_reviewer_logins" {
  description = "GitHub user logins for release approvals. Defaults to the personal repository owner."
  type        = set(string)
  default     = null

  validation {
    condition = var.release_reviewer_logins == null ? true : length(var.release_reviewer_logins) >= 1 && length(var.release_reviewer_logins) <= 6 && alltrue([
      for login in var.release_reviewer_logins : trimspace(login) != ""
    ])
    error_message = "Provide one to six GitHub user logins."
  }
}

variable "release_tagger_logins" {
  description = "GitHub user logins allowed to create v* tags. Defaults to the personal repository owner."
  type        = set(string)
  default     = null

  validation {
    condition = var.release_tagger_logins == null ? true : length(var.release_tagger_logins) >= 1 && alltrue([
      for login in var.release_tagger_logins : trimspace(login) != ""
    ])
    error_message = "Provide at least one GitHub user login."
  }
}

variable "require_independent_review" {
  description = "Require a second person to approve PRs and restrict deployment self-review. Enable when eligible maintainers are available."
  type        = bool
  default     = false

  validation {
    condition = !var.require_independent_review || anytrue([
      for login in coalesce(var.release_reviewer_logins, toset([var.github_owner])) : lower(login) != lower(var.github_owner)
    ])
    error_message = "Provide an additional maintainer in release_reviewer_logins to enable independent review."
  }
}

variable "dockerhub_namespace" {
  description = "Existing Docker Hub organization or personal namespace that will own the public image repository."
  type        = string
  default     = "saleh90"
}

variable "dockerhub_repository_name" {
  description = "Bare name of the public Docker Hub repository."
  type        = string
  default     = "multicloud-toolbox"
}

variable "dockerhub_publish_username" {
  description = "Docker Hub login name for publishing. Defaults to the namespace."
  type        = string
  default     = null
}

variable "enable_azure_state_environment" {
  description = "Create a separate main-only, reviewer-protected environment for future Azure state jobs."
  type        = bool
  default     = false
}
