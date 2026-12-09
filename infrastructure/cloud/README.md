# Cloud Infrastructure (AWS)

This directory will house Terraform / OpenTofu modules for Cloud SaaS deployments on AWS:

- **Networking:** VPC, public/private subnets, NAT gateways, security groups.
- **Compute:** ECS Fargate (or EKS) services for `frontend`, `backend`, and `worker`.
- **Data:** Amazon RDS for PostgreSQL (with `pgvector` enabled), Amazon ElastiCache for Redis, Amazon S3.
- **Security & Edge:** ALB with ACM TLS certificates, AWS WAF, Secrets Manager, and KMS keys.
