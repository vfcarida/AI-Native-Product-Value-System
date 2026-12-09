# Runbook 05 — Scaling & Capacity Management

| Metadata | Value |
| --- | --- |
| **Owner** | AI Platform SRE |
| **Stack** | AWS ECS Fargate + RDS PostgreSQL 15 + ElastiCache Redis 7 (`infrastructure/terraform/`) |
| **Target Duration** | `2–5 minutes` (ECS horizontal) · `10–20 minutes` (RDS/Redis vertical with Multi-AZ minimal blip) |
| **Load Testing Guide** | [Load Testing Guide](../../operations/load-testing-guide.md) |

---

## 1. Automated ECS Fargate Scaling (Configured in `ecs.tf`)

Application Auto Scaling bounds `prod-product-value-system-service` between `ecs_min_count = 2` and `ecs_max_count = 10` using three Target Tracking policies simultaneously (ECS scales out on whichever policy demands the highest count, and scales in conservatively using the 5-minute cooldown):

| Policy | Metric | Target Value | Scale-Out Cooldown | Scale-In Cooldown |
| --- | --- | ---: | ---: | ---: |
| `*-cpu-target` | `ECSServiceAverageCPUUtilization` | `70%` | `60s` | `300s` |
| `*-memory-target` | `ECSServiceAverageMemoryUtilization` | `75%` | `60s` | `300s` |
| `*-alb-req-target` | `ALBRequestCountPerTarget` | `1000 req/min` | `60s` | `300s` |

Verify live scaling targets and recent scaling activities:

```bash
aws application-autoscaling describe-scalable-targets \
  --service-namespace ecs \
  --resource-ids "service/prod-product-value-system/prod-product-value-system-service"

aws application-autoscaling describe-scaling-activities \
  --service-namespace ecs \
  --resource-id "service/prod-product-value-system/prod-product-value-system-service" \
  --max-items 10
```

---

## 2. Manual Horizontal Scaling (Pre-Warming for Traffic Spikes)

Because `ecs.tf` ignores drift on `desired_count` (`lifecycle { ignore_changes = [desired_count] }`), raising the task count before a launch event will not fight Terraform state.

```bash
# Temporarily pre-warm to 6 tasks (~90 seconds to register behind ALB)
aws ecs update-service \
  --cluster prod-product-value-system \
  --service prod-product-value-system-service \
  --desired-count 6

# Raise upper ceiling if expecting load beyond 10 tasks (persist via terraform.tfvars afterward)
aws application-autoscaling register-scalable-target \
  --service-namespace ecs \
  --scalable-dimension ecs:service:DesiredCount \
  --resource-id "service/prod-product-value-system/prod-product-value-system-service" \
  --min-capacity 4 \
  --max-capacity 20
```

> Check PostgreSQL connection headroom before scaling above `10` tasks: `total_connections = tasks × uvicorn_workers × pool_max_size`. Ensure that stays below `80%` of RDS `max_connections` (or introduce RDS Proxy / PgBouncer for `> 15` tasks).

---

## 3. Decoupling Background Workers from API Tasks

The runtime defaults to running the embedded durable worker inside the API container (`PVS_ENABLE_WORKER=true`). Under sustained concurrent agent runs:
1. Set `PVS_ENABLE_WORKER=false` on the latency-sensitive ALB-backed API task definition.
2. Deploy a dedicated internal ECS service (no ALB target group) running `pvs worker` with `PVS_WORKFLOW_ENGINE=temporal` (or PostgreSQL job queue), scaled independently on queue depth.

---

## 4. Vertical Scaling — ECS Task CPU / Memory

Modify `ecs_task_cpu` and `ecs_task_memory` in `infrastructure/terraform/terraform.tfvars` adhering to AWS Fargate's supported combinations, then roll out via Terraform (`infrastructure.yml`):

