<!-- source_sha: 0d0a8bc6d6fd -->

# Contribuire ad AgenticOS

[English](CONTRIBUTING.md) · [Polski](CONTRIBUTING.pl.md) · [Deutsch](CONTRIBUTING.de.md) · [Español](CONTRIBUTING.es.md) · **Italiano**

Grazie per l'interesse. Questo documento evita i formalismi e va dritto alle cose
che fanno davvero rifiutare una pull request.

## Lo standard richiesto

Il codice entra quando un maintainer lo unirebbe senza modifiche. In concreto:

- **Completamente tipizzato.** Niente `Any`, niente `# type: ignore`, niente
  `except:` che faccia sparire un errore. Modella i dati con tipi precisi invece che
  con dizionari generici.
- **Gli errori fanno rumore.** Fallisci con un messaggio chiaro; non inghiottire mai
  un'eccezione e non mascherare un bug con un fallback. Una risposta sbagliata e
  silenziosa è peggiore di un crash.
- **Zero zavorra.** Niente astrazioni speculative, parametri inutilizzati, codice
  commentato o rami «non si sa mai».
- **I commenti spiegano il *perché*.** Cosa fa il codice si vede; perché lo fa in
  quel modo no, ed è proprio ciò che serve a chi leggerà tra sei mesi.
- **Uniformati al codice circostante.** Le convenzioni esistenti prevalgono sulle
  preferenze personali.

## Configurazione iniziale

```bash
make dev            # postgres, redis, api, worker, frontend
make seed           # un'organizzazione, un owner, un profilo modello predefinito
```

Il backend richiede `VAULT_MASTER_KEY`. Se manca, ripiega su `SECRET_KEY`, cosa
accettabile in locale ma rifiutata in produzione.

## Eseguire i test

Vedi [`AGENTS.md`](AGENTS.md#testing) per il quadro completo. In sintesi:

```bash
make test               # backend, con la soglia di coverage
make test-frontend      # test unitari e di integrazione vitest, senza coverage
make test-frontend-cov  # come sopra, più la soglia applicata dalla CI
make test-e2e           # playwright
make check              # tutti i controlli CI tranne e2e — eseguilo prima di una pull request
```

**`make test-frontend` non misura la coverage, e l'unico gate del frontend è una
soglia di coverage.** È il ciclo rapido di sviluppo; `make check` è la verifica
finale.

**Il livello piattaforma è mantenuto al 100% di coverage** e la CI lo impone.
Questo include `app/agents/`, il catalogo dei permessi, il vault e i servizi
costruiti sopra. I sottosistemi ereditati dal template (la pipeline RAG, i
connettori, gli adattatori dei canali) vengono misurati ma non bloccano la build:
applicare la stessa soglia a codice che non abbiamo progettato noi porterebbe a test
pieni di mock che comprano un numero invece di dare fiducia.

Se aggiungi un file al livello piattaforma, servono test che fallirebbero se il
comportamento cambiasse. Un test che copre solo il caso ideale non basta.

## L'architettura, in un paragrafo

Un agent è **dati**, non codice. `AgentSpec` è il contratto: il Builder lo
modifica, il database ne gestisce le versioni, `app/agents/factory.py` lo istanzia
e un cliente può salvarlo nel proprio repository Git come YAML. Tutto ciò da cui è
composto un agent è una **capability** — ricerca nella conoscenza, ricerca web,
controllo del budget, un insieme di skill — dichiarata nel codice con metadati e
composta tramite configurazione. La configurazione può raggiungere solo ciò che il
codice ha registrato.

Ne derivano due regole, a cui riconducono quasi tutti i commenti in review:

**Gli ID sono permanenti.** L'ID di una capability compare negli spec salvati e nei
repository dei clienti. Puoi rinominare liberamente la classe Python; cambiare l'ID
è una modifica incompatibile.

**Valida alla pubblicazione, non all'esecuzione.** Un agent configurato male deve
essere rifiutato mentre qualcuno sta guardando un modulo, non alle 3 di notte
durante una conversazione con un cliente.

## Aggiungere una capability

Una cartella sotto `app/agents/capabilities/`, con la stessa struttura delle altre:

```
app/agents/capabilities/your_thing/
    __init__.py        # registrazione ed export pubblici
    _capability.py     # la sottoclasse di AbstractCapability
    _toolset.py        # i suoi strumenti, se ne ha
    README.md          # le decisioni alla base, non una descrizione del codice
```

Registrala in `load_builtins()` dentro `_registry.py`, altrimenti per il Builder non
esiste — questo accoppiamento è voluto.

Se la capability può agire sul mondo esterno, imposta `side_effecting=True`. Questo
rende predefinita l'approvazione umana; dimenticare quel flag è il modo in cui un
agent finisce per inviare email senza supervisione.

## Pull request

- Un solo tema per PR. Un refactoring e una funzionalità nello stesso diff non
  vengono revisionati bene né come l'uno né come l'altra.
- Le correzioni di bug includono un test di regressione che fallisce senza la fix.
- Nella descrizione spiega cosa hai deciso e perché. Il codice mostra già il cosa.

## Sicurezza

Non aprire una issue pubblica per una vulnerabilità. Vedi [`SECURITY.md`](SECURITY.it.md).

## Licenza

Contribuendo accetti che il tuo lavoro sia rilasciato sotto Apache License 2.0, gli
stessi termini del resto di questo repository. Non è richiesto alcun CLA.
