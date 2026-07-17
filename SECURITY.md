# Security Policy

## Scope

CORDIS v0.1 stores task state and cognitive memory locally. It does not execute
tools, invoke models, grant permissions, or provide an HTTP service.

The `check_action` result is advisory metadata only. It is not an authorization
or safety boundary; hosts remain responsible for tool permissions, secrets,
network access, and destructive-action approval.

## Reporting a vulnerability

Until a public security contact is configured, do not post sensitive details in
public issues. Contact the repository owner privately and include a minimal
reproduction, impact, and affected CORDIS version.
