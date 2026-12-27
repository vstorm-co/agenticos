<!-- source_sha: ff7564428a2b -->

# Sicurezza

[English](SECURITY.md) · [Polski](SECURITY.pl.md) · [Deutsch](SECURITY.de.md) · [Español](SECURITY.es.md) · **Italiano**

> [!IMPORTANT]
> Il testo inglese è quello che fa fede. La traduzione è una comodità: in caso di
> discrepanza tra i due testi, segnala la vulnerabilità facendo riferimento a quanto
> indicato nel file inglese.

## Segnalare una vulnerabilità

Segnala le vulnerabilità tramite un [advisory di sicurezza privato](https://github.com/vstorm-co/agenticos/security/advisories/new). Non pubblicare dettagli di exploit in issue pubbliche. Includi:

- Versione o commit interessato
- Passaggi per riprodurre il problema
- Valutazione dell'impatto (esposizione di dati / escalation di privilegi / DoS / …)

Puntiamo a confermare la ricezione entro 48 ore e a rilasciare una correzione entro 7 giorni per i problemi ad alta gravità.

---

## Modello di sicurezza

Il modello delle minacce, la dichiarazione sui flussi di dati (cosa esce
dall'installazione e verso chi), cosa viene cifrato e dove, e la matrice dei
controlli — ogni controllo associato al meccanismo che lo soddisfa e al test che lo
verifica — si trovano in un'unica copia nella pagina
[Sicurezza](https://vstorm-co.github.io/agenticos/security/) (`docs/security.md`).
Questo file conserva solo i due elementi per cui si legge il `SECURITY.md` di un
repository: come segnalare una vulnerabilità, qui sopra, e la checklist di
hardening per la produzione, qui sotto. Dove risiedono i dati personali e cosa viene
rimosso in caso di cancellazione è descritto in [Protezione dei dati](docs/data-protection.md);
i componenti inclusi nelle immagini e le relative licenze sono in [Licenze](docs/licenses.md).

## Checklist di hardening per la produzione

- [ ] Ruota `SECRET_KEY` e `API_KEY` rispetto ai valori predefiniti generati.
- [ ] Imposta `DEBUG=false` ed `ENVIRONMENT=production`.
- [ ] Limita `CORS_ORIGINS` ai tuoi domini.
- [ ] Regola `RATE_LIMIT_RUN_PER_MINUTE` / `RATE_LIMIT_EMBED_PER_MINUTE` in `.env`.
- [ ] Verifica il limite di messaggi per visitatore del widget e il `rate_limit_rpm` di ogni bot.
      Nella console, controlla `RATE_LIMIT_TABLE_WRITES_PER_MINUTE` e tieni conto di
      20 commenti sui record e 30 scritture in memoria per membro al minuto.
- [ ] Verifica le quote dei canali `ROOMS_MAX_PER_MEMBER` e `ROOMS_MAX_PER_ORGANIZATION`. Entrambe includono i canali archiviati.
- [ ] Verifica `ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION` e i limiti della chat.
      Ogni persona può aprire otto socket di chat e inviare dieci messaggi nei canali
      ogni dieci secondi. Un'organizzazione può aprire 256 socket e inviare 100
      messaggi ogni dieci secondi. Mantieni Redis disponibile per applicare questi
      limiti su tutti i worker.
- [ ] Verifica i limiti delle Virtual Tables (`TABLES_MAX_PER_ORGANIZATION`,
      `TABLES_MAX_RECORDS_PER_TABLE`, `TABLES_MAX_RECORD_BYTES`) e la conservazione
      di ricevute, outbox e cronologia (`TABLES_RECEIPT_TTL_HOURS`,
      `TABLES_OUTBOX_RETENTION_DAYS`, `TABLES_HISTORY_RETENTION_DAYS`).
- [ ] Dietro un proxy o una CDN, imposta `RATE_LIMIT_TRUST_FORWARDED_FOR=true` **e**
      assicurati che l'API non sia raggiungibile anche direttamente — altrimenti ogni
      visitatore condivide lo stesso bucket oppure l'header può essere falsificato. Il
      limiter legge l'hop più a destra di `X-Forwarded-For` (quello aggiunto dal tuo
      proxy), quindi metti esattamente un proxy fidato davanti; se ne hai due,
      compatta l'header in un singolo hop sul bordo della rete.
- [ ] Impone HTTPS a livello di proxy.
- [ ] Esegui `pip-audit` / `bun audit` in CI per individuare vulnerabilità nelle dipendenze.
- [ ] Configura i backup del database e una pianificazione di test di ripristino.

## Limitazioni note

- **MFA:** nessun secondo fattore integrato per le password locali. Con OIDC SSO generico, imponi la MFA sul tuo identity provider.
- **SSO:** sono supportati OIDC discovery generico (authorization code con PKCE), Google OAuth, LDAP e Kerberos. SAML e SCIM nativi non sono supportati; vedi [Directory](docs/directory.md).
- **Nessuna oscurazione automatica dei dati personali (PII)** nei log — presta attenzione a ciò che registri.
