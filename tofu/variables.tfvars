environment = "prod"

available_locations = {
  "de_falkenstein"  = "fsn1"
  "de_nuremberg"    = "nbg1"
  "fi_helsinki"     = "hel1"
  "us_ashburn_va"   = "ash"
  "us_hillsboro_or" = "hil"
  "sg_singapore"    = "sin"
}

pub_keys = {
  ansible = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIP55HD5nSkE/mLcn3Xt0Jnbc0ac00mzVtxtAw6phCYXb"
  andrei  = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJ70nKbc3KOv7ooSo8AZLVpWSuid2e8qlKhKjdoDX+hm"
}

bitwarden = {
  api_url         = "https://api.bitwarden.eu"
  identity_url    = "https://identity.bitwarden.eu"
  project_id      = "d8334327-160f-41fe-84e8-b4fa00b65d67"
  organization_id = "852485cd-37ef-4a1d-97c7-b4fa00b61dd7"
}

users = [
  {
    name   = "andrei-pc"
    groups = ["sudo"]
    sshKey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJ70nKbc3KOv7ooSo8AZLVpWSuid2e8qlKhKjdoDX+hm"
  }
]

# Cloudflare
zone_id = "350b545a0b8657a359772768851597b0"

ip_range = "10.0.1.0/24"

nodes = {
  vpn01 = {
    role         = "standalone"
    server_type  = "cx23"
    location     = "nbg1"
    image        = "ubuntu-26.04"
    ipv4_enabled = true
    ipv6_enabled = false
    nat_gateway  = true
    private_ipv4 = "10.0.1.10"

    labels = {
      service = "vpn"
    }
  }

  manager01 = {
    role         = "manager"
    server_type  = "cx23"
    location     = "nbg1"
    image        = "ubuntu-26.04"
    private_ipv4 = "10.0.1.21"
  }

  manager02 = {
    role         = "manager"
    server_type  = "cx23"
    location     = "nbg1"
    image        = "ubuntu-26.04"
    private_ipv4 = "10.0.1.22"
  }

  worker01 = {
    role         = "worker"
    server_type  = "cx23"
    location     = "nbg1"
    image        = "ubuntu-26.04"
    private_ipv4 = "10.0.1.31"
  }

  worker02 = {
    role         = "worker"
    server_type  = "cx23"
    location     = "nbg1"
    image        = "ubuntu-26.04"
    private_ipv4 = "10.0.1.32"
  }
}

odoo_base_domain = "stratekia.dev"

services = {
  vpn = {
    nodes = ["vpn01"]

    wireguard = {
      subnet              = "192.168.24.0/24"
      port                = 49911
      route_all           = false
      priv_key_secret_id  = "c077b1ba-3c3e-4c5e-8091-b4fb00da0dbf"
      peer_keys_secret_id = "4e12232a-68b1-4c53-aed8-b52a00ca08fe"
    }
  }

  traefik = {
    version  = "3.8.3"
    nodes    = ["manager01", "manager02"]
    replicas = 2

    traefik = {
      network   = "proxy"
      dashboard = true
    }
  }
  "ricardo" = {
    nodes      = ["worker01"]
    version    = "19.0-20261123"
    domain     = "ricardo.stratekia.dev"
    max_memory = "4G"
    max_cpus   = 2
    odoo = {
      workers = 2
      repos = {
        "maywi-modules" = "https://github.com/Stratekia/maywi-modules.git"
        "enterprise"    = "https://github.com/Stratekia/odoo-enterprise-modules.git"
      }
    }
  }
  "manolo" = {
    nodes      = ["worker02"]
    version    = "19.0-20261123"
    domain     = "manolo.stratekia.dev"
    max_memory = "5G"
    max_cpus   = 2
    odoo = {
      workers = 2
      repos = {
        "maywi-modules" = "https://github.com/Stratekia/maywi-modules.git"
        "enterprise"    = "https://github.com/Stratekia/odoo-enterprise-modules.git"
      }
    }
  }
}
