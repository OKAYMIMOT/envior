# ECS Fargate Runtime for Control Plane & Dashboard
terraform {
  required_version = ">= 1.7.0"
  backend "s3" {
    bucket  = "envior-tofu-state-528965473467"
    key     = "ecs/terraform.tfstate"
    region  = "us-west-2"
    encrypt = true
  }
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region
}

variable "region" {
  type    = string
  default = "us-west-2"
}

variable "environment_name" {
  type    = string
  default = "prod"
}

variable "acm_certificate_arn" {
  type        = string
  default     = ""
  description = "ACM certificate ARN for ALB HTTPS listener. When set, HTTP:80 redirects 301 to HTTPS:443."
}

variable "allowed_ingress_cidrs" {
  type        = list(string)
  default     = ["47.149.177.84/32"]
  description = "CIDR blocks allowed to reach the ENVIOR ALB (ports 80/443). Restrict to your IP(s) to block public access while keeping ECS outbound access open."
}

locals {
  enable_https        = var.acm_certificate_arn != ""
  active_listener_arn = local.enable_https ? aws_lb_listener.https[0].arn : aws_lb_listener.http.arn
}

resource "aws_ecs_cluster" "envior" {
  name = "envior-${var.environment_name}"

  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "control_plane" {
  name              = "/ecs/envior-${var.environment_name}/control-plane"
  retention_in_days = 30
}

resource "aws_iam_role" "ecs_task_execution" {
  name = "envior-${var.environment_name}-ecs-exec"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ecs_task_execution" {
  role       = aws_iam_role.ecs_task_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

# Least-privilege execution role policy: ONLY allow injecting DB URL and API token at startup.
resource "aws_iam_role_policy" "ecs_task_execution_secrets" {
  name = "read-db-secret"
  role = aws_iam_role.ecs_task_execution.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid    = "ReadControlPlaneStartupSecrets"
      Effect = "Allow"
      Action = ["secretsmanager:GetSecretValue"]
      Resource = [
        aws_secretsmanager_secret.db_url.arn,
        aws_secretsmanager_secret.api_token.arn,
      ]
    }]
  })
}

resource "aws_ecr_repository" "control_plane" {
  name                 = "envior-control-plane"
  image_tag_mutability = "MUTABLE"
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_repository" "dashboard" {
  name                 = "envior-dashboard"
  image_tag_mutability = "MUTABLE"
  force_delete         = true

  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecs_task_definition" "control_plane" {
  family                   = "envior-${var.environment_name}-control-plane"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_task_execution.arn
  task_role_arn            = aws_iam_role.control_plane_task.arn

  container_definitions = jsonencode([
    {
      name      = "control-plane"
      image     = "${aws_ecr_repository.control_plane.repository_url}:latest"
      essential = true
      portMappings = [
        {
          containerPort = 8000
          protocol      = "tcp"
        }
      ]
      environment = [
        { name = "AWS_REGION", value = var.region },
        { name = "ENVIOR_AUTH_MODE", value = "token" },
        { name = "ENVIOR_BUILDER_BACKEND", value = "ecs" },
        { name = "ENVIOR_BUILDER_DRY_RUN", value = "true" },
        { name = "ENVIOR_MAX_PREVIEWS", value = "2" },
        { name = "ENVIOR_PREVIEW_BUILD_MODE", value = "ci" },
        { name = "ENVIOR_ECS_CLUSTER", value = aws_ecs_cluster.envior.name },
        { name = "ENVIOR_VPC_ID", value = data.aws_vpc.default.id },
        { name = "ENVIOR_SUBNETS", value = join(",", data.aws_subnets.default.ids) },
        { name = "ENVIOR_TASK_SGS", value = aws_security_group.previews.id },
        { name = "ENVIOR_AIRGAPPED_SGS", value = aws_security_group.previews_airgapped.id },
        { name = "ENVIOR_LISTENER_ARN", value = local.active_listener_arn },
        { name = "ENVIOR_PUBLIC_SCHEME", value = local.enable_https ? "https" : "http" },
        { name = "ENVIOR_EXEC_ROLE_ARN", value = aws_iam_role.ecs_task_execution.arn },
        { name = "ENVIOR_PREVIEW_ECR_URL", value = aws_ecr_repository.previews.repository_url },
        { name = "ENVIOR_ARTIFACTS_BUCKET", value = aws_s3_bucket.artifacts.bucket },
        { name = "ENVIOR_JOBS_QUEUE_URL", value = aws_sqs_queue.jobs.url },
        { name = "ENVIOR_GITHUB_PAT_SECRET_ID", value = aws_secretsmanager_secret.github_preview_pat.name },
      ]
      secrets = [
        {
          name      = "DATABASE_URL"
          valueFrom = aws_secretsmanager_secret.db_url.arn
        },
        {
          name      = "ENVIOR_API_TOKEN"
          valueFrom = aws_secretsmanager_secret.api_token.arn
        }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.control_plane.name
          "awslogs-region"        = var.region
          "awslogs-stream-prefix" = "control-plane"
        }
      }
    }
  ])
}

