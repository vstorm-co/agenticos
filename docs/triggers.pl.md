---
source_sha: "d663caf7b0c5"
---

# Konfigurowanie triggera zdarzeniowego { #setting-up-an-event-trigger }

**Trigger zdarzeniowy** uruchamia agenta, gdy coś wydarzy się gdzie indziej.

Są dwie drogi, którymi to do nas dociera, a to, której używa dane źródło, jest
sprawą tego źródła, a nie twoją:

- **Wypychane.** Provider wysyła POST-em uwierzytelniony payload: **GitHub**,
  **HubSpot**, **Zendesk**, **Linear** albo cokolwiek, co potrafi wysłać uwierzytelniony JSON
  (źródło **API**).
- **Odpytywane.** Platforma czyta podłączone konto według harmonogramu: skrzynki
  (**Gmail**, **Outlook**), pliki (**Google Drive**, **OneDrive & SharePoint**) i
  kalendarze (**Google Calendar**, **Outlook Calendar**). Nic nie jest do nas
  wysyłane, więc nie ma URL-a do skonfigurowania ani sekretu do przechowania.
  Podłączasz konto i to cała konfiguracja.

[Koncepcje](concepts.md#trigger) opisują, czym trigger _jest_ i jak zachowuje się
uruchomiony run; [Nadzór](governance.md) opisuje, co on wydaje i jak obsługiwana
jest odmowa.

Ta strona jest o tym, co robisz dalej: jak skierować prawdziwego providera na
webhook, co musi zawierać dostarczenie i jak przetestować całość z laptopa.

!!! tip "Jeśli potrzebujesz tylko zegara, chodzi ci o harmonogram"

    Żadnego webhooka, żadnego sekretu, żadnego providera do skonfigurowania.

    Każdy z tych dwóch rodzajów może zacząć od zasianego **szablonu**
    (`GET /trigger-templates`). Szablon harmonogramu — „podsumuj moje otwarte
    pull requesty każdego ranka w dzień roboczy” — wypełnia z góry prompt i
    sensowną kadencję. Szablon zdarzeniowy — „posegreguj nowe issue”, „napisz
    szkic odpowiedzi na maila” — wypełnia z góry prompt na kroku wiadomości
    swojego własnego źródła. Żaden nie zaczyna od pustego pola.

## Strefa czasowa harmonogramu { #a-schedules-time-zone }

Harmonogram ustawiony na porę dnia - codziennie o 09:00, w dni robocze o 08:30 -
jest czytany w **strefie czasowej**, nazwie IANA takiej jak `Europe/Warsaw`. Nowy
bierze twoją, ze strefy czasowej na twoim koncie, chyba że formularz albo API
wskaże inną (`time_zone`). Trzyma swoją godzinę przez zmianę czasu: „codziennie o
09:00” w Warszawie to 08:00 UTC zimą i 07:00 UTC latem, a run przesuwa się razem z
nią. Harmonogram zapisany, zanim harmonogramy miały strefy, jest czytany w UTC,
jak zawsze, dopóki ktoś nie wybierze mu strefy. Harmonogram interwałowy nie ma
pory dnia ani strefy.

## Surowe wyrażenia cron { #raw-cron-expressions }

Nowe i świadomie edytowane harmonogramy używają pięciu pól według zasad croniter 7.
Krok zaczynający się od maksimum pola wybiera tylko tę wartość: `59/15 * * * *`
oznacza minutę 59, a `*/15 * * * *` — co 15 minut. Do powtarzanego kroku użyj drugiej postaci.

Migracja `0376_croniter7_schedules.py` przepisuje istniejące kroki od maksimum tak,
aby zachowały dotychczasowy rytm. Obejmuje rutyny, ekspozycje workflowów, zapisane
grafy workflowów i zestawy ewaluacji. Zachowuje strefy czasowe i terminy następnych
runów. Przed migracją zatrzymaj stare API i workery. Wykonywalny harmonogram,
którego nie da się zachować, przerywa transakcję ze wskazaniem rekordu; popraw go
przed ponowieniem. Niedokończone szkice pozostają do edycji. Downgrade zapisuje
nowe kroki wybierające maksimum jako pojedynczą wartość. Nieistniejące godziny
podczas zmiany czasu są pomijane.

## Harmonogram, którego ostatni run wciąż trwa { #a-schedule-whose-last-run-is-still-going }

Termin harmonogramu może nadejść, gdy run odpalony poprzednim razem wciąż
trwa - nocna synchronizacja, która trwa dłużej niż noc, albo run zaparkowany na
zatwierdzeniu, którego nikt nie rozstrzygnął. O tym, co się wtedy dzieje,
decyduje **Jeśli poprzedni run wciąż trwa** (If the previous run is still going) w formularzu harmonogramu,
`overlap` w API:

| Opcja                | `overlap`          | Co robi                                                                                                        |
| -------------------- | ------------------ | -------------------------------------------------------------------------------------------------------------- |
| Skip this run        | `skip` (domyślnie) | Wystąpienie przepada, a harmonogram czeka na kolejny termin. Wolny agent działa tak często, jak zdąży skończyć |
| Run when it finishes | `queue`            | Odpala raz po zakończeniu poprzedniego runu, niezależnie od tego, ile wystąpień minęło                         |
| Run anyway           | `allow`            | Odpala o czasie, do tego samego logu runów, więc dwa runy nachodzą na siebie i płaci się za oba                |

Trigger zdarzeniowy nie ma takiego ustawienia: każde dostarczenie to osobne
odpalenie.

Wszystko poniżej dotyczy przypadku zdarzeniowego.

## Dokąd trafia odpowiedź i kiedy rutyna się kończy { #answers-and-ends }

Każde uruchomienie jest zapisane w dzienniku uruchomień triggera. `answer_to` mówi, gdzie odpowiedź
trafia dodatkowo do osoby, która go utworzyła (#2575): `primary`, domyślnie, to jej własna rozmowa z
agentem, więc wszystko, co jej mówi, jest w jednym miejscu; `conversation` to jeden z jej innych czatów
(`delivery_conversation_id`), dla rutyny utworzonej w tym czacie, albo [pokój](console.md#room-work), w którym jest; `run_log` nie wysyła nigdzie indziej.

Gdy rutyna utworzona w czacie prywatnym w komunikatorze otwiera nowy czat dla każdego
uruchomienia (`chat_mode=per_run`), bot publikuje każdą odpowiedź także w tym czacie (zob.
[Odpowiedzi rutyn w czacie prywatnym](channels.md#routine-answers-in-a-private-chat)); status to
`pending`, dopóki nie zostanie wysłana.

Dostarczane jest tylko ukończone uruchomienie z odpowiedzią, a dostarczenie, które nie może wylądować -
czat usunięto - zostawia uruchomienie w dzienniku zamiast je psuć. Czat, który nie należy do
wywołującego, to 404, a zmiana miejsca dostarczenia przez kogoś innego niż twórca kończy działanie
triggera w imieniu twórcy, bo decyduje o tym, kto czyta to, co zwróciły połączenia twórcy.

`ends_at` zatrzymuje rutynę samoczynnie, na „miej to na oku do piątku”. Pierwsze uruchomienie
przypadające po nim wstrzymuje trigger zamiast go wykonać i zapisuje `ended` w ścieżce audytu; koniec
już przeszły jest odrzucany. Wznowienie wymaga późniejszego `ends_at` albo żadnego.

`monthly_budget_usd` daje rutynie własny limit: ile mogą kosztować uruchomienia, które rozpoczęła, w
miesiącu kalendarzowym. Gdy zostanie wykorzystany, jej uruchomienia są pomijane, zanim otworzy się run,
rutyna jest pokazana jako wstrzymana z powodu budżetu i rusza od pierwszego bez ręcznego wznawiania.
Tylko zawęża limity agenta i organizacji. Uruchomienie, które trwa w chwili przekroczenia limitu, kończy
się, bo limit dotyczy tego, co wydano, a nie prognozy.

Uruchomienie zaparkowane na zatwierdzeniu nie zaczęło jeszcze swojej kontynuacji: zatwierdzone, gdy
miesiąc rutyny jest już wydany, kończy się jako `budget_exceeded` bez wywołania modelu.

## Gdzie żyją w produkcie i jak je nazywać { #where-they-live-in-the-product-and-what-to-call-them }

**Rutyny** (Routines) to parasol - nawigacja, strona, własny panel agenta, boczny pasek
czatu i kafelek na dashboardzie używają tego jednego słowa, więc człowiek spotyka
ten sam rzeczownik, gdziekolwiek trafi. Dwie rodziny pod tym parasolem pozostają
rozróżnione, bo zachowują się inaczej: **harmonogram** odpala się z zegara,
**trigger** odpala się na przyjściu czegoś. Tym, czemu nie wolno było się różnić,
był parasol — i tak właśnie nawigacja zaczęła mówić „Routines” nad panelem
zatytułowanym „Schedules & triggers” (#594).

Cztery powierzchnie, jedna lista:

| Gdzie                                     | Do czego służy                                                                                                                                      |
| ----------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Rutyny** (`/routines`)                | Każda rutyna w organizacji i dwa sposoby, żeby zacząć nową                                                                                          |
| Zakładka **Dostępność** (Availability) agenta          | Tylko rutyny tego agenta, obok miejsca, gdzie konfiguruje się jego ekspozycję                                                                       |
| Sekcja Routines w bocznym pasku **czatu** | To, co agent, z którym rozmawiasz, robi sam z siebie                                                                                                |
| Kafelek **Rutyny** na dashboardzie      | Najbliższe na górze, wraz z tym, jak poszło ostatnie odpalenie - rutyna psująca się co godzinę jest niewidoczna gdziekolwiek indziej na tej stronie |

Kafelek dashboardu można dodać z `Customize` i jest na domyślnym układzie pod
**Wymaga uwagi** (Needs attention). Czyta tę samą listę obejmującą całą organizację, więc ten,
kto może widzieć agentów, widzi ich rutyny; wynik i koszt w każdym wierszu
wymagają `runs:view` i po prostu ich nie ma bez tego uprawnienia.

## Wstrzymywanie i archiwizowanie rutyny { #pausing-and-archiving }

Rutyna, która nie działa, jest w jednym z dwóch stanów i każdy znaczy co innego.

**Wstrzymana** to stan tymczasowy. Rutyna zostaje na liście z plakietką **Wstrzymana**, a rutyna
zdarzeniowa zachowuje webhook u dostawcy, więc wznowienie to jedno kliknięcie. Rutynę wstrzymuje
człowiek, a platforma wstrzymuje ją sama po kolejnych błędach, w dniu jej końca albo gdy jej twórca
nie może już uruchamiać agenta.

**Zarchiwizowana** znaczy, że nie jest już potrzebna. Rutyna się zatrzymuje, znika z domyślnej listy
(filtr **Zarchiwizowane** na stronie Rutyny i **Pokaż zarchiwizowane** w panelu agenta znów ją
pokazują), a webhook zarejestrowany automatycznie zostaje usunięty u dostawcy. Nic nie jest kasowane:
jej runy, log runów, sekret i konfiguracja zostają. Zarchiwizowanej rutyny nie można edytować ani
uruchomić teraz; najpierw trzeba ją przywrócić. Obserwacje (watche) archiwizuje się tak samo.

**Przywróć** sprowadza ją z powrotem jako wstrzymaną, nigdy działającą, żeby ktoś włączył ją
świadomie. Przywrócenie zeruje licznik błędów i zaczyna jej miesięczny budżet od nowa: wydatki sprzed
archiwizacji nie liczą się do miesiąca, w którym wraca. Webhook usunięty przy archiwizacji jest
rejestrowany ponownie; jeśli dostawca odmówi, rutyna przechodzi na dostarczanie ręczne i pokazuje URL
do wklejenia.

Rutynę może zarchiwizować lub przywrócić ten, kto może ją wstrzymać lub wznowić: jej twórca albo
każdy z `agents:edit` na agencie. Obserwację archiwizuje osoba, do której należy. API to
`POST /agents/{agent_id}/triggers/{trigger_id}/archive` i `/unarchive` oraz
`POST /me/watches/{watch_id}/archive` i `/unarchive`; listy pomijają zarchiwizowane wiersze, chyba
że poprosi się o nie przez `include_archived=true`.

Baza danych zapisuje, kiedy każda rutyna i obserwacja ostatnio przestała działać (`paused_at`),
niezależnie od tego, co ją zatrzymało.

Archiwizacja agenta archiwizuje też jego rutyny i obserwacje, a jego przywrócenie sprowadza je
wstrzymane; zobacz [Archiwizowanie agenta](concepts.md#archiving-an-agent).

Rutynę można przekazać innemu członkowi, który może uruchomić jej agenta, ikoną przekazania w jej
wierszu. Rutyna, która działała jako jej twórca, przestaje tak działać: **Uruchamiaj jako ja** się
wyłącza, to, do czego sięgała na komputerze lub w czacie twórcy, zostaje odcięte, a ona jest
wstrzymana, dopóki nowy właściciel nie przejrzy, do czego ma dostęp. Tak samo każda inna rutyna, bo jej przegląd był zgodą poprzedniego twórcy. Oddanie jej z powrotem nie włącza ponownie **Uruchamiaj jako ja**;
zobacz [Zmiana właściciela](permissions.md#changing-the-owner).

## Porządki w rutynach { #housekeeping }

[Porządki](governance.md#housekeeping) podpowiadają, co zrobić z rutyną, której chyba nikt nie
potrzebuje: wstrzymać albo zarchiwizować taką, której wyników nikt nie czyta, zarchiwizować długo
wstrzymaną, usunąć długo zarchiwizowaną, a rzadziej uruchamiać taką, która działa znacznie częściej,
niż ktoś czyta jej wyniki, albo za każdym razem daje tę samą odpowiedź.

Podpowiedź widać na wierszu rutyny jako plakietkę z powodem. Jej menu **Przejrzyj** zawiera akcje
samego wiersza dla tego powodu - **Zmień częstotliwość** otwiera edytor harmonogramu na proponowanym
rytmie, **Uruchamiaj tylko ręcznie** wstrzymuje rutynę, **Zamień na obserwację** otwiera nową
obserwację z zadaniem rutyny i pasującym odstępem i wstrzymuje rutynę, gdy obserwacja powstanie, a
**Usuń** prosi o potwierdzenie - oraz dwie, które ma każda podpowiedź: **Zachowaj** i **Przypomnij
później**.

Menu widzi tylko ktoś, kto może działać na rutynie, a szacowaną oszczędność tylko ktoś, kto może
widzieć wydatki. **Zamień na obserwację** pojawia się tylko wtedy, gdy organizacja ma włączone
obserwacje, a ty masz własne połączenie do obserwowania.

Baner nad listą liczy rutyny czekające na przejrzenie i podaje, od kiedy czekają, a komuś, kto może
widzieć wydatki, także mniej więcej, ile miesięcznie warte jest zajęcie się nimi. **Przejrzyj**
otwiera filtr **Do przejrzenia**, który pokazuje tylko je. Zamknięcie banera ukrywa go w tej
przeglądarce, dopóki nocny przebieg nie zgłosi nowej podpowiedzi.

Panel uruchomień każdej rutyny ma
kartę **Użycie**: kiedy i przez kogo ostatnio przeczytano jej wyniki, ile dni w ciągu 60 je czytano,
ile razy działała i ile to kosztowało w 30 dni, zachowanie, które wstrzymuje jej podpowiedzi, oraz
podpowiedź dotyczącą rutyny z jej menu **Przejrzyj**. Okno ustawień obserwacji ma taką samą kartę
dla obserwacji. Lista runów w panelu wymaga `runs:view`: bez niego panel zostawia kartę i mówi, że runów tej rutyny
nie możesz zobaczyć, tak jak wtedy, gdy serwer odmówi odczytu.

Gdy organizacja włączy [automatyczne wstrzymywanie](governance.md#housekeeping-auto-pause), rutyna,
której wyników nikt nie czyta, pokazuje dzień, w którym porządki ją wstrzymają, z **Zachowaj** i
**Wstrzymaj teraz**. Po wstrzymaniu jej wiersz podaje, że wstrzymały ją porządki, dopóki ktoś jej nie
wznowi.

**Run now** działa na wstrzymanej rutynie: uruchamia ją raz, a rutyna pozostaje wstrzymana, więc
rutyna uruchamiana tylko ręcznie jest o jedno kliknięcie. Obowiązują zasady wznawiania: wstrzymaną
rutynę, która działa jako jej twórca, ręcznie uruchamia tylko on, a rutyna zatrzymana po kolejnych
porażkach albo czekająca na przegląd źródeł uruchomi się dopiero po wznowieniu. Tak samo rutyna
utworzona, zanim twórca potwierdził adres, dopóki nie włączy jej z powrotem w tym przeglądzie.
Zarchiwizowanej rutyny nie można uruchomić, dopóki nie zostanie przywrócona.

## Źródła zdarzeń wielokrotnego użytku { #reusable-event-sources }

Otwórz **Źródła zdarzeń (Event sources)** w sekcji **Tworzenie i zarządzanie (Build & manage)** na pasku bocznym. Do strony zarządzania pod `/event-sources` prowadzą też selektory źródeł w rutynach i workflow.

Dodaj widżet **Źródła zdarzeń** do pulpitu, aby sprawdzić, ile widocznych dla Ciebie źródeł jest aktywnych lub wstrzymanych.

Otwórz **Źródła zdarzeń** albo wybierz **Wybierz istniejące / Utwórz nowe** w edytorze webhooka rutyny lub workflow. Każde źródło ma własne poświadczenia, konfigurację dostawcy i jeden adres do odbierania zdarzeń: `{PUBLIC_BASE_URL}{API_V1_STR}/webhooks/{source_id}`, gdzie `source_id` to UUID źródła. Skopiuj ten adres z konsoli. Nie zależy on od dostawcy ani od tego, które workflow subskrybują źródło.

Domyślna wartość `API_V1_STR` to `/api/v1`. Przy ustawieniu `/custom/v2` źródło odbiera zdarzenia pod `/custom/v2/webhooks/{source_id}`. Końcowy ukośnik w `PUBLIC_BASE_URL` jest usuwany przed dołączeniem prefiksu.

Nadawcy wysyłają żądania POST do źródła, a nie do konkretnych workflow czy bezpośrednich wyzwalaczy rutyn. Wiele rutyn i opublikowanych wejść workflow może subskrybować to samo źródło. Każdy subskrybent zachowuje własne filtry, tożsamość wykonania, uprawnienia, zgody i budżety.

Do konfigurowania źródeł, a nie do wysyłania zdarzeń, służy oddzielne API pod `{API_V1_STR}/event-sources`, które wymaga uwierzytelnienia.

!!! warning "Zaktualizuj adresy istniejących nadawców"

    Poprzedni adres `{API_V1_STR}/webhooks/sources/{source_id}` zostaje usunięty bez aliasu ani przekierowania. Podczas przełączenia zmień adresy nadawców na `{API_V1_STR}/webhooks/{source_id}` i dostosuj reguły ingress oparte na ścieżce. Istniejące identyfikatory źródeł i subskrypcje pozostają bez zmian. Wyślij nowe podpisane zdarzenie przez publiczny ingress i sprawdź odpowiedź `202 Accepted` (`200 OK` dla Linear) oraz uruchomienie subskrybującego workflow.

Domyślna widoczność to **Prywatne**. **Organizacja** udostępnia źródło zgodnie z uprawnieniami organizacji. Prawo wyświetlania pozwala zobaczyć konfigurację. Prawo używania pozwala nasłuchiwać przychodzących danych przed zastosowaniem filtrów subskrybentów, nawet bez rutyny lub workflow. Próbkę może odczytać tylko osoba, która rozpoczęła nasłuchiwanie i nadal ma prawo używać źródła. Podłączenie źródła wymaga również prawa do edycji i uruchamiania celu. Worker ponownie sprawdza uprawnienia przed wykonaniem zadania.

Wybierz GitHub, Linear, HubSpot lub Zendesk do weryfikacji właściwej dla dostawcy albo **Niestandardowy webhook** z jedną z poniższych metod. Rejestracja pozostaje ręczna: skopiuj URL źródła do konfiguracji dostawcy.

| Uwierzytelnianie niestandardowe | Konfiguracja |
| --- | --- |
| Niestandardowy HMAC | SHA-256, nazwa nagłówka, opcjonalny prefiks podpisu i kodowanie hex, base64 lub base64url; dostępny jest również wcześniejszy format podpisywania znacznika czasu |
| Basic Auth | Nazwa użytkownika i hasło |
| Klucz API | Nazwa nagłówka, tajny klucz i opcjonalny prefiks |
| Standard Webhooks | Symetryczne podpisy `v1` obejmujące ID, znacznik czasu i body; listy podpisów, pięć minut tolerancji czasu i klucze o długości 24–64 bajtów kodowane w Base64 |

W formularzu źródła wybierz klucz Vault widoczny w organizacji albo utwórz go na miejscu. Źródło zapisuje `credentials.vault_secret_id`, bez kopiowania wartości. HMAC, klucz API i uwierzytelnianie dostawcy używają `api_key`; przychodzące Basic Auth używa `webhook_credentials` z nazwą użytkownika i hasłem. Nie łącz `vault_secret_id` z polami `secret`, `username` ani `password` przekazywanymi bezpośrednio. Powiązanie klucza wymaga `secrets:view`; sekrety osobiste, z innej organizacji lub niezgodnego rodzaju są odrzucane.

Każdy przychodzący webhook ponownie odczytuje aktualną wartość Vault. Obróć klucz w Vault bez ponownego zapisywania wszystkich źródeł, które go wskazują. Usunięty klucz lub odebrana widoczność w organizacji uniemożliwia uwierzytelnienie; źródło nie wraca do starszej kopii poświadczeń. Istniejące poświadczenia przekazywane bezpośrednio przez API i poświadczenia automatycznie generowane dla źródeł zachowują zgodność.

Wyślij POST zawierający obiekt JSON; zachowana jest dotychczasowa adaptacja partii HubSpot. Przed odczytaniem JSON-a źródło weryfikuje podpis na podstawie surowej treści żądania. Poświadczenia są tylko do zapisu i trafiają do sejfu organizacji. Przechowuj je w Vault lub źródle, nigdy w definicji workflow ani przykładzie. Identyfikatory dostawcy lub skonfigurowany nagłówek ID dostawy rozpoznają ponowienia. Poświadczenia Basic Auth i klucze API nie są identyfikatorami zdarzeń. Bez ID zdarzenia ponowienia mogą uruchomić dodatkowe wykonania.

Uwierzytelniona dostawa i zadania wysyłki zapisują się wspólnie, zanim źródło potwierdzi odbiór. Błędy subskrybentów są niezależne. Worker ponawia próbę dostarczenia, gdy subskrybent tymczasowo osiągnie limit częstotliwości lub liczby równoczesnych wykonań. Zdarzenie w kolejce może użyć tylko zgody na źródło rutyny obowiązującej w chwili odbioru. Zmiana źródła wstrzymuje rutynę. Przed jej wznowieniem właściciel musi zatwierdzić nowe źródło.

Wspólny URL asynchronicznie potwierdza trwały odbiór kodem `202 Accepted` (dla Linear: `200 OK`) i nie zwraca własnej odpowiedzi workflow. Workflow ze wspólnym źródłem nie może dotrzeć do **Odpowiedz na webhook**. Dedykowane endpointy workflow zachowują odpowiedzi synchroniczne.

**Wstrzymaj źródło** zatrzymuje uruchamianie subskrybentów dla nowych dostaw. Wstrzymane źródło nadal weryfikuje i zapisuje każdą dostawę, a włączony nasłuch nadal ją przechwytuje. Wstrzymanie rutyny lub workflow dotyczy tylko tego celu. Dane zakończonych dostaw podlegają zasadom retencji zadań w tle.

Wybierz **Subskrybenci** przy źródle, aby zobaczyć, które rutyny i workflow z niego korzystają. Wybierz wpis z nazwą, aby od razu otworzyć rutynę lub workflow. Subskrybenci, których nie możesz wyświetlić, są oznaczeni jako prywatni, bez nazwy i linku. Przed usunięciem źródła odłącz wszystkich subskrybentów.

W wierszu źródła wybierz **Ostatnie dostawy (Recent deliveries)**, aby zobaczyć do 20 przyjętych dostaw, od najnowszej. Każdy wpis pokazuje czas odbioru, wewnętrzny identyfikator i liczbę prób przekazania według stanu: Oczekuje, Przekazano, Pominięto lub Błędy. **Przekazano (Handed off)** oznacza, że subskrybent przyjął zdarzenie, a nie że jego run się powiódł. Odrzucone żądania nie są zapisywane, a duplikaty nie tworzą osobnych potwierdzeń odbioru.

Jeśli masz prawo używać źródła, wybierz **Sprawdź (Inspect)** przy potwierdzeniu odbioru. W sekcji **Żądanie (Request)** zobaczysz metodę `POST` i nagłówek `X-GitHub-Event` dostawy GitHub, dopóki jest przechowywany. Treść to znormalizowany JSON, a nie oryginalne bajty żądania. Nagłówki uwierzytelniające i identyfikatory deduplikacji podane przez nadawcę nie są wyświetlane. Po czyszczeniu potwierdzenie odbioru pozostaje, ale nie można już odczytać treści ani nagłówka zdarzenia.

W sekcji **Odpowiedź (Response)** widać potwierdzenie endpointu: `202 Accepted` (`200 OK` dla Linear) z `content-length: 0` i pustą treścią. Widok nie pokazuje nagłówków proxy ani wyniku rutyny lub workflow. **Wyniki przekazania (Dispatch outcomes)** pokazują stan każdej próby oraz ewentualny kod błędu i czas zakończenia, bez wskazania subskrybenta. W tym widoku nie można ponowić dostawy zdarzenia.

### Nasłuchiwanie na aktywnym URL { #listen-on-the-live-url }

W źródle lub edytorze webhooka wybierz **Nasłuchuj zdarzenia** i w ciągu dwóch minut wyślij uwierzytelnione zdarzenie na pokazany aktywny URL. Nasłuch zwróci następne zdarzenie bez zatrzymywania dostaw: **aktywni subskrybenci nadal się wykonują**. Przechwycenie nie uruchamia dodatkowego wykonania. Przykład jest przechowywany przez dziesięć minut i ograniczony dotychczasowym limitem przypięcia 64 KB. Błąd, zbyt duży przykład lub wygaśnięcie nie zmieniają obsługi zdarzeń na żywo.

W edytorze workflow możesz też wkleić przykładowy JSON. Przykład nie jest wymagany do zapisania rutyny ani opublikowania workflow. Próbka workflow zachowuje `{body, delivery_id}`, przypięcia, powiązania i testy kroków. Gdy workflow ma kilka wyzwalaczy, wybierz właściwe wejście Webhook; nie dodano warstwy przekształcania payloadu. Zobacz [Workflow](workflows.md#reusable-webhook-sources).

## Mechanizm, raz { #the-mechanism-once }

Dedykowany trigger zdarzeniowy używa dwóch rzeczy: **URL webhooka** i **sekret
podpisujący**. Provider wysyła POST-em swój payload na ten URL i podpisuje
żądanie; platforma przelicza podpis i odpala agenta tylko wtedy, gdy oba się
zgadzają.

```mermaid
flowchart TD
    P[A provider, or your own script] -->|POST + signature header| W["/api/v1/webhooks/triggers/{source}/{id}"]
    W --> V{signature verifies?}
    V -->|no| R403["403 - refused before the runner"]
    V -->|yes| J{a JSON object?}
    J -->|no| R400["400"]
    J -->|yes| F{trigger active,<br/>filter matches?}
    F -->|no| R202["202, or 200 for Linear - nothing to do"]
    F -->|yes| SUB["queue a fire-trigger job"]
    SUB --> R202b["202, or 200 for Linear - accepted, not finished"]
    SUB -.->|later, in the worker| RUN[the agent runs, spending the org's budget]
```

- **URL** budowany jest na jednym publicznym adresie deploymentu
  (`PUBLIC_BASE_URL`), a nie na originie dashboardu - webhook serwowany jest przez
  host API, który zwykle jest innym originem niż UI. Jego kształt to:

  ```
  {PUBLIC_BASE_URL}/api/v1/webhooks/triggers/{source}/{trigger_id}
  ```

  `source` to `github`, `hubspot`, `zendesk`, `linear` albo `webhook` (nazwa źródła API na
  drucie); `trigger_id` to nieodgadywalny UUID. Dialog wypełnia to za ciebie -
  skopiuj, nie buduj tego ręcznie. **Odpytywane źródło nie ma URL-a**: nie ma
  drzwi wejściowych, a POST nazywający je dostaje odpowiedź jak każde
  dostarczenie, przy którym nie ma nic do zrobienia.

- **Podpis** to `HMAC-SHA256` kluczowany sekretem podpisującym, w schemacie
  każdego providera:

  | Źródło    | Nagłówek                      | Co jest podpisane                                                                          |
  | --------- | ----------------------------- | ------------------------------------------------------------------------------------------ |
  | `github`  | `X-Hub-Signature-256`         | Surowe body, `sha256=<hex>`                                                                |
  | `webhook` | `X-Signature-256`             | Surowe body, `sha256=<hex>` - albo czas i body, zob. [niżej](#signing-a-delivery-yourself) |
  | `hubspot` | `X-HubSpot-Signature-v3`      | Metoda, URL, body i `X-HubSpot-Request-Timestamp`, base64                                  |
  | `linear` | `Linear-Signature` | Surowe body, hex HMAC-SHA256 |
  | `zendesk` | `X-Zendesk-Webhook-Signature` | `X-Zendesk-Webhook-Signature-Timestamp` i body, base64                                     |

  GitHub, HubSpot, Zendesk i Linear podpisują swoje dostarczenia same, więc dajesz
  providerowi sekret albo używasz tego, który wydał, a on robi podpisywanie. Źródło API domyślnie używa schematu GitHuba pod
  `X-Signature-256`, który to, co skierujesz na ten URL, musi ustawić samo.
  Źródło **odpytywane** nic nie podpisuje i nie trzyma sekretu: nie było
  adresowane, tylko odczytane, a autoryzacją odczytu jest własna zgoda OAuth tego
  konta.

Ogólny `webhook` domyślnie używa powyższego podpisu. W konsoli wybierz schemat podpisu i nagłówek podczas tworzenia lub edycji triggera API. Przez API ustaw `event_config` na `{"signature_scheme":"hmac-sha256-base64","signature_header":"X-Shopify-Hmac-Sha256"}` dla Shopify albo użyj `X-Hookdeck-Signature` dla domyślnego podpisu Hookdeck. `hmac-sha256-hex` przyjmuje skrót szesnastkowy bez prefiksu. Oba podpisują dokładne surowe body i wymagają sekretu dostawcy jako `event_secret`; wielkość liter w nazwie nagłówka nie ma znaczenia.

Te tryby nie uwierzytelniają czasu, więc przechwycone żądanie można ponowić. Ogólny nagłówek ID dostarczenia nie jest podpisany i można go zmienić. Filtruj u dostawcy i użyj dedykowanej integracji, gdy jego kontrakt wymaga kontroli czasu, innej odpowiedzi sukcesu lub innego schematu podpisu. Te opcje nie implementują kontraktu webhooków Linear.

Shopify i Hookdeck zwykle nie wysyłają `X-Delivery-ID`, więc ponowienia mogą ponownie uruchomić trigger. Ten trigger nie sprawdza ich identyfikatorów dostarczenia. Podpis body nie wiąże docelowego URL ani nagłówków dostawcy: używaj osobnego sekretu dla każdej granicy zaufania i nie autoryzuj dostarczeń na podstawie niepodpisanych nagłówków sklepu lub tematu. Sekret aplikacji Shopify może być współdzielony przez sklepy; nie używaj tego trybu, gdy podpis ma dowodzić, z którego sklepu lub subskrypcji pochodzi zdarzenie.

Rotate generuje nowy sekret AgenticOS; nie pozwala wprowadzić nowego sekretu wydanego przez dostawcę. Gdy sekretem zarządza dostawca, utwórz nowy trigger i po zmianie sekretu zaktualizuj jego URL u dostawcy. Drugi podpis Hookdeck przy opóźnionej rotacji nie jest sprawdzany.

!!! danger "Podpis nie jest ozdobą"

    Bez niego URL jest jedyną rzeczą między obcym a budżetem modelowym twojej
    organizacji - a URL-e wyciekają: do logów, do historii dostarczeń providera,
    na zrzut ekranu w zgłoszeniu do supportu. Ktokolwiek ma ten URL, mógłby
    odpalać agenta do woli i wydawać z twoich limitów. Sekret jest tym, co czyni
    dostarczenie *autentycznym*, a nie tylko *poprawnie zaadresowanym*.

Żądanie, którego podpis się nie weryfikuje, jest odrzucane z `403`, zanim
runner zostanie w ogóle osiągnięty; sekret jest zapieczętowany w
[vault](secrets.md) i nigdy nie pojawia się w odczycie, w listingu ani w URL-u.

Dla Linear odpowiedzią sukcesu jest `200`, także gdy filtr niczego nie dopasuje.

!!! info "`202` znaczy przyjęte, a nie zakończone"

    Dopasowane dostarczenie jest kolejkowane jako zadanie `fire-trigger` we
    własnej transakcji żądania, a agent działa w workerze, więc provider dostaje
    swoją odpowiedź po jednym insercie, zamiast czekać na model.
    Nie czytaj `202` jako „agent odpowiedział” - od tego jest przeczytanie runa w
    **Aktywności** (Activity).

Zweryfikowane dostarczenie, przy którym nie ma nic do zrobienia - nieaktywny
trigger albo payload, którego filtr nie dopasowuje - odpowiada tym samym statusem
sukcesu co odpalone, więc posiadanie sekretu nie mówi ci nic o tym, które
triggery istnieją. Body inne niż obiekt JSON daje `400` (HubSpot przyjmuje tablicę);
Linear odrzuca nieprawidłowe body z `403`.

**Jeden trigger odpala się najwyżej 60 razy na minutę.** Zweryfikowane
dostarczenie ponad to jest odrzucane z `429` i `Retry-After`. Provider może
ponowić je po minucie, o ile podpis przejdzie kontrolę świeżości. Liczone jest dopiero, gdy podpis się
zgadza, więc nikt bez sekretu go nie wyczerpie - i to ono powstrzymuje wyciekły
sekret albo przekaźnik w pętli przed wydaniem budżetu w jedno popołudnie.

**Wartości zdarzenia są traktowane jako dane.** Domyślnie wiadomość runa
zawiera Twój prompt, a potem zdarzenie w bloku `<event_content>`. Issue, mail
lub nazwę pliku pisze nadawca. Zdanie, które brzmi jak rozkaz, pozostaje
częścią zdarzenia.

Podczas tworzenia lub edycji rutyny zdarzeniowej otwórz **Pola zdarzenia** pod
polem **Wiadomość**. Wybierz **Lub wklej przykładowy JSON** lub **Nasłuchuj
zdarzenia**, jeśli rutyna korzysta ze współdzielonego źródła webhook. Przy
zdarzeniach pobieranych przez konektor użyj próbki danych, które konektor
przekazuje rutynie. Ustaw kursor w wiadomości albo zaznacz tekst do zastąpienia.
Wybierz pole. Edytor wstawi odwołanie, na przykład `{{ issue.title }}`,
i włączy **Użyj pól zdarzenia w wiadomości**.

Włącz **Użyj pól zdarzenia w wiadomości**, aby wpisywać odwołania. Użyj indeksu
dla elementu tablicy, jak w `{{ items[0].name }}`, oraz cudzysłowu dla kluczy
dosłownych, jak w `{{ issue["short title"] }}`. Wiadomość może zawierać do
20 odwołań. To samo pole można wykorzystać wielokrotnie. Wyłącz **Użyj pól
zdarzenia w wiadomości**, aby zachować podwójne nawiasy klamrowe w zapisanej
postaci.

**Podgląd z próbką** składa prompt tylko z wiadomości i danych próbki.
Przy dostarczeniu zdarzenia odwołania są zastępowane tekstem,
liczbą, wartością logiczną lub null. Każda wartość jest oznaczona jako dane
zdarzenia. Brakujące pola, obiekty, tablice i zbyt duże wartości są oznaczane
jako niedostępne. Rutyna zapisuje wiadomość i wybrane ustawienie. Po zmianie
źródła dodaj nową próbkę, aby sprawdzić odwołania. **Uruchom teraz** używa
wiadomości w zapisanej postaci.

W API triggerów opcja `event_prompt_template: true` włącza odwołania. Przy
wyłączonej opcji rutyna używa wiadomości w zapisanej postaci.

## Rotowanie sekretu i edytowanie filtra { #rotating-the-secret-and-editing-the-filter }

URL jest **tożsamością** triggera i nigdy się nie zmienia. Sekret jest
**poświadczeniem** i jak każdy inny klucz w tym produkcie może być rotowany —
ponowne zapieczętowanie i świeży tekst jawny pokazany dokładnie raz.

```
POST /agents/{agent_id}/triggers/{trigger_id}/rotate-secret
```

Bije nowy sekret, pieczętuje go i zwraca trigger z `reveal_secret` ustawionym raz
— tym samym polem, którego używa tworzenie. Rotuj w chwili, gdy sekret mógł
wyciec; stary natychmiast przestaje się weryfikować.

Sekretu Linear nie można tu rotować: utwórz nowy trigger z nowym sekretem
Linear i zmień URL webhooka.

Dla hooka, który platforma zarejestrowała sama (`auto_webhook`), rotacja
rejestruje go ponownie z nowym sekretem, więc jego dostarczenia dalej się
weryfikują i nie ma czego ujawniać. Chyba że konto nie może go już zarejestrować
— wtedy trigger spada do `manual`, a ujawniony sekret jest tym, co wklejasz
ponownie.

Harmonogram nie ma sekretu, więc rotowanie go jest odrzucane.

**To, które akcje na issue odpalają trigger, jest filtrem, a nie innym
triggerem**, więc daje się edytować w miejscu. Zrób `PATCH` na triggerze z nowym
`event_config`, a zostanie on ponownie zwalidowany wobec reguł źródła dokładnie
tak, jak waliduje tworzenie — nieznany klucz jest odrzucany, a nie zapisywany po
to, żeby nic nie dopasowywać.

Źródło i sekret nie są tą drogą edytowalne. Przekierowanie triggera zdarzeniowego
na inne źródło to nowy trigger: usuń ten, utwórz tamten.

## Gmail (~1 minuta i żadnego sekretu nigdzie) { #gmail-1-minute-and-no-secret-anywhere }

Ustaw **Limit znaków w treści wiadomości** (`event_config.body_limit`) w zakresie od 1 do 20 000. Domyślnie agent dostaje 2000 znaków z wiadomości, która uruchomiła rutynę. Dłuższy tekst zużywa więcej budżetu. Pola wstawiane wprost do instrukcji mają osobne limity. Ze względu na zewnętrznego nadawcę rutyna zdarzeniowa nie może używać kont osobistych, nawet gdy działa jako twórca.

Gmail jest odpytywany, więc konfiguracja to ekran zgody i nic poza tym.

1. **Podłącz konto.** _Routines → New event trigger → Gmail → Connect account_.
   To wymaga `mcp:manage`, tego samego uprawnienia, którego wymaga każde inne
   podłączone konto.
2. **Wybierz, co go odpala**: dowolna nowa wiadomość, tylko skrzynka odbiorcza
   albo oznaczone jako ważne. Zawęź dalej fragmentem nadawcy lub tematu albo
   etykietą Gmaila. Filtr nadawcy odpala się tylko na poczcie podpisanej przez
   domenę nadawcy - zob.
   [Kto to wysłał](#who-sent-it-a-sender-filter-is-a-trust-decision).
3. **Napisz prompt** albo zacznij od szablonu „draft a reply”.

Nie ma URL-a do wklejenia ani sekretu do zapisania, bo nic do nas nie wysyła. Co
warto wiedzieć o tym, jak to czyta:

- **Co minutę albo tak często, jak ustawisz.** Heartbeat pyta Gmaila, co przyszło od ostatniego zajrzenia, więc najgorsze opóźnienie to ten odstęp - minuta, dopóki go nie zmienisz. **Sprawdzaj nowe wiadomości co** (Check for new mail every; 1, 5, 15, 30 lub 60 minut) to ustawienie skrzynki, na jej karcie portalu i w kroku triggera Gmail, i dotyczy każdego triggera na tej skrzynce; zmiana wymaga `mcp:manage`. Odpytywanie jest celowe: alternatywa - `users.watch` do
  tematu Google Cloud Pub/Sub - jest w czasie rzeczywistym i kosztuje temat oraz
  subskrypcję jako wymagania _deploymentu_, plus rejestrację, która wygasa co
  siedem dni i potrzebuje czegoś, co ją odnowi.
- **Podłączenie nic nie odpala - i nic nie gubi.** Pozycja skrzynki jest brana w
  chwili zakończenia zgody, więc podłączenie nie odpala agenta raz na każdą
  wiadomość, która już tam leży, a poczta przychodząca między zgodą a pierwszym
  heartbeatem wciąż ląduje za tą pozycją i odpala.
- **Nawał trafia do kolejki.** Jedno tyknięcie czyta najwyżej 25 wiadomości
  w całości. Nieprzeczytane identyfikatory pozostają w kursorze i są przetwarzane
  od najstarszych w kolejnych tyknięciach, także gdy historia nie zwraca nowych
  wiadomości. Wysłane wiadomości i spam nie wypierają trwale poczty przychodzącej.
- **Jedna wiadomość może odpalić kilka triggerów.** W odróżnieniu od webhooka,
  którego URL nazywa dokładnie jeden - „dowolna wiadomość” i „oznaczone jako
  ważne” na tej samej skrzynce odpalają oba.
- **Tylko poczta, która przyszła.** Historia Gmaila zgłasza jako dodane również
  wiadomości wysłane z konta, szkice, spam i kosz. Żadna z nich nie odpala
  triggera - agent odpowiadający mailem odpalałby sam siebie, a spam dawałby run
  każdemu z adresem e-mail - chyba że `label` triggera wskazuje jedną z nich
  (`SENT`, `DRAFT`, `SPAM` albo `TRASH`).
- **Przegapiony tydzień naprawia się sam.** Google trzyma około tygodnia
  historii. Kursor starszy niż to resynchronizuje się do teraz, zamiast zaparkować
  skrzynkę na zawsze.
- **Prompt nazywa wiadomość i jej wątek.** Obok nadawcy, tematu i tekstu agent
  dostaje wiersz `Message-ID:` i wiersz `Thread:`, każdy tylko wtedy, gdy poczta go
  niosła. Wartość dłuższa niż 998 znaków jest pomijana, nigdy ucinana, a treści
  HTML, referencji i załączników w prompcie nie ma.
- **Wycofana zgoda zatrzymuje triggery.** Gdy Google odmawia grantu na dobre -
  refresh token został unieważniony albo konto usunęło aplikację - triggery
  skrzynki są wyłączane, kafelek prosi o ponowne podłączenie, a dziennik audytu
  zapisuje powód (`mailbox_access_revoked`). Podłącz ponownie, potem włącz je z
  powrotem. Awaria po stronie Google to nie to: odpytanie jest ponawiane przy następnym sprawdzeniu.

Organizacja potrzebuje własnego klienta Google OAuth, zapisanego w Vault jako
sekret **Google OAuth client** (`google_oauth_app`), z włączonym Gmail API w jej
projekcie Google. Bez niego kafelek mówi to wprost, zamiast oferować przycisk
Connect, który mógłby tylko zawieść. To nie jest `GOOGLE_CLIENT_ID` deploymentu,
który służy do logowania.

## Outlook (~1 minuta i żadnego sekretu nigdzie) { #outlook-1-minute-and-no-secret-anywhere }

Skrzynka Outlooka - Microsoft 365 albo Exchange Online - jest odpytywana tak jak
Gmail, więc konfiguracja to znowu ekran zgody.

1. **Zarejestruj aplikację** w centrum administracyjnym Microsoft Entra: webowy
   redirect URI `{FRONTEND_URL}/api/me/mcp-connections/oauth/callback`, sekret
   klienta i delegowane uprawnienia Microsoft Graph `Mail.Read`,
   `Mail.Read.Shared`, `Mail.ReadWrite`, `Mail.ReadWrite.Shared` oraz
   `offline_access`. Żadne z nich nie wymaga zgody administratora. Dwa uprawnienia
   `ReadWrite` są dla kroku workflow [Oznacz
   wiadomość](reference/workflow-nodes.md#outlook-message-mark). Połączenie
   utworzone, zanim o nie proszono, nadal czyta i trzeba je podłączyć ponownie, by
   pozwolić na zapis.
2. **Zapisz ją w Vault** jako sekret **Microsoft OAuth app**
   (`microsoft_oauth_app`): identyfikator albo domena tenanta, client id i wartość
   sekretu. `organizations` jako tenanta użyj tylko dla aplikacji zarejestrowanej
   jako wielodostępna. Musi być widoczny dla organizacji i musi być dokładnie
   jeden.
3. **Podłącz konto.** _Routines → New event trigger → Outlook → Connect
   account_, z `mcp:manage`. Microsoft pyta, którego konta użyć, więc
   przeglądarka zalogowana na konto prywatne nie podłączy niewłaściwej skrzynki.
4. **Wybierz, co go odpala**: dowolna nowa wiadomość, tylko z załącznikami albo
   tylko oznaczona jako bardzo ważna. Zawęź nadawcą albo fragmentem tematu.

Czym różni się od Gmaila:

- **Ten sam odstęp sprawdzania.** **Sprawdzaj nowe wiadomości co** dotyczy skrzynki
  Outlooka tak samo jak Gmaila: jedno ustawienie podłączonej skrzynki, wspólne dla
  każdego triggera na niej.
- **Czyta foldery, nie skrzynkę.** Microsoft Graph zgłasza nową pocztę po jednym
  folderze naraz, więc trigger nazywa folder, który obserwuje - skrzynkę odbiorczą,
  chyba że wskaże inny - a poller czyta dokładnie te foldery, które nazywają
  triggery Outlooka organizacji. `folder` to nazwa dobrze znana (`inbox`,
  `archive`, `junkemail`) albo ścieżka nazw folderów, na przykład `Inbox/Invoices`
  dla folderu, do którego reguła poczty odkłada faktury. `mailbox` czyta zamiast
  własnej skrzynki współdzieloną, którą podłączone konto może otworzyć; wskazanie
  jej wymaga `mcp:manage`, uprawnienia, którym konto podłączono, bo korzysta z
  zasięgu tego konta.
- **Filtr ma własne pola Outlooka**: `has_attachments`, `importance` (`low`,
  `normal`, `high`) i `category`, obok `subject_contains` i `sender_contains`,
  które ma Gmail. Ustawia się je w `event_config` triggera; dialog oferuje presety
  i dwa fragmenty tekstu.
- **Nowy trigger widzi to, co przyszło od jego utworzenia.** Folder jest
  pierwszy raz czytany od chwili utworzenia jego najstarszego triggera, nigdy
  sprzed podłączenia skrzynki, więc ani podłączenie, ani dodanie triggera nie
  odpala się na poczcie, która już tam była.
- **Zmiana to nie nadejście.** Graph zgłasza wiadomość, którą ktoś oznaczył jako
  przeczytaną, równie chętnie jak tę, która właśnie przyszła; odpala tylko poczta
  otrzymana od ostatniego czytania folderu.
- **Run czyta tekst.** Treść przychodzi jako zwykły tekst - Exchange sam konwertuje
  wiadomość HTML - a prompt wymienia załączniki w wierszu `Attachments:`, same nazwy.
  Wypisywane są tylko załączniki-pliki: dołączona wiadomość ani link do chmury nie.
  Same pliki nie są pobierane. Tak jak w Gmailu, prompt ma też wiersz `Message-ID:` i
  `Thread:`, każdy tylko wtedy, gdy wiadomość go niosła.
- **Folder, którego nie da się przeczytać, zatrzymuje swoje triggery.** Folder
  usunięty i utworzony ponownie pod tą samą ścieżką jest wyszukiwany jeszcze raz i
  czytany dalej. Folder, którego już nie ma, albo skrzynka współdzielona, która
  przestała być udostępniana, wyłącza obserwujące go triggery, z
  `mailbox_folder_unreadable` w dzienniku audytu, a reszta skrzynki jest czytana jak
  zwykle. Wycofana zgoda zatrzymuje je wszystkie, tak jak przy Gmailu.
- **Utracony stan synchronizacji zaczyna od ostatniego odczytu.** Graph trzyma
  śledzenie zmian folderu bez stałego terminu i na porzucone odpowiada
  `syncStateNotFound`; folder jest wtedy czytany ponownie od chwili tuż przed
  ostatnim odczytem, więc nic nie odpala się dwa razy i nic nie przepada.
- **Seria wiadomości trafia do kolejki.** Jeden tick czyta w całości co najwyżej 25
  wiadomości, od najstarszej. Reszta zostaje w kursorze i jest czytana w kolejnych
  tickach, więc folder przeniesiony hurtem albo zaległości po awarii niczego nie gubią.

Identyfikatory dostarczeń to niezmienne identyfikatory wiadomości Outlooka, więc
wiadomość przeczytana dwa razy - ponowiony tick, wolne odpytanie nachodzące na
następne - odpala każdy trigger raz.

## Kto to wysłał: filtr nadawcy to decyzja o zaufaniu { #who-sent-it-a-sender-filter-is-a-trust-decision }

`sender_contains` czyta nagłówek `From`, który pisze nadawca: wiadomość
podająca się za `ceo@acme.com` nic nie kosztuje. Dlatego trigger Gmaila albo
Outlooka, który filtruje po nadawcy, odpala się tylko na poczcie, za którą
**poręczyła** domena nadawcy: DMARC przeszedł albo podpis DKIM przeszedł dla tej
domeny lub domeny nadrzędnej.

Werdykt to ten, który twój dostawca poczty zapisał,
gdy wiadomość przyszła - najwyższy nagłówek `Authentication-Results` - więc kopia
wklejona przez nadawcę do wiadomości nic nie znaczy. Sam SPF nie wystarcza:
sprawdza nadawcę z koperty, którego nikt nie widzi. W Outlooku poczta między dwiema
skrzynkami twojego własnego tenanta liczy się jako poręczona, bo Exchange
oznacza ją jako wewnętrzną.

| `authenticated_only`     | Co odpala                                                                   |
| ------------------------ | --------------------------------------------------------------------------- |
| nieustawione (domyślnie) | Tylko poręczona poczta, gdy trigger filtruje po nadawcy; cokolwiek, gdy nie |
| `true`                   | Tylko poręczona poczta, z filtrem nadawcy albo bez                          |
| `false`                  | Cokolwiek, co przepuszczą pozostałe filtry                                  |

Twój własny przekaźnik, który nic nie podpisuje - wewnętrzny skaner, stara bramka
pocztowa - zostaje odrzucony przez filtr nadawcy. Odmowa jest logowana
(`trigger_mail_unauthenticated`, z domeną nadawcy), a ustawienie
`authenticated_only` na `false` w `event_config` triggera przepuszcza tego
nadawcę.

Filtr nadawcy porównuje sparsowany adres, nigdy nazwę wyświetlaną. Pełny adres
lub filtr `@domena` wymaga dokładnego dopasowania; inny tekst jest fragmentem
adresu. DMARC nie uwierzytelnia nazwy wyświetlanej osoby.

## Linear { #linear }

1. Wygeneruj silny sekret podpisujący i zachowaj go w tajemnicy. W AgenticOS utwórz
   trigger zdarzeniowy ze źródłem **Linear** i podaj ten sekret. Skopiuj URL webhooka.
2. Użyj mutacji `webhookCreate` w API GraphQL Linear z tym URL-em i tym samym
   `secret`. Podaj co najmniej jeden wpis `resourceTypes` oraz `teamId` albo
   `allPublicTeams: true`. Pola opisuje [schemat webhooka Linear](https://github.com/linear/linear/blob/master/packages/sdk/src/schema.graphql).

Możesz też utworzyć wyłączony webhook Linear z tymczasowym publicznym adresem HTTPS,
skopiować jego wygenerowany sekret do nowego triggera Linear w AgenticOS, a następnie
użyć `webhookUpdate` w Linear, aby ustawić URL triggera i włączyć dostarczanie. Nie
używaj tymczasowego endpointu, którego nie kontrolujesz. Tych sposobów konfiguracji
nie przetestowano na rzeczywistych dostarczeniach Linear.

API obsługuje też opcjonalne filtry `event_types` i `actions` w `event_config`.

AgenticOS weryfikuje `Linear-Signature` na dokładnym body i sprawdza, czy
podpisany w body `webhookTimestamp` mieści się w 60 sekundach. Odpowiedź `200`
oznacza przyjęcie dostarczenia lub brak pracy, a nie zakończenie działania agenta.
Identyczne body jest deduplikowane przez 15 minut, gdy Redis jest dostępny.

Linear ponawia nieudane dostarczenia po minucie, godzinie i sześciu godzinach.
Jeśli ponowienie zachowa pierwotny czas w body, kontrola świeżości je odrzuci;
dokumentacja Linear nie określa, czy czas jest odświeżany. Sprawdź historię
dostarczeń, jeśli ponowienie nie dotrze. Aby wymienić sekret podpisujący, utwórz
nowy trigger z nowym sekretem Linear i zmień URL webhooka.

## HubSpot { #hubspot }

HubSpot wysyła webhooki z aplikacji - wystarczy private app na twoim koncie
HubSpot - i podpisuje je **client secretem** tej aplikacji.

1. **Utwórz trigger** ze źródłem **Webhook HubSpot** i wklej client secret
   aplikacji (_Settings → Integrations → Private Apps → twoja aplikacja → Auth_).
   Nie ma przycisku Generate: HubSpot podpisuje własnym sekretem, a nie takim,
   który moglibyśmy wygenerować.
2. **Zasubskrybuj webhooki aplikacji** na zdarzenia, które chcesz -
   `contact.creation`, `deal.propertyChange`, `ticket.creation` - z URL-em
   triggera jako celem.

HubSpot wysyła do stu zdarzeń w jednym dostarczeniu, a trigger odpala się dla
niego raz, gdy którekolwiek zdarzenie przejdzie przez filtr: `subscription_types`
zostawia wskazane typy zdarzeń, `property_names` zmianę właściwości do wskazanych
właściwości. Run dostaje każde zdarzenie z paczki, do dwudziestu.

Dostarczenie jest weryfikowane podpisem v3 HubSpota, po metodzie, URL-u, który
HubSpot wywołał, body i znaczniku czasu, który musi mieścić się w pięciu
minutach. HubSpot wciąż podpisuje subskrypcje obiektów CRM starszym schematem v1,
bez czasu, i te też są przyjmowane: paczka jest rozpoznawana po swoich
zdarzeniach, więc dostarczenie v1 odtworzone później niczego nie odpala. URL w
podpisie to ten, który dał ci dialog, więc deployment za proxy też się
weryfikuje.

## Zendesk { #zendesk }

Zendesk wydaje każdemu webhookowi własny **sekret podpisujący**.

1. **Utwórz webhook w Zendesku** (_Admin Center → Apps and integrations →
   Webhooks_) wskazujący na URL triggera - najpierw utwórz trigger ze źródłem
   **Webhook Zendesk**, wklej dowolny tymczasowy sekret i wróć.
2. **Odsłoń sekret webhooka** na jego stronie i wklej go do triggera jako sekret
   podpisujący.
3. **Zdecyduj, kiedy jest wywoływany.** Webhook zasubskrybowany na zdarzenia
   Zendeska - `zen:event-type:ticket.created` i podobne - niesie typ zdarzenia, a
   `event_types` triggera zostawia wskazane. Webhook wywoływany przez trigger albo
   automatyzację Zendeska niesie JSON, który napisał admin, i bez typu, więc
   odpala trigger, który żadnego nie wskazuje: kiedy, zdecydowała już reguła
   Zendeska.

Dostarczenie jest weryfikowane po znaczniku czasu i body i musi mieścić się w
pięciu minutach od naszego zegara; identyfikator wywołania Zendeska rozpoznaje
ponowione.

## Pliki: Google Drive, OneDrive i SharePoint { #files-google-drive-onedrive-and-sharepoint }

Dwa odpytywane portale, każdy z osobną zgodą, więc żaden nie prosi o więcej niż
pliki:

|                | Google Drive                                                     | OneDrive & SharePoint                                                                        |
| -------------- | ---------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| Sekret w vault | Klient Google OAuth, którego używa Gmail, z włączonym Drive API  | Aplikacja Microsoft OAuth, której używa Outlook                                              |
| Uprawnienie    | `drive.metadata.readonly`                                        | `Files.Read.All`, `Sites.Read.All`, `User.Read`, `offline_access` (bez zgody administratora) |
| Gdzie patrzy   | Każdy plik, który konto widzi, łącznie z dyskami współdzielonymi | Własny OneDrive konta albo biblioteka dokumentów jednej witryny SharePoint na `site_url`     |
| Zawęża po      | `folder_id` (link folderu albo jego id), `name_contains`         | `folder_path` (folder i wszystko pod nim), `name_contains`                                   |

Oba odpalają się na `change`: `created`, `modified` albo `any` (domyślnie);
presety oferują **New files** i **New or changed files**.

- **Edytowany plik to jeden run, a nie jeden na minutę.** Google Docs zapisuje w
  trakcie pisania, a OneDrive zgłasza każdy zapis, więc zmiana pliku, który już
  się odpalił, jest wstrzymywana na pół godziny.
- **Własne edycje konta niczego nie odpalają**, chyba że ustawiono
  `include_own_changes`: agent zapisujący przez tę samą zgodę odpalałby sam
  siebie.
- **Podłączenie nic nie odpala.** Oba zaczynają czytać od teraz - nowa biblioteka
  SharePoint jest czytana od chwili jej pierwszego triggera - nigdy od historii
  dysku. Seria - folder zsynchronizowany hurtem - jest ograniczona do 25 ostatnio
  zmienionych plików na tick.
- **Run dowiaduje się, który plik, a nie co w nim jest.** Czytane są tylko
  metadane: nazwa, typ, link, kto zmienił i gdzie leży. Agent, który ma przeczytać
  plik, robi to własnymi narzędziami.
- **Witryna, której nie da się odczytać, zatrzymuje swoje triggery**, z powodem w
  dzienniku audytu, a pozostałe miejsca konta są czytane dalej.

Wybór lub zmiana `site_url` SharePointa wymaga `mcp:manage`, również przez API.
Dostęp podłączonego konta nie uprawnia twórcy triggera do wyboru nowej witryny.
Ta sama zasada dotyczy skrzynek współdzielonych. Odczyt tożsamości używa
`User.Read`; SharePoint nie wymaga osobistego OneDrive. Podłącz ponownie
istniejące konta Microsoft Files i Google Calendar, aby zatwierdzić nowe zakresy.

Edytor triggera pozwala zmieniać filtry plików i kalendarzy, uwzględniać własne
zmiany oraz ustawiać wyprzedzenie spotkania od 5 do 120 minut. Presety GitHub
pozwalają zmienić frazę wzmianki i gałęzie oddzielone przecinkami. Odpytywane
triggery nie mają rotacji sekretu. Ograniczenie powtórzeń plików dotyczy każdego
pasującego triggera osobno: pominięta własna edycja nie blokuje późniejszej cudzej.
Oba kalendarze odczytują kolejne strony do ustalonego limitu; jego przekroczenie
zgłasza błąd dostawcy zamiast przyjmować niepełne wyniki.

## Spotkania: Google Calendar i Outlook Calendar { #meetings-google-calendar-and-outlook-calendar }

Trigger kalendarza odpala się **przed** spotkaniem, a nie wtedy, gdy coś się
zmieniło: domyślnie 15 minut wcześniej, od 5 do 120 (`minutes_before`). Presety
to **Before each meeting**, **Before meetings with outsiders** i **An hour
before**; run dostaje temat, czas, organizatora, kto przychodzi, kto z nich jest
spoza twojej domeny, link do dołączenia i opis - dość, by przygotować brief.

|                   | Google Calendar                                           | Outlook Calendar                   |
| ----------------- | --------------------------------------------------------- | ---------------------------------- |
| Sekret w vault    | Klient Google OAuth, z włączonym Calendar API             | Aplikacja Microsoft OAuth          |
| Uprawnienie       | `calendar.events.readonly`, `calendar.calendars.readonly` | `Calendars.Read`, `offline_access` |
| Czytany kalendarz | Główny kalendarz konta                                    | Domyślny kalendarz konta           |

- **Tylko spotkanie.** Takie bez nikogo innego, odrzucone przez ciebie, odwołane
  i całodniowe wydarzenie nigdy nie odpalają. Sale nie liczą się jako ludzie.
- **Raz na spotkanie.** Każde spotkanie jest ogłaszane raz dla każdego
  wyprzedzenia, które obserwuje jakiś trigger, a ogłoszenie zapisywane jest razem
  z pozycją konta, więc wolny tick albo restart nie odpali go dwa razy. Spotkanie
  zarezerwowane w środku wyprzedzenia - o 10:50 na 11:00, przy triggerze na 15
  minut - odpala się od razu; przeniesione na inną godzinę odpala się znowu dla
  nowej godziny.
- **`external_only`** zostawia spotkania z kimś spoza własnej domeny konta;
  `subject_contains` i `attendee_contains` zawężają po temacie i po adresie
  uczestnika (`@client.com`).

## Dwa sposoby podłączenia GitHuba i jak poznać, który masz { #two-ways-to-connect-github-and-how-to-tell-which-you-are-running }

Są dwa i wdrożenie może oferować jeden albo oba. Wybór pokazuje **GitHub** i
**GitHub (App)** jako osobne źródła, a to, którego trigger używa, rozstrzyga się
przy jego tworzeniu (#1072).

|                 | GitHub (OAuth App)                                                                                                               | GitHub (App)                                                                     |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| Co trzyma       | Token dostępu **osoby**, która wyraziła zgodę                                                                                    | Id instalacji plus prywatny klucz Appa w vaulcie                                 |
| Co może sięgnąć | Każde repozytorium, którym to konto może administrować — `repo` plus `admin:repo_hook`, odczyt i zapis                           | Repozytoria, na których zainstalowano Appa, z uprawnieniami, które App deklaruje |
| Jak długo żyje  | Na zawsze. Klasyczny token OAuth App nie ma refresh ani wygaśnięcia, więc wyciekły jest ważny, dopóki ktoś ręcznie go nie odwoła | Godzinę. Wybijany na żądanie z klucza, który nie opuszcza vaulta                 |
| Hooki           | Jeden na repozytorium, tworzony razem z triggerem i usuwany razem z nim                                                          | Żadnych. App już dostarcza                                                       |
| Rate limit      | 5000/godz. tej osoby, dzielone ze wszystkim, co to konto autoryzowało                                                            | Własny Appa                                                                      |
| Gdzie dostarcza | `/api/v1/webhooks/triggers/github/<id triggera>` — URL na trigger                                                                | `/api/v1/webhooks/github-app` — jeden URL dla wszystkich instalacji              |

**Jak poznać, na którym jest trigger:** po jego źródle. Trigger utworzony pod
**GitHub (App)** nie ma webhooka do znalezienia w ustawieniach repozytorium, bo go
nie ma; trigger pod **GitHub** ma dokładnie jeden, dodany przez platformę przy
tworzeniu.

### Konfiguracja Appa (raz na organizację) { #setting-up-the-app-once-per-organization }

**Kreator manifestu (zalecany).** Z katalogu `backend/` uruchom:

```bash
uv run agenticos cmd github-app-setup --base-url https://agents.example.com \
  --org ORGANIZATION_UUID --name "AgenticOS triggers" --github-org YOUR_GITHUB_ORG
```

Polecenie pyta o krótkotrwały token dostępu AgenticOS z `secrets:view` i `secrets:edit` (ukryte
wpisywanie lub `--access-token-file`) i tworzy tymczasowy formularz rejestracji.
Otwórz plik w przeglądarce i zatwierdź prywatną aplikację w GitHubie. Callback ze
sprawdzanym stanem nasłuchuje wyłącznie na localhost; wygenerowany PEM i sekret
webhooka trafiają bezpośrednio do Vault wybranej organizacji, nigdy do pliku.
Ogranicz zdarzenia powtarzanymi opcjami `--event`; uprawnienia są tylko do odczytu.
Zainstaluj aplikację z otrzymanego URL-a na wybranych repozytoriach, a następnie
podłącz ID instalacji jak w krokach 4–5 poniżej. Bez zgody w GitHubie nie powstaje aplikacja.

Uruchom kreator na komputerze z przeglądarką. Przy SSH ustaw `--callback-port 8765`,
przekieruj ten port do localhost serwera i skopiuj tymczasowy HTML na swój komputer.
Domyślny czas oczekiwania to 15 minut. Jeśli nie potwierdzono rejestracji lub zapisu
w Vault, sprawdź ustawienia GitHub App i Vault przed ponowieniem; zapis o nieznanym
wyniku nie jest powtarzany automatycznie.

**Alternatywa ręczna:**

1. **Zarejestruj Appa** na [github.com/settings/apps](https://github.com/settings/apps)
   (albo w odpowiedniku twojej organizacji).
   - **Adres webhooka** (Webhook URL): `https://<twoje wdrożenie>/api/v1/webhooks/github-app`. Jeden
     URL dla wszystkich instalacji — i dlatego publiczny adres wdrożenia jest tu
     wymaganiem konfiguracji, a nie wartością czytaną w locie.
   - **Webhook secret**: wygeneruj. Podpisuje każdą dostawę z każdej instalacji
     tego Appa.
   - **Uprawnienia**: `Metadata: Read-only` oraz dostęp tylko do odczytu do tego,
     na czym odpalają się twoje triggery - `Issues` dla issue i ich komentarzy,
     `Pull requests`, `Actions` dla runów workflow, `Contents` dla release'ów i
     pushy. Nic więcej nie jest czytane.
   - **Subskrybuj eventy**: te, których używają twoje triggery - `Issues`,
     `Issue comment`, `Pull request`, `Workflow run`, `Release`, `Push`.
2. **Wygeneruj klucz prywatny** na tej samej stronie i pobierz PEM.
3. **Zapisz całą trójkę w vaulcie** jako sekret **GitHub App** — App ID, klucz
   prywatny i webhook secret. Jeden na organizację, widoczny dla organizacji:
   ścieżka dostawy czyta go po organizacji i odmawia zgadywania między dwoma.
4. **Zainstaluj Appa** na repozytoriach, które chcesz, z zakładki _Install App_.
   To — i tylko to — jest tym, do czego wdrożenie może sięgnąć.
5. **Połącz go** — przyciskiem _Connect_ na portalu, który pyta o **id
   instalacji**. GitHub umieszcza je na końcu adresu strony ustawień samej
   instalacji (`…/settings/installations/<id instalacji>`). To nie jest sekret:
   jedzie w każdej dostawie i to ono mówi platformie, do którego grantu dostawa
   należy.

Krok 5 nie ma odpowiednika na ścieżce OAuth, bo App nie ma flow zgody do
uruchomienia. Połączenie od razu mintuje jeden token instalacji — nie po to, żeby
go trzymać, ale żeby udowodnić, że App ID, klucz prywatny i id instalacji zgadzają
się ze sobą. Literówka w id albo PEM, który po drodze do formularza stracił
podziały wierszy, zostaje odrzucony tam, a nie odkryty później jako dostawy, które
po cichu do niczego nie pasują. To jest też jedyny moment, w którym klucz w ogóle
da się sprawdzić: vault nigdy więcej nie pokazuje zapisanego sekretu.

Tworzenie triggera wybiera wtedy repozytorium z instalacji i nie rejestruje nic.

!!! tip "Wyłączanie"

    Wyłączenie połączenia sprawia, że dostawy przestają być w ogóle dopasowywane —
    wyłączone granty nie są kandydatami. To jest wyłącznik dla całej instalacji,
    bez dotykania GitHuba.

### Kiedy przychodzi dostawa { #when-a-delivery-arrives }

Jeden URL, więc ścieżka niczego nie nazywa. Id instalacji z payloadu wybiera
granty, do których dostawa mogłaby należeć, webhook secret Appa dla tej
organizacji weryfikuje podpis, a repozytorium i event wybierają triggery —
**wszystkie**, nie jeden. Dwa triggery na tym samym repozytorium odpalają oba, co
jest tym, do czego zachęcają presety, i czego URL per trigger nie potrafi.

Dostawa, która nie pasuje do niczego, odpowiada `202` dokładnie jak ta, która
odpaliła wszystko. Podpis, który nie zweryfikował się przy żadnym kandydacie, to
`403`, więc **Recent Deliveries** GitHuba pokazuje temu, kto źle skonfigurował
Appa, co jest nie tak.

### Który wybrać { #which-to-choose }

Appa, chyba że nie możesz go zarejestrować. Ścieżka OAuth App to fallback dla
wdrożenia, którego organizacja na GitHubie nie pozwala nikomu utworzyć Appa, i
nigdzie się nie wybiera — ale token, który może pushować do każdego repozytorium
dostępnego administratorowi i nigdy nie wygasa, to duże poświadczenie do trzymania
po to, żeby czytać issues.

## Przepis na GitHuba (~5 minut) { #a-github-recipe-5-minutes }

GitHub podpisuje własne dostarczenia, więc to najszybsze źródło do podłączenia.
Najpierw utwórz trigger ze źródłem **GitHub**, skopiuj jego URL webhooka i sekret
podpisujący, a potem:

1. W repozytorium, które chcesz obserwować, wejdź w **Settings → Webhooks → Add webhook**.
2. **Payload URL** - wklej URL webhooka z dialogu triggera.
3. **Content type** - wybierz `application/json`. Nie `application/x-www-form-urlencoded`:
   podpis obejmuje dokładne bajty, które GitHub wysyła, a kodowanie formularzowe je
   zmienia, więc dostarczenie zakodowane formularzowo weryfikuje się z niczym i wraca `403`.
4. **Secret** - wklej sekret podpisujący.
5. **Which events?** - wybierz _Let me select individual events_ i zaznacz to,
   które wskazuje `event` triggera; dostarczenie każdego innego zdarzenia
   (czytanego z nagłówka `X-GitHub-Event`) jest odrzucane. Zawęź to, _które_
   akcje odpalają, filtrem triggera.
6. **Add webhook.** GitHub wysyła `ping`, który nie jest zdarzeniem żadnego
   triggera, więc nie odpali agenta - i tak ma być.

**Na czym trigger GitHuba może się odpalać**, jego `event`, z tym, co odpala domyślnie:

| `event`              | Odpala na, chyba że `actions` mówi inaczej          | Zawęża też po                                       |
| -------------------- | --------------------------------------------------- | --------------------------------------------------- |
| `issues` (domyślnie) | Nowe issue (`opened`)                               |                                                     |
| `pull_request`       | `opened`, `ready_for_review`, `review_requested`    | `branches` (gałąź bazowa)                           |
| `issue_comment`      | Nowy komentarz (`created`)                          | `mention`, fraza, którą musi zawierać, np. `@agent` |
| `workflow_run`       | Zakończony run (`completed`), który się nie powiódł | `conclusions`, `branches`                           |
| `release`            | Opublikowany release                                |                                                     |
| `push`               | Push do gałęzi                                      | `branches`                                          |

**Czyje issue go odpalają.** W publicznym repozytorium każdy może otworzyć issue, a
każde byłoby runem i stroną cudzego tekstu w prompcie. Dlatego issue, pull
request albo komentarz odpala się tylko wtedy, gdy GitHub nazywa autora
`OWNER`, `MEMBER` albo `COLLABORATOR` repozytorium - ustaw `authors` na `anyone`,
żeby przepuścić wszystkich. Bot nigdy go nie odpala, tak samo jak konto, przez
które trigger podłączono, więc agent komentujący przez nie nie odpali sam siebie.

Kiedy dostarczenie zostaje odrzucone, zdiagnozuj to w zakładce **Recent Deliveries**
przy webhooku w GitHubie: pokazuje ona dokładne żądanie i odpowiedź. `403` tam to
niezgodność podpisu - prawie zawsze sekret jest zły albo content type nie jest
`application/json`.

## Kontrakt payloadu dla źródeł dostarczanych przez przekaźnik { #the-payload-contract-for-relay-delivered-sources }

GitHub jest właścicielem kształtu swojego payloadu, a payload źródła odpytywanego
czyta adapter, który go czyta - filtry triggera Gmaila albo Outlooka dopasowywane
są do samej wiadomości, więc nie ma kontraktu, który miałbyś spełnić.

Tym, który należy do ciebie, jest uniwersalne źródło `webhook` - **API** w
dialogach. **Nie ma filtra**: zweryfikowane dostarczenie odpala, a całe body JSON
jest doklejane do promptu. Użyj go do wszystkiego, czego nie obejmuje żaden
portal - obserwowania kanału, dla którego żaden provider nie wystawia API (strona
na LinkedInie, ogłoszenie na marketplace) albo dowolnego narzędzia, które potrafi
wysłać POST - przy czym obserwowanie robi przekaźnik, który napiszesz.

Było tu kiedyś źródło `email` i było to właśnie to źródło pod inną nazwą:
zmieniało nazwy dwóch pól filtra i prosiło cię o uruchomienie przekaźnika - kroku
kodu w Zapierze albo Make, małego skryptu - który podpisywał i wysyłał do nas
JSON, bo nic w tym produkcie nie potrafiło odbierać poczty. Zostało usunięte z
tego samego powodu co `linkedin`: pozycja w liście rozwijanej, której nazwa
obiecuje integrację, której nie ma. Gmail zastąpił je jako prawdziwe podłączone
konto (powyżej), a skrzynka karmiona przekaźnikiem to źródło API z
udokumentowanym przykładem.

**E-mail karmiony przekaźnikiem, jako źródło API:**

```json
{ "from": "billing@acme.com", "subject": "Invoice #4021", "body": "…" }
```

Nic już nie filtruje po tych nazwach, więc całe body dociera do promptu i agent je
czyta. Jeśli chcesz _filtrowania_, podłącz skrzynkę zamiast tego.

## Samodzielne podpisanie dostarczenia { #signing-a-delivery-yourself }

Dla uniwersalnego źródła `webhook` (i żeby przetestować ręcznie źródło GitHuba)
podpisujesz żądanie sam. O tym, czy podpis się zweryfikuje, decydują dwie pułapki,
bo obie zmieniają bajty:

- **Podpisuj te bajty, które wysyłasz, i tylko te.** `echo` dokleja kończący znak
  nowej linii, który zostaje podpisany, ale może nie zostać wysłany, albo wysłany, ale
  nie podpisany; użyj `printf '%s'` i przekaż body przez `curl --data-raw`, żeby nic nie
  zostało dodane ani zinterpretowane.
- **Nie serializuj ponownie.** Podpisanie słownika, a potem pozwolenie klientowi HTTP
  zakodować go na nowo, daje inne bajty (przestawione klucze, inne odstępy). Podpisz
  string i wyślij _ten sam_ string.

=== "curl"

    ```bash
    SECRET='your-signing-secret'
    URL='https://api.example.com/api/v1/webhooks/triggers/webhook/<trigger_id>'
    BODY='{"hello":"world"}'

    SIG="sha256=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')"

    curl -sS -X POST "$URL" \
      -H 'Content-Type: application/json' \
      -H "X-Signature-256: $SIG" \
      --data-raw "$BODY"
    ```

=== "Python (httpx)"

    ```python
    import hashlib
    import hmac

    import httpx

    secret = b"your-signing-secret"
    url = "https://api.example.com/api/v1/webhooks/triggers/webhook/<trigger_id>"
    body = b'{"hello":"world"}'

    signature = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()

    # content=body sends these exact bytes. json=... would re-serialize and sign nothing.
    httpx.post(
        url,
        content=body,
        headers={"Content-Type": "application/json", "X-Signature-256": signature},
    )
    ```

Dla źródła `github` algorytm jest identyczny; zmienia się tylko nazwa nagłówka na
`X-Hub-Signature-256`.

**Podpisz też czas, przeciw odtworzeniom.** Podpis samego body nie niesie czasu,
więc przechwycone dostarczenie można wysyłać ponownie w nieskończoność. Wyślij
`X-Signature-Timestamp` (sekundy Uniksa) i podpisz zamiast tego
`{timestamp}.{body}`: dostarczenie odległe o ponad pięć minut od naszego zegara
jest odrzucane, a usunięcie nagłówka, żeby je odtworzyć, też zawodzi, bo podpis
nie obejmuje już samego body. Nadawca, który nie wysyła znacznika czasu, jest
weryfikowany jak dotąd.

```bash
TS="$(date +%s)"
SIG="sha256=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')"
curl -sS -X POST "$URL" -H 'Content-Type: application/json' \
  -H "X-Signature-Timestamp: $TS" -H "X-Signature-256: $SIG" --data-raw "$BODY"
```

## Zapier i Make nie zrobią tego bez kroku kodu { #zapier-and-make-cannot-do-this-without-a-code-step }

!!! warning "Żaden z nich nie ma akcji HMAC"

    Ich standardowe kroki „POST na webhooka” wysyłają body, ale nie potrafią go
    podpisać, więc każde dostarczenie przychodzi niepodpisane i jest odrzucane
    `403`. Zaplanuj godzinę z krokiem kodu, a nie pięć minut klikania.

Kusi, żeby sięgnąć po no-code'ową akcję webhooka w Zapierze albo Make. Musisz
dodać ich **krok kodu** (_Code by Zapier_ w Zapierze, moduł _Custom JS / functions_ w Make), policzyć
HMAC `sha256=<hex>` po dokładnym body, które zaraz wyślesz, i ustawić z niego
nagłówek `X-Signature-256`.

To działa, ale bądź szczery co do kosztu: to mniej więcej godzina z krokiem kodu, a
nie pięć minut klikania. Jeśli tylko sprawdzasz trigger od początku do końca, podpisz
najpierw żądanie ręcznie snippetem powyżej.

## Testowanie lokalnie { #testing-locally }

!!! tip "Spróbuj _Run now_, zanim skonfigurujesz providera"

    Odpala jednorazowo trigger dowolnego rodzaju, na żądanie, bez podpisu i bez
    udziału webhooka - to najszybszy sposób, żeby potwierdzić, że agent, jego
    prompt i jego budżet zachowują się jak trzeba.

Na laptopie `PUBLIC_BASE_URL` domyślnie ma wartość `http://localhost:8000`, więc URL,
który daje ci dialog, jest nieosiągalny z GitHuba ani z żadnego hostowanego
przekaźnika - nie widzą twojej maszyny. Dwa sposoby, żeby to obejść:

- **Po prostu użyj Run now.** _Run now_ odpala trigger dowolnego rodzaju raz, na
  żądanie - harmonogram odpala się jeden dodatkowy raz przy nietkniętej kadencji, a
  **trigger zdarzeniowy też się odpala**, jako ręczne odpalenie testowe: agent
  uruchamia swój bazowy prompt **bez kontekstu dostarczenia, bez podpisu i bez udziału
  webhooka**. To najszybszy sposób, żeby potwierdzić, że agent, jego prompt i jego
  budżet zachowują się jak trzeba, bez konfigurowania jakiegokolwiek providera.
  Wstrzymany trigger uruchamia się raz i pozostaje wstrzymany, według zasad wznawiania; zarchiwizowany jest
  odrzucany, dopóki nie zostanie przywrócony. Jego
  jedyną luką jest to, że nie ćwiczy ścieżki podpisu ani prawdziwego payloadu, więc nie
  wyłapie złego sekretu ani źle nazwanego pola.

- **Wystaw port tunelem**, kiedy rzeczywiście chcesz przetestować prawdziwą ścieżkę
  webhooka. Skieruj tunel na API, ustaw `PUBLIC_BASE_URL` na publiczny adres tunelu i
  **utwórz trigger dopiero potem** - URL budowany jest z `PUBLIC_BASE_URL` w momencie
  odczytu, więc trigger utworzony przed tą zmianą wciąż wydawałby URL z `localhost`.

  ```bash
  cloudflared tunnel --url http://localhost:8000
  # then set PUBLIC_BASE_URL to the printed https URL, restart the API,
  # and create the trigger
  ```

  Skieruj providera (albo swój skrypt podpisujący) na URL tunelu, a dostarczenie
  dotrze do twojej maszyny jak każde hostowane.

## Podsumowanie { #recap }

- Trigger używa **URL-a** i **sekretu podpisującego**. URL jest jego tożsamością;
  sekret jest poświadczeniem. Wymiana sekretu Linear wymaga nowego triggera.
- Podpis to `HMAC-SHA256` po **dokładnych surowych bajtach**, w schemacie
  każdego providera, i to on czyni dostarczenie autentycznym, a nie tylko
  poprawnie zaadresowanym. Użyj tego samego sekretu podpisującego u providera i w AgenticOS.
- Odpowiedź sukcesu (`202`, dla Linear `200`) znaczy **przyjęte**, a nie zakończone. Przeczytaj run w Aktywność.
- **Skrzynki, pliki i kalendarze są odpytywane**, więc nie mają URL-a ani sekretu
  w ogóle - podłącz konto i to cała konfiguracja.
- Filtr nadawcy odpala się tylko na poczcie podpisanej przez domenę nadawcy.
- Pora dnia harmonogramu jest czytana w jego strefie czasowej, domyślnie twojej.

- Podpis to `HMAC-SHA256` po **dokładnych surowych bajtach** i to on czyni
  dostarczenie autentycznym, a nie tylko poprawnie zaadresowanym.
- Odpowiedź sukcesu (`202`, dla Linear `200`) znaczy **przyjęte**, a nie zakończone. Przeczytaj run w Aktywności.
- **Gmail jest odpytywany**, więc nie ma URL-a ani sekretu w ogóle — podłącz
  skrzynkę i to cała konfiguracja.
- Na laptopie sięgnij po **Uruchom teraz** (Run now), zanim sięgniesz po tunel.


Wbudowane połączenia Google, Microsoft, Slack i IMAP również działają w tym obszarze. [Wbudowane integracje](integrations.md) opisują konfigurację, wybór konta, capabilities, operacje workflow, synchronizację wiedzy i trwałe kursory zmian.
