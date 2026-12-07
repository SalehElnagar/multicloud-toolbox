terraform {
  required_version = ">= 1.15.6, < 2.0.0"

  required_providers {
    github = {
      source  = "integrations/github"
      version = "6.13.0"
    }
    docker = {
      source  = "docker/docker"
      version = "0.8.0"
    }
  }
}

provider "github" {
  owner = var.github_owner
}

provider "docker" {}