resource "aws_ecs_task_definition" "dashboard" {
  family                   = "envior-${var.environment_name}-dashboard"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_task_execution.arn

  container_definitions = jsonencode([
    {
      name      = "dashboard"
      image     = "${aws_ecr_repository.dashboard.repository_url}:latest"
      essential = true
      portMappings = [
        {
          containerPort = 80
          protocol      = "tcp"
        }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.control_plane.name
          "awslogs-region"        = var.region
          "awslogs-stream-prefix" = "dashboard"
        }
      }
    }
  ])
}

output "cluster_arn" {
  value = aws_ecs_cluster.envior.arn
}

output "log_group_name" {
  value = aws_cloudwatch_log_group.control_plane.name
}

output "task_execution_role_arn" {
  value = aws_iam_role.ecs_task_execution.arn
}

output "control_plane_ecr_url" {
  value = aws_ecr_repository.control_plane.repository_url
}

output "dashboard_ecr_url" {
  value = aws_ecr_repository.dashboard.repository_url
}

resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1", "1c58a3a8518e8759bf075b76b750d4f2df264fcd"]
}

resource "aws_iam_role" "github_actions_ecr" {
  name = "envior-github-actions-ecr"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com"
        }
        StringLike = {
          "token.actions.githubusercontent.com:sub" = [
            "repo:OKAYMIMOT/envior:*",
            "repo:OKAYMIMOT/ENVIOR:*",
            "repo:OKAYMIMOT@330191932/envior@1486517959:*"
          ]
        }
      }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "github_actions_ecr" {
  role       = aws_iam_role.github_actions_ecr.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryPowerUser"
}

# Least-privilege ECS rollout policy: ONLY allow forcing new deployments on the 2 prod services.
resource "aws_iam_role_policy" "github_actions_ecs_deploy" {
  name = "rollout-ecs-services"
  role = aws_iam_role.github_actions_ecr.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid    = "ForceNewDeploymentProdServices"
      Effect = "Allow"
      Action = ["ecs:UpdateService"]
      Resource = [
        aws_ecs_service.control_plane.id,
        aws_ecs_service.dashboard.id,
        aws_ecs_service.sqs_worker.id,
      ]
    }]
  })
}

output "github_actions_role_arn" {
  value = aws_iam_role.github_actions_ecr.arn
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
}

