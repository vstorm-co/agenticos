---
source_sha: "a7479d5a0710"
---

# Ochrona danych { #data-protection }

Gdzie we wdrożeniu mieszkają dane osobowe, co je opuszcza i przy jakiej
konfiguracji, które kontrole istnieją w kodzie i mają za sobą test, a które są
wciąż otwartymi zgłoszeniami. Napisane dla osoby, która odpowiada na przegląd
ochrony danych jednego wdrożenia — inspektora ochrony danych, oficera
bezpieczeństwa, operatora — i uczciwe co do różnicy między tym, co
oprogramowanie potrafi, a tym, co wdrożenie faktycznie postanowiło.

!!! warning "Strona to nie zgodność"

    Nic tutaj nie jest dowodem, że wdrożenie jest zgodne z RODO. Kod da się
    wdrożyć wewnątrz zgodnego środowiska; czy dane wdrożenie *jest* zgodne,
    zależy od skonfigurowanych providerów, ustalonej retencji, podpisanych umów
    i operatora, który je prowadzi. Każdy taki warunek jest poniżej nazwany jako
    coś do zdobycia i zweryfikowania, nigdy jako coś założonego.

Inwentarz capability uwzględnia też lokalnego coding agenta wybieranego dla konwersacji, nawet gdy opublikowany spec nie ma takiego bindingu albo używa sandboxa. Ten wiersz opisuje możliwą ścieżkę, a nie dowód jej użycia.

Eksport danych osobowych zawiera Twoje wiadomości z pokoi. Pomija wiadomości pozostałych osób i agentów w tych pokojach. Gdy po upływie okresu retencji system usunie pokój, recenzent nadal widzi czasy i konfigurację uruchomienia. Zapis rozmowy pozostaje ukryty.

Eksport danych osobowych zawiera nazwy plików i patche zadań kodujących z rozmów objętych eksportem; ich JSON wlicza się do limitu rozmiaru przed pobraniem. Zakończenie członkostwa w organizacji usuwa osobiste połączenia kodujące w tej samej transakcji. Ponowne dołączenie wymaga nowego połączenia i nowej zgody; nie przywraca poprzedniego uprawnienia.

Eksport danych osobowych obejmuje także prywatne tablice zadań, wartości rekordów, zachowaną historię zmian i schematy kolumn oraz przeglądy dostępu ich rutyn z ustawieniem każdego narzędzia. Te dane JSON wliczają się do limitu rozmiaru eksportu. Wspólne tabele projektów, grup i organizacji nie są eksportowane tylko dlatego, że osoba utworzyła w nich zadanie.

