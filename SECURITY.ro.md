<!-- source_sha: 10605f59fecf -->

# Securitate

[English](SECURITY.md) · [Polski](SECURITY.pl.md) · [Deutsch](SECURITY.de.md) · [Español](SECURITY.es.md) · **Română**

> [!IMPORTANT]
> Textul în limba engleză este cel care prevalează. Traducerea este oferită pentru
> comoditate, iar acolo unde cele două variante diferă, raportează vulnerabilitatea
> față de ceea ce prevede fișierul în engleză.

## Raportarea unei vulnerabilități

Raportează vulnerabilitățile printr-un [aviz privat de securitate](https://github.com/vstorm-co/agenticos/security/advisories/new). Nu publica detalii de exploit în issue-uri publice. Te rugăm să incluzi:

- Versiunea / commit-ul afectat
- Pașii de reproducere
- Evaluarea impactului (expunere de date / escaladare de privilegii / DoS / …)

Ne propunem să confirmăm primirea în 48 de ore și să livrăm o remediere în 7 zile pentru problemele de severitate ridicată.

---

## Modelul de securitate

Modelul de amenințări, declarația privind fluxurile de date (ce părăsește instanța
și către cine), ce este criptat și unde, precum și matricea controalelor — fiecare
control asociat mecanismului care îl îndeplinește și testului care îl verifică — se
găsesc într-un singur loc, pe pagina [Securitate](https://vstorm-co.github.io/agenticos/security/)
(`docs/security.md`). Acest fișier păstrează doar cele două lucruri pentru care este
citit `SECURITY.md` într-un repository: cum raportezi o vulnerabilitate, mai sus, și
lista de verificare pentru întărirea securității în producție, mai jos. Unde sunt
stocate datele personale și ce acoperă ștergerea lor este descris în
[Protecția datelor](docs/data-protection.md); componentele incluse în imagini și
licențele lor sunt în [Licențe](docs/licenses.md).

## Listă de verificare pentru producție

- [ ] Rotește `SECRET_KEY` și `API_KEY` față de valorile implicite generate.
- [ ] Setează `DEBUG=false` și `ENVIRONMENT=production`.
- [ ] Restricționează `CORS_ORIGINS` la domeniile tale.
- [ ] Ajustează `RATE_LIMIT_RUN_PER_MINUTE` / `RATE_LIMIT_EMBED_PER_MINUTE` în `.env`.
- [ ] Verifică limita de mesaje per vizitator a widgetului și `rate_limit_rpm` pentru fiecare bot.
      În consolă, verifică `RATE_LIMIT_TABLE_WRITES_PER_MINUTE` și ține cont de
      20 de comentarii pe înregistrări și 30 de scrieri în memorie per membru pe minut.
- [ ] Verifică cotele canalelor `ROOMS_MAX_PER_MEMBER` și `ROOMS_MAX_PER_ORGANIZATION`. Ambele includ canalele arhivate.
- [ ] Verifică `ROOM_MAX_STORAGE_BYTES_PER_ORGANIZATION` și limitele de chat.
      Fiecare persoană poate deschide opt conexiuni socket de chat și trimite zece
      mesaje în canale la fiecare zece secunde. O organizație poate deschide 256 de
      conexiuni socket și trimite 100 de mesaje la fiecare zece secunde. Menține
      Redis disponibil pentru a aplica aceste limite între workeri.
- [ ] Verifică limitele pentru Virtual Tables (`TABLES_MAX_PER_ORGANIZATION`,
      `TABLES_MAX_RECORDS_PER_TABLE`, `TABLES_MAX_RECORD_BYTES`) și perioada de
      păstrare pentru confirmări, outbox și istoric (`TABLES_RECEIPT_TTL_HOURS`,
      `TABLES_OUTBOX_RETENTION_DAYS`, `TABLES_HISTORY_RETENTION_DAYS`).
- [ ] În spatele unui proxy sau CDN, setează `RATE_LIMIT_TRUST_FORWARDED_FOR=true` **și**
      asigură-te că API-ul nu este accesibil și direct — altfel toți vizitatorii
      împart aceeași cotă sau antetul poate fi falsificat. Limitatorul citește
      ultimul hop din dreapta din `X-Forwarded-For` (cel adăugat de proxy-ul tău),
      așa că plasează exact un proxy de încredere în față; dacă ai două, comasează
      antetul într-un singur hop la marginea rețelei.
- [ ] Impune HTTPS la nivelul proxy-ului.
- [ ] Rulează `pip-audit` / `bun audit` în CI pentru vulnerabilități ale dependențelor.
- [ ] Configurează backupuri ale bazei de date și un program de testare a restaurării.

## Limitări cunoscute

- **MFA:** nu există un al doilea factor integrat pentru parolele locale. Cu OIDC SSO generic, impune MFA la furnizorul tău de identitate.
- **SSO:** sunt suportate OIDC discovery generic (authorization code cu PKCE), Google OAuth, LDAP și Kerberos. SAML și SCIM native nu sunt suportate; vezi [Directory](docs/directory.md).
- **Fără anonimizare automată a datelor personale (PII)** în jurnale — ai grijă ce înregistrezi în loguri.
