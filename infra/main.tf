locals {
  rg_name      = "rg-asnr-rag-${var.env}"
  foundry_name = "foundry-asnr-rag-${var.env}"
  project_name = "asnr-rag-${var.env}"
  search_name  = "search-asnr-rag-${var.env}"
  tags         = { project = "asnr-rag", env = var.env }

  # dev : niveau Gratuit ; prod (éphémère, pour un déploiement ponctuel de la solution) : Basic.
  search_sku   = var.env == "prod" ? "basic" : "free"
  semantic_sku = var.env == "prod" ? "standard" : "free"

  search_roles_deployer = ["Search Index Data Contributor", "Search Service Contributor"]
  search_roles_project  = ["Search Index Data Reader", "Search Service Contributor"]
}

resource "azurerm_resource_group" "rg" {
  name     = local.rg_name
  location = var.location
  tags     = local.tags
}

resource "azurerm_cognitive_account" "foundry" {
  name                       = local.foundry_name
  location                   = azurerm_resource_group.rg.location
  resource_group_name        = azurerm_resource_group.rg.name
  kind                       = "AIServices"
  sku_name                   = "S0"
  custom_subdomain_name      = local.foundry_name
  project_management_enabled = true
  local_auth_enabled         = false # authentification Entra uniquement, aucune clé
  tags                       = local.tags

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_cognitive_account_project" "project" {
  name                 = local.project_name
  cognitive_account_id = azurerm_cognitive_account.foundry.id
  location             = azurerm_resource_group.rg.location
  tags                 = local.tags

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_cognitive_deployment" "model" {
  for_each             = var.model_deployments
  name                 = each.key
  cognitive_account_id = azurerm_cognitive_account.foundry.id
  rai_policy_name      = "Microsoft.DefaultV2" # garde-fou : contenus sensibles + Prompt Shields (jailbreak) sur les prompts

  model {
    format  = "OpenAI"
    name    = each.key
    version = each.value.version
  }

  sku {
    name     = "GlobalStandard"
    capacity = each.value.capacity
  }
}

resource "azurerm_search_service" "search" {
  name                         = local.search_name
  location                     = azurerm_resource_group.rg.location
  resource_group_name          = azurerm_resource_group.rg.name
  sku                          = local.search_sku
  semantic_search_sku          = local.semantic_sku
  local_authentication_enabled = false
  tags                         = local.tags

  identity {
    type = "SystemAssigned"
  }
}

# Vectorisation des questions par l'index (agents du portail en recherche hybride).
resource "azurerm_role_assignment" "search_models" {
  scope                = azurerm_cognitive_account.foundry.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = azurerm_search_service.search.identity[0].principal_id
}

resource "azurerm_role_assignment" "deployer_search" {
  for_each             = toset(local.search_roles_deployer)
  scope                = azurerm_search_service.search.id
  role_definition_name = each.key
  principal_id         = var.deployer_object_id
}

resource "azurerm_role_assignment" "deployer_models" {
  scope                = azurerm_cognitive_account.foundry.id
  role_definition_name = "Cognitive Services OpenAI User"
  principal_id         = var.deployer_object_id
}

# Déploiement de l'agent hébergé : Foundry User + Foundry Project Manager au niveau du projet.
resource "azurerm_role_assignment" "deployer_project" {
  for_each             = toset(["Foundry User", "Foundry Project Manager"])
  scope                = azurerm_cognitive_account_project.project.id
  role_definition_name = each.key
  principal_id         = var.deployer_object_id
}

resource "azurerm_role_assignment" "project_search" {
  for_each             = toset(local.search_roles_project)
  scope                = azurerm_search_service.search.id
  role_definition_name = each.key
  principal_id         = azurerm_cognitive_account_project.project.identity[0].principal_id
}

resource "azurerm_consumption_budget_resource_group" "budget" {
  name              = "budget-asnr-rag-${var.env}"
  resource_group_id = azurerm_resource_group.rg.id
  amount            = var.budget_eur
  time_grain        = "Monthly"

  time_period {
    start_date = "2026-01-01T00:00:00Z"
  }

  notification {
    enabled        = true
    threshold      = 80
    operator       = "GreaterThan"
    contact_emails = [var.budget_email]
  }
}