Eksport danych osobowych pokazuje wywołania narzędzi tak, jak widzi je na czacie osoba spoza konfiguracji agenta: wywołanie, które agent ukrywa, jest pomijane, a wywołanie `redacted` zachowuje nazwę i argumenty bez wyniku. Organizacja nadal może sięgnąć do całego wywołania przez manifest runa, gdy odpowiada na żądanie dostępu. Zobacz [Ukryte wywołania narzędzi](governance.md#hidden-tool-calls).

## Co wychodzi domyślnie { #nothing-leaves-by-default }

Świeże wdrożenie trzyma wszystko we własnym PostgreSQL-u i na własnym dysku albo
w magazynie obiektów, który skonfigurowano. Nie wysyła nigdzie promptów, rozmów
ani dokumentów. Każdy skok na zewnątrz to wiersz albo ustawienie, które ktoś dodał
później: profil modelu wskazujący providera, kolekcja wybierająca parser albo
zdalnego dostawcę embeddingów (który wtedy otrzymuje chunki dokumentów), metoda
wyszukiwania w specu, token Logfire, serwer MCP, bot kanału. Usuń
wiersz i skok znika.

Jeden raport jest domyślnie włączony i nie niesie treści: [diagnostyka
wdrożenia](#deployment-diagnostics) wysyła do kolektora stan instalacji, zgrubne
liczniki użycia, liczby nieudanych runów, zadań i ingestii według zamkniętej
kategorii oraz pseudonimowy sygnał aktywności. Wdrożenie, które nie chce
**żadnego kontaktu z zewnątrz**, ustawia `DIAGNOSTICS_ENABLED=false`.

Wdrożenie, które nie chce **żadnej trzeciej strony w łańcuchu**, konfiguruje się
tak i oprogramowanie współpracuje:

| Zagadnienie | Lokalna odpowiedź |
| --- | --- |
| Model czatowy | Profil `ollama` albo `litellm` — bezkluczowy, wskazujący endpoint, który hostujesz. Każdy z 28 providerów z `base_url` przyjmie też Twój gateway |
| Parsowanie dokumentów | `pymupdf`, wartość domyślna, działa w workerze. OCR LiteParse też działa w workerze albo na serwerze OCR zarejestrowanym jako połączenie usługi. LlamaParse to wybór per kolekcja, wymagający klucza w vault; bez niego nic nie jest parsowane poza wdrożeniem. Docling to wybór per kolekcja, który wysyła dokumenty do Docling Serve zarejestrowanego jako połączenie usługi, w Twojej własnej sieci |
| Embeddingi | Ollama, którą hostujesz, albo gateway zgodny z OpenAI, który wybierasz, zarejestrowane jako połączenie usługi w Knowledge → Integrations i wybrane per kolekcja jako provider `ollama` albo `openai_compatible`. Ollama jest bezkluczowa i to jedyny provider, którego może użyć kolekcja app-scoped; gateway może leżeć poza wdrożeniem |
| Trace'y | Zostaw `LOGFIRE_TOKEN` nieustawiony i nie wiąż żadnego tokenu `observability` ze specem ani ze środowiskiem. Runy dalej zapisują id trace'u lokalnie |
| Wyszukiwanie, przeglądanie, pamięć, narzędzia | Nie wiąż sekretu `search`, żadnej capability `web_fetch` ani `browser_use`, żadnego połączenia MCP. Przeglądarka może zostać, gdy każda strona, którą może otworzyć, jest na `allowed_domains`, a jej kroki idą do modelu, który sam hostujesz |
| Poczta | Twój własny relay SMTP |
| Mowa, obrazy i wideo | Dla zamiany mowy na tekst żaden provider: zostaw dyktowanie na `off` albo `browser` i wyłączone boty kanałów, bo własnego serwera zamiany mowy na tekst nie da się jeszcze wskazać (planowany kolejny krok). Dla syntezy mowy i wideo brak capability `text_to_speech` ani `video_generation`. Dla obrazów profil u providera, którego hostujesz, albo brak takich profili |

Przy dyktowaniu systemowym w [aplikacji na iPhone’a](mobile.md) iOS rozpoznaje mowę na telefonie, jeśli obsługuje tę funkcję. W przeciwnym razie może za Twoją zgodą przesłać nagranie do Apple. Tekst trafia do serwera AgenticOS po wysłaniu wiadomości.

Embeddingi w to wliczone: katalog wymienia OpenRouter i OpenAI, do których kolekcja
sięga kluczem z vaultu, oraz `ollama`, do której kolekcja sięga przez połączenie usługi
— wiersz wskazujący serwer prowadzony przez organizację albo wdrożenie. Kolekcja na
`ollama` wysyła swoje chunki i zapytania wyłącznie na ten host i nikomu nie płaci.
Wdrożenie, które musi trzymać dokumenty na własnym sprzęcie, tam tworzy każdą kolekcję.

Własny provider `openai_compatible` też sięga do gatewaya przez połączenie, a ten
gateway może leżeć poza wdrożeniem: każdy chunk i zapytanie trafia tam, gdzie wskazuje
jego adres, z kluczem z vaultu organizacji, jeśli połączenie go ma. [Raport ochrony
danych](#verifying-one-deployment) wymienia połączenia jako **Service connections**, z
kolumną **Vault key**, która mówi, czy każde z nich wysyła poświadczenie.

## Kto za co odpowiada { #who-is-responsible-for-what }

| Strona | Rola | Co to tutaj znaczy |
| --- | --- | --- |
| Organizacja, która to wdraża (miasto, firma) | **Administrator danych** | Decyduje o celach, retencji, o tym, do których providerów agent może sięgać, i podpisuje z nimi umowy |
| Vstorm jako autor oprogramowania | **Żadna z tych ról**, dla wdrożenia self-hosted | Kod działa na Twojej infrastrukturze. Vstorm nigdy nie widzi Twoich promptów, rozmów ani dokumentów. Dopóki używany jest domyślny kolektor, który prowadzi Vstorm, otrzymuje on [diagnostykę wdrożenia](#deployment-diagnostics); z `DIAGNOSTICS_ENABLED=false` albo z Twoim kolektorem nie otrzymuje jej wcale |
| Vstorm, jeśli prowadzi wdrożenie za Ciebie | **Podmiot przetwarzający** | Umowa powierzenia przetwarzania to kontrakt między nami, a nie ustawienie. Musi istnieć przed opublikowaniem pierwszego agenta |
| Provider modelu, embeddingów, parsowania, wyszukiwania albo obserwowalności | **Podprzetwarzający**, wybrany konfiguracją | Platforma zapisuje, _którego_ providera i _który_ endpoint używa każdy agent. Ich lokalizacja, retencja i warunki treningu są ich, i weryfikuje się je per wdrożenie |

Platforma niczego nie trenuje ani nie dostraja. Wysyła prompty, dokumenty
i wyniki narzędzi do providerów, których wdrożenie skonfigurowało, i zapisuje
to, co wraca. To, czy provider używa ruchu API do treningu, jest własnością
konta i warunków providera, a lista kontrolna na końcu prosi o oświadczenie,
zamiast je zakładać.

## Gdzie mieszkają dane osobowe { #where-personal-data-lives }

Wszystko poniżej jest we własnym PostgreSQL-u wdrożenia, na jego własnym dysku
albo w usłudze, którą wdrożenie wybrało. Każda tabela należąca do organizacji
niesie `organization_id`; wiersz podrzędny — wiadomość, załącznik, ocena — jest
ograniczany przez konwersację albo użytkownika, przy którym wisi, a odczyt idzie
przez sprawdzenie rodzica.

### Baza danych { #the-database }

Łączny limit jest sprawdzany w savepoincie zmiany, pod blokadą organizacji, przed commitem. Przekroczenie cofa rekord i wszystkie zachowane kopie, także dla wiersza importu; pozostałe wiersze są raportowane jako odrzucone. Ponowienie z potwierdzenia, zapis bez zmian, odczyt i usuwanie nadal działają po obniżeniu limitu. Retencja zwalnia usuwane bajty. Bajty danych JSONB PostgreSQL na organizację łącznie dla rekordów, historii, potwierdzeń i outboxa; narzut tabel i indeksów jest osobny.

Postęp onboardingu zapisuje wyłącznie identyfikator dozwolonego kroku i czas aktualizacji w `organization_members`, obok zapisanego ukończenia. Nie zawiera szkiców formularzy ani dodatkowych pól osobistych. Osoby już uprawnione do listowania członków organizacji mogą odczytać postęp tych członkostw na tej liście. Postęp nie jest wywnioskowany z istniejącej zawartości profilu.

`organization_members.last_active_at` zapisuje, kiedy osoba ostatnio działała w tej organizacji: zalogowane żądanie, wywołanie jednym z jej kluczy API albo wiadomość przez bota kanału. Jest aktualizowane najwyżej raz na godzinę i nie zawiera niczego o tym, co zrobiła. Jest w eksporcie danych osobowych. Porządki czytają je, by podpowiedzieć [przegląd członka, który przestał działać](governance.md#housekeeping-members); ta podpowiedź i powiadomienie o niej trafiają tylko do osób z `members:manage`, nigdy do samego członka. Po osobnym, dłuższym progu, domyślnie wyłączonym, te same osoby mogą z przeglądu [usunąć członka](governance.md#housekeeping-members); nikt nie jest usuwany automatycznie.

| Magazyn | Trzyma | Dane osobowe w nim | Cel |
| --- | --- | --- | --- |
| `users`, `sessions`, `organization_members` | Konta i logowania | E-mail, imię, awatar, zahaszowane hasło albo id konta Google, hash refresh tokenu, adres IP i user agent na sesję; to, co osoba powiedziała agentom o sobie - język konsoli, strefa czasowa, rola, czym się zajmuje, godziny pracy - oraz pierwsze wiadomości napisane dla jej pustego czatu | Uwierzytelnianie i autoryzacja; to, co każdy agent słyszy o osobie; rola i strefa czasowa, pokazana jako lokalna godzina osoby, na karcie, którą otwierają inni członkowie jej organizacji (`GET /people/{user_id}`) |
| `oidc_usernames` | Nazwy użytkowników u dostawcy tożsamości, zapisywane, gdy ustawione jest `MATRIX_OIDC_HOMESERVERS`, i zachowywane po jego wyczyszczeniu | Każdy `preferred_username` z logowania OIDC, bez zmian, i konto, które wskazuje. Nazwa, którą przedstawiły dwa konta albo której posiadacz przestał używać, zachowuje swój wiersz bez konta; usunięcie konta zostawia nazwę tak samo, żeby nigdy nie połączyła cudzego konta Matrixa. Eksport danych osobowych zawiera nazwę, którą konto ma | Łączenie nadawcy z Matrixa z jego kontem bez `link` ([Matrix](channels.md#matrix)) |
| `browser_sign_ins` | Zapisane logowania osoby do stron, dla przeglądarki | Strona, organizacja, kiedy ostatnio użyte, i sama sesja (ciasteczka i `localStorage` strony) zapieczętowana w vaulcie w zakresie tej osoby | Kolejne przeglądanie w jej imieniu zaczyna się już zalogowane. Eksport danych osobowych podaje strony, nigdy sesji |
| `user_statuses` | Skupienie lub Nieobecność, które osoba ustawiła w konsoli | Dla każdej osoby i organizacji: stan, czas jego końca i linijka tekstu, którą do niego dopisała, do 100 znaków. Współpracownicy w tej organizacji widzą go, dopóki trwa. Zakończony status zostaje, dopóki nie zastąpi go następny albo nie zostanie usunięte konto lub organizacja | Informowanie współpracowników, kiedy nie przeszkadzać |
| `coding_accounts` | Osobiste konta Claude Code/Codex | Organizacja, właściciel, nazwa konta, wersja zgody i klucz API lub para tokenów ChatGPT zaszyfrowane w zakresie użytkownika | Eksport metadanych tylko dla właściciela; osobny kontener na zadanie; odłączenie usuwa zgodę w platformie, nie u dostawcy |
| `conversations`, `messages`, `tool_calls` | Każdy czat na każdej powierzchni | Tekst, który ludzie napisali, odpowiedzi i rozumowanie modelu, argumenty i wyniki narzędzi, to, które połączenie MCP obsłużyło wywołanie - organizacji czy własne danej osoby - oraz kroczące podsumowanie długich wątków | Podstawowa funkcja produktu; historia, do której człowiek wraca |
| `content_reports`, `member_blocks` | [Zgłoszone wiadomości](governance.md#reported-messages) i blokady ustawione przez członków | Zgłaszający, zgłoszony autor albo agent, powód, notatka zgłaszającego, pierwsze 500 znaków wiadomości (zachowane po jej usunięciu), kto zdecydował i kiedy; przy blokadzie: kto zablokował kogo. Usunięcie któregokolwiek konta usuwa blokadę. Usunięcie zgłaszającego usuwa jego zgłoszenia | Moderacja tego, co piszą członkowie i agenci |
| `coding_task_changes` | Zadanie agenta kodującego przy `edit` w rozmowie | Zmienione pliki, patch do wyświetlania i bezstratna kopia base64 ograniczonego patcha (do 256 KiB przed kodowaniem), skróty plików, odwołanie do pierwotnego workspace, izolacja snapshotu, rezerwacja zadania cofnięcia, czas próby, ścieżki błędów i czas sukcesu | Diff zadania i bezpieczne cofnięcie; odczyt z dostępem rozmowy, cofnięcie z bieżącym dostępem do edycji |
| `voice_calls` | Każde połączenie [rozmowy głosowej](voice.md) | Id użytkownika rozmówcy (brak dla odwiedzającego), agent, run, konwersacja i embed, do których należała, provider i model, id rozmowy u providera, id klucza z vaultu, którym była prowadzona, worker, który ją trzyma, jej heartbeat, czasy startu, końca i rozłączenia, jej koszt, sekundy i liczba trafień guardraili. **Bez dźwięku i bez transkrypcji** - słowa rozmowy to zwykłe wiersze w `messages`, każdy oznaczony `turn_id` i, gdy rozmówca wszedł agentowi w słowo, `interrupted` | Rozłączanie rozmowy, której proces umarł, i liczenie miesięcznych minut rozmów organizacji |
| `chat_files` | Załączniki do wiadomości | Nazwa pliku, typ, rozmiar, wyciągnięty tekst (`parsed_content`) i ścieżka bajtów na dysku | Odpowiadanie o pliku |
| `generated_media` | Jeden wiersz na każdy obraz, klip mowy lub wideo wygenerowane przez agenta | Organizacja, konwersacja, w której powstał, jeśli run ją miał, nazwa pliku, ścieżka w magazynie i rozmiar - **nie jego treść**, która jest plikiem pod `MEDIA_DIR` | Liczenie wygenerowanych mediów każdej organizacji względem jej limitu oraz usuwanie ich razem z konwersacją albo po okresie retencji |
| `context_files` | Stała wiedza, którą builder napisał dla agentów | Cokolwiek autor tam umieścił — i trafia to do promptu dosłownie. Zobacz [Pliki kontekstu](context.md) | Instrukcje i fakty, które agent zawsze ma znać |
| `virtual_table_records`, `virtual_table_record_history`, `virtual_table_receipts`, `virtual_table_outbox` | Wiersze [Virtual Table](virtual-tables.md) i ślad każdej zmiany w nich | Cokolwiek organizacja umieściła w komórkach, w tym potencjalnie dane osobowe. Bieżące wartości (records); cały rekord przy create i delete, a przy update tylko komórki, które się zmieniły (history); cały rekord tak, jak zwrócił go zapis z kluczem, albo wynik operacji zbiorczej z opisami odmów (receipts); id i external id każdego utworzonego rekordu (outbox, bez wartości). Usunięcie rekordu usuwa tylko bieżący wiersz: history i receipts zachowują wartości, dopóki nie usunie ich codzienny sweep retencji: receipts po 24 godzinach, wysłane wiersze outbox po 3 dniach, a history po 365 dniach, wszystko jako ustawienia wdrożenia. Usunięcie konta usuwa jego receipts i czyści je jako autora w history; usunięcie grupy, projektu albo konta usuwa tabelę jego tablicy zadań razem z potwierdzeniami zapisów rekordów i operacji zbiorczych. Aktualizacja kasuje starsze wyniki operacji zbiorczych bez możliwego do odtworzenia powiązania z tabelą, zachowując klucze do wygaśnięcia, aby nie powtórzyć zapisów (zobacz [Bezpieczne ponawianie](virtual-tables.md#safe-retries)); usunięcie organizacji usuwa wszystkie cztery | Typowane rekordy dla agentów i workflow, bezpieczne ponawianie zapisu i przekazanie utworzonego rekordu |
| `record_comments` | Komentarze do [rekordu tabeli](virtual-tables.md#comments) i odpowiedzi na nie | Markdown wpisany przez autora, który może zawierać dane osobowe; członek, w którego imieniu powstał komentarz, oraz kto lub co go napisało, z nazwą; nazwy wspomnianych członków. Czyta je każdy, kto może oglądać tabelę. Komentarze znikają razem z rekordem, tabelą i organizacją. Usunięcie konta zostawia to, co napisało, ale jako autora podaje byłego członka, tak jak w rekordach i ich historii, i usuwa je ze wzmianek w komentarzach; imię wpisane w treść komentarza zostaje | Rozmowa o rekordzie tam, gdzie pracują jego czytelnicy |
| `virtual_table_triggers`, `virtual_table_trigger_revisions`, `table_trigger_admissions` | [Wyzwalacze](virtual-tables.md#triggers) tabeli, każda konfiguracja, jaką miały, i to, co każdy zdecydował o utworzonym rekordzie | Członek, jako który działa wyzwalacz; wartości jego filtrów i klucze mapowania, które mogą zawierać dane osobowe, jeśli builder jakieś wpisał (filtr po adresie e-mail). Decyzja trzyma status, ogólny powód i run, który uruchomiła, nigdy wartości rekordu. Żadna klasa retencji ich nie usuwa: znikają razem z tabelą i wyzwalaczem, a usunięcie konta czyści je jako członka, po czym wyzwalacz niczego nie uruchamia | Uruchamianie workflow, gdy przybędzie rekord |
| `artifacts`, `artifact_versions` i ich pliki | Strony opublikowane przez agentów — raporty, dashboardy | Cokolwiek strona pokazuje, a run zbudował ją z tego, co mógł przeczytać — albo, dla strony powiązanej z danymi tabel, jej zapytania strony (tabela, filtry, sortowanie, limit i kolumny, każde rozwiązane do identyfikatorów), przy czym same rekordy są czytane w chwili oglądania, z dostępem właściciela strony, i nigdy nie są przechowywane w stronie; dla każdej wersji — kto ją opublikował i zgoda właściciela na udostępnienie jej danych (odcisk zapytań, członkostwo właściciela i kiedy) oraz zgoda strony na dane publiczne (kto ją potwierdził, członkostwo właściciela, kiedy); wiersz organizacji trzyma wyłącznik `public_live_data`; właściciel, run, który zapisał każdą wersję, i — gdy jest włączony — klucz publicznego linku, jego ustawienia (hasło jako hash bcrypt) i to, ile razy go otwarto — liczba i czas, nic o odwiedzającym. Zobacz [Aplikacje](artifacts.md) | Udostępnienie wyniku pod stałym linkiem |
| `datasets`, `dataset_cases` | Przypadki testowe do evali | Pytania i odpowiedzi skopiowane z rozmów, gdy ktoś wybrał „Dodaj do datasetu”, komentarz do odpowiedzi ocenionej negatywnie jako notatka przypadku oraz to, co zawierał zaimportowany plik. Poświadczenia są redagowane przed zapisaniem przypadku. Każdy przypadek zapisuje też, czyje słowa zawiera - kto zadał pytanie, kto napisał każdą wcześniejszą turę, czyj komentarz jest jego notatką - czego nigdy się nie pokazuje ani nie eksportuje i co przetrwa rozmowę. Wymazanie osoby, która zadała pytanie, anonimizuje przypadek w każdej wersji, która go zawiera; wymazanie kogokolwiek innego, czyją turę lub komentarz zachował, zastępuje tę turę i odpowiedź agenta na nią oraz czyści tę notatkę. Zobacz [Datasety](datasets.md#personal-data) | Sprawdzanie, czy agent się poprawił |
| `spec_proposal_hunks`, `skill_proposals`, `context_proposals`, `authoring_requests` | Zmiany proponowane przez asystenta tworzenia i jego raporty | Cytaty, do 600 znaków każdy, z runów, które przeczytał: o co pytali ludzie, co odpowiedział agent i komentarze zostawione przy ocenie. Wymazanie osoby usuwa cytaty z jej runów oraz cytaty jej komentarzy do runów innych osób. Zobacz [Asystent tworzenia](authoring.md#every-quote-is-checked) | Pokazywanie, dlaczego asystent zaproponował zmianę |
| `skill_improvement_runs` | Sesja ulepszania współdzielonego skilla | Gdy Improve agenta przekazało skill, to, co znalazło: problemy i cytaty z runów, które przeczytało. Wymazanie osoby usuwa wszystkie przekazane cytaty sesji, jeśli wskazują one na run tej osoby | Rozpoczęcie Improve skilla od tego, co znalazło Improve agenta |
| `improvement_search_variants` | Warianty instrukcji agenta albo treści skilla wypróbowane przez wyszukiwanie Improve | Instrukcje każdego wariantu i ich uzasadnienie, napisane przez model z pytań treningowych i odpowiedzi wzorcowych datasetu, więc mogą powtarzać treść przypadku, oraz wynik wariantu. Wymazanie osoby, której słowa są w tym datasecie, czyści tekst każdego wariantu każdej sesji na nim i zostawia wyniki. Czyści też zmiany, które zwycięzca wyszukiwania przyniósł do kroku **Zmiany**, oraz tekst uruchomiony przez jego sprawdzenie, zostawiając miejsce każdej zmiany oraz wyniki i werdykt sprawdzenia, a sesja tego wyszukiwania, która jest jeszcze otwarta, staje się nieaktualna. Przy wyszukiwaniu dla agenta wygenerowany tekst znika też z kopii cofania zaakceptowanych zmian, a otwarta partia Zmian jest zamykana, aby wymazanych zmian nie można było przyjąć ani cofnąć. Tekst, który ktoś już przyjął do draftu agenta, do skilla albo do wersji, należy do nich i zostaje | Wybór tekstu, który wyszukiwanie Improve przynosi do kroku **Zmiany** |
| `improvement_iterations` | Jedna próba sesji Improve | To, co osoba prosząca o próbę przekazała jej pomocnikowi (`note`). Wymazanie osoby czyści notatki sesji, które rozpoczęła albo ostatnio kontynuowała | Wskazanie pomocnikowi, czego spróbować dalej |
| `rag_model_calls` | Żądania i odpowiedzi modeli RAG do 16 MiB na wymianę | Tekst dokumentów, obrazy, zapytania, prompty, wektory, wyniki i zużycie. Obowiązuje okres retencji uruchomień. Usunięcie powiązanego uruchomienia lub dokumentu usuwa jego wywołania. | Analiza wywołań i błędów. Lista pomija treść. Otwarcie szczegółów wymaga zgodności organizacji, `runs:view` i dostępu do powiązanej bazy wiedzy. |
| `knowledge_searches`, `knowledge_gap_topics`, `knowledge_gap_members` | Każde wyszukiwanie w wiedzy wykonane przez agenta w runie oraz chybione wyszukiwania pogrupowane w tematy | Zapytanie, które agent sformułował z czyjegoś pytania, przeszukane bazy wiedzy i to, jak blisko był najbliższy fragment. Wyszukiwanie, trafione czy chybione, jest trzymane tak długo jak jego run, więc sięga do niego klasa runów w [retencji](governance.md#retention). Temat nie kopiuje pytań: trzyma średnią wektorów swoich pytań, a resztę czyta z wyszukiwań. Jego jedyny tekst to szkic, który napisał dla niego model albo człowiek, sprawdzany pod kątem danych osobowych i liczb powtórzonych z pytań, zanim będzie można dodać go do bazy wiedzy; temat zapisuje, kto go dodał i jakim dokumentem. Dokument dodany z tematu zostaje w bazie wiedzy, gdy osoba, której pytanie go ukształtowało, zostanie usunięta, bo jego treść potwierdził człowiek. Zobacz [Luki w wiedzy](knowledge-gaps.md#personal-data) | Pokazywanie, na które pytania baza wiedzy nie miała odpowiedzi |
| `knowledge_gap_classifications` | Każda odpowiedź, którą model przeczytał w poszukiwaniu luk w wiedzy, z werdyktem | Która odpowiedź, dla której bazy wiedzy, werdykt, jednozdaniowe uzasadnienie klasyfikatora i jego run. Znika razem z rozmową odpowiedzi; uzasadnienie jest czyszczone, gdy osoba pytająca zostanie usunięta, chyba że run odpowiedzi już nie istnieje. Pytanie odczytane z odpowiedzi jako luka to wiersz `knowledge_searches` z pytaniem osoby. Zobacz [Luki w wiedzy](knowledge-gaps.md#answers-and-comments) | Niepłacenie dwa razy za przeczytanie tej samej odpowiedzi |
| `knowledge_gap_eval_classifications` | Każda nieudana odpowiedź z ewaluacji, którą sesja poprawiania dała modelowi do przeczytania pod kątem luk w wiedzy, z werdyktem | Który run odpowiedzi, dla której bazy wiedzy, werdykt, jednozdaniowe uzasadnienie klasyfikatora i jego run. Znika razem z runem odpowiedzi oraz gdy kopie przypadku w wynikach ewaluacji zostają wymazane. Pytanie odczytane z takiej odpowiedzi jako luka to wiersz `knowledge_searches` z pytaniem przypadku, który znika razem z nimi. Zobacz [Luki w wiedzy](knowledge-gaps.md#answers-and-comments) | Żeby nie płacić dwa razy za przeczytanie tej samej odpowiedzi |
| `resource_last_uses`, `usage_aggregations` | Kiedy każdy agent, skill, baza wiedzy, połączenie MCP, bot kanału, rutyna i obserwacja były ostatnio użyte, i na kiedy ta informacja jest aktualna | Czas ostatniego użycia i członek, który go dokonał (`last_used_by_user_id`), bez niczego z tego, co powiedziano czy zrobiono. Kopiowane codziennie z runów, wyszukiwań w wiedzy, wywołań narzędzi, sesji czatu, odczytów rozmów i rozstrzygniętych znalezisk, do których runy testowe, ewaluacyjne i Improve nic nie dodają; zostaje po tym, jak retencja runów i rozmów usunie te wiersze. Wyszukiwanie przez API wyszukiwania albo krok wyszukiwania w wiedzy w workflow zapisuje się od razu; takie wyszukiwanie w runie workflow uruchomionym zewnętrznym wyzwalaczem nie wskazuje nikogo. Identyfikator członka jest czyszczony przy usunięciu jego konta, co robi wymazanie; użycie bota kanału nie wskazuje nikogo. Wywołanie własnego połączenia MCP członka jest zapisywane w organizacji, w której padło, a `usage_aggregations` zapisuje, od kiedy takie wywołania są zapisywane. Wiersz znika razem ze swoim zasobem | „Nieużywane od N dni” w porządkach |
| `housekeeping_findings`, `housekeeping_keeps`, `housekeeping_snoozes`, `housekeeping_mutes` | Podpowiedzi [porządków](governance.md#housekeeping), odpowiadające na nie decyzje „Zostaw” i osobiste „Przypomnij później” oraz „Nigdy” | Podpowiedź wskazuje swój zasób i liczby, na których się opiera, oraz właściciela zasobu osobistego, takiego jak obserwacja albo jego własne połączenie MCP. „Zostaw” zapisuje, kto zdecydował i kto odwołał, powód i opcjonalną notatkę tekstową; odłożenie albo „Nigdy” zapisuje, czyj widok ukrywa. Wymazanie osoby czyści notatki jej decyzji „Zostaw” i zachowuje samą decyzję; usunięcie konta czyści ją jako decydującą lub odwołującą i usuwa jej odłożenia, wybory „Nigdy” oraz podpowiedzi o jej zasobach osobistych. Wpis audytu dla „Zostaw” pomija notatkę. Wiersze znikają razem z organizacją | Podpowiedzi archiwizacji lub usunięcia i wspólna odpowiedź na nie |
| `housekeeping_planned_actions` | [Automatyczne wstrzymania](governance.md#housekeeping-auto-pause), o których porządki ostrzegły, które wykonały albo odwołały | Rutyna albo baza wiedzy, kiedy wyszło ostrzeżenie, zaplanowany dzień, kiedy nastąpiło wstrzymanie i dlaczego zaplanowane nie nastąpiło, a dla bazy wstrzymane źródła. Nikt nie jest wymieniony; samo ostrzeżenie jest powiadomieniem. Wiersze znikają razem z organizacją | Wstrzymanie tego, czego nikt nie używa, po tygodniu uprzedzenia |
| `housekeeping_read_days` | Dni, w których ktoś przeczytał wynik rutyny albo obserwacji lub przeszukał bazę wiedzy | Tylko zasób i dzień - bez tego, kto czytał, i bez niczego z przeczytanej treści. Dzienne kopiowanie użyć zapisuje każdy dzień z przeczytanych rozmów, rozstrzygniętych znalezisk i przeszukań wiedzy, przeszukanie poza uruchomieniem zapisuje swój dzień od razu, a nocny przebieg porządków dodaje dzień ostatniego użycia jako uzupełnienie. Trzyma 90 dni i usuwa dni zasobu, którego już nie ma. Wiersze znikają razem z organizacją | Podpowiedzi porządków „Działa częściej, niż ktoś czyta wyniki” i „Synchronizowana częściej, niż ktoś ją przeszukuje” |
| `run_skill_uses` | Których skilli użył każdy run i który agent | Bez tekstu: id runa, agenta, skilla i wersji skilla oraz to, jak skill został użyty (otwarty, przeczytane pliki, podana ścieżka w jego folderze w workspace). Znika razem ze swoim runem, więc obejmuje go klasa runów [retencji](governance.md#retention). Zobacz [Skille](skills.md#which-skills-an-answer-used) | Pokazanie, którzy agenci używają skilla, i czytanie dowodów dla skilla |
| `case_scores` | Co ocenianie ustaliło o odpowiedzi jednego runa na jeden przypadek | Kopia ocenianej odpowiedzi, do 8000 znaków; uzasadnienia sędziego i cytaty, których nie znalazł w odpowiedzi; decyzja przeglądu i notatka osoby oraz to, kto je wydał. Decyzje, które osoba wydała, i odpowiedzi zachowane z jej runów wracają w jej eksporcie (`GET /me/data/export`); wymazanie osoby czyści te odpowiedzi, razem z uzasadnieniami i cytatami, które mogą je powtarzać. Odpowiedź udzielona odwiedzającemu na powierzchni opublikowanej przez tę osobę nie jest jej, więc nie trafia do jej eksportu ani nie jest z nią wymazywana. Poświadczenia są redagowane przed zapisaniem wyniku, a odpowiedź widzi tylko czytelnik, który może zobaczyć agenta, który jej udzielił. Zobacz [Datasety](datasets.md#personal-data) | Rozstrzyganie, czy odpowiedź agenta zaliczyła |
| `eval_runs`, `eval_run_arms`, `eval_run_cases` | Co agent odpowiedział na każdy przypadek eval runa | Odpowiedź i argumenty każdego wywołania, które wykonał - czyli to, o co pytał przypadek, a dla przypadku odpowiadanego z nagrania także to, co zwróciła konwersacja, z której go wzięto; spec draftu zamrożony przez run. Usuwane razem z runem, a run razem z agentem lub datasetem. Wymazanie osoby, od której wzięto przypadek albo której turę zawierał, czyści odpowiedzi i wywołania zapisane dla niego, przycina manifesty runów agenta i sędziego do tego, co ustalił spec, i czyści argumenty wywołań wstrzymanych przez te runy; same runy zostają. Zob. [Eval runy](evals.md#what-a-run-keeps) | Porównywanie wersji agenta |
| `case_generations`, `case_proposals` | Propozycje generatora przypadków czekające na decyzję | Parafrazy pytań, które ludzie zadali agentowi, fragmenty jego dokumentów i odnośniki do nich. Poświadczenia są redagowane przed zapisaniem propozycji. Decyzja usuwa propozycję. Zobacz [Datasety](datasets.md#generating-cases) | Proponowanie przypadków testowych, które człowiek akceptuje albo odrzuca |
| `case_key_drafts` | Klucze, które ekstraktor kluczy wypisał z odpowiedzi referencyjnej przypadku, czekające na osobę | Etykiety i wartości skopiowane z odpowiedzi referencyjnej oraz run, który je wypisał. Usuwane po użyciu lub odrzuceniu, zastępowane kolejnym szkicem dla przypadku, usuwane razem z datasetem i przy anonimizacji przypadku. Szkic, którym nikt się nie zajął, usuwa codzienne zadanie `expire-case-key-drafts` 7 dni po zleceniu. Jakkolwiek szkic znika, run ekstraktora zapomina odpowiedź referencyjną i zachowuje tylko swój koszt. Zobacz [Datasety](datasets.md#checks) | Wypełnianie sprawdzenia kluczy przypadku |
| `key_coverage_reports` | Których kluczy datasetu nie zawiera żadne źródło agenta, jeden raport na parę agenta i datasetu | Etykiety kluczy, ocena każdego, nazwy źródeł, które go zawierają, zdanie uzasadnienia, które może cytować źródło, oraz run, który to ocenił. Nigdy wartość klucza. Zastępowany kolejnym raportem dla pary i usuwany razem z agentem, jego wersją lub datasetem. Zobacz [Datasety](datasets.md#key-coverage) | Pokazywanie, których faktów agent nie znajdzie |
| `artifacts`, `artifact_versions` i ich pliki | Strony opublikowane przez agentów — raporty, dashboardy | Cokolwiek strona pokazuje, a run zbudował ją z tego, co mógł przeczytać; właściciel, run, który zapisał każdą wersję, i — gdy jest włączony — klucz publicznego linku, jego ustawienia (hasło jako hash bcrypt) i to, ile razy go otwarto — liczba i czas, nic o odwiedzającym. Zobacz [Aplikacje](artifacts.md) | Udostępnienie wyniku pod stałym linkiem |
| `agent_memory_files` | Notatki, które agent napisał o osobie albo o czacie grupowym | Cokolwiek agent uznał za warte zapamiętania, kluczowane przez `person:<user_id>` albo pokój czatu | Ciągłość między rozmowami |
| `memory_claims`, `memory_scope_state` | Fakty, preferencje i decyzje zapisane przez agenta oraz ewidencja każdego zakresu pamięci | Stwierdzenie i jego temat, kto je wypowiedział, run i rozmowa, z których pochodzi, a przy decyzji sytuacja, wybór i jego skutki - kluczowane przez `person:<user_id>`, pokój czatu, projekt albo organizację. `memory_scope_state` trzyma tylko rewizję zakresu i czas ostatniej konsolidacji | Ciągłość między rozmowami |
| `memory_objects`, `memory_claim_revisions`, `memory_claim_evidence`, `shared_memory_notes` | Obiekty biznesowe, historia i jawnie udostępnione notatki | Nazwy i tożsamości obiektów, zmiany stanu i ważności, do 300 znaków zweryfikowanej wiadomości w jednym dowodzie oraz sprawdzone kopie notatek. Usunięcie wiadomości lub twierdzenia usuwa dowód. Usunięcie notatki osobistej usuwa jej udostępnione kopie | Pamięć osobista, grupowa i organizacyjna z historią |
| `memory_mail_sources`, `memory_mail_events` | Dowody zweryfikowanego zdarzenia workflow | Odnośnik do dostawy, uprawnienia źródła, przyjęty cytat i czas. Zapis nowych obserwacji Gmaila wymaga aktywnej autoryzacji skrzynki. Przechowywane cytaty i fakty podlegają uprawnieniom, retencji i zasadom usuwania pamięci. Usunięcie ekspozycji workflow usuwa zależne dowody i zachowuje niezależne publikacje. | Historia terminów i zmiany w Inbox |
| `personal_context_cache` | Prywatny, odtwarzalny indeks pracy dla członkostwa | Cytaty ze źródeł, ograniczone podsumowania, oznaczenia usunięcia i odcisk odczytu; ponowna kontrola dostępu przed użyciem i eksportem. Wymazanie pamięci usuwa te wiersze; usunięcie członkostwa usuwa je kaskadowo. Manifesty wywołań modeli zachowują dotychczasowe zasady wymazania i retencji | Osobista pomoc bez ponownego czytania niezmienionej historii |
| `rag_documents`, `knowledge_bases` i jedna tabela wektorowa na kolekcję | Wgrane i zsynchronizowane dokumenty, ich chunki i embeddingi | Tekst dokumentu i jego wektory, oryginalna ścieżka pliku w źródle | Wyszukiwanie |
| `rag_image_descriptions` | To, co model opisu obrazów powiedział o każdym obrazie dokumentu, zapisywane, gdy tylko przyjdzie odpowiedź | Tekst opisu, SHA-256 obrazu, model i skrót promptu oraz ustawień; bez bajtów obrazu. Usuwane razem z dokumentem, bazą wiedzy lub organizacją | Ponowienie albo ponowne indeksowanie tego samego dokumentu nie płaci drugi raz za te same obrazy |
| `rag_document_pictures` i ich pliki | Obrazy, których opisy trafiły do indeksu, zapisane, żeby agent mógł je otworzyć | Bajty obrazu w postaci znalezionej w dokumencie, jego SHA-256, typ i strona. Usuwane razem z dokumentem, bazą wiedzy lub organizacją | Narzędzie agenta `view_picture` pokazuje modelowi i czatowi obraz, który opisuje wynik wyszukiwania; pokazana kopia jest trzymana z mediami wygenerowanymi w tej rozmowie i usuwana z rozmową, nie z dokumentem |
| `agent_runs`, `tool_approvals`, `run_manifests` | Ile każdy run kosztował i co zrobił | Prompt systemowy i ostatnie żądanie podane modelowi, argumenty narzędzi czekające na zatwierdzenie, osoba decydująca i jej notatka. Obok argumentów `tool_approvals.context` przechowuje nazwy, które oznaczają id zaparkowanego wywołania - nazwę widoku i tabeli, nigdy zawartość rekordu - ustalone jako osoba runa w chwili parkowania wywołania. Zostają z wierszem zatwierdzenia także po zmianie nazwy albo zniknięciu widoku czy tabeli i czyta je każdy, kto może rozstrzygać zatwierdzenia, niezależnie od własnego dostępu do tej tabeli. Manifest runa utrzymania pamięci trzyma też do 8000 znaków przeczytanej rozmowy i wyciągnięte z niej fakty, a manifest dziennego briefingu przeczytane notatki i prośby osoby; wymazanie pamięci osoby przycina oba do tego, co ustaliła specyfikacja Run rutyny zakończony odpowiedzią zapisuje też `answer_fingerprint`, skrót SHA-256 tej odpowiedzi, nigdy jej tekst; znika razem z runem, więc usuwa go retencja runów. | Budżety, zatwierdzenia, historia runów |
| `routine_deliveries` | Trwałe [przekazania wznowionych rutyn](governance.md#resumed-routine-answers) | Gotowa odpowiedź, właściciel, organizacja, źródłowy przebieg i rutyna, cel i stan dostarczenia. W ograniczonym eksporcie danych właściciela; usuwane z właścicielem lub przebiegiem źródłowym, więc podlegają retencji przebiegów | Ponowienie dostarczenia do konsoli bez nowego modelu ani podwójnej wiadomości |
| `routine_device_waits` | Oczekujące aktywacje rutyn lokalnych | Identyfikatory właściciela, organizacji, rutyny i urządzenia, skrót zadania, niewykorzystany kontekst zdarzenia, stan i ograniczony licznik błędów zadań. Ograniczony eksport właściciela; kontekst po starcie lub anulowaniu od razu usuwany; zakończone wiersze podlegają retencji przebiegów; usunięcie użytkownika, organizacji i rutyny usuwa je kaskadowo | Oczekiwanie na konkretny zatwierdzony komputer bez modelu i powtarzania rozpoczętej pracy |
| `workflow_runs`, `node_runs`, `node_attempts`, `workflow_events`, `dispatch_outbox`, `resource_refs` | Każdy run workflowu, próby każdego węzła i strumień zdarzeń runa | Konto, w imieniu którego działa run, a dla runa uruchomionego z [akcji strony](artifacts.md#actions) także strona i numer jej wersji; wynik każdej próby, zawierający to, co węzeł wytworzył z otrzymanych danych; kod i komunikat błędu; referencje do plików i tabel, które powiązał graf. Gdy krok Python z akcjami czeka, jego węzeł zapisuje stan interpretera wraz ze zmiennymi skryptu, które mogą zawierać dane osobowe. Wiersz [szybkiego logu](workflows.md#quick-log) kroku w `workflow_log_entries` może zawierać jego wyjście i wejście: nowy szybki log domyślnie zapisuje wyjście. Historia workflow, wiersze logu i pliki podlegają `run_retention_days`. Czyszczenie zachowuje źródła aktywnych ponowień, podprocesy potrzebne działającym wywołującym i producentów plików używanych przez zachowane przebiegi. W workflowach z krokiem Python z akcjami czyszczenie zachowuje też pierwotne uruchomienie, jego wyniki i pliki, dopóki przechowywane jest ponowienie niezakończone sukcesem. Dzięki temu ponowienie może sprawdzić wcześniejsze wyniki akcji przed powtórzeniem zapisu. Kolejne ponowienie może wydłużyć ten okres. Jawne usunięcie workflow nadal może usunąć jego historię. | Doprowadzenie workflowu do końca mimo restartów i pokazanie jego historii |
| `workflow_approvals` | Prośby, które zgłosiły kroki [`human.approval`](reference/workflow-nodes.md#human-approval) workflow | Tytuł i szczegóły kroku, powiązana z nim propozycja i zatwierdzony tekst końcowy (treść, jawnym tekstem), id wskazanych zatwierdzających, osoba decydująca i jej notatka oraz to, jak bardzo zatwierdzający zmienił propozycję (`edit_ratio`, liczba od 0 do 1, nigdy tekst). Usuwane razem z runem | Pozwalają osobie zatwierdzić, odrzucić albo poprawić to, co workflow ma zrobić |
| `workflow_files` | Pliki zapisane przez kroki runa workflow - pobrane pliki, zapisane pliki, wyrenderowane strony, przekształcone obrazy, wynik skryptu oraz załączniki wiadomości Gmail lub Outlook, która uruchomiła run | Wszystko, co zawiera plik, co może być danymi osobowymi, oraz jego nazwa. Bajty są w `MEDIA_DIR` albo w magazynie obiektów. Historia workflow i pliki podlegają `run_retention_days`. Czyszczenie zachowuje źródła aktywnych ponowień, podprocesy potrzebne działającym wywołującym i producentów plików używanych przez zachowane przebiegi. Jawne usunięcie workflow nadal może usunąć jego historię. | Przekazywanie plików między krokami i pobieranie ich z runa |
| `app_tasks`, `app_task_events` | [Zadania aplikacji](artifacts.md#app-tasks): jedna praca wykonywana przez aplikację i jej historia | Tytuł zadania, odpowiedzi zapisane przez stronę, autor i każde zdarzenie: kto dodał lub usunął który plik, które runy zostały wysłane, co dostarczono albo dlaczego nie. Przechowywane do usunięcia zadania; usunięcie jego projektu albo aplikacji je usuwa. | Kontynuowanie pracy przez aplikację między wizytami i pokazanie, kto co zrobił |
| `app_task_files` | Własne kopie plików przekazanych zadaniu, a przy zadaniu osobistym także pliki dostarczone przez jego runy | Cokolwiek plik zawiera, oraz jego nazwa. Bajty leżą w `MEDIA_DIR` albo w magazynie obiektów, pod `app-tasks/`. Wszystko zostaje do usunięcia zadania, chyba że operator ustawi `APP_TASK_SCRATCH_DAYS`: wtedy kopie plików wejściowych zadania, którego nikt nie ruszał przez tyle dni, są usuwane. Wyniki zadania w projekcie są plikami projektu. | Przekazanie plików zadania jego runom i otwarcie tego, co dostarczyły |
| `workflow_exposures`, `workflow_webhook_deliveries` | Webhooki i harmonogramy workflow oraz każde dostarczenie webhooka, które przyjął | Członek, jako który każdy działa, wejście harmonogramu, signing secret webhooka zapieczętowany w sejfie oraz id każdego dostarczenia obok runa, który uruchomiło. Znikają razem z workflow i organizacją, a członek jest czyszczony przy usunięciu konta | Uruchamianie workflow spoza konsoli dokładnie raz na dostarczenie |
| `agent_triggers` | Runy zaplanowane i wyzwalane zdarzeniem | Prompt oraz konfiguracja i filtr źródła zdarzeń | Uruchamianie agenta bez człowieka |
| `app_admin_audit_logs` | Kto zmienił dostęp albo wydał pieniądze — ślad organizacji i ślad administratora wdrożenia dzielą jedną tabelę | Aktor, podszywający się, adres IP, akcja i mapa `details`. Mapa przeważnie nazywa pola, ale niektóre wpisy trzymają wartości: e-mail konta, pod które się podszyto, e-mail konta usuniętego przez administratora, imię i nazwisko członka usuniętego z Porządków (nigdy jego e-mail), notatka publikacji. Wpis logowania trzyma adres, z którego przyszło: osoba czyta wpisy własnego konta, a Właściciele organizacji czytają wpisy swoich członków bez adresów i szczegółów | Rozliczalność. Zobacz [Nadzór](governance.md#audit) |
| `notifications`, `notification_deliveries` | Każde powiadomienie zaadresowane do kogoś oraz jego dostarczenie mailem. Wiersz powstaje nawet wtedy, gdy odbiorca wyłączył dla tego zdarzenia wszystkie kanały — to on nie pozwala zapisać tego samego wystąpienia dwa razy — i po prostu nigdy nie jest pokazywany ani wysyłany; warunkowy jest tylko wiersz dostawy | Odbiorca, wyrenderowane wcześniej podsumowanie (nigdy surowy komentarz albo wartość sekretu) oraz otypowane zmienne, z których e-mail się odtwarza; wiersz dostawy dodaje swój kanał, status, liczbę prób i oczyszczony powód niepowodzenia — nigdy tekst błędu od providera. Prośba o zatwierdzenie zachowuje też, dla pierwszych trzech zaparkowanych wywołań, co każde robi, jego narzędzie, konto, jako które działa, delegata, który poprosił, i krótkie fragmenty argumentów cytowanych w e-mailu, obok nazwy albo adresu e-mail osoby, której to run. Zatwierdzenie zadane przez niepowiązane konto czatu zachowuje tę nazwę wyświetlaną albo uchwyt w podsumowaniu i zmiennych. Jedno i drugie zostaje, aż sweep retencji powiadomień usunie wiersz — usunięcie tożsamości go nie obejmuje | Alerty, które ktoś czyta raz, bez asysty. Zobacz [Nadzór](governance.md#alerts) |
| `notification_preferences`, `announcements` | Przełączniki kanału per zdarzenie oraz własne ogłoszenia administratora aplikacji | Id użytkownika na przełącznik; nadawca ogłoszenia, jego treść oraz organizacje i rola, do których było zaadresowane — nigdy rozwiązana lista odbiorców, którą można odtworzyć z `notifications` tylko dopóki ten wiersz nie wypadnie w ramach [zamiatania retencji powiadomień](governance.md#alerts) — po czym wpis audytowy zachowuje tylko liczbę, nigdy odbiorców | Rezygnacja z powiadomień i własny zapis autora |
| `notification_routes` | Jawnie wybrany prywatny czat danej platformy w jednej organizacji | Identyfikatory osoby, organizacji, sesji prywatnej i generacji autoryzacji; bez danych logowania i treści wiadomości | Powiadomienia po wyrażeniu zgody. Zmiana odwołuje stare kolejki. Eksport obejmuje metadane; usunięcie osoby, sesji lub organizacji usuwa wpis |
| `embed_visitors`, `channel_identities`, `channel_sessions` | Obcy na hostowanej stronie oraz ludzie na Slacku, Teams, Telegramie, Mattermoście, Discordzie, WhatsAppie albo Feishu / Lark | Losowy klucz odwiedzającego; id użytkownika platformy, nazwa użytkownika i nazwa wyświetlana; id czatu. Dla nadawcy z WhatsAppa: business-scoped user ID, wybrana przez niego nazwa profilu oraz, jako jego etykieta, nazwa użytkownika WhatsApp, jeśli ją ma, a w przeciwnym razie numer telefonu zamaskowany jako `•••• 1234`. Dla nadawcy z Feishu lub Lark: open ID w zakresie aplikacji, w obrębie jego wersji, aplikacji i tenanta, bez imienia i nazwiska | Wznowienie właściwego wątku. Dla pytającego bez powiązanego konta nazwa wyświetlana albo uchwyt jest też pokazywana w kolejce zatwierdzeń, jej eksporcie CSV i e-mailu o zatwierdzeniu osobom, które decydują |
| `whatsapp_customers`, `whatsapp_held_runs` | Klienci WhatsApp, którzy napisali do bota, i runy, których odpowiedzi na nich czekają | Business-scoped user ID, kiedy ostatnio pisali (czas Meta), kiedy Meta ostatnio odrzuciła wiadomość jako wysłaną poza 24-godzinnym oknem, kiedy ostatnio dostali informację, że odpowiedź jest w drodze, i co na nich czeka: identyfikatory runów i zapisanych odpowiedzi oraz klucz stałego komunikatu (wskaźniki i klucze, nigdy treść). Numer telefonu jest zapisywany tylko dla nadawcy, którego bot przyjął jako obcego na [linii publicznej](channels.md#whatsapp-public-line), jako cyfry, i znika, gdy nadawca powiąże konto; nadawca powiązany nie ma go wcale. Bez treści wiadomości. Znikają razem z botem, organizacją albo runem, albo gdy ktoś użyje [Zapomnij tego klienta](#whatsapp-customers) | Wiedza, czy [24-godzinne okno](channels.md#whatsapp-late-answers) WhatsApp jest otwarte i co jeszcze jest należne |
| Zadania dostarczenia WhatsApp w `background_jobs` | Zweryfikowane paczki webhooka i statusy zamkniętego okna | Tekst, metadane nadawcy, identyfikatory mediów oraz bota, organizacji i klienta potrzebne workerowi; bez pobranych plików i credentials providera. Lokalna retencja zadań; zapomnienie klienta usuwa niewykonywane kopie | Dostarczenie odporne na restart, oddzielne od bridge’a OAuth |
| `message_ratings` | Kciuki i komentarze pod odpowiedziami | Oceniający i jego komentarz | Przegląd jakości |
| `suggestions` | Co [praca z własnej inicjatywy](governance.md#proactive-work) zaproponowała osobie i czy to przyjęła | Osoba, tytuł i linijka opisu wzięte z jej ostatnich próśb, prompt rutyny albo profil, który by ustawiła, i klucz, który nie pozwala zaproponować ponownie czegoś odrzuconego | Propozycje, o których osoba decyduje |
| `watches` | Co osoba kazała [pracy z własnej inicjatywy](governance.md#proactive-work) obserwować na swoich połączeniach | Osoba, które z jej połączeń, czego szukać i co pomijać jej własnymi słowami, jak często i kiedy ostatnio sprawdzono | Obserwacje, które osoba ustawia |
| `ml_service_calls` | Każde wywołanie [usług ML](ml-services.md) i każda transkrypcja: dyktowanie, wiadomość głosowa z kanału, API, dyktowanie odwiedzającego na hostowanej stronie albo w widgecie | Organizacja, kto poprosił, która usługa, liczby bajtów i jednostek, czas trwania i sposób zakończenia; przy transkrypcji także provider i model, identyfikator klucza z vaultu, z którym ją wysłano, skąd przyszła, agent i bot kanału, dla których była, oraz długość nagrania. Wiersz wiadomości głosowej z kanału wskazuje osobę, z którą powiązane jest konto nadawcy, a przy niepowiązanym nadawcy nikogo. Wiersz odwiedzającego nie wskazuje nikogo - ani odwiedzającego, który nie ma konta, ani tego, kto opublikował stronę. Usunięcie osoby, agenta, bota albo klucza czyści powiązanie i zostawia wiersz - **nic z tego, co wysłano, i nic z tego, co wróciło** | Raportowanie zużycia i wgląd operatora w integrację, która się psuje |
| `agent_workspaces`, `sandbox_operations` | Pliki, na których pracował agent, i log tego, co uruchomił | Dla backendu `state` same pliki, jako JSON, i skrót SHA-256 każdego z nich; dla kontenera id sesji oraz każda komenda, cel i podsumowanie wyniku | Sandbox. Zobacz [Sandbox](sandbox.md#what-was-done-in-one-and-where-that-record-lives) |
| `organization_secrets`, `model_profiles`, `mcp_connections`, `channel_bots` | Poświadczenia i to, gdzie wskazują | Wyłącznie zapieczętowany szyfrogram, z podpowiedzią; provider, model i `base_url` jawnie | Sięganie do providerów. Zobacz [Sekrety](secrets.md) |

Usunięcie rozmowy usuwa też zapisane zestawy zmian zadań programistycznych (`coding_task_changes`).

`workflow_node_spend` zachowuje bezpośrednie opłaty za decyzje i embeddingi po usunięciu historii: organizację, UUID próby, koszt, znacznik częściowego kosztu i daty. Nie zawiera promptów, wyników, plików ani tożsamości użytkownika. Opłaty agentów pozostają w `agent_runs` i nie są liczone podwójnie. Nigdy niezapisanych kosztów historycznych nie można odtworzyć.

Tekst przypadku skopiowanego z rozmowy widzą tylko czytelnicy z `runs:view` lub dostępem do rozmowy źródłowej. Pozostali widzą metadane i placeholder, zarówno w najnowszej i historycznych wersjach, jak i eksportach CSV/JSONL. Brak źródła nie odsłania tekstu. Czytelnik nie może edytować ukrytej treści, a zmiana metadanych jej nie ujawnia. Ewaluacje nadal wykonują pełną zapisaną rewizję.

Odpowiedzi, notatki recenzenta i dowody oceny w przeglądzie wymagają `runs:view` oraz dostępu do odpowiadającego agenta. Bez któregoś z nich pozostają wynik i status, ale tekst odpowiedzi, uzasadnienia, reguły i cytaty są usuwane. Przed dodaniem cudzej prywatnej rozmowy dialog wskazuje jej właściciela i ostrzega, że czytelnicy datasetu mogący odczytywać runy zobaczą jej tekst.

`messages.search_vector` to indeks pełnotekstowy nad tą samą treścią,
a `conversations.summary_messages` to jej kompresja napisana przez model. Oba są
kopiami czatu i idą razem z nim.

### Wygenerowane media { #generated-media }

Obraz, klip mowy albo wideo wygenerowane przez agenta to plik pod
`generated_<org>/` i nazywający go wiersz `generated_media`. Wiersz zapisuje
organizację, konwersację, jeśli run ją miał, oraz rozmiar - więc suma organizacji
jest ograniczona przez `GENERATED_MEDIA_QUOTA_MB` (5120), sprawdzane przed każdym
płatnym wywołaniem generowania. Liczy się każdy plik, także utworzony bez
konwersacji: z podglądu albo przebiegu testowego, z wtrącenia `/btw` w kanale, z
runu API, który nie wskazuje konwersacji, albo plik, którego konwersację usunęła
ścieżka, która go zostawiła.

Plik jest usuwany razem ze swoją konwersacją, razem z kontem, do którego ta
konwersacja należała, przez codzienne zadanie `sweep-generated-media`, gdy jest
starszy niż `GENERATED_MEDIA_RETENTION_DAYS` (90), nawet jeśli konwersacja wciąż
istnieje, oraz po prefiksie razem ze swoją organizacją. 0 wyłącza każde z tych
ograniczeń. Pliku bez konwersacji żaden członek nie może usunąć, żeby zwolnić
miejsce, więc to samo zadanie usuwa go po 7 dniach, bez względu na
`GENERATED_MEDIA_RETENTION_DAYS`, także przy 0. Link do niego - w odpowiedzi w
kanale albo w odpowiedzi API - przestaje wtedy działać.

Usunięcie konwersacji, konta albo organizacji usuwa wiersze we własnej
transakcji i w tej samej transakcji kolejkuje odpięcie bajtów jako zadanie w
tle, więc bajty odchodzą tylko wtedy, gdy odchodzą wiersze, a restart po commicie
nie gubi odpięcia. To zadanie ponawia prefiks, którego magazyn nie usunie w
całości - prefiks organizacji - oraz pojedynczy plik usuniętej konwersacji albo
konta, którego magazyn nie chce usunąć, bo nic innego nie znalazłoby już tych
bajtów. Plik, którego magazyn nie usunie także przy ostatniej próbie zadania,
zostaje bez wiersza pod `generated_<org>/`, dopóki nie odejdzie jego
organizacja, a raport niżej go liczy.

Sweep usuwa najpierw plik, a jego wiersz dopiero wtedy, gdy
pliku już nie ma; plik, którego magazyn nie chce usunąć, zachowuje wiersz, a
następny sweep próbuje ponownie.

Pliki wygenerowane, zanim tabela powstała, nie mają wiersza. Nadal są serwowane,
ale nie wliczają się do limitu, a sweep ich nie widzi: odchodzą razem ze swoją
organizacją albo ręcznie, a raport ochrony danych liczy je wśród plików bez
wiersza.

### Poza bazą danych { #outside-the-database }

| Magazyn | Trzyma | Usuwane, gdy |
| --- | --- | --- |
| `MEDIA_DIR` na hoście API (wolumen `media_data`) | Załączniki czatu pod `<user_id>/`, awatary, logotypy embedów, obrazy, mowę i wideo wygenerowane przez agentów pod `generated_<org>/` oraz tymczasową kopię każdego dokumentu pod `_rag_tmp` na czas parsowania | Dokument zostaje usunięty przez produkt. Jego kopia do parsowania pod `_rag_tmp` znika, gdy kończy się jego zadanie ingestu - zaindeksowany, odrzucony, jego dokument usunięty albo błąd przy ostatniej próbie - oraz gdy dokument zostaje usunięty; cogodzinne zadanie `sweep-rag-scratch` usuwa kopię, której dokumentu już nie ma albo który nie jest już przetwarzany, i to ono czyści kopie, których wcześniejsze wersje nigdy nie usuwały. Bajty załącznika czatu są odpinane po commicie, który usuwa jego konwersację albo jego właściciela. Wygenerowany plik odchodzi razem z konwersacją, w której powstał, po `GENERATED_MEDIA_RETENTION_DAYS` (90) bez względu na los konwersacji - po 7 dniach, gdy nie ma konwersacji - oraz razem ze swoją organizacją; zobacz [Wygenerowane media](#generated-media). Zobacz [Co obejmuje usunięcie](#what-deletion-reaches) |
| `SANDBOXD_WORKSPACE_ROOT` na hoście sandboksa | Pliki każdego workspace'u opartego o kontener | Konwersacja zostaje usunięta albo zamiata je `SANDBOXD_WORKSPACE_TTL`; nieustawiony — trzymane bezterminowo. Zobacz [Jak długo cokolwiek przeżywa](sandbox.md#how-long-anything-survives) |
| Wolumen `subscription_accounts` usługi `subscription-gateway` | Logowania osoby do [kont subskrypcyjnych](models.md#subscription-accounts) — tokeny dostawcy, adres e-mail konta — oraz klucze procesu tej osoby, jeden katalog na osobę w każdej organizacji | Osoba odłącza konto. Zadanie w tle usuwa katalog, gdy osoba odchodzi z organizacji, gdy jej konto zostaje usunięte i gdy organizacja zostaje usunięta |
| Redis | Kubełki rate limitu kluczowane wywołującym — dla powierzchni publicznej to **jawny adres IP**, w kluczu, na czas TTL okna; klucze deduplikacji triggerów i kanałów; stan wymiany OAuth; zaparkowane zaproszenia; podgląd przeglądania na żywo — ostatni zrzut ekranu, kroki oraz to, co osoba trzymająca przeglądarkę kliknęła i wpisała, dopóki przeglądanie tego nie odczyta; kroki do powtórzenia danej osoby — adresy i etykiety tego, co nacisnęły jej zakończone przeglądania, nigdy to, co wpisała; kto ma otwartą konsolę w każdej organizacji — identyfikator członka i czas jego ostatniego heartbeatu, żeby współpracownicy widzieli go jako dostępnego; kto ma otwartą każdą tabelę — identyfikator członka, losowy identyfikator jego karty przeglądarki, rekord i kolumna, na których jest, oraz czas, kiedy ostatnio to zgłosił; kiedy kończy się spotkanie, na którym według podłączonego kalendarza jest członek — tylko ta godzina, nigdy tytuł, miejsce ani uczestnicy | Po wygaśnięciu: podgląd na żywo godzinę po ostatniej klatce przeglądania, kroki do powtórzenia dwa tygodnie po ostatnim wykonaniu zadania, zaparkowane zaproszenie 30 minut po ostatnim odczycie — strony logowania odczytują je, dopóki są otwarte, najwyżej przez dobę, na którą wystawiono jego ciasteczko — obecność w konsoli pięć minut po zamknięciu ostatniej otwartej konsoli danej osoby, osoby przeglądające tabelę trzy minuty po tym, jak ostatnia z nich zgłosiła, że tam jest, koniec spotkania wraz z końcem spotkania albo 15 minut po ostatnim odczycie kalendarza, zależnie od tego, co nastąpi wcześniej, wszystko inne w ciągu minut |
| [Źródła zdarzeń wielokrotnego użytku](triggers.md#reusable-event-sources) | PostgreSQL przechowuje pełną uwierzytelnioną treść JSON, identyfikator dostawy i metadane routingu, nawet bez aktywnych subskrybentów. Osoba z prawem używania źródła może sprawdzić zapisane dane żądania lub zapisać jedną próbkę w Redis. | Próbka wygasa po dziesięciu minutach. Po upływie `BACKGROUND_JOB_RETENTION_DAYS` mechanizm retencji usuwa treść i nagłówki routingu, gdy żadne zadanie wysyłki już nie oczekuje. Identyfikatory dostaw i rekordy wysyłki pozostają do usunięcia źródła |
| `background_jobs` w PostgreSQL | Payload każdego zadania w tle, jego ostatni błąd - typ wyjątku i miejsce, w którym go zgłoszono, z komunikatem tylko wtedy, gdy napisała go platforma - i odpowiedź asynchronicznego runu przez API | Sweep retencji usuwa zakończone zadanie po `BACKGROUND_JOB_RETENTION_DAYS` (14). Payloady to id i ścieżki, z trzema wyjątkami: **zadanie wycofania zgody Dropbox** trzyma zastąpiony lub usunięty refresh token Dropbox, zapieczętowany przez vault, do końca zadania, a potem go czyści, **`event_context` odpalenia wyzwolonego zdarzeniem** — nadawca, temat i treść wiadomości Gmail albo Outlook wraz z id wiadomości i wątku, zgłoszenia GitHub, ładunku webhooka — oraz **prompt i odpowiedź asynchronicznego runu przez API** zostają w zadaniu do tego czasu. Logi workera przechodzą przez ten sam filtr redakcji co logi API |
| Logfire, jeśli skonfigurowany | Trace'y każdego runu | Retencja providera. Dziś trace niesie pełny prompt, wyjście i argumenty narzędzi — zobacz [Trace'y](#traces) |
| Twój relay SMTP | Zaproszenia, magic linki, prośby o zatwierdzenie, alerty budżetowe, raporty użycia oraz własny mail [skrzynki powiadomień](governance.md#alerts) - nienadzorowane zakończenie albo błąd runa, zakończenie albo błąd ingestii dokumentu, zdarzenie bezpieczeństwa albo zmiana konfiguracji, własne ogłoszenie administratora - oraz temat i treść kroku [`email.send`](reference/workflow-nodes.md#email-send) workflow, na adresy, które dostał | Cokolwiek relay zachowa. Mail o zatwierdzeniu nazywa agenta oraz, dla maksymalnie trzech zaparkowanych wywołań, co każde robi, jego narzędzie i konto, jako które działa. Odbiorcy, który może o nim zdecydować - `approvals:decide` albo osobie, dla której działa run, przy jej własnym wywołaniu platformy - dodaje link, informację, czyj to run, i fragmenty argumentów: dokąd idzie wywołanie i ten, który mówi, czego dotyczy, każdy ucięty do 140 znaków, z poświadczeniami wykrytymi przez redaktor zastąpionymi i bez cytowania argumentu nazwanego jak poświadczenie, pola oznaczonego przez capability jako prywatne ani samego identyfikatora. Każdy inny nie dostaje argumentów ani nazwiska. Przy wywołaniu zadanym przez niepowiązane konto czatu podaje też jego nazwę wyświetlaną albo uchwyt oraz bota |
| Kopie zapasowe | `pg_dump` to cała baza; wolumen mediów to pliki | Twoje wygaśnięcie kopii. Usunięcie nigdy nie sięga kopii już zrobionej — zobacz [Kopie zapasowe](deploy.md#backups) |

## Co opuszcza wdrożenie { #what-leaves-the-deployment }

Nic nie wychodzi, dopóki wiersz albo ustawienie nie wskaże celu, z jednym
wyjątkiem: [diagnostyka wdrożenia](#deployment-diagnostics) jest domyślnie
włączona. To jest pełna lista celów, wraz z konfiguracją, która o każdym decyduje.

Aplikacja na telefon prosi też każdą osobę o zgodę, zanim jej wiadomości trafią
do modelu czatu. Pytanie wymienia dostawców i modele skonfigurowane w
organizacji, a czas wyrażenia zgody jest zapisany przy koncie
(`users.ai_processing_consented_at`). Konsola webowa i aplikacja desktopowa nie
pytają: obejmują je własne warunki wdrożenia uzgodnione z jego członkami.

| Cel | Co jest wysyłane | Decyduje o tym | Lokalizacja i warunki |
| --- | --- | --- | --- |
| Kolektor diagnostyki | Stan instalacji, zgrubne liczniki użycia, liczby nieudanych runów, zadań i ingestii według zamkniętej kategorii oraz pseudonimowy sygnał aktywności wysyłany przez każdą przeglądarkę lub aplikację; bez promptów, rozmów, nazw plików, nazw kont, adresów e-mail i kluczy providerów | `DIAGNOSTICS_ENABLED` (domyślnie `true`) i `DIAGNOSTICS_COLLECTOR_URL` | Domyślnie `https://analytics-agenticos.testapp.ovh`; [co jest wysyłane](configuration.md#diagnostics) |
| Model czatowy | Rozmowa jak dotąd, załączniki wklejone albo opisane - dane uwierzytelniające wpisane albo wklejone w jedno lub drugie są wysyłane tak, jak je wpisano, chyba że guardrail agenta czyści sekrety z pytania ([zabezpieczenia](reference/capabilities.md#guardrails)) -, pobrane chunki, wyniki narzędzi; raz na noc, dla [pracy z własnej inicjatywy](governance.md#proactive-work), ostatnie prośby osoby (tylko prompty, które przeszły wejściowy guardrail agenta; prompt przez niego zredagowany jest czytany bez redakcji, [#2655](https://github.com/vstorm-co/agenticos/issues/2655)), jej profil i to, co zanotował o niej jej agent | [Profil modelu](models.md#a-model-profile): `provider`, `model`, `base_url` i zapieczętowany klucz. Dwudziestu siedmiu providerów; `ollama` i `litellm` są bezkluczowe i sięgane pod endpointem, który hostujesz, a `openai`, `anthropic`, `google`, `huggingface` i inne przyjmują `base_url`, więc endpoint w UE albo gateway to pole, a nie rozwidlenie. Profil `openai` lub `azure` na Responses API wysyła `store: false`, więc provider nie trzyma zapisanej, możliwej do pobrania odpowiedzi, chyba że profil ustawi `openai_store`; retencja OpenAI na potrzeby monitorowania nadużyć nadal obowiązuje, chyba że konto ma zero data retention | Providera. Weryfikuj per profil |
| Model generatora przypadków | Instrukcje testowanego agenta, fragmenty jego skilli i opisy narzędzi; fragmenty dokumentów z jego bazy wiedzy; pytania, które zadali mu ludzie, z komentarzem przy odpowiedzi ocenionej łapką w dół. Poświadczenia są redagowane z fragmentów i pytań przed wysłaniem | Model generowania skonfigurowany na datasecie, wyłącznie po uruchomieniu przez osobę z `datasets:edit`. Źródła rozmów wymagają dodatkowo `runs:view`. | Providera. Weryfikuj per profil |
| Model ekstraktora kluczy | Cała zapisana odpowiedź referencyjna przypadku, która mogła zostać skopiowana z rozmowy osoby | Model generowania skonfigurowany w datasecie, tylko gdy o klucze przypadku poprosi osoba z `datasets:edit`, która może czytać jego tekst | Providera. Weryfikuj per profil |
| Model agenta pokrycia źródeł | Etykiety kluczy datasetu - nigdy ich wartości - oraz, z każdego źródła agenta, które zlecający widzi, fragmenty baz wiedzy znalezione dla każdej etykiety, fragmenty plików kontekstu i skilli, w których pada etykieta, oraz nazwy i opisy narzędzi MCP | Model generowania skonfigurowany w datasecie, tylko gdy o raport pokrycia poprosi osoba, która może edytować i uruchamiać agenta | Providera. Weryfikuj per profil |
| Model embeddingowy | Każdy chunk każdego dokumentu w kolekcji, każde zapytanie wyszukujące i ponownie zapytania, które nic nie znalazły, gdy [luki w wiedzy](knowledge-gaps.md#topics) je grupują | Per kolekcja i tylko tam: `embedding_provider` (`openrouter`, `openai`, `ollama` albo `openai_compatible`, z katalogu), a dla dwóch pierwszych klucz z vaultu `embedding_secret_id`, który płaci. Nie ma klucza embeddingowego na poziomie wdrożenia; kolekcja z kluczem, ale bez wskazanego, odmawia indeksowania i wyszukiwania. `ollama` jest bezkluczowa i sięgana pod połączeniem usługi, które kolekcja wskazuje (`embedding_endpoint_id`), na hoście, który prowadzisz; `openai_compatible` też jest sięgana przez połączenie, endpoint, który rejestrujesz, z opcjonalnym kluczem z vaultu tego połączenia | Providera albo Twój własny host. [Wybór na stałe](choosing-models.md#embeddings-are-a-separate-permanent-choice) |
| LlamaCloud | Cały dokument | Kolekcja, której `pdf_parser` to `llamaparse`; musi wskazać klucz z vaultu (`llamaparse_secret_id`), nie ma klucza wdrożenia. Plik `.docx` też tam trafia, bo wybrany parser czyta każdy format, który obsługuje. Domyślny `pymupdf` parsuje w workerze | LlamaCloud, jeśli użyty |
| Docling Serve | Cały dokument | Kolekcja, której `pdf_parser` to `docling`; musi wskazać połączenie usługi rodzaju *Parser dokumentów*. Jego klucz, jeśli go ma, to sekret w vault wysyłany jako `X-Api-Key` | Host zarejestrowany przez organizację — zwykle jej własny; platforma nie ogranicza połączeń do adresów prywatnych, więc sprawdź każde |
| Serwer OCR | Wyrenderowane strony dokumentu | Kolekcja, której `pdf_parser` to `liteparse` **i** której `ocr_endpoint_id` wskazuje połączenie usługi; bez tego OCR działa w workerze | Host zarejestrowany przez organizację — zwykle jej własny; platforma nie ogranicza połączeń do adresów prywatnych, więc sprawdź każde |
| Model opisujący obrazy | Obrazy wewnątrz dokumentów | `image_description_model` kolekcji | Providera tego modelu |
| Web research | Zapytanie agenta, a w przypadku Keenable także opcjonalny cel wyszukiwania | `web_research.method` w specu: `duckduckgo` (bez klucza), `tavily`, `brave`, `exa` albo `keenable` (każde z sekretem `search`), albo `native`, gdzie szuka provider modelu czatowego | Dostawcy wyszukiwania albo providera modelu |
| GitHub, dla skilli, które [podążają za publicznym repozytorium](skills.md#following-github) | Nazwy repozytorium, gałęzi i plików, w żądaniach z adresu serwera; nic o organizacji ani jej ludziach | Osoba z `skills:create`, która importuje skill z GitHuba, a potem raz dziennie aż do odłączenia | `api.github.com` i `raw.githubusercontent.com`, GitHuba |
| Pobieranie stron i przeglądarka | URL; dla przeglądarki to, co wpisuje na otwieranych stronach | Capability w specu; przeglądarka potrzebuje też endpointu CDP na `BROWSER_CDP_ALLOWED_HOSTS`, domyślnie pustej | Pobieranej strony; hosta przeglądarki i stron, które otwiera |
| Proxy przeglądarki agenta albo przeglądarka hostowana | Wszystko, co przeglądarka ładuje i wysyła, tak jak inaczej robiłaby to przeglądarka we wdrożeniu - strony, treść formularzy, ciasteczka, logowania - oraz własny zapis proxy albo usługi | `browser_use.connection` w spec (#2130); domyślnie `built_in` | Proxy albo usługa przeglądarki hostowanej (Browserbase, Steel lub inna), na umowie organizacji z nią |
| Kroki przeglądarki | Każdy krok przeglądania idzie do modelu tego agenta: adres strony, jej tytuł, etykiety widocznych elementów i do 4000 znaków jej widocznego tekstu, plus zrzut ekranu przy włączonym `vision` — co może być zawartością systemu wewnętrznego. To, co zawiera pole, nie jest powtarzane: tabela elementów podaje tylko, że pole jest wypełnione | Capability `browser_use` w specu | Dostawcy modelu agenta, tak jak przy rozmowie |
| Obsługa komputera | Każdy zrzut ekranu pulpitu idzie do modelu tego agenta i może pokazywać wszystko, co jest na nim otwarte; żaden nie jest przechowywany z runem. Akcje, łącznie z tekstem wpisywanym przez model, idą do pulpitu | Capability `computer_use` w specu, z połączeniem sandboksa dla pulpitu w sandboksie; pulpit daemona wymaga swojego hosta na `COMPUTER_DAEMON_ALLOWED_HOSTS`, domyślnie pustej, oraz tokena organizacji do niego w vaulcie | Dostawcy modelu agenta; połączenie sandboksa agenta albo host `computerd`, który uruchamia operator |
| Lokalne agenty programistyczne | Zadanie i kod odczytywany przez Claude Code lub Codex na komputerze użytkownika | `coding_agent.runs_on: this_computer`, pełny dostęp do folderu i natywne potwierdzenie uruchomienia. Lokalny agent wybiera własny model, endpoint i logowanie; wdrożenie ich nie ustawia | Bezpośrednio z tego komputera do dostawcy lub bramki skonfigurowanej w lokalnym agencie. Raport ochrony danych odróżnia tę ścieżkę od wykonania w sandboxie |
| Sandbox, ruch wychodzący | **Cokolwiek z workspace'u, do dowolnego hosta** — runtime `workbench` ma sieć, powłokę i `curl` | Capability `sandbox` i runtime z `needs_network`; zatwierdzanie komend bramkuje to, co się uruchamia, a nie to, dokąd się łączy | Dokądkolwiek poszła komenda. Kontrola ruchu wychodzącego to firewall hosta sandboksa, a nie ustawienie tutaj |
| Serwer MCP | Argumenty i wyniki narzędzi, agenta albo kroku [`mcp.call`](reference/workflow-nodes.md#mcp-call) workflow | `mcp_connections.url`, per organizacja albo per osoba | Operatora serwera |
| Google Workspace i Microsoft 365, przez serwer, który prowadzisz | To, o co prosi krok `mcp.call` agenta lub workflow: frazy wyszukiwania, identyfikatory wiadomości i wątków, treść odpowiedzi, szczegóły wydarzeń. Twój własny serwer przekazuje to dalej do API Google lub Microsoft i trzyma też tokeny zalogowanego konta | Połączenie organizacji lub osoby utworzone z wpisu katalogu `google-workspace` albo `ms-365` | Twój serwer, a potem Google lub Microsoft |
| Microsoft Work IQ | To, o co prosi wywołanie narzędzia, i odpowiedź, w hostowanej usłudze Microsoftu; rozliczane w Copilot Credits | Połączenie utworzone z wpisu katalogu `work-iq` | Microsoftu |
| Host we własnej sieci | Wszystko, co krok HTTP workflow, konektor, wywołanie A2A albo połączenie MCP tam wysyła | `OUTBOUND_PRIVATE_ALLOWLIST`, domyślnie pusta; `MCP_ALLOWED_HOSTS` tylko dla MCP | Host, który wpiszesz. Każde konto każdej organizacji może sięgnąć do każdego jego portu |
| Model agenta piszącego szkice luk | Najnowsze pytania luki w wiedzy (do 20): o co pytała każda osoba, co zwróciło wyszukiwanie, jaką dostała odpowiedź i komentarze czytelników, po usunięciu adresów e-mail, numerów telefonów, kart i rachunków oraz numerów przypominających numery zamówień - imion i nazwisk się nie usuwa; a także pliki kontekstowe agentów tematu, które może czytać osoba pisząca szkic | Ktoś, kto prosi o szkic brakującej treści tematu; piszący szkice to agent systemowy z własnym profilem modelu, odrzucany, gdy organizacja wyłączyła asystenta AI. Zobacz [Luki w wiedzy](knowledge-gaps.md#drafting-the-missing-content) | Dostawcy tego modelu |
| Model klasyfikatora luk w wiedzy | Ostatnie odpowiedzi bazy wiedzy (do 100 na sprawdzenie) albo złe odpowiedzi sesji ulepszania: o co pytała każda osoba, jaką dostała odpowiedź i komentarze do ocen negatywnych, a także te instrukcje i pliki kontekstowe agenta, który odpowiedział, które może czytać osoba sprawdzająca | Ktoś, kto prosi o sprawdzenie odpowiedzi bazy wiedzy; klasyfikator to agent systemowy z własnym profilem modelu, odrzucany, gdy organizacja wyłączyła asystenta AI. Zobacz [Luki w wiedzy](knowledge-gaps.md#answers-and-comments) | Dostawcy tego modelu |
| Usługi wirtualnego terminala | Polecenia, które agent uruchamia na każdym zamontowanym folderze, i to, co tam zapisuje; to, co czyta, wraca do modelu agenta | Foldery capability `mirage` w specu: usługa, jej opcje i sekret z vaulta albo [podłączone konto](secrets.md#connected-accounts). Wpisany host musi być w `MIRAGE_ALLOWED_HOSTS` | Każdej zamontowanej usługi - Google, GitHub, Notion, Twojej własnej bazy albo serwera |
| Logfire | Spany każdego żądania i runu | `LOGFIRE_TOKEN` na poziomie wdrożenia; token `observability` w specu albo `logfire_token_secret_id` na środowisku przekierowuje te runy do innego projektu. `LOGFIRE_BASE_URL` wybiera wdrożenie w USA albo w UE. Nieustawione wszędzie — nic nie jest wysyłane | Pydantic, USA albo UE |
| Mowa na tekst, generowanie obrazów | Notatka głosowa z kanału, nagranie podyktowane w `/chat` albo nagranie anonimowego odwiedzającego na hostowanej stronie lub w widgecie; prompt | Provider, do którego rozwiązuje się nagranie - własna para bota, nadpisanie agenta albo domyślny provider organizacji, który bot dziedziczy, chyba że ma to wyłączone - wysyłane z kluczem z vaultu wskazanym obok tej pary - kluczem API dla `groq`, `mistral` albo `openai`, widocznym dla organizacji na poziomie organizacji i bota; przy dyktowaniu w `/chat` także silnik organizacji ustawiony na `server`, a dla strony albo widgetu jego własne `dictation: server`. Profil dla `google` albo `openai` przy obrazach. Dźwięk dyktowania nie jest tu przechowywany. Przy `browser` na stronie albo w widgecie przeglądarka odwiedzającego wysyła dźwięk do swojego dostawcy i nic z niego nie przechodzi przez ten deployment | Providera albo, przy obrazach, twój własny host; przy `browser` dostawcy przeglądarki |
| Provider głosu realtime | W trakcie [rozmowy głosowej](voice.md): dźwięk rozmówcy, instrukcje agenta i definicje narzędzi, wyniki narzędzi oraz wcześniejsze tury rozmowy jako tekst, gdy rozmowa się zaczyna albo łączy ponownie | Sekcja Głos agenta: `provider`, `model` (albo wdrożenie Azure) i klucz z vaultu `secret_id`, opublikowana; bez sekcji Głos agent nie odbiera rozmów. Przez WebRTC (OpenAI) dźwięk płynie bezpośrednio między przeglądarką a providerem; przez relay (Azure, Gemini, xAI) przechodzi przez to wdrożenie, nie będąc przechowywanym. Dźwięk nie jest tu zatrzymywany, a sesja zachowuje tylko transkrypcje | Providera |
| Zamiana tekstu na mowę | Tekst do wypowiedzenia i ewentualna wskazówka, jak go wypowiedzieć | `provider` capability `text_to_speech`: `openai`, `elevenlabs` albo `google`, z kluczem bindingu | Providera |
| Generowanie wideo | Prompt i ewentualny obraz początkowy | `provider` capability `video_generation`: `google`, `byteplus`, `xai`, `alibaba` albo `giky`, z kluczem bindingu. `google` zapisuje interakcję (`store: true`), bo Gemini dostarcza klip pod adresem tylko z zapisanej; pozostałych czterech nikt o to nie prosi. `giky` wysyła obraz początkowy do tymczasowego magazynu Giky, który domyślnie trzyma go 24 godziny, bo zadanie przyjmuje obraz tylko pod adresem | Providera |
| Slack, Teams, Telegram, Mattermost, Discord, WhatsApp (`graph.facebook.com`; multimedia są pobierane z `lookaside.fbsbx.com`), Feishu / Lark (`open.feishu.cn` albo `open.larksuite.com`, zależnie od wersji bota) | Odpowiedzi agenta i pliki; adres e-mail nowego członka, żeby znaleźć go na [powitanie](channels.md#a-welcome-for-a-new-member) w Slacku, Mattermost albo Teams | Wiersz `channel_bots` z tokenem w vaulcie | Dostawca komunikatora i tak ma już ten czat |
| Logowanie Google | Nic wychodzącego; Google zwraca e-mail, imię, zdjęcie i id konta | `GOOGLE_CLIENT_ID` | Google |
| Twój relay SMTP | Poczta wymieniona wyżej oraz tekst kroku [`email.send`](reference/workflow-nodes.md#email-send) workflow, na adresy wybrane przez jego autora | `SMTP_HOST`, `SMTP_TLS` | Twoja, potem każdego odbiorcy |

Konektory synchronizacji działają w drugą stronę: źródło Google Drive albo S3
zaciąga dokumenty **do środka**, uwierzytelnione sekretem `connector`, a od tej
chwili dokumenty są kopią wdrożenia i podlegają regułom powyżej. To, kto może
przeczytać, co zaciągnęło źródło, jest
[decyzją, którą podejmuje wiersz źródła](file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

## Dane tabel pokazywane na stronie { #table-data-on-a-page }

Opublikowana [strona](artifacts.md#live-data) może pokazywać rekordy z tabeli,
a te rekordy mogą być danymi osobowymi. To **przepływ wewnątrz wdrożenia, od
właściciela strony do każdego, kto może ją otworzyć** — nie cel poza nim — ale
omija on własną kontrolę dostępu tabeli, więc jest tu wymieniony.

- **Co przepływa.** Tylko kolumny, które nazywa zapytanie strony, i wiersze, które
  wybierają jego filtry, do 1000 na binding. Filtr może używać kolumny, której strona
  nie pokazuje, a właściciel dowiaduje się, której. Formuły, lookupy, rollupy
  i etykiety linków niosą też dane z powiązanych tabel, a zgoda wymienia te tabele.
- **Z czyjego upoważnienia.** Właściciela strony. Każdy oglądający dostaje te same
  rekordy, niezależnie od własnego dostępu do tabeli. Dane opuszczają tabelę dopiero
  wtedy, gdy właściciel to potwierdzi, po przeczytaniu zapytań słowami i tego, kto
  może otworzyć stronę teraz i później (role, które otwierają każdą stronę,
  widoczność, osoby i grupy). Dane są czytane od nowa przy każdym załadowaniu,
  nigdy nie są przechowywane w stronie. Odczyty dla członków nie są cache'owane;
  odczyty dla strony publicznej są, jak opisano niżej.
- **Co się o tym przechowuje.** Dla każdej wersji strony: kto ją opublikował, odcisk jej
  zapytań, czy właściciel wyraził zgodę, kiedy i pod jakim członkostwem. Prośby
  o udostępnienie zachowują proszącego, rodzaj, opcjonalną notatkę, decyzję i to, kto
  ją podjął. Ślad audytu zapisuje zgodę, jej wycofanie, auto-zgodę, granty `edit_data`,
  zmiany właściciela i prośby, razem z tekstem, który człowiek potwierdził.
- **Czego nigdy się nie loguje.** Wartości rekordów, wartości filtrów i adres treści
  strony serwowanej z danymi. Wpisy audytu i powiadomienia nazywają stronę i osoby,
  nigdy wiersz.
- **Co tam nie dociera.** Zgoda usuniętego członka wygasa wraz z jego członkostwem,
  a strona, której właściciel odszedł, nie serwuje danych, dopóki inny właściciel
  ich nie potwierdzi.

### Dla osób bez konta { #table-data-on-a-public-page }

To jedyny przepływ tutaj, który **wychodzi poza krąg osób mających konto**. [Publiczny
link strony i jej embedy](artifacts.md#live-data-on-a-public-link) mogą wpisać te same
rekordy do strony dla każdego, kto otworzy adres, i dla każdej witryny, która ją
osadza, bez logowania. Otwierają go dwie decyzje, a wdrożenie, które tego przepływu
nie chce, zostawia pierwszą wyłączoną.

- **Domyślnie wyłączone, w całej organizacji.** `public_live_data` to wyłącznik, który
  zmienia tylko Owner albo Admin, jako on sam. Gdy jest wyłączony, żadna strona nie
  pokazuje danych w linku ani w embedzie, cokolwiek potwierdził jej właściciel.
- **Potem per strona.** Właściciel strony, albo w jego imieniu Owner lub Admin,
  potwierdza to po ekranie, który nazywa tabele i kolumny i mówi, kto może je czytać —
  każdy z linkiem, jego hasło i wygaśnięcie, każda witryna osadzająca. Zgoda jest
  związana z zapytaniami strony i z tym kręgiem odbiorców. Dodanie witryny, usunięcie
  hasła, wyłączenie linku, archiwizacja strony, nowy właściciel i wycofana zgoda
  członka ją czyszczą.
- **Co jest przechowywane.** Na stronie: odcisk zapytań, którym ją udzielono, kto ją
  potwierdził, członkostwo właściciela i kiedy. Wiersz organizacji trzyma wyłącznik.
  Ślad audytu zapisuje `organization.public_live_data_changed`,
  `artifact.public_data_consented`, `artifact.public_data_withdrawn` i
  `artifact.public_data_voided` z nazwami tabel i kolumn, witrynami osadzającymi,
  informacją, czy hasło jest ustawione, i powodem — nigdy wiersz, wartość ani odwiedzający.
- **Cache.** Rekordy bindingu są trzymane przez 30 sekund w pamięci procesu API, żeby
  ruchliwa strona nie czytała swojej tabeli przy każdym odwiedzającym. **Nigdy nie są
  zapisywane** w Redisie, w bazie danych ani w pliku, pamięć jest ograniczona w bajtach
  (`ARTIFACT_PUBLIC_DATA_CACHE_BYTES`) i znika, gdy proces się zatrzymuje. Każda bramka
  dostępu działa, zanim cache zostanie odczytany, więc wyłączenie wyłącznika albo
  wymiana klucza linku kończy przepływ przy następnym ładowaniu; to, co odwiedzający
  już załadował, zostaje w jego przeglądarce.
- **Czego nigdy się nie loguje.** Wartości rekordów, wartości filtrów, klucz linku i
  adres treści strony załadowanej z danymi są trzymane poza logami, śladami i wpisami
  audytu. Żaden odwiedzający nie jest zapisywany: link liczy otwarcia, nie osoby. Tylko
  klucz limitu żądań trzyma IP odwiedzającego, w Redisie, przez minuty.
- **Nikt nie dowiaduje się, dlaczego.** Odwiedzający, którego ładowanie nie przechodzi
  bramki, widzi stronę bez jej danych i bez powodu, więc strona nie mówi, co trzyma
  tabela ani dlaczego jest ukryta.
- **Co widzi witryna osadzająca stronę.** Witryna osadzająca ramkuje stronę; strona
  działa w nieprzezroczystym originie bez sieci, więc witryna nie może odczytać rekordów
  z ramki, ale czyta je każdy, kto otwiera witrynę.

Rekordy pokazane każdemu z linkiem może skopiować każdy, kto je widzi. Wiąż publiczną
stronę tylko z kolumnami, które mają być publiczne.

Wdrożenie, które musi zachować wiersze tabeli przed niektórymi swoimi członkami,
nie powinno wiązać z nią strony, którą ci członkowie mogą otworzyć; potwierdzenie
wymienia, kim są.

## Kontrole i gdzie każda jest dowiedziona { #controls-and-where-each-is-proved }

Każdy wiersz nazywa mechanizm w kodzie oraz test albo stronę, która go przypina,
albo zgłoszenie, które to zrobi. Wiersz, którego ostatnia kolumna to zgłoszenie,
jest luką — i tak jest nazwany.

| Kontrola | Mechanizm | Dowiedziona przez |
| --- | --- | --- |
| Izolacja tenantów | `organization_id` w każdej tabeli należącej do organizacji, rozwiązywany z `X-Organization-Id` do członkostwa przy każdym żądaniu; wiersze podrzędne osiągalne tylko przez sprawdzenie rodzica | `tests/integration/test_conversation_tenant_isolation.py` i jego rodzeństwo; [Uprawnienia](permissions.md) |
| Dostęp do wiersza | Trzy warstwy: administrator wdrożenia, rola w organizacji, grant per zasób przez `resolve_access`. Kontrolka, której wywołujący nie może użyć, nie jest renderowana | Testy odmów w `tests/api/`; [Uprawnienia](permissions.md#how-the-layers-combine) |
| Czytanie cudzego czatu | Właściciel, jawne udostępnienie albo administrator aplikacji wdrożenia — nigdy rola w organizacji. Czat projektu czyta się wyłącznie przez projekt: każdy, kto może widzieć projekt, łącznie z osobą, która czat zaczęła, i nikt, kto przestał móc. Czat, w którym są wiadomości z pokoju, na przykład zadanie utworzone z jednej z nich, czytają tylko te uprawnione osoby, które są w tym pokoju, i nie ma on publicznego linku. Konwersacje mają własne sprawdzenie, `ConversationService._may_read`, a nie formułę grantów | `admin_conversations.py` wymaga `is_app_admin`; `tests/integration/test_conversation_tenant_isolation.py` |
| Poświadczenia w spoczynku | Szyfrowanie kopertowe per organizacja, wersjonowane klucze główne, rotacja z suchym przebiegiem | [Sekrety](secrets.md#what-never-happens), cztery gwarancje przypięte testami |
| Treść w spoczynku | **Nieszyfrowana przez aplikację.** Dane Postgresa, `media_data` i katalog główny workspace'ów sandboksa polegają na szyfrowaniu dysku albo wolumenu, które zapewniasz. Wyjątkiem są pliki z uploadu i czatu przy `FILE_STORAGE_BACKEND=s3` i `FILE_STORAGE_S3_ENCRYPTION` ustawionym na `sse-s3` (domyślnie) albo `sse-kms` pod kluczem, który trzymasz: każdy zapis prosi wtedy magazyn o ich zaszyfrowanie. Trzeci tryb, `none`, nie wysyła nagłówka szyfrowania i istnieje dla magazynu zgodnego z S3 bez KMS | Kontrola operatora. [Konfiguracja](configuration.md#uploaded-files-at-rest); `agenticos cmd doctor` wypisuje, na którym backendzie stoi działające wdrożenie |
| W tranzycie, przychodzące | HTTPS na Twoim proxy; `Strict-Transport-Security`, gdy `ENVIRONMENT=production`; ciasteczka sesji `httpOnly`, a `secure` ze schematu żądania przy logowaniu i odświeżeniu. Trasa zmiany hasła ustawia `secure` tylko w buildzie produkcyjnym | [Wdrożenie](deploy.md#choose-a-reverse-proxy); `frontend/src/app/api/auth/login/route.ts` |
| W tranzycie, do magazynów | `POSTGRES_SSLMODE` i `REDIS_SSL`; `agenticos cmd doctor` raportuje, czy połączenie, które nawiązał, było szyfrowane | [Połączenia szyfrowane](configuration.md#encrypted-connections-tls); `tests/integration/test_store_tls.py` |
| W tranzycie, do providerów | HTTPS do każdego skatalogowanego endpointu. Własny `base_url` jest odrzucany bez hosta albo z poświadczeniami w środku, ale **`http://` jest przyjmowany**, dla Ollamy albo gatewaya w sieci samego wdrożenia; profil na zwykłym HTTP wskazujący poza tę sieć wysyła prompty i klucz jawnie. Punkt 4 listy kontrolnej wypisuje każdy taki profil | `refused_field("base_url", ...)` w serwisie profili modeli; schemat to kontrola operatora |
| Sekrety w odpowiedziach, logach, audycie, eksportach | Żaden endpoint nie zwraca jawnego tekstu; `SecretStr` wszędzie; spece odwołują się do sekretów po id | [Sekrety](secrets.md#what-never-happens) |
| Dane osobowe w logach | `app/core/logging.py` redaguje adresy e-mail, JWT, klucze API, tokeny bearer, tokeny interakcji Discorda, całe ciągi zapytań podpisanych adresów załączników Discorda i multimediów WhatsAppa, identyfikator multimediów w ścieżce zapytania Graph WhatsAppa, pary `password=` oraz sekretny segment adresu — klucz linku albo token treści artefaktu, token udostępnionej rozmowy, formularza workflow, testu webhooka, linku kanału albo zaproszenia, albo token wznowienia przebiegu workflow — a także wartość parametru zapytania będącego poświadczeniem — `visitor` i `token` socketu widgetu agenta, `code`, `state` i `invitation_handle` logowania oraz `token` linku wysłanego e-mailem — z każdego rekordu logu, tak w API, jak i w workerze, łącznie z logiem dostępu uvicorna i jego liniami WebSocketu. Nieudane zapytanie do bazy trafia do logu ze swoim SQL, ale bez wartości: każdy silnik bazy ukrywa parametry zapytania, a filtr redaguje linię `DETAIL:` dodawaną przez Postgresa i wartość cytowaną w błędzie o złej wartości. Znika cała linia `DETAIL:`, więc ukryte są też niebędące danymi osobowymi szczegóły diagnostyczne, na przykład identyfikatory procesów przy zakleszczeniu. Te same segmenty i wartości są redagowane w spanach Logfire i w argumentach endpointu, które te spany niosą, zanim span zostanie skopiowany albo wypisany. Dołączone konfiguracje Traefika i Nginx pomijają ścieżkę, query string i `Referer` w logu dostępu proxy. Wywołanie Discorda uwierzytelnione tokenem interakcji, który jest w jego URL, nie jest śledzone | `tests/test_logging.py`, `tests/test_logfire_redaction.py`; worker instaluje to w `app/worker/__main__.py`, a każdy proces potomny ingestii w `app/worker/child.py` (#440); [Wdrożenie na serwer](deploy.md#choose-a-reverse-proxy) |
| Dane osobowe docierające do modelu | Capability `guardrails` redaguje numery IBAN, numery kart, amerykańskie numery ubezpieczenia społecznego, numery telefonów i adresy e-mail z promptów, odpowiedzi, wyników i argumentów narzędzi, jeśli jest skonfigurowana | [Capabilities](reference/capabilities.md); jej testy pod `tests/` |
| Dane osobowe w kolumnie błędu | `rag_documents.error_message` i pokrewne zapisują etap i klasę, nigdy tekst klienta | `app/services/rag/failures.py` (#423) |
| Rozliczalność | Wpisy audytu dzielą transakcję działającą i zawodzą zamknięte; podszycie nazywa obie osoby; eksporty masowe są zapisywane | [Nadzór](governance.md#audit) |
| Eksport audytu | `GET /audit/export`, CSV albo JSONL w oknie czasu, bramkowany na `audit:read` i zapisywany w samym śladzie | [Governance](governance.md#audit) (#1422) |
| Dowód nienaruszalności śladu | Każdy wpis wchodzi w łańcuch haszy danej organizacji, a każdy łańcuch ma checkpoint na swoim najwyższym stanie, więc przepisany wpis, urwany koniec i skasowany łańcuch są wykrywalne. `agenticos cmd audit-verify` przechodzi je i kończy się kodem niezerowym przy naruszeniu | [Nadzór](governance.md#audit) (#1622, #1648). Wykrywanie, nie zapobieganie: kto ma poświadczenia samej bazy, ten przekuje łańcuch od nowa albo zdejmie trigger pilnujący checkpointu |
| Trace'y | `observability.content` per agent: `full` zapisuje wszystko, `none` tylko czas, tokeny, koszt i nazwy narzędzi, a tryb ten dziedziczy specjalista tego agenta | [Środowiska](environments.md) (#1413); stan pośredni `redacted` został odrzucony, [#1616](https://github.com/vstorm-co/agenticos/issues/1616) |
| Retencja według harmonogramu | Na organizację i na klasę — rozmowy z ich plikami i mediami odciążonymi z historii, runy i manifesty, workspace'y, pamięć agentów, wgrane dokumenty i audyt — w ramach domyślnej wartości, sufitu i podłogi audytu na poziomie wdrożenia. Codzienny sweep usuwa twardo i zapisuje liczniki, nigdy treść. Receipts, wysłane wiersze outbox i history Virtual Tables są zamiatane w tym samym przebiegu, według okresów całego wdrożenia, a nie per organizacja. Backupy i cokolwiek już wysłane do zewnętrznego kolektora są poza tym. `notifications` nie jest jedną z tych klas: zamiast tego jest zamiatane według własnego, stałego harmonogramu — wiersz _przeczytany_ po 90 dniach, a każdy wiersz po roku bez względu na to. Same `announcements` są wyłączone, więc to, co zostało wysłane, pozostaje możliwe do sprawdzenia w śladzie audytu, nawet gdy jego dostawy się przedawnią Wygenerowane media też mają osobny okres `GENERATED_MEDIA_RETENTION_DAYS`. | [Retencja](governance.md#retention); `test_retention.py`, `tests/integration/test_retention_sweep.py`; zamiatanie powiadomień to `tests/integration/test_notification_retention.py` (#1598, Decision 8); `test_generated_media.py`, `tests/integration/test_generated_media.py` |
| Usunięcie jednej osoby | Usunięcie konta uzgadnia to, co by je zablokowało, odpina bajty załączników po commicie i czyści to, do czego nie sięga żadna kaskada — notatki, które agenci o niej zapisali, jej tożsamości platformowe, jej workspace'y. Usunięcie pamięci to również osobne wywołanie | [Co obejmuje usunięcie](#what-deletion-reaches) — co jest zatrzymywane celowo; `test_personal_data.py` |
| Dostęp do własnych danych | Osoba czyta w Ustawienia → Pamięć wszystko, co każdy agent tutaj o niej zapisał, i może notatkę wyłączyć, przywrócić albo usunąć. Czytanie _cudzego_ magazynu należy wyłącznie do administratora wdrożenia — nie do roli w organizacji — i jest audytowane z aktorem, tenantem, podmiotem i powodem, nigdy z treścią | [Jak to czytać i jak wymazać](reference/capabilities.md#reading-it-and-erasing-it); `test_memory_self_service.py`. Wszystko inne, co jest o niej trzymane, wraca z `GET /me/data/export`, ograniczone rozmiarem i audytowane (#1421) |
| Tożsamość korporacyjna | Logowanie Google, hasła, generyczne OIDC przeciwko dostawcy, którego już prowadzisz — konfigurowane samym discovery z `OIDC_ISSUER` — oraz własny katalog przez LDAP albo Kerberos. Adres z katalogu, nazwa wyświetlana i stabilny identyfikator są trzymane na koncie; grupy z katalogu są czytane przy każdym logowaniu i nie są przechowywane — przechowywane są tylko członkostwa, które tworzą z nich mapowania organizacji. Bez SAML i SCIM | [Logowanie katalogowe i grupy](directory.md); `OIDC_ISSUER`, `LDAP_URL` |
| Macierz kontroli, którą czyta przegląd bezpieczeństwa | [Bezpieczeństwo](security.md#controls-matrix) mapuje każdą kontrolę na jej mechanizm i test, który go trzyma, w ramach HIPAA §164.312 i SOC 2 CC6–CC8; ta strona i [Wdrażanie](rollout.md#what-your-security-review-will-ask) to reszta | [Bezpieczeństwo](security.md) (#1412) |
| Powierzchnie publiczne | Klucz odwiedzającego hostowanej strony jest losowy, nigdy wyprowadzony z osoby; wpuszczanie i wgrywanie są rate-limitowane per adres, a adres leży w kluczu Redisa na czas okna i nigdzie indziej | [Kanały](channels.md#a-hosted-page) |
| Noty prawne | Własne adresy Regulaminu i Polityki prywatności wdrożenia zastępują strony wbudowane | [Wdrożenie](deployment.md#identity) |

### Trace'y { #traces }

Spany agenta zawierają jego nazwę. W pełnych śladach `user.id` wskazuje UUID osoby, która zainicjowała wykonanie, również w wywołaniach delegowanych. Atrybut jest pomijany dla anonimowych użytkowników, wykonań w imieniu agenta i przy `content: none`. AgenticOS ignoruje przychodzący kontekst śledzenia i pomija baggage w wychodzących nagłówkach HTTP.

`instrument_pydantic_ai()` działa z domyślnym ustawieniem biblioteki, więc span
trzyma wiadomość użytkownika, odpowiedź modelu oraz każdy argument i wynik
narzędzia. Z nieustawionym `LOGFIRE_TOKEN`, bez tokenu `observability` w żadnym
specu i bez `logfire_token_secret_id` na żadnym środowisku nic nie jest
wysyłane, a id trace'u i tak jest zapisywane lokalnie. Wdrożenie, które
potrzebuje trace'ów bez treści, ustawia agentowi `observability.content` na
`none`: zapisywane są czas, tokeny, koszt i nazwy narzędzi, a żaden tekst
wiadomości nie wychodzi — i tryb ten dziedziczy specjalista tego agenta, czy to
napisany inline przez autora, czy wymyślony przez model w trakcie runu.

Trzeciego trybu pomiędzy nie ma. Eksport wyczyszczony filtrem PII to gwarancja,
której nikt nie zaudytuje — jeden identyfikator, który filtr przepuści, już
wyszedł, a operator sądzi, że nie — więc wybór jest świadomie między całą treścią
a żadną ([#1616](https://github.com/vstorm-co/agenticos/issues/1616)).

### Co obejmuje usunięcie { #what-deletion-reaches }

Usuwanie to to, co produkt robi dziś, gdy ktoś o to poprosi; retencja według
harmonogramu to [#1420](https://github.com/vstorm-co/agenticos/issues/1420).

| Akcja | Usuwa | Zostawia |
| --- | --- | --- |
| `DELETE /conversations/{id}` (właściciel) | Konwersację, jej wiadomości, wywołania narzędzi, oceny, udostępnienia, wiersze `chat_files` i wykonane w niej wyszukiwania w wiedzy, kaskadą - w tym transkrypcję rozmowy głosowej, bo jej tury są wiadomościami; bajty załączników pod `MEDIA_DIR`, zebrane przed usunięciem i odpięte po commicie; obiekty mediów odciążone z tego wątku, po prefiksie; workspace kontenerowy przez `purge_for_conversation`; wygenerowane z niej propozycje przypadków do datasetu, które wciąż czekają na decyzję Wygenerowane w tych rozmowach obrazy, mowa i filmy są usuwane wraz z rekordami; zadanie dodane w tej samej transakcji usuwa ich pliki. | Wiersze runów i manifesty, które nazywały tę konwersację, zachowują swoją kopię promptu; wiersz `voice_calls` zachowuje swoje czasy i koszt, z wyczyszczonym powiązaniem z konwersacją. Przypadki w datasetach skopiowane z tej konwersacji zachowują tekst, a każde powiązanie z konwersacją, jej runem i wiadomościami jest czyszczone - tekst może nadal zawierać dane osobowe, które ktoś wpisał, i znika, gdy ta osoba zostanie wymazana. Wyniki eval runów już uzyskane z tych przypadków zachowują zapisane odpowiedzi i wywołania. Rozgałęzienia utworzone z niej zachowują skopiowane wiadomości i wywołania narzędzi, z wyczyszczonym powiązaniem, a wygenerowane obrazy przestają się w nich wczytywać; okres retencji rozgałęzienia liczy się od jego utworzenia |
| `DELETE /projects/{id}` (`projects:edit`) | Kontener projektu i każdy plik w nim; czaty, których autor usunął konto i do których prowadził już tylko projekt, wraz z tym, co usuwa usunięcie konwersacji; wygenerowane z tych czatów propozycje przypadków do datasetu, które wciąż czekają na decyzję | Pozostałe czaty, zachowane jako zwykłe czaty poza projektem. Przypadki datasetu skopiowane z usuniętego czatu zachowują treść, ale bez żadnego powiązania z czatem, jego runem i wiadomościami |
| `DELETE /memory/person/{user_id}` (osoba albo `members:manage`) | Każdy wiersz `agent_memory_files` kluczowany na osobę we wszystkich agentach organizacji, każdy zapisany claim w zakresie osoby i kopie z nich udostępnione dalej; tekst rozmów, fakty, notatki i prośby w manifestach runów utrzymania pamięci i dziennych briefingów wykonanych dla osoby. Run, który zaczął się przed wymazaniem albo w trakcie jego zatwierdzania, także czekający na zatwierdzenie, nic już do pamięci osoby nie zapisze, a późniejszy dzienny briefing czyta tylko prośby złożone po nim. Ochrona kolejności transakcji działa także bez dostępu do danych kontrolnych PostgreSQL. Po restarcie lub odtworzeniu bazy rozpocznij nowy run przed zapisem pamięci; starsze snapshoty nie pozwalają na zapis. Runy sprzed rejestrowania snapshotów są blokowane po każdym wymazaniu dotyczącej ich pamięci. Usuwa też pierwsze wiadomości i propozycje, które dzienne briefingi przygotowały dla osoby w organizacji; ustalenia obserwacji (watch) zostają | Notatki kluczowane na czat grupowy, w którym osoba się odzywała |
| `DELETE /users/me` (własne konto po potwierdzeniu tożsamości)<br>`DELETE /users/{id}` (administrator) | Konto, jego sesje, jego osobistą organizację i osobiste kolekcje wraz z ich tabelami wektorowymi i plikami, jawnym teardownem; konwersacje poza projektami i pliki czatu kaskadą; ich bajty, odpięte po commicie; oraz to, do czego nie sięga żadna kaskada — notatki i claimy, które agenci zapisali o tej osobie (`owner_key` to string, nie klucz obcy), oraz tekst rozmów, fakty, notatki i prośby w manifestach runów utrzymania pamięci i dziennych briefingów wykonanych dla niej, jej tożsamości platformowe, workspace'y przypisane do użytkownika, wyszukiwania w wiedzy z każdego runu, który uruchomiła, także w czacie projektu, kopię odpowiedzi, którą wynik evala zachował z jednego z jej runów, propozycje przypadków do datasetu wygenerowane z wpisanych przez nią pytań, jej rozmów albo runów, które wciąż czekają na decyzję; tekst przypadków w datasetach, których pytanie zadała, w każdej wersji, odnajdywanych nawet po usunięciu rozmowy, razem z odpowiedziami i wywołaniami, które eval runy zapisały dla tych przypadków, wiadomościami w manifestach runów agenta i sędziego, które na nie odpowiadały, oraz argumentami wywołań wstrzymanych przez te runy; jej tury we wcześniejszej historii przypadków innych osób, razem z odpowiedziami agenta na nie; jej komentarze zachowane jako notatka przypadku; cytaty z niej u asystenta tworzenia; oraz szkice tematów luk w wiedzy, które zawierają jej wyszukiwania Wygenerowane w tych rozmowach obrazy, mowa i filmy są usuwane wraz z rekordami; zadanie dodane w tej samej transakcji usuwa ich pliki. | Wpisy audytowe nazywające id aktora, a przy niektórych akcjach e-mail — zatrzymywane celowo, bo wpis z usuniętym aktorem jest gorszy niż wpis nazywający usunięte konto. Nazwa użytkownika u dostawcy tożsamości, którą miało konto, w `oidc_usernames` bez konta, żeby nigdy nie połączyła cudzego konta Matrix. Wiadomości w konwersacjach należących do kogoś innego albo w pokojach oraz czaty projektów, które ta osoba zaczęła - zostają dla zespołu, bez autora; jej wiadomości są w nich pokazywane jako byłego członka. Przypadki w datasetach skopiowane z jej konwersacji lub runów - zostają z oznaczeniem **Zanonimizowany po usunięciu osoby** i z wyczyszczonym każdym powiązaniem z nią, tak by ich kurator mógł je przepisać albo usunąć; do tego czasu eval run je pomija. Przypadek zapisany, zanim przypadki zaczęły zapisywać, kto zadał pytanie, którego rozmowę usunięto jeszcze wcześniej, zachowuje swój tekst. Przypadek z runu innej osoby, który ona jedynie oceniła, zachowuje pytanie i odpowiedź Wygenerowane media bez rozmowy nie są powiązane z osobą i wygasają po siedmiu dniach. |
| Usunięcie dokumentu albo kolekcji | Wiersze, tabelę wektorową (albo tylko chunki kolekcji, dopóki tabelę zachowuje inna kolekcja lub chunki, których nie posiada żadna kolekcja) i zapisany plik, przez trwały flow po commicie; kopię do parsowania pod `_rag_tmp`, gdy dokument zostaje usunięty albo gdy następnym razem uruchomi się jego zadanie ingestu, a w przeciwnym razie przez cogodzinny sweep, gdy kopia ma już godzinę - w ciągu około dwóch godzin od wgrania. Kopia zostaje, dopóki jej dokument jest jeszcze przetwarzany | Nic, gdy flow już przebiegł, poza historycznymi chunkami bez zapisanej kolekcji, które mogą zostać do usunięcia tabeli, dopóki zachowuje ją inna kolekcja albo treść operatora; liczniki `sync_logs` zostają |
| Usunięcie organizacji | Wszystko do niej ograniczone, tym samym odroczonym rozmontowaniem - jej wygenerowane media po prefiksie, łącznie z plikami zapisanymi, zanim zaczęto je rejestrować | Kolekcje osobiste, które jedynie niosły to id |

Pokoju nie można usunąć; jego właściciel może go zarchiwizować. Jego wiadomości, znaczniki przeczytania i to, co agenci zapamiętali o pokoju (pamięć z kluczem `room:web:<id pokoju>`), zostają, zarchiwizowane czy nie, dopóki nie usunie ich [retencja](governance.md#retention) organizacji, tak jak inne rozmowy i pamięć agentów, albo do usunięcia organizacji.

Usunięcie konta najpierw wyprowadza osobę z każdego pokoju: pokój, którego była właścicielem, przechodzi na osobę, która dołączyła najwcześniej po niej, albo jest archiwizowany, gdy nikt w nim nie zostaje. To, co napisała w pokoju, zostaje, oznaczone jako wiadomości byłego członka.

Wiadomości kanałowe zapisują wyłącznie tekst nadawcy. Etykiety autora są odczytywane z tożsamości kanałowych tuż przed wysłaniem zapytania do modelu, poza instrukcjami systemowymi. Konsola oraz kopiowanie, przypinanie i skróty otrzymują samą treść. Zapisana historia i wstrzymane runy przechowują niejawne odwołania do tożsamości, a manifesty pomijają dopisane części kontekstu kanałowego. Usunięcie konta usuwa jego tożsamości, więc kolejne zapytania nie odczytają etykiet tej osoby; treść wspólnych wiadomości zostaje.

Usunięcie konta zachowuje dane współdzielonych organizacji. Prywatne
poświadczenia pozostawione w sejfie współdzielonej organizacji stają się
dostępne zgodnie z jej uprawnieniami do sejfu. Aby zachować poświadczenie jako
prywatne, usuń je z sejfu przed usunięciem konta.

Żadne z tych nie sięga kopii zapasowej. Odtworzenie przywraca to, co usunięto,
więc wygaśnięcie kopii jest częścią polityki retencji i jest spisane razem z nią.

### Klienci WhatsApp { #whatsapp-customers }

[Linia publiczna](channels.md#whatsapp-public-line) odpowiada osobom, których nikt
nie powiązał z kontem, więc przechowuje dane osobowe ludzi, którzy nie są
członkami.

- **Numer telefonu** (`whatsapp_customers.phone`) jest zapisywany, gdy niepowiązany
  nadawca zostaje przyjęty jako obcy, i czyszczony, gdy powiąże konto. Posiadacze
  `channels:manage` widzą go w całości w widoku klientów i mogą po nim szukać.
  Wyszukiwanie wysyła numer w treści żądania, a ślad żądania zamazuje każde pole
  treści o nazwie `phone`, więc numer nie trafia do śladu.
- **Nie ma automatycznego przechowywania z limitem czasu.** Wiersz klienta zostaje,
  dopóki ktoś nie zapomni klienta albo nie zostanie usunięty bot, organizacja lub
  run, do których należy.
- **Pliki obcych** należą do członka, który utworzył powiązanie, i idą za usunięciem
  jego konta.

**Zapomnij tego klienta** (albo `channel-forget-customer`) usuwa klienta we
wszystkich botach WhatsApp organizacji. Anuluje jego zaparkowane runy, usuwa
powiadomienia o oczekujących akceptacjach i zamazuje argumenty, kontekst i notatkę
każdej akceptacji w jego runach. Usuwa manifesty tych runów, czego usunięcie konta
nie robi, oraz zadania zwrotne, które nie są uruchomione. Ich piaskownice są
usuwane po zatwierdzeniu transakcji. Akceptacje dostają status wygasłych bez
osobnego wpisu audytu; jeden wpis audytu o usunięciu zawiera tylko liczby.

Czego to nie obejmuje:

- **Łańcuch audytu** zachowuje wpisy z chwili pytania o akceptacje lub ich decyzji.
- **Wiersze tabel zapisane przez agenta** dla klienta: wiersz nie ma odnośnika do
  klienta, więc nie da się go znaleźć.
- **Wcześniejsze runy członka** z okresu, gdy konto czatowe było powiązane.
- **Tura w toku** w chwili usunięcia. Kończy się albo kończy błędem wobec usuniętej
  rozmowy, a następna wiadomość klienta zaczyna od nowa.
- **Działające zadanie dostarczenia**, które przeżywa do przeglądu retencji zadań.
- **Redis**, gdzie klucz deduplikacji żyje 15 minut.
- **Logfire i Meta**, które trzymają to, co dostały, zgodnie z własną retencją,
  oraz **kopie zapasowe**.

## Co wdrożenie musi rozstrzygnąć i zdobyć { #what-a-deployment-has-to-decide-and-obtain }

Oprogramowanie nie może dostarczyć żadnej z tych rzeczy. Każda jest dowodem,
o który poprosi przegląd, i jest czymś innym niż techniczna możliwość, która ją
umożliwia.

- **Umowa powierzenia z każdym skonfigurowanym podprzetwarzającym** — każdym
  providerem nazwanym przez wiersz `model_profiles` albo `organization_secrets`,
  providerem embeddingów, LlamaCloud, jeśli kolekcja go używa, dostawcą
  wyszukiwania nazwanym przez `method` agenta, Logfire, relayem
  SMTP i Google, jeśli logowanie jest włączone.
- **Oświadczenie o lokalizacji danych dla każdego providera**, dopasowane do
  `base_url`, którego faktycznie używa każdy profil. Provider z endpointem w UE
  jest w UE tylko wtedy, gdy profil tak mówi.
- **Wyłączenie z treningu dla każdego providera**: ustawienie konta albo zapis
  umowny, na mocy którego dane z API nie są używane do treningu. Własne
  stanowisko platformy to jedno zdanie — niczego nie trenuje — a reszta jest ich.
- **Umowa powierzenia z Vstorm**, tylko jeśli Vstorm prowadzi wdrożenie.
- **Harmonogram retencji** dla konwersacji, plików, pamięci, dokumentów, runów
  i audytu, a obok niego wygaśnięcie kopii zapasowych. Dopóki
  [#1420](https://github.com/vstorm-co/agenticos/issues/1420) nie wymusi
  harmonogramu, retencja jest ręcznym usuwaniem.
- **Szyfrowanie dysku albo wolumenu** na hoście bazy, wolumenie mediów i hoście
  sandboksa, skoro aplikacja sama nie szyfruje treści — oraz reguła ruchu
  wychodzącego na hoście sandboksa, jeśli agenci mogą uruchamiać komendy.
- **Strony prawne**, do których wdrożenie linkuje, i to, kto odpowiada na żądanie
  dostępu albo usunięcia. Mechanizmy są tutaj — `GET /me/data/export` i usunięcie
  konta — ale kto przyjmuje żądanie i w jakim terminie, należy do administratora
  danych.

## Weryfikacja jednego wdrożenia { #verifying-one-deployment }

Powtarzalne sprawdzenia, z hosta, na działającym wdrożeniu. Każde wypisuje
fakty, które przegląd może załączyć; żadne nie wypisuje poświadczenia ani
danych osoby. W checkoutcie źródeł uruchamiaj poniższe polecenia z `backend/`,
z konfiguracją danego wdrożenia:

```bash
# 1. Czy to w ogóle ruszy i czy połączenia do magazynów są szyfrowane?
#    `postgres` raportuje stan TLS połączenia, które sam doctor nawiązał.
uv run agenticos cmd doctor

# 2. Każde zapieczętowane poświadczenie wciąż otwiera się pod skonfigurowanymi
#    kluczami głównymi.
uv run agenticos cmd vault-rotate --dry-run

# 3. Łańcuchy haszy śladu audytowego i ich checkpointy, przeliczone od nowa.
#    Kod wyjścia niezerowy, jeśli którykolwiek łańcuch został naruszony.
uv run agenticos cmd audit-verify

# 4. Wszystko, co to wdrożenie faktycznie skonfigurowało: ustawienia decydujące
#    o tym, co wychodzi na zewnątrz, każdy provider i endpoint, do którego może
#    sięgnąć agent, trzymane poświadczenia według przeznaczenia, kolekcje i to,
#    kto liczy dla nich embeddingi, serwery we własnej sieci, serwery MCP,
#    portale triggerów, źródła synchronizacji i boty kanałów, zdolności, które
#    sięgają pod własny adres, gdzie trafiają trace'y runów i ile treści niesie
#    span, ile w każdym magazynie objąłby okres retencji oraz pliki pod
#    `MEDIA_DIR`, na które nie wskazuje już żaden wiersz.
uv run agenticos cmd data-protection-report --older-than 365
```

Przy wdrożeniu przez Compose wywołuj bezpośrednio zainstalowane CLI; obraz
uruchomieniowy nie zawiera `uv`. Uruchamiaj polecenia z katalogu wdrożenia,
z tymi samymi plikami Compose, plikiem środowiska i opcjami projektu co działający
stos:

```bash
docker compose exec app agenticos cmd doctor
docker compose exec app agenticos cmd vault-rotate --dry-run
docker compose exec app agenticos cmd audit-verify
docker compose exec app agenticos cmd data-protection-report --older-than 365
```

Punkt 4 to ten do załączenia. Wypisuje konfigurację i liczby, nigdy treść:
żadnego tekstu wiadomości, żadnego dokumentu, żadnej wartości sekretu ani jej
podpowiedzi, a ustawienie trzymające poświadczenie jest raportowane jako
ustawione albo nieustawione, nie wypisywane.

`--older-than` to rozważany okres retencji, w dniach, a ostatnia kolumna jego
tabeli retencji liczy wiersze utworzone wcześniej. Codzienne zadanie
`apply-retention` już czyści każdą organizację według jej własnych okresów
[retencji](governance.md#retention), część klas mierząc od ostatniej aktywności,
a nie od utworzenia, a `embed_visitors` i `app_admin_audit_logs` nie czyści
żaden sweep. Wiersz liczony w tej kolumnie nie musi więc być tym, który okres by
usunął; notka tabeli mówi, do których magazynów sweep sięga.

Jego ostatnia sekcja liczy bajty, których nie nazywa już żaden wiersz. Usunięcie
konwersacji albo konta odpina teraz ich załączniki po commicie, więc ta ścieżka
już do licznika nie dokłada; to, co jeszcze znajduje, pochodzi sprzed tamtych
usunięć albo z odpięcia, którego zamiatanie best-effort nie dokończyło.

Katalog roboczy parsowania jest wyłączony, bo z założenia nie ma wiersza;
cogodzinne zadanie `sweep-rag-scratch` usuwa kopię, której dokumentu już nie ma
albo który nie jest już przetwarzany.

Wygenerowane media są liczone, odkąd `generated_media` zapisuje każdy plik, więc
to, co pojawia się pod katalogiem `generated_<org>`, to głównie plik wygenerowany,
zanim ta tabela powstała, który odchodzi tylko razem ze swoją organizacją. Może to
być też plik, którego odpięcie się nie udało po usunięciu jego wiersza, albo plik
wciąż zapisywany, zanim powstał jego wiersz. Wszystko inne, co się tam liczy, to bajty, których produkt już nie znajdzie i nie
umie usunąć. Raportuje katalog i liczbę, a nie
nazwę pliku, bo zapisana ścieżka zachowuje nazwę, pod którą plik został wgrany.

Dwie sekcje czyta się z tego, co się wykonuje, a nie z tabeli. **Cele zdolności**
wymieniają zdolności podpięte do agenta, które sięgają pod własny adres —
`web_research` szuka przez DuckDuckGo bez żadnego poświadczenia, a więc bez
wiersza gdziekolwiek indziej w raporcie — a **Tracing** czyta się z każdej wersji
zdolnej do uruchomienia: domyślnej oraz tej, którą przypina każde nazwane
[środowisko](environments.md), bo run przez to środowisko używa obserwowalności
tamtej wersji, a nie domyślnej.

Czego żadna komenda nie wytworzy, to druga połowa tej strony: umowy, lokalizacje
i wyłączenia z treningu z poprzedniej sekcji. Załącz je obok wyniku.

## Otwarte warunki pierwszego wdrożenia { #open-conditions-for-a-first-rollout }

Spisane dla wdrożenia, pod które powstała ta strona, i prawdziwe dla każdego
wdrożenia, dopóki każdy z nich się nie zamknie.

**W kodzie, i trwałe:**

- Trace'y niosą pełną treść, chyba że agent ustawi `observability.content` na
  `none`. Nie ma stanu pośredniego z filtrem i nie będzie: częściowo wyczyszczony
  eksport to gwarancja, której nikt nie zaudytuje
  ([#1616](https://github.com/vstorm-co/agenticos/issues/1616)).
- **Treść w spoczynku należy do operatora.** Treści wiadomości, dokumenty i ich
  wektory oraz workspace'y sandboksa to zwykłe kolumny i pliki; vault pieczętuje
  poświadczenia, nie treść. Pliki z uploadu mogą trafić do magazynu zgodnego z S3,
  który szyfruje je po swojej stronie, ale baza i wolumen mediów są chronione
  szyfrowaniem dysku albo wolumenu — albo wcale.
- **Pokoju nie można usunąć.** Archiwizacja go ukrywa, ale niczego nie
  kasuje: wiadomości i to, co agenci o nim zapamiętali, zostają, dopóki nie
  usunie ich okres retencji organizacji albo do usunięcia organizacji
  ([#3902](https://github.com/vstorm-co/agenticos/issues/3902)).

**Zamknięte i opisane wyżej, a nie tutaj:** dowód nienaruszalności śladu
audytowego (#1622, #1648), tryb treści trace'u per agent i jego dziedziczenie przez specjalistów (#1413, #1699), trace'owanie w procesie wykonującym
uruchomionego agenta (#1700), macierz
kontroli HIPAA i SOC 2 w [Bezpieczeństwie](security.md#controls-matrix) (#1412),
usunięcie i eksport danych jednej osoby (#1421), backend S3 z szyfrowaniem po
stronie serwera (#1423) oraz generyczne logowanie OIDC (#1419).
Trace'y nie mają stanu pośredniego z filtrem i go nie dostaną
([#1616](https://github.com/vstorm-co/agenticos/issues/1616)); dla wdrożenia,
które nie może eksportować treści, odpowiedzią jest `none`.

**We wdrożeniu, rozstrzygane przez jego operatora:** umowy, lokalizacje,
wyłączenia z treningu, harmonogram retencji, wygaśnięcie kopii zapasowych,
szyfrowanie dysku, ruch wychodzący sandboksa i strony prawne z poprzedniej
sekcji. Każdy z nich to dowód, którego `data-protection-report` celowo nie
wytwarza.

Przegląd, który zastanie każdy wiersz powyżej albo zamknięty, albo zaakceptowany
na piśmie, ma to, co ta strona może mu dać. Reszta należy do wdrożenia.

## Diagnostyka wdrożenia { #deployment-diagnostics }

Kolektor otrzymuje stan instalacji, przedziały użycia, zgrupowane liczby awarii
(komponent, zamknięty kod błędu i liczba, nigdy tekst wyjątku) oraz pseudonimową
aktywność okien, którą każda zalogowana przeglądarka lub aplikacja wysyła do niego
bezpośrednio. Raportowanie jest domyślnie włączone, również po aktualizacji ze
starszym `.env`, a domyślny kolektor to zdalny adres,
`https://analytics-agenticos.testapp.ovh`. [Konfiguracja diagnostyki](configuration.md#diagnostics)
opisuje pola, retencję, wskazanie własnego kolektora i wyłączenie przez
`DIAGNOSTICS_ENABLED=false`.

## Dane mostu iMessage { #imessage-bridge-data }

Opcjonalny kanał iMessage przesyła tekst wiadomości i jawnie dołączone pliki przez skonfigurowanego Maca organizacji z BlueBubbles oraz Wiadomości Apple. Mac i jego konto Apple to dodatkowe miejsca przechowywania kopii. AgenticOS zapisuje powiązane adresy, rozmowy kanałowe, uruchomienia i pliki zgodnie z istniejącymi zasadami retencji i usuwania kanałów; usunięcie danych tutaj nie usuwa kopii na Macu ani w Wiadomościach. Prywatne powiadomienia wymagają jawnej trasy; rozmowy grupowe nie dziedziczą prywatnej pamięci profilu.

Hasło serwera i osobny sekret callbacku są szyfrowane w sejfie. Klient HTTP nie ujawnia hasła w widocznych adresach żądań; sam most otrzymuje wymagany parametr uwierzytelnienia, więc jego operator musi chronić własne logi i sieć.

## Copilot OAuth { #copilot-oauth-storage }

Osobiste tokeny OAuth Copilot trafiają do istniejącego magazynu poświadczeń modeli szyfrowanego dla użytkownika, bez zastępowania kluczem organizacji. Stan logowania jest związany z właścicielem, tenantem i agentem oraz wygasa w Redis; tokeny nie trafiają do odpowiedzi API ani audytu. Nowe logowanie, zmiana klucza i odłączenie zmieniają rewizję w bazie w tej samej transakcji. Metadane pozostają po usunięciu klucza, aby odrzucać starsze zgody; eksport danych właściciela obejmuje je bez wartości rewizji. Usuwa się je wraz z członkostwem lub użytkownikiem. Odłączenie usuwa lokalne poświadczenie; aplikację OAuth cofa się osobno w GitHub.
