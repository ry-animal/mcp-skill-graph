---
name: deploy-aws
description: Step-by-step procedure for deploying to AWS via the CI pipeline.
type: leaf-skill
links:
  - rollback
  - health-checks
---

# Deploy to AWS

Follow these steps to deploy a release to AWS.

1. Push your branch and open a pull request.
2. Once merged, the CI pipeline triggers automatically.
3. After the pipeline succeeds, verify the deployment using [[health-checks]].
4. If the deployment fails, immediately follow [[rollback]] to revert the release.
