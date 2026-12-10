# Security Policy

## Scope & Simulated MVP Disclaimer
TCU Pharmacy Operations Decision-Support Platform is a **simulated MVP** using synthetic 180-day operational data.
- **No PII / PHI**: Zero patient names, prescription identifiers, or real facility stock records are stored.
- **Simulated Auth**: `/auth/demo-login` issues short-lived HMAC-SHA256 JWTs for the five demo stakeholder roles (`central_coordinator`, `pharmacist`, `doctor`, `procurement_manager`, `viewer`). Before any live clinical pilot, replace demo login with an enterprise IdP (OIDC/OAuth2) and disable `ALLOW_DEMO_HEADERS`.

## Threat Model & Controls
- **RBAC & Facility Scoping**: Enforced server-side via `app.security.get_actor` and `require_roles`.
- **Input Validation & CSV Hardening**: Pydantic `extra="forbid"`, regex/range bounds, 5 MB / 10,000-row CSV caps, UTF-8 enforcement, `.csv` extension check, and spreadsheet formula-injection sanitization (`=`, `+`, `-`, `@`, `\t`, `\r`).
- **Concurrency & Stock Integrity**: Atomic conditional `UPDATE` on `batches` prevents concurrent double-reservation; `idempotency_key` uniqueness prevents duplicate approvals.
- **HTTP Security Headers**: Strict `Content-Security-Policy` (`script-src 'self'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cross-Origin-Opener-Policy: same-origin`, `Referrer-Policy`, and `Strict-Transport-Security` over HTTPS.
- **Rate Limiting**: In-memory sliding-window rate limiter on write/import/simulation routes.

## Reporting a Vulnerability
Please open a private security advisory on GitHub or email the maintainers directly. Do not disclose vulnerabilities publicly before a fix is released.
