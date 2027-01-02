---
source_sha: "0b232e393a4b"
---

# Aplikacja na telefon { #the-phone-app }

Natywne osłony prywatności ukrywają dane konta, zanim iOS i Android wykonają podgląd do przełącznika aplikacji, także przy wyłączonej blokadzie biometrycznej. Powrót nadal podlega ustawieniom biometrii. Powiadomienia i inne linki niezwiązane z logowaniem nie anulują rozpoczętego logowania OAuth w przeglądarce systemowej.

Natywne logowanie OAuth korzysta z PKCE S256. Aplikacja zachowuje prywatny weryfikator, a callback przenosi tylko jego publiczny skrót. Weryfikator jest wysyłany w treści żądania wymiany, nigdy w adresie URL. Wylogowanie usuwa natywne podglądy powiadomień telefonu.

Konsola działa w przeglądarce telefonu i można ją dodać do ekranu głównego jako
aplikację. Aplikacja AgenticOS na iOS i Androida dodaje to, co potrafi tylko
aplikacja: ekran blokady, Dynamic Island, widżety, arkusz Udostępnij, push przy
zamkniętej aplikacji i własną blokadę. Tak jak [aplikacja desktopowa](desktop.md)
jest powłoką wokół konsoli samego wdrożenia, więc logowanie, uprawnienia i
kontrole tenanta są konsoli.

> **Miejsce na zrzut — aplikacja na telefon, live activity i widżety.**

