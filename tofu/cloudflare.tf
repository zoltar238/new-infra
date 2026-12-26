resource "cloudflare_dns_record" "tenant_dns_records" {
  for_each = {
    for key, tenant in var.services :
    key => tenant
    if tenant.odoo != null && try(trimspace(tenant.domain), "") != ""
  }

  zone_id = var.zone_id
  name    = each.value.domain
  ttl     = 3600
  type    = "A"
  content = hcloud_primary_ip.primary_ips[local.nat_gateway].ip_address
  proxied = false
  comment = "DNS record for tenant ${each.key}"
}
