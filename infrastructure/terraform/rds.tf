# Amazon RDS PostgreSQL (Multi-AZ, KMS encrypted, AWS-managed master secret, TLS enforced)

resource "aws_db_subnet_group" "main" {
  name        = "${local.name_prefix}-db-subnets"
  description = "Isolated Multi-AZ database subnets for ${local.name_prefix}."
  subnet_ids  = aws_subnet.isolated[*].id

  tags = {
    Name = "${local.name_prefix}-db-subnets"
  }
}

resource "aws_db_parameter_group" "postgres15" {
  name        = "${local.name_prefix}-pg15-params"
  family      = "postgres15"
  description = "Hardened PostgreSQL 15 parameters enforcing TLS and slow-query logging."

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }

  parameter {
    name  = "log_min_duration_statement"
    value = "1000"
  }

  parameter {
    name  = "log_connections"
    value = "1"
  }

  parameter {
    name  = "log_disconnections"
    value = "1"
  }

  parameter {
    name  = "idle_in_transaction_session_timeout"
    value = "60000"
  }

  lifecycle {
    create_before_destroy = true
  }

  tags = {
    Name = "${local.name_prefix}-pg15-params"
  }
}

resource "aws_db_instance" "main" {
  identifier = "${local.name_prefix}-rds"

  engine                      = "postgres"
  engine_version              = var.rds_engine_version
  instance_class              = var.rds_instance_class
  storage_type                = "gp3"
  allocated_storage           = var.rds_allocated_storage
  max_allocated_storage       = var.rds_max_allocated_storage
  storage_encrypted           = true
  kms_key_id                  = aws_kms_key.data.arn
  auto_minor_version_upgrade  = true
  allow_major_version_upgrade = false

  db_name  = var.rds_database_name
  username = var.rds_master_username
  port     = 5432

  # Keeps master database credentials out of Terraform state; stored and rotatable in Secrets Manager.
  manage_master_user_password   = true
  master_user_secret_kms_key_id = aws_kms_key.data.arn

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.rds.id]
  parameter_group_name   = aws_db_parameter_group.postgres15.name
  multi_az               = var.rds_multi_az
  publicly_accessible    = false

  # Continuous PITR WAL archival enables 5-minute RPO across the retention window.
  backup_retention_period   = var.rds_backup_retention_days
  backup_window             = var.rds_backup_window
  maintenance_window        = var.rds_maintenance_window
  copy_tags_to_snapshot     = true
  delete_automated_backups  = !local.is_prod
  deletion_protection       = var.enable_deletion_protection
  skip_final_snapshot       = !local.is_prod
  final_snapshot_identifier = local.is_prod ? "${local.name_prefix}-rds-final-snapshot" : null

  performance_insights_enabled          = true
  performance_insights_kms_key_id       = aws_kms_key.data.arn
  performance_insights_retention_period = 7
  monitoring_interval                   = 60
  monitoring_role_arn                   = aws_iam_role.rds_monitoring.arn
  enabled_cloudwatch_logs_exports       = ["postgresql", "upgrade"]

  tags = {
    Name = "${local.name_prefix}-rds"
  }
}
