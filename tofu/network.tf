resource "hcloud_primary_ip" "primary_ips" {
  for_each = {
    for name, node in var.nodes :
    name => node
    if node.ipv4_enabled
  }

  name        = "${each.key}-primary-ip"
  type        = "ipv4"
  location    = each.value.location
  auto_delete = false
  labels      = each.value.labels
}

resource "hcloud_network" "priv_network" {
  name              = "priv_network"
  ip_range          = var.ip_range
  delete_protection = true
}

resource "hcloud_network_subnet" "priv_subnet" {
  type         = "cloud"
  network_id   = hcloud_network.priv_network.id
  network_zone = "eu-central"
  ip_range     = var.ip_range
}

# Private-only servers use the NAT gateway for Internet access.
resource "hcloud_network_route" "private_internet" {
  network_id  = hcloud_network.priv_network.id
  destination = "0.0.0.0/0"

  gateway = one(
    hcloud_server.nodes[local.nat_gateway].network
  ).ip
}
