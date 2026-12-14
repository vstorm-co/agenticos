---
source_sha: "00a071afb760"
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

Potrzebujesz uprawnienia do uruchomienia wybranego agenta. Dotyczy to też
domyślnego agenta AgenticOS. Jeśli organizacja go nie ma, wysłanie bota do samej
transkrypcji wymaga `agents:run`. Przy wysyłaniu bota z kalendarza system ponownie
sprawdza uprawnienia w chwili dołączenia.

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

Administrator może podłączyć jedno osobne konto Google w **Spotkania → Konto Google
Meet**. Potrzebna jest przeglądarka do logowania (`BROWSER_SIGN_IN_CDP_URL`) i
zaufany serwer sandboxd. Zaloguj się na konto bota i po powrocie na `meet.google.com`
potwierdź zgodę na zapisanie go dla wszystkich botów Meet w organizacji. Sejf
organizacji szyfruje dane logowania. Kalendarz łączy się osobno przez OAuth lub
Bridge.

W konsoli, czacie i kalendarzu boty Meet domyślnie używają tego konta. Aby wysłać
gościa, w oknie **Wyślij bota** wybierz **Dołącz jako → Gość** lub poproś o gościa na
czacie. Bez konta bot dołącza jako gość. W Teams zawsze jest gościem. Gospodarz może
nadal musieć go wpuścić. Po nieudanej próbie właściciel może otworzyć formularz z
uzupełnionym linkiem i projektem oraz sprawdzić ustawienia przed ponownym wysłaniem.

Odłączenie konta usuwa zapisane logowanie. Bot w kolejce nie przełączy się sam na
inne konto ani na gościa. Bot, który już dołączył, zostaje do końca rozmowy. Gdy
Google wymaga ponownego logowania, podłącz konto jeszcze raz.

## Na spotkaniu { #in-the-call }

**Mówi, czym jest.** Meet pokazuje nazwę konta bota. Gość ma nazwę agenta albo `guest_name`. Po
wpuszczeniu pisze jeden komunikat na czacie spotkania: rozmowa jest transkrybowana
dla osoby, która go wysłała, czy dźwięk jest nagrywany i na jak długo, oraz że bot
nie będzie mówił. Jeśli gospodarz wyłączył czat, komunikatu nie ma, a bot wychodzi,
zanim cokolwiek zachowa.

**Jego kamera pokazuje agenta.** Kafelek pokazuje animowany awatar agenta i to, co
bot robi: czeka na wpuszczenie, słucha, myśli albo odpowiada. Nie jest używana
żadna prawdziwa kamera ani mikrofon. `show_avatar` wyłącza kamerę.

**Odpowiada na czacie.** Każdy uczestnik może zadać pytanie, wpisując
`@<nazwa bota>` na czacie spotkania. Wszyscy widzą odpowiedź. Agent dostaje
ostatnie napisy i wiadomości z czatu. Odpowiada bez dostępu do narzędzi ani
kont osobistych. Koszt każdej odpowiedzi ponosi osoba, która wysłała bota.
Aby wyłączyć odpowiedzi, wyłącz `answer_in_chat`. Bot odpowiada na maksymalnie
`MEETING_CHAT_QUESTIONS_MAX` pytań w kolejności ich zadawania i zapisuje każdą
odpowiedź w takiej postaci, w jakiej pojawiła się na czacie.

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
bota drugi raz. Właściciel może wyłączyć spotkanie z serii (**Wyłącz z serii** pod
**Seria** na jego stronie albo `leave_series` w `PATCH /meetings/{id}`): kolejne spotkania nie czytają go już jako poprzedniego, a
ono nigdy więcej nie trafia do serii.

Czytane podsumowanie zaczyna się tam, gdzie seria skończyła. **Od ostatniego
spotkania** wymienia zadania poprzedniego podsumowanego spotkania serii w obecnym
stanie tablicy zadań: zrobione, wciąż otwarte, zmienione tam (tytuł, osoba albo
termin) albo zasugerowane i nigdy niedodane, z linkiem do tamtego spotkania.
Asystent przeczytał to samo przy pisaniu podsumowania, a lista przychodzi razem z
czytanym podsumowaniem (`since_last` w `GET /meetings/{id}/summary`). Spotkanie
dopasowane do serii omyłkowo wyłącza się na jego własnej stronie i następne
spotkanie już go nie podejmuje.

