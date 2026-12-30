output "cluster" {
  value = aws_eks_cluster.this.name
}

output "region" {
  value = var.region
}

output "repository" {
  value = aws_ecr_repository.this.repository_url
}

output "database" {
  value = aws_db_instance.this.address
}
