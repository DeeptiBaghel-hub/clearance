---
title: Deployment Runbook
department: engineering
---
# Deployment Runbook

Acme deploys through GitHub Actions to Kubernetes. Production deployments are allowed Tuesday to Thursday only; there are no Friday deployments and none in the last week of a quarter.

Every production change needs 2 approvals and starts as a 10 percent canary for 30 minutes. If error rates rise, roll back with `kubectl rollout undo` and post in the incident channel.
