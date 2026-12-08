---
name: bad-config-deploy
description: Errors begin right after a release because of invalid or missing configuration in that release.
applies_to: [bad_config_deploy]
actions: [rollback_deploy]
---
## Diagnosis checks
- A deploy event immediately precedes the first error.
- Errors point at configuration: settings validation errors, `KeyError` on env/config keys.
- Other dependencies (DB, cache, payments) healthy.

## Remediation steps
1. `rollback_deploy` to the previous release.
2. Fix the config in the release pipeline and add validation to CI.

## Rollback
- Re-deploy the newer release once fixed.

## Risk
- Low: previous release was known good. Any data migrations in the release must be backward compatible.
