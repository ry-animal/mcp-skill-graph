---
name: deploy-aws
description: Step-by-step procedure for deploying services to AWS ECS/Fargate. Use when the target is any AWS environment.
type: leaf-skill
links:
  - rollback
  - health-checks
tags:
  - deployment
  - aws
---

# AWS Deployment

## Prerequisites

- Authenticated to AWS CLI with production role
- Docker image tagged and pushed to ECR

## Procedure

1. Validate the task definition against current running config.
2. Register the new task definition with the updated image tag.
3. Update the ECS service to use the new task definition.
4. Monitor the deployment until all tasks are running.

## After Deployment

Verify the deployment succeeded using [[health-checks]]. If any health check fails, immediately follow [[rollback]] to revert the deployment.
