# Security Policy

If you discover a security vulnerability in Nova, please report it privately via GitHub Security Advisories. Do not publicly disclose until a fix or mitigation is available.

## Known security and privacy limitations

- **Provider-neutral Data-Out enforcement and release proof remain incomplete.** Current
  DeepSeek reasoning paths check `external_reasoning_enabled` before provider use. The default
  outbound mediator fails closed without reviewed disclosure policy and evidence wiring.
  These path-specific guards do not establish whole-product Data-Out proof. Do not add provider
  keys or personal data to an unreviewed test environment, or distribute a build on that basis.
- **The Windows installer can package runtime data.** The installer copies the backend tree
  broadly, so files present under `nova_backend/src/data` — including saved provider API keys
  (`nova_state/connections/provider_keys.json`) — can be included in a built installer. Build
  only from a clean source export and inspect the artifact before distribution.
- **Tests can write into the source tree.** The test configuration does not consistently set
  `NOVA_RUNTIME_DIR`; some runs can create `ledger.jsonl` or `nova_state` under
  `nova_backend/src/data`. Use an isolated checkout and inspect it for generated runtime state
  after testing.

These disclosures describe the current source and remaining release gates; they are not a
whole-product security certification.

Reporting
- Preferred: GitHub Security Advisories (https://docs.github.com/en/code-security/security-advisories)

Do not publicly disclose vulnerabilities until a fix or mitigation is available.

What to include in your report:
- A clear description of the vulnerability
- Steps to reproduce
- Environment (OS, Nova version / commit, dependencies)
- Any exploit PoC (if available)
- Contact info (optional) for follow-up

We will acknowledge receipt within 14 days and may ask for additional information to reproduce and triage the issue.
