provider "aws" {
  region = var.aws_region

  default_tags {
    tags = merge(var.tags, {
      Platform  = "ai-native-product-value-system"
      Component = "github-oidc-bootstrap"
      ManagedBy = "terraform"
    })
  }
}
