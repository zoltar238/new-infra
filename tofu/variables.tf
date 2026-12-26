variable "environment" {
  type = string
}

variable "available_locations" {
  type = map(string)
}

variable "pub_keys" {
  type = map(string)
}

variable "bitwarden" {
  type = object({
    api_url         = string
    identity_url    = string
    project_id      = string
    organization_id = string
  })
}

variable "users" {
  type = list(object({
    name   = string
    groups = list(string)
    sshKey = string
  }))
}

variable "ip_range" {
  type = string
}

# Cloudflare
variable "zone_id" {
  type = string
}

variable "nodes" {
  type = map(object({
    role         = string
    server_type  = string
    location     = string
    image        = string
    ipv4_enabled = optional(bool, false)
    ipv6_enabled = optional(bool, false)
    nat_gateway  = optional(bool, false)
    private_ipv4 = string
    labels       = optional(map(string), {})
  }))
}

variable "odoo_base_domain" {
  description = "Base DNS name covered by the shared wildcard certificate (without *.)"
  type        = string
  nullable    = false

  validation {
    condition = length(var.odoo_base_domain) <= 251 && length(split(".", var.odoo_base_domain)) >= 2 && alltrue([
      for label in split(".", var.odoo_base_domain) : can(regex("^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", label))
    ])
    error_message = "Use a lowercase DNS domain without a wildcard or trailing dot."
  }
}

variable "services" {
  description = "Services assigned to infrastructure nodes"
  type = map(object({
    nodes      = list(string)
    version    = optional(string)
    replicas   = optional(number, 1)
    max_memory = optional(string)
    max_cpus   = optional(number)
    domain     = optional(string)

    odoo = optional(object({
      workers = optional(number, 2)
      repos   = optional(map(string), {})
    }))

    traefik = optional(object({
      network   = optional(string, "proxy")
      dashboard = optional(bool, false)
    }))

    wireguard = optional(object({
      subnet              = string
      port                = optional(number, 51820)
      route_all           = optional(bool, false)
      priv_key_secret_id  = string
      peer_keys_secret_id = optional(string)
    }))
  }))

  nullable = false

  validation {
    condition = alltrue([
      for name in keys(var.services) :
      can(regex("^[a-z0-9][a-z0-9_-]*$", name))
    ])
    error_message = "Invalid service name."
  }

  validation {
    condition = alltrue([
      for service in values(var.services) :
      length(service.nodes) > 0 &&
      length(service.nodes) == length(distinct(service.nodes))
    ])
    error_message = "Each service must reference at least one node without duplicates."
  }

  validation {
    condition = alltrue([
      for service in values(var.services) :
      length(compact([
        service.odoo != null ? "odoo" : "",
        service.traefik != null ? "traefik" : "",
        service.wireguard != null ? "wireguard" : ""
      ])) == 1
    ])

    error_message = "Each service must define exactly one application configuration block."
  }

  validation {
    condition = alltrue([
      for service in values(var.services) :
      service.wireguard != null || try(trimspace(service.version) != "", false)
    ])
    error_message = "Odoo and Traefik require a version."
  }

  validation {
    condition = alltrue([
      for service in values(var.services) :
      service.traefik != null ? (
        service.replicas >= 1 && floor(service.replicas) == service.replicas &&
        service.replicas <= length(service.nodes)
      ) : length(service.nodes) == 1 && service.replicas == 1
    ])
    error_message = "Traefik needs one manager per replica. Odoo and WireGuard currently support one node and one replica."
  }
}
