output "azure_search_endpoint" {
  value = "https://${azurerm_search_service.search.name}.search.windows.net"
}

output "foundry_openai_endpoint" {
  value = "https://${azurerm_cognitive_account.foundry.custom_subdomain_name}.openai.azure.com/"
}

output "foundry_project_endpoint" {
  value = "https://${azurerm_cognitive_account.foundry.custom_subdomain_name}.services.ai.azure.com/api/projects/${azurerm_cognitive_account_project.project.name}"
}