resource "aws_security_group" "alb" {
  name        = "envior-${var.environment_name}-alb-sg"
  description = "Allow HTTP/HTTPS inbound to ENVIOR ALB from allowed CIDRs only"
  vpc_id      = data.aws_vpc.default.id

  ingress {
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = var.allowed_ingress_cidrs
  }

  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = var.allowed_ingress_cidrs
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_security_group" "ecs_tasks" {
  name        = "envior-${var.environment_name}-ecs-tasks-sg"
  description = "Allow traffic from ALB to ECS tasks"
  vpc_id      = data.aws_vpc.default.id

  ingress {
    from_port       = 80
    to_port         = 80
    protocol        = "tcp"
    security_groups = [aws_security_group.alb.id]
  }

  ingress {
    from_port       = 8000
    to_port         = 8000
    protocol        = "tcp"
    security_groups = [aws_security_group.alb.id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

resource "aws_lb" "envior" {
  name               = "envior-${var.environment_name}-alb"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = data.aws_subnets.default.ids
}

resource "aws_lb_target_group" "dashboard" {
  name        = "envior-${var.environment_name}-dash-tg"
  port        = 80
  protocol    = "HTTP"
  vpc_id      = data.aws_vpc.default.id
  target_type = "ip"

  health_check {
    path                = "/"
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_target_group" "control_plane" {
  name        = "envior-${var.environment_name}-cp-tg"
  port        = 8000
  protocol    = "HTTP"
  vpc_id      = data.aws_vpc.default.id
  target_type = "ip"

  health_check {
    path                = "/health"
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.envior.arn
  port              = 80
  protocol          = "HTTP"

  dynamic "default_action" {
    for_each = local.enable_https ? [1] : []
    content {
      type = "redirect"
      redirect {
        port        = "443"
        protocol    = "HTTPS"
        status_code = "HTTP_301"
      }
    }
  }

  dynamic "default_action" {
    for_each = local.enable_https ? [] : [1]
    content {
      type             = "forward"
      target_group_arn = aws_lb_target_group.dashboard.arn
    }
  }
}

resource "aws_lb_listener" "https" {
  count             = local.enable_https ? 1 : 0
  load_balancer_arn = aws_lb.envior.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.acm_certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.dashboard.arn
  }
}

# Control-plane static rules are reserved in priorities 1-999; previews allocate >= 1000.
resource "aws_lb_listener_rule" "api" {
  listener_arn = local.active_listener_arn
  priority     = 10

  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.control_plane.arn
  }

  condition {
    path_pattern {
      values = ["/api/*", "/health", "/docs", "/openapi.json"]
    }
  }
}

resource "aws_ecs_service" "control_plane" {
  name            = "envior-${var.environment_name}-control-plane"
  cluster         = aws_ecs_cluster.envior.id
  task_definition = aws_ecs_task_definition.control_plane.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs_tasks.id]
    assign_public_ip = true
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.control_plane.arn
    container_name   = "control-plane"
    container_port   = 8000
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  depends_on = [aws_lb_listener.http]
}

resource "aws_ecs_service" "dashboard" {
  name            = "envior-${var.environment_name}-dashboard"
  cluster         = aws_ecs_cluster.envior.id
  task_definition = aws_ecs_task_definition.dashboard.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs_tasks.id]
    assign_public_ip = true
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.dashboard.arn
    container_name   = "dashboard"
    container_port   = 80
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  depends_on = [aws_lb_listener.http]
}

output "alb_dns_name" {
  value = aws_lb.envior.dns_name
}

resource "random_password" "db" {
  length  = 24
  special = false
}

resource "aws_security_group" "rds" {
  name        = "envior-${var.environment_name}-rds-sg"
  description = "Allow PostgreSQL from ECS tasks"
  vpc_id      = data.aws_vpc.default.id

  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.ecs_tasks.id]
  }
}

resource "aws_db_subnet_group" "envior" {
  name       = "envior-${var.environment_name}-db-subnets"
  subnet_ids = data.aws_subnets.default.ids
}

resource "aws_db_instance" "envior" {
  identifier             = "envior-${var.environment_name}-pg"
  engine                 = "postgres"
  engine_version         = "16"
  instance_class         = "db.t4g.micro"
  allocated_storage      = 20
  storage_encrypted      = true
  db_name                = "envior"
  username               = "envior_admin"
  password               = random_password.db.result
  db_subnet_group_name   = aws_db_subnet_group.envior.name
  vpc_security_group_ids = [aws_security_group.rds.id]
  skip_final_snapshot    = true
  publicly_accessible    = false
}

resource "aws_secretsmanager_secret" "db_url" {
  name                    = "envior/${var.environment_name}/database-url"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "db_url" {
  secret_id     = aws_secretsmanager_secret.db_url.id
  secret_string = "postgresql+psycopg://${aws_db_instance.envior.username}:${random_password.db.result}@${aws_db_instance.envior.endpoint}/${aws_db_instance.envior.db_name}"
}

output "rds_endpoint" {
  value = aws_db_instance.envior.endpoint
}

output "db_secret_arn" {
  value = aws_secretsmanager_secret.db_url.arn
}

resource "random_password" "api_token" {
  length  = 48
  special = false
}

resource "aws_secretsmanager_secret" "api_token" {
  name                    = "envior/${var.environment_name}/api-token"
  description             = "Bearer API token for Envior CLI and CI/CD authentication"
  recovery_window_in_days = 0
}

resource "aws_secretsmanager_secret_version" "api_token" {
  secret_id     = aws_secretsmanager_secret.api_token.id
  secret_string = random_password.api_token.result
}

output "api_token_secret_arn" {
  value = aws_secretsmanager_secret.api_token.arn
}

resource "aws_sqs_queue" "jobs_dlq" {
  name                      = "envior-${var.environment_name}-jobs-dlq"
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "jobs" {
  name                       = "envior-${var.environment_name}-jobs"
  visibility_timeout_seconds = 300
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.jobs_dlq.arn
    maxReceiveCount     = 3
  })
}

output "jobs_queue_url" {
  value = aws_sqs_queue.jobs.url
}

