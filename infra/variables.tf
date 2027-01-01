variable "site_address" {
  description = "The site's name, such as support.example.com"
  type        = string
}

variable "my_ip" {
  description = "Your public IPv4 address, the only one let in by SSH"
  type        = string

  validation {
    condition = (
      can(cidrhost("${var.my_ip}/32", 0)) &&
      var.my_ip != "0.0.0.0"
    )
    error_message = "Give one IPv4 address, such as 203.0.113.7."
  }
}

variable "repo" {
  description = "Your copy of the code; the server runs its live branch"
  type        = string

  # No default: whoever controls this repo controls the server.
  validation {
    condition = can(regex(
      "^https://github\\.com/[\\w-]+/[\\w.-]+$", var.repo
    ))
    error_message = "Give it as https://github.com/you/your-repo."
  }
}

variable "mail_records" {
  description = "The DNS records Resend shows for your domain"
  type = list(object({
    type     = string
    name     = string
    value    = string
    priority = optional(number)
  }))
  default = []

  validation {
    condition = alltrue([
      for r in var.mail_records :
      contains(["MX", "TXT", "CNAME"], r.type)
    ])
    error_message = "Each record is an MX, a TXT or a CNAME record."
  }
}

variable "ssh_public_key_file" {
  type    = string
  default = "~/.ssh/id_ed25519.pub"
}