To aplikacja [Tauri](https://tauri.app) w `mobile/`, z natywnymi połówkami - Swift
dla iOS, Kotlin dla Androida - w `mobile/src-tauri/`.

## Dostępność i samodzielna instalacja { #availability-and-self-installation }

!!! info "iPhone w App Store, Android do rozwoju"

    Aplikacja na iPhone jest w [App Store](https://apps.apple.com/app/agenticos-by-vstorm/id6841941462). Łączy się z wdrożeniem
    AgenticOS prowadzonym przez Ciebie lub Twoją organizację; nie zapewniamy
    hostowanego serwera AgenticOS. Androida nie ma w Google Play ani we wspieranym
    wydaniu do pobrania: zbuduj i zainstaluj go samodzielnie, jak opisano niżej.

Workflow **Apps** buduje debugowy APK Androida i niepodpisaną aplikację symulatora
iOS. Są to kontrole deweloperskie, nie wydania sklepowe. Buildu symulatora iOS nie
można zainstalować na fizycznym iPhonie. Uruchomienie na urządzeniu wymaga własnego
podpisywania i profili provisioning dla aplikacji oraz rozszerzeń.

Po sklonowaniu repozytorium zainstaluj Rust i narzędzia platformy: Xcode na macOS
dla iOS albo Android SDK, NDK i JDK dla Androida. Następnie:

```bash
cd mobile
bun install --frozen-lockfile
bun run ios        # rozwój iOS na macOS
# albo
bun run android    # rozwój Androida
```

Przy uruchomieniu wpisz adres swojego wdrożenia. Musi być osiągalny z telefonu;
`localhost` na telefonie oznacza telefon, nie komputer deweloperski. Możesz też
korzystać z [wersji przeglądarkowej dodanej do ekranu głównego](#installing-the-console-instead)
bez budowania natywnej aplikacji.

Ekran powitalny oferuje **Scan a code** i **Enter the address**, a pod nimi
**I don't have a server**. Ten ekran wyjaśnia, że AgenticOS działa na serwerze,
z którym łączy się telefon, że firma może już mieć taki serwer i że aplikacja
desktopowa uruchamia AgenticOS na komputerze. **Get the desktop app** otwiera
[wydanie na GitHubie](https://github.com/vstorm-co/agenticos/releases/latest) w
przeglądarce systemowej. Lokalny workspace aplikacji desktopowej odpowiada tylko
na loopbacku tego komputera, więc ekran mówi wprost, że telefon potrzebuje
serwera, do którego może dotrzeć; z lokalnym workspace'em telefon się nie połączy.

Workflow wydawniczy włącza dystrybucję osobno dla każdej platformy. Android używa
`AGENTICOS_MOBILE_RELEASES_ENABLED=true`. iOS używa `AGENTICOS_TESTFLIGHT_ENABLED=true`
i konfiguracji podpisywania opisanej w [wydaniach aplikacji](desktop.md#installers-and-updates).
Przy `AGENTICOS_APP_STORE_SUBMISSION_ENABLED=true` wydanie, które zmieniło aplikację,
trafia też do review w App Store. Zwykłe buildy CI pozostają aktywne.

## Logowanie { #signing-in }

Skanowanie najpierw pokazuje nazwę i e-mail konta docelowego. Potwierdź konto, aby się zalogować; anulowanie pozostawia obecną sesję bez zmian. Podgląd nie zużywa kodu ani nie przedłuża jego minutowej ważności.

**Ustawienia → Aplikacja mobilna** w konsoli pokazuje kod QR; zeskanowanie go
aplikacją pozwala potwierdzić logowanie na Twoje konto. Pokazanie go prosi o potwierdzenie, że to Ty,
jeśli logowałeś się dawno. Kod działa raz, przez minutę, póki sesja konsoli, która go pokazała,
jest zalogowana, a sesja telefonu
jest otwierana dopiero po potwierdzeniu, pod własną nazwą telefonu. Wpisanie adresu
serwera i zalogowanie się też działa. Sesja przetrwa restarty, a aplikacja
blokuje się za Face ID, Touch ID albo odciskiem palca po pięciu minutach
nieobecności.

**Aktywne sesje** w Ustawienia → Konto i bezpieczeństwo wymieniają każde zalogowane urządzenie:
„AgenticOS for iOS 0.2.0” dla aplikacji, w innym razie przeglądarkę, oraz które z
nich dostają push. Unieważnienie jednej z nich od razu wylogowuje tę aplikację.

Aby usunąć zwykłe konto, otwórz **Ustawienia → Konto i bezpieczeństwo → Usuń konto**. Jeśli od zalogowania minęło trochę czasu, potwierdź swoją tożsamość.

Jeśli pierwsze połączenie albo powrót z logowania nie zakończy ładowania w ciągu
30 sekund, aplikacja wróci do formularza z zapisanym adresem i komunikatem o
połączeniu. Ponów próbę albo wpisz inny adres. Poprawnie załadowana kopia offline
pozostaje otwarta.

## Gotowość połączenia i zapisane serwery { #connection-readiness-and-saved-servers }

Na ekranie logowania i rejestracji wybierz **Zmień serwer**, aby otworzyć zapisane połączenia.

Po zalogowaniu panel **Dokończ konfigurację telefonu** sprawdza konto, dostępnego
opublikowanego agenta, blokadę aplikacji i powiadomienia. Dotyczy również
istniejących kont, jeśli konfiguracja jest niepełna. Kontynuuj odkłada opcjonalne
ustawienia; można do nich wrócić w **Ustawienia → Aplikacja mobilna**. Zmieniony
zestaw braków jest pokazywany ponownie. Aparat jest wymagany przy skanowaniu,
mikrofon przy rozpoczęciu rozmowy głosowej; kontrola gotowości ich nie uruchamia.
Odmowa powiadomień iOS udostępnia przycisk ustawień systemowych. Powrót do aplikacji
ponownie sprawdza zgodę.

**Ustawienia → Aplikacja mobilna → Zmień serwer** otwiera zapisane połączenia.
Nadaj serwerowi nazwę, zeskanuj kolejny kod lub wpisz adres. Limit wynosi 20
serwerów. Obecny adres jest migrowany automatycznie. Powrót otwiera czat z
zachowaną sesją. Cookies i dane offline nie są kopiowane między originami;
wylogowanie lub zmiana konta nadal usuwa jego pamięć urządzenia. Serwery muszą mieć
różne nazwy hostów: porty nie izolują cookies. Usunięcie wpisu nie usuwa danych
przeglądarki; przed udostępnieniem telefonu najpierw się wyloguj.

Przełączenie usuwa rejestrację push poprzedniego serwera przed otwarciem listy;
jeśli push jest zarejestrowany, potrzebne jest połączenie z tym serwerem. Na
kolejnym włącz push jawnie. Aplikacja nie utrzymuje równocześnie powiadomień w tle
z wielu serwerów. Polityki organizacji dotyczące serwera i blokady mają
pierwszeństwo. Wyłączenie blokady wymaga uwierzytelnienia na urządzeniu.

Przełączenie czyści również stare Live Activities, oczekujące akcje i przypięcia
widżetów. Natywne kliknięcia powiadomień są związane z logowaniem, które
zarejestrowało push; opóźnione powiadomienie nie otworzy rozmowy na innym
serwerze.

Zmiana powiązanego konta usuwa już wyświetlone powiadomienia Androida. Zmiana
serwera usuwa też przypięte agenty z szybkich akcji ikony aplikacji iOS.


## Prywatność powiadomień { #notification-privacy }

Czynności na żywo dla akceptacji pokazują działanie i agenta, który o nie prosi. Otwórz akceptację, aby zobaczyć argumenty i zdecydować.

Preferencje telefonu dotyczą bieżącego logowania. W **Ustawienia → Powiadomienia**
można ukryć treść, a w ustawieniach czatu wyciszyć rozmowę. Serwer stosuje je przed
wysłaniem APNs lub Web Push, więc działają przy zamkniętej aplikacji. Widoczny,
aktywny czat odnawia 90-sekundowe wyciszenie co 30 sekund. Opuszczenie czatu lub
tło usuwa aktywność; po wymuszonym zamknięciu wygasa ona najpóźniej po 90 sekundach.
Ustawienia dotyczą push, nie skrzynki w aplikacji ani trwających Live Activities.

Test potwierdza przyjęcie przez usługę push, a nie wyświetlenie na konkretnym
telefonie. Sprawdź ekran blokady lub centrum powiadomień. Android korzysta z
UnifiedPush i pokazuje instrukcję instalacji ntfy, gdy brakuje dystrybutora.
iOS rozróżnia brak konfiguracji APNs organizacji i odmowę zgody systemowej.
Nie dodano zależności od Firebase.


## Push { #push }

| Gdzie | Przez | Włączane w |
|---|---|---|
| iPhone | Usługę push Apple, z własnym kluczem APNs organizacji (Admin → Ustawienia) | Ustawienia aplikacji → Powiadomienia |
| Android | ntfy (ntfy.sh albo własny serwer firmy), nie Google | Ustawienia aplikacji → Powiadomienia, z zainstalowaną aplikacją ntfy |
| Przeglądarka albo konsola dodana do ekranu głównego | Web Push, z własnym kluczem wdrożenia | Ustawienia → Powiadomienia |

Powiadomienia każdego zdarzenia - e-mail, push - wybiera się osobno w Ustawienia →
Powiadomienia, gdzie nagłówek kolumny kanału włącza lub wyłącza go też dla wszystkich
zdarzeń naraz. Powiadomienie otwiera swoją stronę przez blokadę aplikacji.

Wiadomość w pokoju albo wiadomość bezpośrednia trafia na telefony i do przeglądarek pozostałych osób, chyba że przeczytają ją w ciągu kilku sekund. Odpowiedź w wątku trafia do osób, które w nim pisały. Pokój pokazuje jedno powiadomienie naraz, najnowsze. Nic nie przychodzi z pokoju, który wyciszysz, ani od osoby, którą zablokujesz, a w trakcie **Skupienia** powiadomienie przychodzi bez dźwięku. O wiadomości, która Cię wymienia, dowiesz się zamiast tego jako o wzmiance. Odpowiedź agenta w Twoim czacie przychodzi, gdy już z niego wyszedłeś.

Push zarejestrowany przez sesję przestaje być wysyłany po jej odwołaniu lub
wygaśnięciu. Powiązany token działa tylko wtedy, gdy sesja należy do tego samego
użytkownika. Starsze subskrypcje bez zapisanej sesji zachowują dotychczasową
zgodę; usuń je i zarejestruj ponownie, aby przypisać je do bieżącego urządzenia.

Podgląd APNs jest skracany tak, aby cała wiadomość mieściła się w 4 KiB; zbyt
długi adres docelowy otwiera dashboard. Błąd tematu lub środowiska APNs nie usuwa
rejestracji urządzenia, dzięki czemu administrator może poprawić konfigurację.
Jeśli choć jedno urządzenie przyjęło push przed upływem limitu czasu, dostawa jest
uznawana za wysłaną, bez ponawiania na już powiadomionych urządzeniach.


## Poza aplikacją { #outside-the-app }

**Live activities** - ekran blokady i Dynamic Island na iOS, stałe powiadomienie
na Androidzie - pokazują to, co dla ciebie trwa:

- twoje runy w toku, z zegarem, ale bez
  [pracy platformy](governance.md#what-the-dashboards-aggregates-show);
- akceptację czekającą na ciebie, z przyciskiem Sprawdź akceptację;
- pytanie, na którego odpowiedź czeka agent, otwierające jego rozmowę;
- rozmowę głosową w toku, z zegarem, mówiącą, kiedy agent o coś pyta.

Po odblokowaniu aplikacji przycisk **Sprawdź akceptację** otwiera tę konkretną
prośbę w kolejce. Aplikacja sprawdza, czy nadal czeka ona na decyzję, i pokazuje
argumenty. Zatwierdzasz lub odrzucasz prośbę w aplikacji. Jeśli jest już
niedostępna, zamknij komunikat, żeby wrócić do listy. Starsze linki otwierają
kolejkę bez podejmowania decyzji.

**Widżety.** Widżet podglądu liczy akceptacje czekające na ciebie i twoje runy w
toku, z czasem, kiedy je policzono, oraz część miesięcznego budżetu organizacji,
która została, gdy ma ona limit. Widżet przypiętych agentów otwiera nowy czat z
agentem przypiętym na jego stronie; na Androidzie przypięcie stawia też skrót w
launcherze z twarzą agenta. Liczby pochodzą z konsoli i odświeżają się, ilekroć je
odczyta.

Na iPhonie widżet szybkiego czatu otwiera nową rozmowę, skrzynkę lub listę
agentów. Przyciski głosowe uruchamiają dyktowanie lub połączenie. Widżet
ostatnich rozmów prowadzi do maksymalnie dwóch twoich czatów. Widać w nim
nazwę agenta i czas, bez tytułu ani treści wiadomości. Pomija rozmowy wyciszone
i zarchiwizowane. Ukrycie podglądu powiadomień ukrywa też listę rozmów.
Otwórz aplikację, żeby ją odświeżyć.

**Skróty.** Menu długiego przytrzymania ikony, Skróty i Siri, przycisk czynności i
Centrum sterowania na iOS oraz kafelek Szybkich ustawień na Androidzie zaczynają
rozmowę głosową, dyktowanie, nowy czat albo akceptacje.

**Udostępnij do AgenticOS.** Arkusz Udostępnij każdej aplikacji oferuje AgenticOS:
tekst, linki, zdjęcia i pliki (do 20 MB każdy) trafiają do nowej wiadomości. Nic
nie jest dołączane, gdy aplikacja jest zablokowana.

## W aplikacji { #in-the-app }

- **Kto odpowiada.** U góry czatu, na środku, widać wybranego agenta. Stuknij jego nazwę, aby wybrać agenta lub workflow dla następnej wiadomości. Stuknij `+`, aby zmienić model, tryb zatwierdzania lub dodać plik. Na długiej liście możesz wyszukać agenta lub workflow po nazwie albo opisie. Stuknij gwiazdkę, aby ustawić domyślnego agenta dla nowych rozmów.
- **Panele i listy.** Przeciągnij uchwyt lub tytuł panelu w dół, żeby go zamknąć. Po krótkim, powolnym przeciągnięciu panel pozostanie otwarty. Gdy wrócisz ze szczegółów bezpośrednio do listy, aplikacja podświetli wybrany wiersz, jeśli nadal jest dostępny.
- **Zakres dat.** W Przeglądzie lub Aktywności stuknij okres i wybierz **Własny zakres**. Stuknij dwie daty w dowolnej kolejności. Między stuknięciami możesz zmienić miesiąc. Wybierz **Wstecz**, aby wrócić do listy okresów bez zmiany filtra.
- **Skrzynka odbiorcza.** Rozstrzygaj po jednej sprawie: karta pokazuje, o co chodzi, a odpowiedzi masz pod kciukiem; **Później** przechodzi dalej. **Pokaż jako listę** przywraca wiersze; filtr zawsze pokazuje listę. Na liście otwórz powiązaną rozmowę lub omów wpis z agentem. Pozostałe akcje znajdziesz w menu wpisu.
- **Czat na telefonie.** Użyj `+`, aby otworzyć Aparat, Zdjęcia lub Pliki. Na iPhonie i Androidzie otwiera się od razu wybrana funkcja. Jeśli wystąpi błąd, możesz ponowić próbę bez utraty szkicu. Stuknij załącznik, aby obejrzeć podgląd przed wysłaniem. Mikrofon dyktuje tekst do wiadomości. Gdy agent obsługuje rozmowy głosowe, na pustym polu główny przycisk rozpoczyna rozmowę, a po wpisaniu tekstu lub dodaniu załącznika wysyła wiadomość. Przesuwaj palcem w bok, żeby przeglądać po jednej pozycji ze skrzynki odbiorczej. Stuknij w pole wiadomości, żeby zwinąć skrzynkę i podpowiedzi. Po wysłaniu wiadomości klawiatura się chowa.
- **Dyktowanie na iPhonie.** Jeśli agent korzysta z dyktowania na serwerze, nagranie przetwarza jego dostawca. W pozostałych przypadkach zezwól na rozpoznawanie mowy, gdy poprosi o to iOS. Możesz dyktować do minuty na raz, chyba że organizacja ustawiła krótszy limit.
- **Sterowanie dotykiem.** Na wąskim ekranie wybierz „Uporządkuj” w menu powiększenia grafu workflow. Rączka, zaznaczanie, dopasowanie widoku i przyciski przypadków w zbiorze danych mają osobne pola dotyku.
- **Gesty.** Przesuń czekającą akceptację w prawo, żeby ją zatwierdzić, albo w
  lewo, żeby odrzucić, i pociągnij stronę w dół, żeby odczytać ją ponownie, z
  wibracją, gdy puszczenie zadziała.
- **Strony ruszają się jak w telefonie.** Otwierana strona wjeżdża od końcowej
  krawędzi, a ta, do której się wraca, od początkowej. Ograniczony ruch to
  wyłącza.
- **Systemowe elementy telefonu.** Na iPhonie pasek statusu, klawiatura i
  arkusze systemu idą za motywem konsoli, a nie tylko telefonu. Stuknij pasek
  statusu, żeby przewinąć do góry. Klawiatura otwiera się bez paska przeglądarki
  z poprzednim, następnym polem i przyciskiem Gotowe; przeciągnij stronę, żeby ją
  schować.
- **Tytuł zawsze widoczny.** Gdy tytuł strony zjedzie pod górny pasek, pasek go
  pokazuje. Przełącznik daje wibrację pod palcem, gdy się przestawia.
- **Pasek nawigacji.** Pasek na dole ekranu otwiera **Czat**, **Inbox**, nową
  rozmowę, **Pokoje** oraz **Więcej**, czyli pełne menu. Znika w otwartej
  rozmowie, która ma menu na górze, i podczas pisania. Widzisz tylko strony, do
  których masz dostęp.
- **Menu na telefonie.** Pływające przyciski otwierają menu i ustawienia czatu. Stuknij **Odpowiedz** pod ostatnią odpowiedzią lub przytrzymaj miejsce obok dowolnej wiadomości, aby otworzyć jej akcje. Przytrzymaj tekst, żeby go zaznaczyć. Przytrzymaj rozmowę lub pokój na liście, aby otworzyć ich menu. W menu konta otwarcie sekcji Język zamyka sekcję Wygląd i odwrotnie.
  W aplikacji i mobilnej przeglądarce tryb **Czat**
  udostępnia wyszukiwarkę, wybór organizacji, nowy czat, skrzynkę odbiorczą
  i powiadomienia. W czacie menu zawiera też listę rozmów. Na dole znajdziesz
  swoje konto. Wybierz **Deweloper**, aby zobaczyć wszystkie dostępne
  strony. Aplikacja i przeglądarka zapamiętują wybór osobno. W Ustawieniach, panelu administratora i widokach szczegółów przesuń palcem
  w prawo, aby wrócić. Na stronach głównych ten gest otwiera menu. Przesuń
  w lewo, by zamknąć menu. Przesuń kartę skrzynki odbiorczej w bok, by zobaczyć kolejną.
- **Edycja dokumentów.** Stuknij ołówek w podglądzie aplikacji, by edytować szkic. Narzędzia formatowania znajdziesz nad klawiaturą. Przesuń pasek w bok, by zobaczyć kolejne. W menu **⋯** znajdziesz kod źródłowy, historię, powiązane dane i udostępnianie.
- **Załączniki na iPhonie.** Zdjęcia i pliki otwierają się na połowie ekranu.
  Przeciągnij uchwyt w górę, aby zobaczyć więcej, lub w dół, aby anulować.
- **Zgoda przed pierwszą wiadomością.** Aplikacja na telefon pyta raz na
  konto, zanim cokolwiek trafi do modelu. Pytanie wymienia dostawców AI i modele
  skonfigurowane w organizacji. Pole wiadomości otwiera się po wyrażeniu zgody,
  a zgoda jest zapisana przy koncie, więc ponowna instalacja albo drugi telefon
  nie pytają znowu. Zobacz
  [ochronę danych](data-protection.md#what-leaves-the-deployment).
- **Zgłaszanie i blokowanie.** Flaga pod wiadomością
  [zgłasza ją](governance.md#reported-messages) i może zablokować członka
  zespołu.
- **Okrągłe przyciski i arkusze.** Przyciski górnego paska są okrągłe i unoszą się
  nad stroną, a krawędź paska pojawia się dopiero, gdy strona pod niego wjedzie.
  Arkusz ma przycisk zamknięcia po prawej i tytuł na środku. Stuknij linię nad
  odpowiedzią, np. „Worked for 12s · 3 steps”, żeby otworzyć jej kroki w arkuszu,
  na osi czasu.

Formularz logowania i czat mieszczą się nad klawiaturą, z uwzględnieniem paska
stanu i wskaźnika gestów. Przyciski zachowują pełne pole dotyku także przy małych
ikonach; kopiowanie i ukrywanie wskazówek jest dostępne bez najeżdżania kursorem.
Natywnego logowania nie zasłania baner cookies przeznaczony dla przeglądarki.

## Bez sieci { #without-a-network }

Aplikacja na telefon, aplikacja desktopowa i konsola dodana do ekranu głównego
trzymają na urządzeniu kopię przez siedem dni: listę rozmów, dwadzieścia ostatnio
otwartych rozmów z ich najnowszymi plikami, listy pokoi, projektów i agentów, Inbox, kolejkę akceptacji oraz wydatki,
błędy i rozmowy do podjęcia z dashboardu. Kopia jest zapieczętowana kluczem,
którego żaden skrypt nie odczyta, i usuwana przy wylogowaniu, zmianie organizacji
albo utracie dostępu do niej; zwykła karta przeglądarki nie trzyma niczego.

Rozmowy, pokoje, Inbox, akceptacje i agenci pokazują swoją kopię od razu, także gdy sieć
działa, a odpowiedź serwera zastępuje ją, gdy nadejdzie.

Bez sieci konsola pokazuje zapisaną kopię i godzinę jej zapisu. Wiadomości
z kolejki przetrwają zamknięcie aplikacji. Otwarta rozmowa wyśle oczekujące
wiadomości po odzyskaniu połączenia. Stuknij **Zobacz kolejkę**, żeby sprawdzić
liczbę wiadomości w pozostałych rozmowach. Otwórz każdą z nich, aby je wysłać.
Wstrzymaną wysyłkę możesz wznowić w rozmowie. Jeśli serwer odrzucił wiadomość,
oznaczenie „Nie wysłano” i powód pozostaną widoczne do ponowienia lub usunięcia.

## Zainstaluj konsolę zamiast tego { #installing-the-console-instead }

W przeglądarce, która potrafi ją zainstalować, pasek pod nagłówkiem konsoli to
proponuje: własne okno, push i ikona na ekranie głównym, bez natywnych dodatków
powyżej. Na iPhonie mówi, jak to zrobić - Udostępnij, potem Do ekranu
początkowego. Raz odrzucony nie wraca w tej przeglądarce.

## Zarządzanie urządzeniami { #device-management }

Organizacja może ustawić serwer, z którym łączy się aplikacja, zablokować go,
żeby nie dało się wskazać innego, i wymusić włączenie albo wyłączenie blokady
biometrycznej - klucze `serverUrl`, `serverLocked` i `biometricLock` (`person` |
`on` | `off`) w zarządzanych konfiguracjach Androida i zarządzanej konfiguracji
aplikacji iOS (AppConfig). Polityka, której nie da się odczytać, jest ignorowana,
zamiast kogoś zablokować.

## Gdzie to jest w drzewie { #where-it-sits-in-the-tree }

- `mobile/src-tauri/src/` - pluginy Rust, które wywołuje konsola: live activities
  (`live.rs`), widżety (`widget.rs`), przypięcia, udostępnianie, push i zarządzana
  konfiguracja.
- `mobile/src-tauri/ios/Sources/AgenticOSNative/` - pluginy iOS i typy, które
  rozszerzenie widżetów dzieli z aplikacją.
- `mobile/src-tauri/gen/apple/Widgets/` - widżety, kontrolki i live activity.
- `mobile/src-tauri/gen/android/` - projekt Androida: pluginy, widżety i ich
  układy.
- `frontend/src/components/mobile/` - połowa konsoli: co trwa, liczby widżetu,
  akcje, które oddaje aplikacja.

## Podsumowanie { #recap }

- **Konsola zostaje na serwerze.** Aplikacja ją otwiera i dodaje własne miejsca
  telefonu.
- **Na żywo poza aplikacją**: runy, akceptacje, pytania i rozmowy na ekranie
  blokady; liczby, budżet i przypięte agenty na widżetach.
- **Push bez Google** na Androidzie, z własnym kluczem organizacji na iPhonie.
- **Kopia na urządzeniu**, zapieczętowana, na czas bez sieci.
