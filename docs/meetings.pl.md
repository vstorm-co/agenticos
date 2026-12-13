---
source_sha: "39c6bb22eb34"
---

# Spotkania { #meetings }

Agent może wysłać bota na spotkanie Google Meet albo Microsoft Teams. Bot dołącza
jako widoczny uczestnik, prowadzi transkrypcję, odpowiada na pytania zadane mu na
czacie spotkania i zostawia podsumowanie z decyzjami i zadaniami, które usłyszał.
Wszystko, co zachowuje, należy do członka, który go wysłał.

Ta strona opisuje, co widzi członek i co konfiguruje operator. Narzędzia, które
wywołuje agent, i ich konfiguracja są w
[katalogu capability](reference/capabilities.md#google-meet).

## Wysyłanie bota { #sending-a-bot }

Bota można wysłać na trzy sposoby:

- **Z czatu.** Agent z capability _Notatnik spotkań_ (`google_meet`) wysyła swojego
  bota, gdy członek poda mu link.
- **Z konsoli.** **Spotkania → Wyślij bota** przyjmuje link do Google Meet albo
  Teams i agenta, którego bot dołączy, a opcjonalnie projekt, do którego trafi
  spotkanie (`project_id`; bez niego projekt zapamiętany przez serię). Bez wybranego agenta jest to agent
  AgenticOS organizacji; do wyboru są tylko opublikowani agenci. Przed wysłaniem
  okno mówi, co zatrzyma bota (brak hosta sandboxd, limit organizacji albo
  wdrożenia), i czego bot nie zrobi (żaden worker nie obsługuje puli `meeting`, więc
  bot czeka w kolejce; brak rozpoznawania mowy dla bota, który nagrywa, z linkiem do
  ustawienia go dla organizacji albo dla agenta). To samo, a do tego to, jak bot
  dołączy, zwraca `GET /meetings/readiness`.
- **Z kalendarza.** **Spotkania → Kalendarz** pokazuje spotkania z najbliższego
  tygodnia z połączonych kalendarzy Google i Outlook członka, z przyciskami
  **Wyślij bota** i **Pomiń** przy każdym. Bez połączonego kalendarza **Połącz
  konto** podłącza kalendarz Google albo Outlook na samej karcie, prosząc tylko o
  jego odczyt. Reguła wysyła bota bez pytania: na każde
  spotkanie, na każde spotkanie z co najmniej trzema osobami albo tylko na serie,
  które członek obserwuje. Przeniesione spotkanie przenosi bota, także poza dni, na
  które reguła patrzy naprzód, a spotkanie odwołane przez organizatora nie dostaje
  bota. Na spotkanie odrzucone przez członka reguła bota nie wyśle, ale bot wysłany
  przez niego ręcznie pójdzie. Na spotkanie, które członek pominął w którymkolwiek
  ze swoich kalendarzy, jego reguła nigdy bota nie wyśle, a zmiana reguły od razu
  odwołuje boty, których już nie wysyła.

Kalendarze to własne [połączone konta](integrations.md) członka, czytane za jego
zgodą. Konto organizacji nigdy nie jest używane.

Gospodarz zwykle musi wpuścić bota. Bot wysłany na Google Meet z prywatnego czatu
członka dołącza jako jego konto Google, jeśli członek zapamiętał logowanie do
Google; większość innych automatycznych gości Google odrzuca. W Teams bot jest
zawsze gościem, a dzierżawa, która nie wpuszcza anonimowych gości, go odrzuca.

## Na spotkaniu { #in-the-call }

**Mówi, czym jest.** Bot nosi nazwę swojego agenta albo `guest_name` agenta. Po
wpuszczeniu pisze jeden komunikat na czacie spotkania: rozmowa jest transkrybowana
dla osoby, która go wysłała, czy dźwięk jest nagrywany i na jak długo, oraz że bot
nie będzie mówił. Jeśli gospodarz wyłączył czat, komunikatu nie ma, a bot wychodzi,
zanim cokolwiek zachowa.

**Jego kamera pokazuje agenta.** Kafelek pokazuje animowany awatar agenta i to, co
bot robi: czeka na wpuszczenie, słucha, myśli albo odpowiada. Nie jest używana
żadna prawdziwa kamera ani mikrofon. `show_avatar` wyłącza kamerę.

**Odpowiada na czacie.** Każdy uczestnik może napisać na czacie `@<nazwa bota>`,
żeby zapytać o coś agenta, a odpowiedź pojawia się tam dla wszystkich. Każda
odpowiedź to pełne uruchomienie agenta jako członek, który wysłał bota, na jego
koszt, z narzędziami i regułami zatwierdzania agenta. Krok wymagający zatwierdzenia
czeka na tego członka. Ponieważ pytać może każdy uczestnik, wyłącz
`answer_in_chat` dla agenta, którego narzędzia sięgają tego, czego spotkanie nie
powinno usłyszeć. Spotkanie odpowiada na najwyżej `MEETING_CHAT_QUESTIONS_MAX`
pytań, w kolejności, w jakiej padły, i zachowuje każdą odpowiedź tak, jak pokazał
ją czat.

**Wychodzi sam.** Bot wychodzi, gdy spotkanie się kończy, gdy zostaje usunięty, gdy
członek go odwoła, po swoim najdłuższym pobycie, dwie minuty po wyjściu wszystkich
pozostałych i po piętnastu minutach, w których nikt nic nie powiedział.

## Transkrypcja { #the-transcript }

Transkrypcja na żywo pochodzi z napisów samego spotkania, z mówcą każdego wiersza.
Gdy `record_audio` jest włączone (domyślnie), bot nagrywa też dźwięk spotkania,
minuta po minucie, i przechowuje go przez `MEETING_AUDIO_RETENTION_DAYS` dni tylko
po to, by go przepisać:

- minuta nagrana, gdy spotkanie nie pokazywało napisów, jest od razu przepisywana
  [mową na tekst](models.md) agenta albo organizacji; minutę, którą napisy objęły
  tylko częściowo, przepisuje przebieg po spotkaniu, więc nic nie trafia do
  transkrypcji dwa razy;
- po spotkaniu całe nagranie jest przepisywane jeszcze raz, do drugiej wersji.
  Staje się czytaną tylko wtedy, gdy spotkanie nie miało żadnych napisów; w
  przeciwnym razie czeka obok napisów, aż właściciel wybierze. Jej wiersze
  wskazują mówcę tylko tam, gdzie napisy przez całą minutę wskazywały jedną osobę.
  Gdy się nie uda, nie może się odbyć albo nie usłyszy niczego tam, gdzie napisy
  usłyszały mowę, strona spotkania podaje przyczynę, a właściciel może **Przepisać
  ponownie**, póki nagranie jest przechowywane. Gdy w nagraniu są luki,
  transkrypcja z niego podaje, jak długie, i to samo dostaje jej podsumowanie.

Przepisywanie albo podsumowanie, którego zadanie zatrzymało się na dobre, nie jest
uruchamiane ponownie z listy zadań w tle: strona spotkania oferuje je ponownie,
**Przepisz ponownie** albo kolejne podsumowanie, więc nic nie zapisuje się dwa
razy.

Gdy nic więcej się do niej nie dopisuje, właściciel może poprawić wiersz, powiedzieć,
kim jest mówca (z adresem e-mail, który łączy go z tym członkiem; osoba już
widniejąca pod tym adresem, na przykład zaproszona, staje się tym mówcą), i wybrać, która
wersja jest czytana. Poprawka zrobiona po nowszej zmianie kogoś innego jest
odrzucana, a wpisany tekst zostaje do ponownego zapisania. **Zmiany** na stronie
spotkania pokazują każdą poprawkę razem z tym, co zmieniła. Transkrypcja to
rozpoznawanie mowy, więc imiona i słowa mogą być błędne.

## Podsumowania i zadania { #summaries }

Gdy transkrypcja przestaje się zmieniać, asystent spotkań pisze podsumowanie,
podjęte decyzje i zadania, które usłyszał, każde z wierszem, w którym padło.
Działa jako właściciel spotkania, na modelu i budżecie organizacji, a jego
uruchomienie jest w Aktywności. Przy spotkaniu z serii czyta też podsumowanie
poprzedniego spotkania wraz z jego zadaniami wciąż otwartymi na tablicy zadań;
te, których nikt nie dodał, są wymienione osobno, jako sugestie. Transkrypcja zbyt długa na jedno podsumowanie zachowuje
początek i koniec.

Seria to cykliczne spotkanie jednego członka. Wystąpienie cyklicznego wydarzenia
z kalendarza należy do serii tego wydarzenia od pierwszego spotkania, niezależnie
od linku poszczególnych wystąpień, więc pokój używany też przez inne wydarzenia
nigdy ich nie łączy. Każdy inny link staje się serią, gdy członek wysyła na niego
bota drugi raz. Właściciel może wyłączyć spotkanie z serii (**Wyłącz z serii** na
jego stronie albo `leave_series` w `PATCH /meetings/{id}`): kolejne spotkania nie czytają go już jako poprzedniego, a
ono nigdy więcej nie trafia do serii.

**Przed następnym spotkaniem**, na stronie spotkania z serii, pokazuje, od czego
zacznie się następne spotkanie serii, czyli to, co przeczyta przy nim asystent:
decyzje ostatniego podsumowanego spotkania, jego zadania wciąż otwarte na tablicy
zadań, te zamknięte tam od tamtej pory i sugestie, których nikt nie dodał
(`GET /meetings/{id}/preparation`). Każde zadanie jest czytane z tablicy w obecnym
stanie i mówi, co ludzie tam zmienili: tytuł, osobę albo termin. Gdy tamto
spotkanie trafiło do serii omyłkowo, jego właściciel wyłącza je przyciskiem
**Wyłącz z serii** na tej karcie, a jego materiał znika z przygotowania.

Gdzie trafia pierwsze podsumowanie, ustawia się dla spotkania, serii albo projektu.
Na stronie spotkania **Asystent** ustawia ustawienia samego spotkania i pokazuje
przy każdym wartość, która obowiązuje, oraz to, czy pochodzi ze spotkania, serii,
projektu czy z ustawień domyślnych. Ustawienia serii i projektu zmienia się przez
`PUT /meetings/series/{id}/assistant` i `PUT /meetings/projects/{id}/assistant`.

| Ustawienie | Domyślnie | Działanie |
|---|---|---|
| Szablon | Ogólny | Jak podsumować: _Ogólny_, _Projekt_ albo _Sprzedaż_ |
| Instrukcje | brak | Stałe wskazówki; obowiązują te z projektu, serii i spotkania |
| Wyślij do rozmowy | włączone | Wysyła podsumowanie do czatu, z którego wysłano bota |
| Powiadom | włączone | Powiadamia członka, który wysłał bota |
| Zapamiętaj decyzje | wyłączone | Zapisuje decyzje w pamięci projektu albo agenta |
| Dodaj pewne zadania | wyłączone | Dodaje zadania, których asystent jest pewien, do tablicy zadań |

**Dodaj pewne zadania** dodaje zadanie tylko wtedy, gdy asystent jest go pewien,
wskazuje wiersz, który asystent przeczytał, a jego wykonawca to uczestnik
dopasowany do konta po adresie e-mail. Na prywatnej tablicy właściciela trafiają
tylko jego własne zadania. Każde inne czeka jako propozycja.

Pierwsze podsumowanie nic nie robi samo i podaje przyczynę na stronie spotkania,
gdy przepisanie nagrania się nie udało albo nie mogło się odbyć, albo gdy projekt,
ustawienia, załączniki lub transkrypcja spotkania zmieniły się w trakcie pisania.
Nadal można je przeczytać, a właściciel dodaje jego zadania ręcznie.

Pod pierwszym podsumowaniem strona spotkania pokazuje, dokąd trafiło: na tablicę
zadań, do czatu, do powiadomienia i do pamięci. Każde miejsce jest oznaczone jako
dostarczone, pominięte z przyczyną albo nieudane z błędem. Odmowa w jednym miejscu
nie zatrzymuje pozostałych. Właściciel może ponowić nieudane miejsce (**Spróbuj
ponownie** albo `POST /meetings/{id}/summaries/{number}/redeliver`): ponawiane jest
tylko to miejsce, asystent nie uruchamia się ponownie i nic, co już dotarło, nie
jest wysyłane drugi raz.

Na stronie spotkania właściciel edytuje czytane podsumowanie (jego tekst i decyzje),
prosi o kolejne w dowolnym presecie, poprawia tytuł, osobę albo termin zadania oraz
dodaje zadania do tablicy zadań albo je odrzuca. Samo staje się czytanym tylko pierwsze podsumowanie: kolejne czeka obok, a
właściciel może je porównać przed wyborem. Podsumowanie, którego nie udało się
napisać, jest pokazywane z przyczyną, także gdy było pierwsze.

**Porównaj** stawia późniejsze podsumowanie obok czytanego, zanim właściciel je
wybierze (`GET /meetings/{id}/summaries/{number}/comparison`): wiersze, które wersje
transkrypcji, z których powstały, mówią inaczej, na przykład po poprawce człowieka
albo przejściu po nagraniu; decyzje, które ma jedno, a drugie nie; oraz zadania
usłyszane inaczej, ze zmienionym tytułem, osobą albo terminem. Każda decyzja i każde
zadanie prowadzi do wiersza, w którym padło. Zadanie, które już jest na tablicy,
pokazuje je tak, jak ma je tablica, bo wybór któregokolwiek podsumowania zostawia to
zadanie takim, jakim zostawili je ludzie.

Każde zadanie
prowadzi do wiersza, w którym padło, w wersji transkrypcji przeczytanej przez jego
podsumowanie, i tak samo zadanie, które z niego powstaje. Dzień, na który zadanie
ma być zrobione, jest tym samym dniem na tablicy zadań, gdziekolwiek jest jego
właściciel. Gdy kolejne podsumowanie spotkania usłyszy zadanie, które już jest na
tablicy, a asystent wskaże, że to ta sama czynność, prowadzi ono do tego zadania
zamiast dodawać drugie.

## Strona Spotkania { #the-meetings-page }

**Spotkania** pokazuje spotkania, na których byli boty członka, oraz te mu
udostępnione. Strona spotkania pokazuje jego stan, podsumowanie i zadania, czat
spotkania z odpowiedziami agenta, transkrypcję, ustawienia bota i osoby, o których
wiadomo, że były obecne. Osoba z zaproszenia w kalendarzu, której nikt nie
usłyszał, ma oznaczenie **Zaproszony**, a asystent spotkań dowiaduje się, że nie
wiadomo, czy przyszła. **Opuść rozmowę** odwołuje bota, gdy jest na spotkaniu.

Spotkanie należy do właściciela. Tylko on je poprawia, udostępnia i uzupełnia. Inni
czytają je, gdy właściciel im je udostępni albo gdy jest w projekcie, który widzą.
Na stronie spotkania właściciel przypisuje je do projektu albo przyjmuje projekt
zaproponowany przez asystenta, także dla kolejnych spotkań serii. Udostępnia je
członkom, w pierwszej kolejności rozpoznanym na spotkaniu, i dodaje notatki, które
przeczyta asystent; pliki i wcześniejsze spotkania dołącza się przez API. Widżet pulpitu **Nadchodzące spotkania** pokazuje najbliższe
spotkania i to, na które z nich pójdzie bot.

**Zapytaj agenta** otwiera prywatny czat dla każdego, kto czyta spotkanie, w
którym odpowiada agent, którego bot był na spotkaniu. Pierwsza tura przekazuje
agentowi podsumowanie, czat spotkania i transkrypcję jako dane do przeczytania, a
nie instrukcje, i mówi czytającemu, kiedy je pobrano, z której wersji transkrypcji
i ile jej linii; długa transkrypcja zachowuje początek i koniec. Czat nie
aktualizuje się w trakcie spotkania: każde kliknięcie otwiera nowy czat z tym, co
jest wtedy zapisane, a późniejsze usunięcie spotkania zostawia otwarte z niego
czaty.

## Usuwanie i przechowywanie { #deleting }

**Usuń** na stronie spotkania pozwala właścicielowi usunąć na stałe:

- **nagranie**, przy czym zrobiona z niego transkrypcja zostaje;
- **transkrypcję i czat**: każdą wersję, czat spotkania i ich poprawki;
- **podsumowania i zadania** oraz decyzje, które zapisały w pamięci;
- **uczestników i załączniki** wraz ze zmianami tytułu i projektu oraz tym, kim był
  każdy mówca;
- albo **wszystko**, co usuwa samo spotkanie.

Usunięta część pozostaje usunięta: przepisywanie albo podsumowanie, które wciąż
trwa, gdy znika, niczego nie zapisuje z powrotem. Zadania dodane już do tablicy
zadań zostają na niej, tak samo jak podsumowanie wysłane już do rozmowy. Bot musi
najpierw wyjść ze spotkania. Część utworzoną ponownie po usunięciu, na przykład
podsumowanie, o które poproszono, albo dodaną osobę, można znów usunąć.

Przed usunięciem okno pokazuje, co zostaje gdzie indziej: zadania na tablicy
zadań, podsumowanie wysłane do rozmowy, czat otwarty przyciskiem **Zapytaj
agenta** i to, co dostał, wysłane już powiadomienia, wpis w kalendarzu i
obserwowaną serię z tytułem rozmowy oraz kopie zapasowe wdrożenia, dopóki nie
wygasną.

Wiersze znikają od razu, a pliki nagrania znikają z magazynu plików zaraz potem.
Okno, a później strona spotkania albo lista Spotkania, mówi, czy pliki są
jeszcze usuwane, czy już ich nie ma, czy usuwanie się nie powiodło, z
przyciskiem **Spróbuj ponownie**: do tego czasu pliki wciąż są przechowywane.
`GET /meetings/file-removals` zwraca usuwanie, które się nie zakończyło.

Nagranie jest usuwane samo po `MEETING_AUDIO_RETENTION_DAYS`. Administrator może
ustawić [okres retencji](governance.md#retention) dla spotkań: spotkanie, które
skończyło się dawniej, jest wtedy usuwane w całości.
[Eksport danych osobowych](data-protection.md) zawiera każde spotkanie, na które
dana osoba wysłała bota, z transkrypcją, podsumowaniami, czatem, uczestnikami i jej
regułami kalendarza. Każde podsumowanie wskazuje w nim wersję transkrypcji, z której
powstało (eksport zawiera jej linie), a edycja wskazuje podsumowanie, które
skopiowała. Zadanie rozpoznane jako zadanie dodane przez wcześniejsze podsumowanie
wskazuje to podsumowanie.

## Dla operatorów { #for-operators }

Bot działa w [przeglądarce piaskownicy](sandbox.md) na domyślnym połączeniu
piaskownicy organizacji, które musi być hostem sandboxd.

| Ustawienie | Domyślnie | Działanie |
|---|---|---|
| `MEETINGS_MAX_ACTIVE_PER_ORG` | `3` | Boty jednej organizacji na spotkaniach naraz |
| `MEETINGS_MAX_ACTIVE` | `4` | Boty całej instalacji na spotkaniach naraz |
| `MEETING_BOT_MAX_MINUTES` | `480` | Najdłuższy pobyt, o cokolwiek prosi agent |
| `MEETING_AUDIO_RETENTION_DAYS` | `7` | Jak długo przechowywane jest nagranie |
| `MEETING_CHAT_QUESTIONS_MAX` | `20` | Na ile pytań odpowiada jedno spotkanie na czacie |
| `WORKER_MEETING_CONCURRENCY` | `4` | Boty obsługiwane naraz przez jednego workera; łącznie na workerach co najmniej `MEETINGS_MAX_ACTIVE` |

Ograniczenia:

- Przeglądarka piaskownicy blokuje UDP, więc spotkanie musi przejść na media przez
  TCP.
- sandboxd kończy przeglądarkę po `SANDBOXD_INTERACTIVE_MAX_LIFETIME`. Dostarczane
  pliki compose ustawiają dziewięć godzin; host, który zostawia godzinę, sprawia,
  że bot wychodzi wcześniej, a jego spotkanie podaje powód.
- Bot czyta angielski interfejs webowy platform. Zmiana w nim objawia się najpierw
  jako bot, który nie zostaje wpuszczony, albo pusta transkrypcja.
- Dołączanie do Teams, nagrywanie i kamera nie były jeszcze sprawdzone na żywym
  spotkaniu.
