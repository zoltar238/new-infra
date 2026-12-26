resource "hcloud_server" "nodes" {
  for_each = var.nodes

  name        = each.key
  image       = each.value.image
  server_type = each.value.server_type
  location    = each.value.location

  labels = merge(each.value.labels, {
    role = each.value.role
  })

  delete_protection  = true
  rebuild_protection = true

  ssh_keys = values(hcloud_ssh_key.main)[*].id

  public_net {
    ipv4_enabled = each.value.ipv4_enabled
    ipv4 = each.value.ipv4_enabled ? (
      hcloud_primary_ip.primary_ips[each.key].id
    ) : null

    ipv6_enabled = each.value.ipv6_enabled
  }

  network {
    subnet_id = hcloud_network_subnet.priv_subnet.id
    ip        = each.value.private_ipv4
  }

  user_data = templatefile("${path.module}/cloud-init.yaml", {
    ssh_public_key    = var.pub_keys["ansible"]
    nat_gateway       = each.value.nat_gateway
    private_interface = local.private_interface
    private_ipv4      = each.value.private_ipv4
    subnet            = var.ip_range
    gateway           = local.private_gateway
  })

  lifecycle {
    ignore_changes = [
      ssh_keys
    ]
  }
}
