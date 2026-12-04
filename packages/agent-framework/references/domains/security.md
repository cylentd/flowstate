# Security library and reference shelf

Verified: 2026-12-03. Local boundary checklist and grep checks live in `shared/skills/build-right/references/security.md`. Use platform-provided auth, parameterized queries, and standard crypto primitives; never roll custom cryptography or ad-hoc HTML/SQL sanitization.

## Libraries and scanners

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [semgrep/semgrep](https://github.com/semgrep/semgrep) | Fast multi-language SAST with OWASP rule packs | Automated static security scanning in CI or pre-land reviews |
| [gitleaks/gitleaks](https://github.com/gitleaks/gitleaks) | Secret detection across git diffs and history | Catching leaked API keys, tokens, and private keys before push |
| [trufflesecurity/trufflehog](https://github.com/trufflesecurity/trufflehog) | Secret scanning with live credential verification | Deep audit of an existing repo's history for active leaked credentials |
| [aquasecurity/trivy](https://github.com/aquasecurity/trivy) | Vulnerability and misconfiguration scanner (deps, containers, IaC) | Auditing lockfiles, Docker images, and cloud configs for CVEs |
| [PyCQA/bandit](https://github.com/PyCQA/bandit) | Python AST security linter | Catching `shell=True`, unsafe `pickle`/`yaml.load`, weak hashes in Python |
| [cure53/DOMPurify](https://github.com/cure53/DOMPurify) | Battle-tested HTML/SVG sanitizer for XSS prevention | Rendering any user- or third-party-supplied rich HTML in the browser |
| [helmetjs/helmet](https://github.com/helmetjs/helmet) | Standard HTTP security headers (CSP, HSTS, framing, MIME sniff) | Hardening Express/Node HTTP responses |
| [better-auth/better-auth](https://github.com/better-auth/better-auth) | TypeScript authentication, sessions, OAuth, MFA, RBAC | Adding user auth to a TS/Node app instead of rolling session/token code |
| [pyca/cryptography](https://github.com/pyca/cryptography) | Audited Python cryptographic primitives (Fernet, AES-GCM, Ed25519) | Encrypting or signing payloads in Python |

## Standards and agent skills

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [OWASP/CheatSheetSeries](https://github.com/OWASP/CheatSheetSeries) | Concise per-topic secure coding cheat sheets (Auth, XSS, SSRF, SQLi, CSP) | Checking exact implementation details for a security control |
| [OWASP/ASVS](https://github.com/OWASP/ASVS) | Application Security Verification Standard checklists by assurance level | Threat-modeling or auditing a production web app or API |
| [trailofbits/skills](https://github.com/trailofbits/skills) | Security research, code audit, and vulnerability-hunting agent skills | Running deep security audits or threat reviews with an agent |

## Rules

- **Verify authorization on every call:** check object ownership and role at the `app/` boundary on every request (prevents IDOR); never trust client-supplied user IDs or roles.
- **Parameterize every query:** bind SQL parameters through the driver or query builder; never interpolate strings into SQL, shell commands, or `innerHTML`.
- **Guard outbound fetches (SSRF):** when fetching a user-supplied URL, allowlist scheme (`https`), resolve DNS, and block private/loopback/link-local IP ranges (`127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.169.254`, `::1`).
- **Session hygiene:** `HttpOnly`, `Secure`, `SameSite=Lax` (or `Strict`) cookies, short-lived tokens, and rate limiting on login/reset/webhook endpoints.
- **Rotate, never just delete:** a secret committed to git history is compromised; revoke and rotate immediately.
