---
name: health-checks
description: How to verify service health after deployments or rollbacks. Use after any infrastructure change.
type: shared-concept
tags:
  - reliability
  - monitoring
---

# Health Checks

## What to Check

1. HTTP endpoint returns 200 within 5 seconds.
2. Error rate is below 1% over a 2-minute window.
3. CPU and memory are within normal operating ranges.

## Tools

Use the service dashboard to verify all metrics are green before declaring success.
