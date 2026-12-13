<!-- source_sha: 81a61c63230a -->

# Sicherheit

[English](SECURITY.md) · [Polski](SECURITY.pl.md) · **Deutsch** · [Español](SECURITY.es.md)

> [!IMPORTANT]
> Der englische Text ist der maßgebliche. Eine Übersetzung ist eine
> Annehmlichkeit, und wo die beiden voneinander abweichen, melden Sie die
> Schwachstelle gegen das, was der englische Text sagt.

## Eine Schwachstelle melden

Melden Sie Schwachstellen über ein [privates Security Advisory](https://github.com/vstorm-co/agenticos/security/advisories/new). Veröffentlichen Sie keine Exploit-Details in öffentlichen Issues. Bitte geben Sie an:

- Betroffene Version / betroffener Commit
- Schritte zur Reproduktion
- Einschätzung der Auswirkung (Datenoffenlegung / Rechteausweitung / DoS / …)

Wir streben an, innerhalb von 48h zu bestätigen und bei Problemen hoher Schwere innerhalb von 7 Tagen einen Fix auszuliefern.

---

## Das Sicherheitsmodell

Das Bedrohungsmodell, die Datenfluss-Erklärung (was das Deployment verlässt und
an wen), was wo verschlüsselt ist, und die Kontrollmatrix — jede Kontrolle auf den
Mechanismus abgebildet, der sie erfüllt, und auf den Test, der sie hält — stehen
in einer einzigen Kopie auf der Seite
[Sicherheit](https://vstorm-co.github.io/agenticos/de/security/) (`docs/security.md`).
Diese Datei behält nur die zwei Dinge, für die man die `SECURITY.md` eines
Repositorys liest: wie man eine Schwachstelle meldet, oben, und die
Härtungs-Checkliste für die Produktion, unten. Wo personenbezogene Daten liegen
und was eine Löschung erreicht, steht in
[Datenschutz](docs/data-protection.de.md); die Komponenten, die die Images
ausliefern, und ihre Lizenzen in [Lizenzen](docs/licenses.de.md).

## Härtungs-Checkliste für die Produktion

- [ ] `SECRET_KEY` und `API_KEY` gegenüber den generierten Standardwerten rotieren.
- [ ] `DEBUG=false` und `ENVIRONMENT=production` setzen.
- [ ] `CORS_ORIGINS` auf Ihre Domain(s) einschränken.
- [ ] `RATE_LIMIT_RUN_PER_MINUTE` / `RATE_LIMIT_EMBED_PER_MINUTE` in `.env` justieren.
- [ ] Die Rate Limits auf jeder öffentlichen Oberfläche prüfen — das Limit an
      Nachrichten je Besucher beim Embed-Widget und das `rate_limit_rpm` je
      Absender bei jedem Channel-Bot. Die Routen der Konsole selbst werden nicht
      gemessen, außer Schreibzugriffen auf Virtual Tables, die auf
      `RATE_LIMIT_TABLE_WRITES_PER_MINUTE` angerechnet werden, sowie Kommentaren zu
      Datensätzen und Aussagen und Notizen im Gedächtnis, begrenzt auf 20 und 30 pro
      Minute je Mitglied.
- [ ] Die Limits der Virtual Tables (`TABLES_MAX_PER_ORGANIZATION`,
      `TABLES_MAX_RECORDS_PER_TABLE`, `TABLES_MAX_RECORD_BYTES`) und die Aufbewahrung von
      Receipts, Outbox und History (`TABLES_RECEIPT_TTL_HOURS`,
      `TABLES_OUTBOX_RETENTION_DAYS`, `TABLES_HISTORY_RETENTION_DAYS`) prüfen.
- [ ] Hinter einem Proxy oder CDN `RATE_LIMIT_TRUST_FORWARDED_FOR=true` setzen
      **und** sicherstellen, dass die API nicht zusätzlich direkt erreichbar ist
      — sonst teilen sich alle Besucher einen Bucket, oder der Header lässt sich
      fälschen. Der Limiter liest den am weitesten rechts stehenden
      `X-Forwarded-For`-Hop (den, den Ihr Proxy angehängt hat), setzen Sie also
      genau einen vertrauenswürdigen Proxy davor; bei zweien fassen Sie den
      Header an Ihrem Edge zu einem einzigen Hop zusammen.
- [ ] HTTPS auf der Proxy-Ebene erzwingen.
- [ ] `pip-audit` / `bun audit` in der CI auf Schwachstellen in Abhängigkeiten laufen lassen.
- [ ] Datenbank-Backups + einen Zeitplan für Restore-Tests einrichten.

## Bekannte Einschränkungen

- **MFA:** lokale Passwörter haben keinen eingebauten zweiten Faktor. Erzwingen Sie MFA beim Identitätsanbieter für generisches OIDC-SSO.
- **SSO:** generische OIDC-Discovery (Authorization Code mit PKCE), Google OAuth, LDAP und Kerberos werden unterstützt. Natives SAML und SCIM werden nicht unterstützt; siehe [Directory](docs/directory.de.md).
- **Keine automatische PII-Schwärzung** in Logs — achten Sie darauf, was Sie loggen.
