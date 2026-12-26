terraform {
  required_providers {
    hcloud = {
      source  = "hetznercloud/hcloud"
      version = "1.72.0"
    }
    bitwarden-secrets = {
      source  = "bitwarden/bitwarden-secrets"
      version = "1.0.1"
    }
    ansible = {
      version = "1.5.2"
      source  = "ansible/ansible"
    }
    cloudflare = {
      source  = "cloudflare/cloudflare"
      version = "5.30.0"
    }
  }
}

provider "cloudflare" {}

provider "bitwarden-secrets" {
  identity_url    = var.bitwarden.identity_url
  api_url         = var.bitwarden.api_url
  organization_id = var.bitwarden.project_id
}

provider "hcloud" {
  poll_interval = "1000ms"
  token         = data.bitwarden-secrets_secret.hetzner_token.value
}