data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "artifacts" {
  bucket        = "envior-artifacts-${data.aws_caller_identity.current.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_versioning" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "artifacts" {
  bucket = aws_s3_bucket.artifacts.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_cloudwatch_dashboard" "envior" {
  dashboard_name = "envior-${var.environment_name}-overview"
  dashboard_body = jsonencode({
    widgets = [
      {
        type   = "metric"
        x      = 0
        y      = 0
        width  = 12
        height = 6
        properties = {
          metrics = [
            ["AWS/ECS", "CPUUtilization", "ClusterName", aws_ecs_cluster.envior.name],
            ["AWS/ECS", "MemoryUtilization", "ClusterName", aws_ecs_cluster.envior.name]
          ]
          period = 300
          stat   = "Average"
          region = var.region
          title  = "ECS Cluster Utilization"
        }
      }
    ]
  })
}

output "artifacts_bucket_name" {
  value = aws_s3_bucket.artifacts.id
}

# Least-privilege SQS async worker role & ECS Fargate service
resource "aws_iam_role" "sqs_worker_task" {
  name = "envior-${var.environment_name}-sqs-worker-task"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "sqs_worker_policy" {
  name = "consume-jobs-and-archive"
  role = aws_iam_role.sqs_worker_task.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ConsumeJobsQueue"
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
        Resource = [aws_sqs_queue.jobs.arn]
      },
      {
        Sid      = "ArchiveJobResults"
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = ["${aws_s3_bucket.artifacts.arn}/jobs/*"]
      }
    ]
  })
}

resource "aws_ecs_task_definition" "sqs_worker" {
  family                   = "envior-${var.environment_name}-sqs-worker"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = aws_iam_role.ecs_task_execution.arn
  task_role_arn            = aws_iam_role.sqs_worker_task.arn

  container_definitions = jsonencode([
    {
      name      = "sqs-worker"
      image     = "${aws_ecr_repository.control_plane.repository_url}:latest"
      essential = true
      command   = ["python", "-m", "workers.jobs.sqs_worker"]
      environment = [
        { name = "AWS_REGION", value = var.region },
        { name = "ENVIOR_JOBS_QUEUE_URL", value = aws_sqs_queue.jobs.url },
        { name = "ENVIOR_ARTIFACTS_BUCKET", value = aws_s3_bucket.artifacts.bucket },
      ]
      secrets = [
        {
          name      = "DATABASE_URL"
          valueFrom = aws_secretsmanager_secret.db_url.arn
        }
      ]
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          "awslogs-group"         = aws_cloudwatch_log_group.control_plane.name
          "awslogs-region"        = var.region
          "awslogs-stream-prefix" = "sqs-worker"
        }
      }
    }
  ])
}

resource "aws_ecs_service" "sqs_worker" {
  name            = "envior-${var.environment_name}-sqs-worker"
  cluster         = aws_ecs_cluster.envior.id
  task_definition = aws_ecs_task_definition.sqs_worker.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets          = data.aws_subnets.default.ids
    security_groups  = [aws_security_group.ecs_tasks.id]
    assign_public_ip = true
  }

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
}

# Production CloudWatch Alarms (free tier covers first 10 alarms)
resource "aws_cloudwatch_metric_alarm" "alb_5xx" {
  alarm_name          = "envior-${var.environment_name}-alb-5xx"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "HTTPCode_ELB_5XX_Count"
  namespace           = "AWS/ApplicationELB"
  period              = 300
  statistic           = "Sum"
  threshold           = 5
  treat_missing_data  = "notBreaching"
  alarm_description   = "ALB returned >= 5 5XX responses in 5 minutes"
  dimensions          = { LoadBalancer = aws_lb.envior.arn_suffix }
}

resource "aws_cloudwatch_metric_alarm" "control_plane_cpu" {
  alarm_name          = "envior-${var.environment_name}-cp-high-cpu"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 2
  metric_name         = "CPUUtilization"
  namespace           = "AWS/ECS"
  period              = 300
  statistic           = "Average"
  threshold           = 85
  treat_missing_data  = "notBreaching"
  alarm_description   = "Control plane ECS service CPU >= 85% for 10 minutes"
  dimensions = {
    ClusterName = aws_ecs_cluster.envior.name
    ServiceName = aws_ecs_service.control_plane.name
  }
}

resource "aws_cloudwatch_metric_alarm" "jobs_dlq_depth" {
  alarm_name          = "envior-${var.environment_name}-jobs-dlq-nonempty"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 1
  metric_name         = "ApproximateNumberOfMessagesVisible"
  namespace           = "AWS/SQS"
  period              = 300
  statistic           = "Maximum"
  threshold           = 1
  treat_missing_data  = "notBreaching"
  alarm_description   = "Failed jobs present in envior-prod-jobs-dlq"
  dimensions          = { QueueName = aws_sqs_queue.jobs_dlq.name }
}
