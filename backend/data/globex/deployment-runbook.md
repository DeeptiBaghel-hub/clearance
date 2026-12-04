---
title: Deployment Runbook
department: engineering
---
# Deployment Runbook

Globex deploys with Jenkins to AWS ECS using blue/green releases, on any weekday. Rollback is done by reverting the ECS service to the previous task definition. One approval is required for production changes.
