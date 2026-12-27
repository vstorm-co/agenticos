# Security

**English** · [Polski](SECURITY.pl.md) · [Deutsch](SECURITY.de.md) · [Español](SECURITY.es.md) · [Italiano](SECURITY.it.md)

> [!IMPORTANT]
> The English text is the authoritative one. A translation is a convenience, and
> where the two disagree, report the vulnerability against what this file says.

## Reporting a vulnerability

Report vulnerabilities through a [private security advisory](https://github.com/vstorm-co/agenticos/security/advisories/new). Do not post exploit details in public issues. Please include:

- Affected version / commit
- Steps to reproduce
- Impact assessment (data exposure / privilege escalation / DoS / …)

We aim to acknowledge within 48h and ship a fix within 7 days for high-severity issues.

---

## Security model

The threat model, the data-flow statement (what leaves the deployment and to
whom), what is encrypted where, and the controls matrix — each control mapped to
the mechanism that satisfies it and the test that holds it true — live in one
copy on the [Security](https://vstorm-co.github.io/agenticos/security/) page
(`docs/security.md`). This file keeps only the two things a repository's
`SECURITY.md` is read for: how to report a vulnerability, above, and the
production hardening checklist, below. Where personal data lives and what a
deletion reaches is [Data protection](docs/data-protection.md); the components
the images ship and their licences are [Licences](docs/licenses.md).

## Hardening checklist for production

- [ ] Rotate `SECRET_KEY` and `API_KEY` from generated defaults.
- [ ] Set `DEBUG=false` and `ENVIRONMENT=production`.
- [ ] Restrict `CORS_ORIGINS` to your domain(s).
- [ ] Tune `RATE_LIMIT_RUN_PER_MINUTE` / `RATE_LIMIT_EMBED_PER_MINUTE` in `.env`.
- [ ] Review the widget's messages per visitor and each bot's `rate_limit_rpm`.
      In the console, check `RATE_LIMIT_TABLE_WRITES_PER_MINUTE` and allow for
      20 record comments and 30 memory writes per member per minute.
- [ ] Review the room quotas `ROOMS_MAX_PER_MEMBER` and `ROOMS_MAX_PER_ORGANIZATION`. Both include archived rooms.
- [ ] Review `ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION` and the chat limits.
      Each person can open eight chat sockets and send ten room messages per
      ten seconds. An organization can open 256 sockets and send 100 messages
      per ten seconds. Keep Redis available to enforce these across workers.
- [ ] Review the Virtual Tables limits (`TABLES_MAX_PER_ORGANIZATION`,
      `TABLES_MAX_RECORDS_PER_TABLE`, `TABLES_MAX_RECORD_BYTES`) and the retention of
      their receipts, outbox and history (`TABLES_RECEIPT_TTL_HOURS`,
      `TABLES_OUTBOX_RETENTION_DAYS`, `TABLES_HISTORY_RETENTION_DAYS`).
- [ ] Behind a proxy or CDN, set `RATE_LIMIT_TRUST_FORWARDED_FOR=true` **and**
      make sure the API is not also reachable directly — otherwise every
      visitor shares one bucket, or the header can be forged. The limiter reads
      the rightmost `X-Forwarded-For` hop (the one your proxy appended), so put
      exactly one trusted proxy in front; with two, collapse the header to a
      single hop at your edge.
- [ ] Enforce HTTPS at the proxy layer.
- [ ] Run `pip-audit` / `bun audit` in CI for dependency vulnerabilities.
- [ ] Configure database backups + restore test schedule.

## Known limitations

- **MFA:** no built-in second factor for local passwords. With generic OIDC SSO, enforce MFA at your identity provider.
- **SSO:** generic OIDC discovery (authorization code with PKCE), Google OAuth, LDAP and Kerberos are supported. Native SAML and SCIM are not supported; see [Directory](docs/directory.md).
- **No automatic PII redaction** in logs — be careful what you log.
