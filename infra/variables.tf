variable "env" {
  description = "Environnement : suffixe de toutes les ressources."
  type        = string
  validation {
    condition     = contains(["dev", "prod"], var.env)
    error_message = "env vaut dev ou prod."
  }
}

variable "subscription_id" {
  description = "Abonnement Azure cible."
  type        = string
}

variable "deployer_object_id" {
  description = "Object ID Entra de la personne qui déploie (az ad signed-in-user show --query id -o tsv)."
  type        = string
}

variable "location" {
  type    = string
  default = "francecentral"
}

variable "budget_eur" {
  description = "Budget mensuel du groupe de ressources, alerte à 80 %."
  type        = number
  default     = 30
}

variable "budget_email" {
  description = "Destinataire de l'alerte de budget."
  type        = string
}

# Mêmes noms de déploiement dans tous les environnements.
variable "model_deployments" {
  type = map(object({
    version  = string
    capacity = number
  }))
  default = {
    "gpt-6-luna"             = { version = "2026-09-22", capacity = 125 }
    "gpt-6-sol"              = { version = "2026-09-22", capacity = 100 } # juge d'évaluation
    "text-embedding-3-small" = { version = "1", capacity = 500 }
  }
}
