locals {
  private_interface = "enp7s0"
  private_gateway   = cidrhost(var.ip_range, 1)

  nat_gateway = one([
    for name, node in var.nodes :
    name if node.nat_gateway
  ])
}
