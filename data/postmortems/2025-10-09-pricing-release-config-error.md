# Pricing failures after release with malformed environment value

Date: 2025-10-09 · Service: orders · Duration: 18 min · Severity: critical

## Summary
Immediately after release 3.4.0 most order creations failed with 500.

## Root cause
The release changed a settings field to a float but the environment still held "30s"; settings validation
failed and a required integration URL key was missing (KeyError on startup paths). The previous release
was unaffected.

## Resolution
Rolled back to 3.3.2. Added settings validation to the CI pipeline.

## Lessons
Errors that start exactly at a deploy and mention settings or config keys: roll back first, debug later.
