---
name: deployment
description: Routes to the correct deployment procedure based on target platform. Use for all production deployments.
type: map-of-content
links:
  - deploy-aws
  - rollback
tags:
  - deployment
---

# Deployment

Choose the deployment path that matches your target platform.

## By Platform

- Use [[deploy-aws]] when deploying to any AWS environment (ECS, Fargate, or EC2).
- Follow [[rollback]] immediately if any deployment step fails health checks or causes degraded performance.
