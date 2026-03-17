---
name: rollback
description: Procedure for reverting a failed deployment to the previous stable release.
type: shared-concept
links:
  - health-checks
---

# Rollback

Use this procedure when a deployment introduces a critical regression.

1. Identify the last known good release tag in the CI system.
2. Trigger the rollback pipeline with that tag.
3. After the rollback completes, run [[health-checks]] to confirm system stability.
