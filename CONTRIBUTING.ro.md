<!-- source_sha: b6f147825e01 -->

# Cum contribui la AgenticOS

[English](CONTRIBUTING.md) · [Polski](CONTRIBUTING.pl.md) · [Deutsch](CONTRIBUTING.de.md) · [Español](CONTRIBUTING.es.md) · **Română**

Mulțumim pentru interes. Acest document lasă deoparte formalismul și merge direct la
lucrurile care chiar duc la respingerea unui pull request.

## Ștacheta de calitate

Codul intră atunci când un maintainer l-ar îmbina fără modificări. Concret:

- **Complet tipizat.** Fără `Any`, fără `# type: ignore`, fără `except:` care face o
  eroare să dispară. Modelează cu tipuri precise, nu cu dicționare generice.
- **Erorile sunt vizibile.** Oprește execuția cu un mesaj clar; nu înghiți niciodată
  o excepție și nu masca un bug cu un fallback. Un răspuns greșit și tăcut este mai
  rău decât o eroare fatală.
- **Fără balast.** Fără abstractizări speculative, parametri nefolosiți, cod
  comentat sau ramuri „pentru orice eventualitate”.
- **Comentariile explică *de ce*.** Ce face codul se vede; de ce o face în acel fel
  nu se vede, iar exact asta îi trebuie cititorului peste șase luni.
- **Aliniază-te la codul din jur.** Convențiile existente câștigă în fața
  preferințelor personale.

## Configurare inițială

```bash
make dev            # postgres, redis, api, worker, frontend
make seed           # o organizație, un owner, un profil de model implicit
```

Backendul are nevoie de `VAULT_MASTER_KEY`. Fără ea, revine la `SECRET_KEY`, ceea ce
este acceptabil local, dar refuzat în producție.

## Rularea testelor

Vezi [`AGENTS.md`](AGENTS.md#testing) pentru imaginea completă. Pe scurt:

```bash
make test               # backend, cu pragul de acoperire (coverage)
make test-frontend      # teste unitare + integrare vitest, fără coverage
make test-frontend-cov  # la fel, plus pragul aplicat în CI
make test-e2e           # playwright
make check              # toate verificările CI în afară de e2e — rulează-l înainte de PR
```

**`make test-frontend` nu măsoară acoperirea, iar singurul prag obligatoriu din
frontend este cel de coverage.** Este bucla rapidă de lucru; `make check` este
verificarea completă.

**Stratul de platformă este menținut la 100% acoperire** și CI-ul impune acest prag.
Asta înseamnă `app/agents/`, catalogul de permisiuni, vault-ul și serviciile
construite peste ele. Subsistemele moștenite din șablon (pipeline-ul RAG,
conectorii, adaptoarele de canale) sunt raportate, dar nu blochează buildul — a
impune același prag unui cod pe care nu l-am proiectat noi ar însemna teste pline
de mock-uri care cumpără o cifră, nu încredere.

Dacă adaugi un fișier în stratul de platformă, el are nevoie de teste care ar pica
dacă s-ar schimba comportamentul. Un test care parcurge doar cazul fericit nu este
suficient.

## Arhitectura, într-un singur paragraf

Un agent este **date**, nu cod. `AgentSpec` este contractul: Builderul îl editează,
baza de date îl versionează, `app/agents/factory.py` îl instanțiază, iar un client
îl poate salva în propriul repository Git ca YAML. Tot ceea ce compune un agent este
o **capability** — căutare în baze de cunoștințe, cercetare web, control de budget,
un set de skill-uri — declarată în cod cu metadate și asamblată prin configurare.
Configurarea nu poate accesa niciodată mai mult decât a înregistrat codul.

De aici decurg două reguli, la care revin majoritatea comentariilor din review:

**ID-urile sunt permanente.** ID-ul unei capability apare în spec-urile salvate și
în repository-urile clienților. Poți redenumi liber clasa Python; schimbarea ID-ului
este o modificare incompatibilă (breaking change).

**Validează la publicare, nu la rulare.** Un agent configurat greșit trebuie refuzat
cât timp cineva are formularul în față, nu la 3 dimineața într-o conversație cu un
client.

## Adăugarea unei capability

Un singur dosar sub `app/agents/capabilities/`, urmând structura celorlalte:

```
app/agents/capabilities/your_thing/
    __init__.py        # înregistrare + exporturi publice
    _capability.py     # subclasa AbstractCapability
    _toolset.py        # instrumentele ei, dacă are
    README.md          # deciziile din spatele ei, nu descrierea codului
```

Înregistreaz-o în `load_builtins()` din `_registry.py`, altfel nu există pentru
Builder — această cuplare este intenționată.

Dacă acea capability poate acționa asupra lumii exterioare, marcheaz-o cu
`side_effecting=True`. Asta face ca aprobarea umană să fie implicită, iar uitarea
acestui flag este modul în care un agent ajunge să trimită e-mailuri nesupravegheat.

## Pull request-uri

- O singură temă per PR. Un refactoring și o funcționalitate în același diff nu vor
  fi evaluate bine nici ca una, nici ca cealaltă.
- Corecțiile de buguri vin împreună cu un test de regresie care pică fără remediere.
- Explică în descriere ce ai decis și de ce. Codul arată deja *ce* s-a schimbat.

## Securitate

Nu deschide un issue public pentru o vulnerabilitate. Vezi [`SECURITY.md`](SECURITY.ro.md).

## Licență

Contribuind, ești de acord ca munca ta să fie licențiată sub Apache License 2.0, în
aceiași termeni ca restul acestui repository. Nu există CLA.
