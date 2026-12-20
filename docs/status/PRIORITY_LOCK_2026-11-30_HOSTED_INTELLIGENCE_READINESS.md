# Hosted Intelligence Readiness Priority Lock

Owner approved November 30, 2026. The first slice covers offline dashboard and provider controls.

The owner separately approved a fictional, default-off **offline hosted conversation
pilot** on December 19, 2026. Its scope and unchanged live-use HOLD are recorded in
[`2026-12-19-hosted-conversation-pilot.md`](../decisions/2026-12-19-hosted-conversation-pilot.md).
This later approval permits offline preparation and verification only. Real credentials,
provider requests, and hosted conversation activation still require separate approval.

- Save credentials locally. Only the separate Test Connection action may invoke the existing connection probe under current Data-Out policy.
- Display credential configuration and verification separately from AI settings and request authorization.
- Preserve the Governor, Data-Out policy, runtime profile restrictions, and the local inference lock.
- Verify using synthetic credentials and mocked provider responses in isolation. Leave the active desktop installation and personal state untouched.
- Retain separate approval for merge and deployment.

Credential migration, cumulative spending controls, new model routing, and hosted conversation activation each require separate implementation authorization. Real credentials and external provider requests are outside this slice.
