terraform {
  required_version = ">= 1.17"
  required_providers {
    digitalocean = {
      source  = "digitalocean/digitalocean"
      version = "~> 2.115"
    }
  }
}

# Reads its token from DIGITALOCEAN_TOKEN.
provider "digitalocean" {}

locals {
  key_file       = pathexpand(var.ssh_public_key_file)
  ssh_public_key = trimspace(file(local.key_file))
}

resource "digitalocean_ssh_key" "me" {
  name       = "fluxdesk"
  public_key = local.ssh_public_key
}

resource "digitalocean_droplet" "server" {
  name     = "fluxdesk"
  region   = "fra1"
  size     = "s-1vcpu-2gb"
  image    = "ubuntu-24-04-x64"
  backups  = true
  ssh_keys = [digitalocean_ssh_key.me.id]

  user_data = templatefile("${path.module}/cloud-init.yaml", {
    repo           = var.repo
    ssh_public_key = local.ssh_public_key
  })

  # Changing user_data or ssh_keys replaces the server, and the
  # database is on it. Remove this only to delete it for good.
  lifecycle {
    prevent_destroy = true
  }
}

resource "digitalocean_firewall" "server" {
  name        = "fluxdesk"
  droplet_ids = [digitalocean_droplet.server.id]

  inbound_rule {
    protocol         = "tcp"
    port_range       = "22"
    source_addresses = ["${var.my_ip}/32"]
  }

  inbound_rule {
    protocol         = "tcp"
    port_range       = "80"
    source_addresses = ["0.0.0.0/0"]
  }

  inbound_rule {
    protocol         = "tcp"
    port_range       = "443"
    source_addresses = ["0.0.0.0/0"]
  }

  outbound_rule {
    protocol              = "tcp"
    port_range            = "1-65535"
    destination_addresses = ["0.0.0.0/0"]
  }

  outbound_rule {
    protocol              = "udp"
    port_range            = "1-65535"
    destination_addresses = ["0.0.0.0/0"]
  }
}

resource "digitalocean_domain" "site" {
  name = var.site_address
}

resource "digitalocean_record" "site" {
  domain = digitalocean_domain.site.id
  type   = "A"
  name   = "@"
  value  = digitalocean_droplet.server.ipv4_address
  ttl    = 300
}

# Where email for the site arrives, and the proof that ours is ours.
resource "digitalocean_record" "mail" {
  for_each = {
    for r in var.mail_records : "${r.type} ${r.name}" => r
  }
  domain   = digitalocean_domain.site.id
  type     = each.value.type
  name     = each.value.name
  value    = each.value.value
  priority = each.value.priority
  ttl      = 300
}
