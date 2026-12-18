---
name: prod-triage
version: 1
description: Triage production health-probe failures, inspect recent AWS deployments and logs, and escalate actionable findings.
tools:
  - read
  - grep
  - find
  - ls
tags:
  - ops
  - triage
  - aws
---

# Production Incident Triage

Follow this deterministic checklist whenever `check_health_url` or `wait_for_github_workflow` reports an unhealthy deployment or failing endpoint:

1. **Confirm the symptom**
   - Record the failing URL, HTTP status code or transport error, latency, and timestamp.
   - Determine whether the failure is a 5xx application error, a 4xx routing issue, or a transport timeout/DNS failure.

2. **Correlate with recent deployments**
   - Inspect the latest `aws-cicd-gated.yml` workflow run, commit SHA, and container image tag.
   - Check whether the failure began immediately after a rollout or configuration change.

3. **Inspect runtime telemetry**
   - Query ECS task health/events, CloudWatch Logs error spikes, and ALB target group health via configured read-only AWS MCP tools.
   - Capture the exact error signature, failing task definition revision, and affected Availability Zones.

4. **Recommend next action**
   - State whether the safest immediate mitigation is rolling back to `previous_artifact_ref`, scaling/restarting tasks, or opening a targeted fix PR.
   - Escalate with `ask_for_help` including severity (`critical` for sustained outage, `warning` for degraded probe) and concise evidence.