Pierwsze podsumowanie powiadamia właściciela, że jest gotowe, i zapamiętuje
decyzje w pamięci projektu albo w pamięci agenta, który wysłał bota, o jego
właścicielu. Zadania są propozycjami: właściciel dodaje je do tablicy zadań
przyciskiem, pojedynczo albo wszystkie jasne naraz. Nic nie jest publikowane w
czacie.

Asystent uwzględnia najpierw instrukcje projektu, potem serii, a na końcu
samego spotkania. Instrukcje serii i projektu ustawisz przez
`PUT /meetings/series/{id}/assistant` i `PUT /meetings/projects/{id}/assistant`.

Instrukcje dla nowego spotkania możesz wpisać w oknie **Wyślij bota**.
Jeśli ponowisz żądanie lub wyślesz bota na spotkanie, w którym Twój bot już
uczestniczy, zapisane instrukcje pozostaną bez zmian. Aby je zmienić, wybierz
**Dodaj instrukcje** albo **Instrukcje dla asystenta** nad podsumowaniem. Zobaczysz tam również
instrukcje odziedziczone z projektu i serii.

Pierwsze podsumowanie niczego nie zapamiętuje i mówi dlaczego na stronie spotkania,
gdy przepisanie nagrania się nie udało albo nie mogło się odbyć, albo gdy projekt,
instrukcje, załączniki lub transkrypcja spotkania zmieniły się w trakcie pisania.
Nadal można je czytać, a właściciel dodaje zadania ręcznie.

Na dole pierwszego podsumowania strona spotkania mówi, co zrobiło samo:
powiadomienie i pamięć, każde dostarczone albo pominięte z przyczyną, a nieudane z
błędem. Odmowa jednego nie zatrzymuje drugiego. Właściciel może ponowić nieudane
(**Spróbuj ponownie** albo `POST /meetings/{id}/summaries/{number}/redeliver`):
próbowane jest tylko ono, asystent nie uruchamia się ponownie i nic już
dostarczonego nie jest wysyłane drugi raz.

Na stronie spotkania właściciel edytuje czytane podsumowanie (jego tekst i decyzje),
prosi o kolejne, poprawia tytuł, osobę albo termin zadania oraz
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

W module **Spotkania** widzisz spotkania swoich botów i te, które Ci udostępniono.
Strona spotkania to jedna kolumna. Pod tytułem są platforma, czas rozmowy i twarze
osób, o których wiadomo, że były obecne, potem projekt i seria obok zakładek.

W zakładce **Podsumowanie** znajdziesz zadania. **Transkrypcja** zawiera wypowiedzi,
a **Czat** odpowiedzi agenta. W zakładce **Pliki** są notatki właściciela, a w
zakładce **Historia** ustawienia bota i poprawki. Gdy bot jest na spotkaniu, strona
otwiera się na transkrypcji, a link do linii otwiera transkrypcję na niej. Osoba z
zaproszenia w kalendarzu, której nikt nie usłyszał, ma oznaczenie **Zaproszony**, a
asystent spotkań dowiaduje się, że nie wiadomo, czy przyszła. Aby wycofać bota,
wybierz **Więcej działań → Opuść rozmowę**.

Spotkanie należy do właściciela. Tylko on je poprawia, udostępnia i uzupełnia. Inni
czytają je, gdy właściciel im je udostępni albo gdy jest w projekcie, który widzą.
Pod tytułem **Projekt** przypisuje spotkanie do projektu albo przyjmuje projekt
zaproponowany przez asystenta, także dla kolejnych spotkań serii.

**Udostępnij** pozwala właścicielowi wyszukać członka organizacji, wybrać
rozpoznanego uczestnika lub odebrać bezpośredni dostęp do odczytu. Sam link nie
nadaje uprawnień. Dostęp z projektu działa niezależnie.

Tylko właściciel widzi link do dołączenia do rozmowy. Udostępnienie spotkania
lub projektu pozwala przeczytać zapis spotkania, ale nie przekazuje linku do
Google Meet ani Teams, którego można użyć ponownie.

Notatki dla asystenta trafiają do zakładki **Pliki**. Pliki i wcześniejsze spotkania
dołącza się przez API. Widżet pulpitu **Nadchodzące spotkania** pokazuje najbliższe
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
zadań zostają na niej, tak samo jak wysłane już powiadomienia. Bot musi
najpierw wyjść ze spotkania. Część utworzoną ponownie po usunięciu, na przykład
podsumowanie, o które poproszono, albo dodaną osobę, można znów usunąć.

Przed usunięciem okno pokazuje, co zostaje gdzie indziej: zadania na tablicy
zadań, czat otwarty przyciskiem **Zapytaj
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
