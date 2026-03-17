---
name: rollback
description: Procedures for reverting a failed deployment across all platforms. Follow when health checks fail after a deployment.
type: shared-concept
links:
  - health-checks
tags:
  - deployment
  - reliability
---

# Rollback

Rollback is triggered when [[health-checks]] report degraded service after a deployment.

## Universal Rollback Principles

1. Stop forward traffic to the new version immediately.
2. Restore the last known good task definition or image tag.
3. Verify recovery via [[health-checks]].
