terraform {
  required_version = ">= 1.11" # write-only arguments: the database password stays out of the state
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  # The state is a local file, for one person. For a team: an S3 backend.
}

provider "aws" {
  region = var.region
  default_tags {
    tags = local.tags
  }
}

locals {
  name = "marketplace"
  tags = { Project = "microservices-demo" } # down.sh looks for it to say if anything is left
}
