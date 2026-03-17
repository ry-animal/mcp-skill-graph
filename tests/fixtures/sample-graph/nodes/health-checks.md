---
name: health-checks
description: Checklist for verifying that a service is healthy after a deployment or rollback.
type: leaf-skill
links: []
---

# Health Checks

Run these checks after any deployment or rollback to confirm system health.

1. Verify the service responds to HTTP GET `/health` with status 200.
2. Confirm that error rates in the dashboard remain below 1%.
3. Check that response latency at p99 is within the SLA threshold.
4. Review recent log output for unexpected error patterns.