| Profile | `ecs_task_cpu` | `ecs_task_memory` (MiB) | Typical Workload |
| --- | ---: | ---: | --- |
| Dev / Sandbox | `512` (0.5 vCPU) | `1024` | Functional verification, mock mode |
| Baseline Prod | `1024` (1 vCPU) | `2048` | Default API control plane (`2–10` tasks) |
| Heavy NLP / Presidio ML | `2048` (2 vCPU) | `4096` | `SECRET_DETECTION_USE_ML=true` (spaCy loaded in memory) |
| High-Throughput API | `4096` (4 vCPU) | `8192` | Large concurrent streaming/SSE fan-out |

---

## 5. Scaling RDS PostgreSQL

- **Storage (Automatic)**: `gp3` storage autoscales automatically from `100 GiB` up to `500 GiB` (`rds_max_allocated_storage`) whenever free space drops below `10%`.
- **Compute (Vertical via Terraform preferred)**: Update `rds_instance_class` (e.g., `db.t3.medium` → `db.r6g.large`) and raise `rds_connection_alarm_threshold` proportionally in `terraform.tfvars`. In Multi-AZ mode, RDS upgrades the standby first and executes a DNS failover (`~60s` brief write interruption). For emergency immediate resize via CLI (backport into `terraform.tfvars` right after):
  ```bash
  aws rds modify-db-instance \
    --db-instance-identifier prod-product-value-system-rds \
    --db-instance-class db.r6g.large \
    --apply-immediately
  ```
- **Read-Heavy Workloads (Audit Exports / Dashboards)**: Provision an encrypted RDS Read Replica (`aws_db_instance` with `replicate_source_db = aws_db_instance.main.identifier`) and route read-only reporting queries there.

---

## 6. Scaling ElastiCache Redis

- **Scale-Up (Vertical)**: Update `redis_node_type` (`cache.t3.medium` → `cache.r6g.large`) in `terraform.tfvars` and apply. With `automatic_failover_enabled = true` (`redis_num_cache_clusters >= 2`), ElastiCache performs an online rolling replacement.
- **Scale-Out (Read Replicas)**: Increase `redis_num_cache_clusters` from `2` up to `6` and point read-only lookups to Terraform output `redis_reader_endpoint`.
- **Memory Pressure Check**: If `*-redis-evictions-high` fires persistently, verify key TTL hygiene before bumping the node class.

---

## 7. Scheduled Off-Peak Scale-Down (Dev / Staging FinOps)

Cut non-production Fargate compute spend outside business hours (`UTC`) using scheduled scaling actions:

```bash
# Scale staging down to 1 task at 22:00 UTC Monday–Friday
aws application-autoscaling put-scheduled-action \
  --service-namespace ecs \
  --scalable-dimension ecs:service:DesiredCount \
  --resource-id "service/staging-product-value-system/staging-product-value-system-service" \
  --scheduled-action-name "staging-scale-down-night" \
  --schedule "cron(0 22 ? * MON-FRI *)" \
  --scalable-target-action MinCapacity=1,MaxCapacity=2

# Restore staging to 2–6 tasks at 11:00 UTC Monday–Friday
aws application-autoscaling put-scheduled-action \
  --service-namespace ecs \
  --scalable-dimension ecs:service:DesiredCount \
  --resource-id "service/staging-product-value-system/staging-product-value-system-service" \
  --scheduled-action-name "staging-scale-up-morning" \
  --schedule "cron(0 11 ? * MON-FRI *)" \
  --scalable-target-action MinCapacity=2,MaxCapacity=6
```

---

## Post-Scaling Verification Checklist

- [ ] New capacity registered cleanly in target group (`HealthyHostCount == desiredCount`).
- [ ] RDS `DatabaseConnections` remains `< 80%` of the instance class `max_connections`.
- [ ] Any emergency AWS CLI override is mirrored into `infrastructure/terraform/terraform.tfvars` to eliminate Terraform drift.
- [ ] Review forecasted monthly spend in AWS Budgets after permanent upward capacity changes.
