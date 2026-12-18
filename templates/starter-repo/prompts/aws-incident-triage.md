---
name: aws-incident-triage
version: 1
description: Structured prompt template for diagnosing AWS service health regressions after deployment or during scheduled observation.
parameters:
  - name: service_name
    type: string
    required: true
  - name: aws_region
    type: string
    default: us-east-1
  - name: health_url
    type: string
    required: true
  - name: error_summary
    type: string
    required: false
tags:
  - aws
  - incident
  - triage
---

Investigate the health regression reported for **{{service_name}}** in AWS region `{{aws_region}}`.

- **Health endpoint:** `{{health_url}}`
- **Observed error:** `{{error_summary}}`

Produce a concise triage brief covering:
1. Root-cause hypothesis backed by recent deployment SHA, container logs, and target health.
2. Blast radius (single task/AZ vs. full service).
3. Immediate mitigation recommendation (rollback vs. hotfix vs. infrastructure intervention).
