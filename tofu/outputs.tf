output "pyinfra_inventory" {
  value = {
    globals = {
      ansible_key   = var.pub_keys["ansible"]
      users         = var.users
      bitwarden     = var.bitwarden
      github_secret = "d26879da-3aaa-49d6-91b4-b4fb00f17d1d"

      subnet            = var.ip_range
      gateway           = local.private_gateway
      private_interface = local.private_interface
      dns               = ["1.1.1.1", "9.9.9.9"]
      odoo_base_domain  = var.odoo_base_domain
    }

    nodes = {
      for name, node in var.nodes : name => merge(node, {
        public_ipv4 = node.ipv4_enabled ? hcloud_primary_ip.primary_ips[name].ip_address : null
      })
    }
    services = var.services
  }

  precondition {
    condition = alltrue(flatten([
      for service in values(var.services) : [
        for name in service.nodes :
        try(var.nodes[name].role, "") == (service.odoo != null ? "worker" : service.traefik != null ? "manager" : "standalone")
      ]
    ]))
    error_message = "Assign Odoo to workers, Traefik to managers and WireGuard to a standalone node."
  }

  precondition {
    condition = (
      length([for s in values(var.services) : s if s.traefik != null]) == 1 &&
      length([for s in values(var.services) : s if s.wireguard != null]) == 1 &&
      alltrue([for s in values(var.services) : s.wireguard == null || try(s.nodes[0] == local.nat_gateway && var.nodes[s.nodes[0]].ipv4_enabled, false)])
    )
    error_message = "Expected one Traefik service and one WireGuard service on the public NAT gateway."
  }
}
