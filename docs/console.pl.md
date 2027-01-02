---
source_sha: "3eaf4c58f140"
---

Selektor modeli utrzymuje nagłówek, karty dostawcy i wyszukiwarkę na miejscu, a listy modeli i dostawców przewijają się niezależnie. Zmiana karty dashboardu zachowuje krótkie przejście; wejście na dashboard ani przywrócenie historii przeglądarki nie animuje całego panelu. Karuzela avatarów pozostaje dostępna także obok wgranego zdjęcia, z wyjaśnieniem, że wybór koloru dotyczy avatara pokazywanego, gdy zdjęcie jest niedostępne.

**Odśwież modele** (Refresh models) w katalogu dostawcy ponownie pobiera listę, zachowując wyszukiwanie i wybór. Przy zapisanych modelach organizacji odczytuje ponownie zapisane profile. Odświeżenie nie zapisuje modelu ani nie uruchamia agenta. Endpoint, klucz Vault, typ API i region pojawiają się zgodnie z możliwościami dostawcy; osobiste subskrypcje korzystają z ustawień połączonego konta.

Tabela subskrypcji pokazuje dwa pierwsze zgłoszone limity w skróconym podglądzie. **Szczegóły** rozwijają wszystkie okna, daty resetu i czas pomiaru. Akcje konta mieszczą się w jednym wierszu, a odłączenie jest dostępne w menu akcji.

Biblioteka modeli czatu domyślnie chowa wyszukiwanie pod lupą obok kart Models oraz Account lub Key. Escape czyści i zamyka wyszukiwanie przed zamknięciem selektora. Odświeżanie i kompaktowy licznik modeli są w wierszu kart; źródło katalogu jest dostępne przy liczniku, a dane konta pozostają w Account. Zapisany model subskrypcji przywraca konkretną usługę, konto i model zamiast zbiorczego wyboru subskrypcji.

Tytuły stron, kontrolki list i nagłówki tabel mają wspólną, zwartą hierarchię. Tabela osadzona w liście ma jedną zewnętrzną ramkę i zachowuje wysokość wierszy podczas ładowania. Karta agenta otwiera Build również wtedy, gdy Evals wymaga uwagi; znacznik pozostaje widoczny. Historia uruchomień jest w Aktywności, zamiast nad Builderem. Podgląd uruchomienia pokazuje zapisany powód błędu, a pełne surowe zdarzenia pozostają w rozwijanych sekcjach. Czat pokazuje nazwę modelu nad dostawcą lub osobistym kontem. Projekty poprzedzają Build w nawigacji; Wiedza zaczyna zwinięta i otwiera się dla aktywnej strony lub po Twoim wyborze.

# Konsola { #the-console }

Nowe generowane propozycje Inbox zawierają gotową prośbę o konkretne działanie zamiast pytania z identyfikatorem wpisu. Powtarzalna praca zachowuje źródłowe prośby oraz ich lokalne daty, dni tygodnia i strefę czasową, dzięki czemu sugerowany harmonogram może wynikać z dowodów. Wybór propozycji przygotowuje edytowalny szkic i nigdy nie wysyła go automatycznie. Chat na telefonie pokazuje dwa startery; szersze ekrany zachowują cztery.

Operator może sprawdzić plan odświeżenia przez `agenticos cmd refresh-inbox --organization-id UUID`, a następnie dodać `--queue`, aby je zakolejkować. Nadal obowiązują skonfigurowany model i dotychczasowe budżety. Tylko otwarte, generowane propozycje są zastępowane po poprawnym odczycie; błąd lub odmowa pozostawia je bez zmian. Zaakceptowane i odrzucone decyzje, findings, powiązane sprawy oraz approval pozostają nietknięte. Decyzja podjęta podczas generowania anuluje zastąpienie propozycji danej osoby.

Domyślne motywy rozróżniają tło strony, sidebar, karty i panele pływające. Niebieski oznacza linki i fokus klawiatury, a włączone przełączniki wypełnia kolor tekstu. Nawigacja ma zwykłą grubość tekstu i mocniejszą etykietę aktywnej strony. Podsumowania sekcji Buildera pokazują bieżący model, zmienne, stan głosu i pierwsze wiadomości przed otwarciem edytorów. Logowanie i odzyskiwanie konta korzystają ze wspólnego, krótkiego nagłówka i statycznego panelu marki.

Agregaty użycia i wydatków dashboardu korzystają z tej samej odpowiedzi w pamięci dla tego samego okresu przez maksymalnie 30 minut. Nie są licznikami na żywo: zdarzenia wykonań nie odświeżają agregatów po każdym wykonaniu. Pełne przeładowanie przeglądarki zaczyna od pustego cache i ponownie pyta API.

To, czego konfiguracja organizacji jeszcze od ciebie potrzebuje, czeka na końcu **Inboxa**, a następny krok widać też nad polem wiadomości w nowym czacie. Pojawia się tylko to, czego brakuje i na co pozwala twoja rola: podłączenie modelu, pierwsze zadanie, poczta lub pliki oraz zaproszenie zespołu.

Każdy krok ma jeden przycisk, który otwiera właściwą stronę albo czat z wpisanym zadaniem. Zrobiony krok znika sam; zegar odkłada go na obowiązujący okres przypomnień: 1, 3 lub 7 dni (domyślnie jeden dzień).

Dopóki konfiguracja z przewodnikiem jest nieukończona - twoja, organizacji albo wdrożenia - jedynym krokiem jest powrót do niej; dopóki nie ma modelu, jedynym krokiem jest jego podłączenie. Kroki konfiguracji nie wliczają się do oczekujących spraw ani na stronie, ani w nawigacji.

**Ustawienia → Profil** zawsze zachowują ręczny link do konfiguracji, również po wyłączeniu przypomnień. Wracasz z własnej inicjatywy: przewodnik nie uruchamia się automatycznie. W tej samej przeglądarce link pamięta ostatni dozwolony krok dla tego konta i organizacji, bez zapisywania wartości formularza.

Aplikację desktopową proponuje jedna ikona u dołu sidebara; zwinięty sidebar jej nie pokazuje. Konsola pyta o nią po początkowych danych strony. Odrzucenie zaproszenia odkłada je na czternaście dni dla konta, na wszystkich urządzeniach i w każdej organizacji.

Konfiguracja z przewodnikiem zapisuje bieżący krok i czas aktualizacji dla twojego członkostwa w organizacji. Tabela członków pokazuje stan nierozpoczęty, w trakcie lub ukończony wraz z czytelną nazwą kroku. Postęp dotyczy danego członkostwa; ukończenie konfiguracji w jednej organizacji nie oznacza ukończenia w pozostałych. Wcześniej zapisane ukończenie pozostaje ważne, ale zawartość profilu nigdy nie stanowi dowodu postępu ani ukończenia.

Krok wyświetlony przed wyborem organizacji lub dołączeniem do niej nie jest zapisywany jako postęp członkostwa. Język konta i wygląd zapisują się osobno. W karcie Asystent organizacji Architect i pozostałe usługi asystenta są przed stroną startową czatu, każda pod takim samym nagłówkiem karty jak każda inna karta ustawień.

Każdy wpis w **Inboxie** ma taki sam wiersz, niezależnie od źródła: twarz agenta, pytanie ze źródłem i czasem, fakt, który przesądza o decyzji, dwa przyciski i menu **…**. Naciśnij wiersz, aby otworzyć resztę na miejscu; otwarty jest jeden wpis naraz, a przyciski się nie przesuwają.

Na telefonie przyciski są pod tekstem, a prośbę można też przesunąć palcem. Menu otwiera uruchomienie albo odrzuca prośbę z notatką dla agenta. Krok z kilkoma możliwościami pokazuje je w otwartym wpisie, a krok z propozycją otwiera ją do przejrzenia. Zakładka zakończonych pokazuje każdą decyzję i pozwala przywrócić odrzucone wpisy.

Na komputerze panel roboczy zajmuje początkowo 55% szerokości czatu. Przeciągnij krawędź, żeby zmienić szerokość w zakresie od 35% do 65%. Pierwsza strona panelu wymienia to, co jest w czacie, i ma stałą szerokość; aplikacja, rysunek, przeglądarka lub komputer otwierają się z niej w szerokości, którą wybierzesz. Na telefonie panel zajmuje cały ekran.

Źródła pozostają osobnym zwartym panelem, a kliknięcie cytatu przewija tylko ich listę, zachowując pozycję konwersacji. Gdy przewiniesz o ponad pół ekranu w górę od najnowszej wiadomości, okrągła strzałka nad polem wiadomości wraca do niej i znów śledzi rozmowę.

Strony leżą na zaokrąglonym arkuszu obok paska bocznego. **Nowa rozmowa** to ciemny przycisk na górze paska, otwarta strona ma biały wiersz, a Inbox liczy czekające sprawy w fioletowej plakietce.

Zwinięta do paska ikon nawigacja zostawia strony używane na co dzień - Przegląd, Inbox, Odkrywaj, Czat, Pokoje, Projekty i Agenci - oraz stronę, na której jesteś. Jedno menu **Więcej** zbiera wszystkie pozostałe strony pod ich nagłówkami. Na dole zostaje twój awatar; wersja, z której korzystasz, i nowsza, jeśli jest, są w menu pod awatarem. Wyszukiwanie, ostatnie projekty i ustawienia sidebara wracają po jego rozwinięciu, a Cmd lub Ctrl + K otwiera wyszukiwanie w obu widokach.

Lista rozmów w /chat startuje rozwinięta, z przyciskiem zwinięcia, nowym czatem i wyszukiwaniem na górze. Zwinięcie jej do paska jest zapamiętywane dla twojego konta w tej przeglądarce, dopóki znowu jej nie rozwiniesz. Gdy okno się zwęża, najpierw zwija się lista rozmów, a potem nawigacja aplikacji. Rozwinięcie automatycznie zwiniętego paska otwiera szufladę, zachowując miejsce na czat i workspace. Poszerzenie okna przywraca układ bez zmiany zapisanych preferencji.

/chat startuje też z nawigacją aplikacji zwiniętą do ikon, przy każdej szerokości okna, zostawiając szerokość rozmowie. Rozwinięcie jej tutaj jest zapamiętywane tylko dla czatu; inne strony zachowują własne ustawienie.

Przycisk panelu działa od pierwszej wiadomości i otwiera lub zamyka jeden panel obok czatu. Na górze jest to, kto odpowiada, model i koszt; niżej przeglądarka, komputer, wizualizacje, aplikacje, źródła i pliki tego czatu, każde dopiero wtedy, gdy coś w nim jest. Kliknięcie twarzy lub nazwy agenta nad jego odpowiedzią otwiera panel o tym agencie.

W pokoju panel zaczyna się od zadań, decyzji, przypiętych wiadomości i wiadomości do wysłania. Otwarta pozycja zastępuje listę, a strzałka w nagłówku wraca do niej. Panel nie otwiera się po skończonej odpowiedzi; otwiera się, gdy agent zaczyna używać przeglądarki, komputera lub aplikacji. Kliknięcie zrzutu ekranu z Computer use otwiera komputer.

Przypięcie zostawia panel Desktop otwarty obok czatu; nadal można zmienić jego szerokość albo go zwinąć. Pulpit lokalnego komputera zostaje w tym panelu między wiadomościami, dopóki dostępny jest ostatni ekran.

Kliknij kartę aplikacji w czacie, żeby otworzyć podgląd. Kliknij ponownie,
żeby zamknąć panel. Karta pojawia się, gdy agent zaczyna pisać, i zachowuje
wersję z tej odpowiedzi. Zależnie od uprawnień możesz z panelu przejść do
edycji bieżącego szkicu, komentarzy i udostępniania aplikacji.

Jeśli w rozmowie jest kilka aplikacji, kliknij tytuł nad podglądem, żeby
wybrać inną. Przy otwartej aplikacji zobaczysz znacznik wyboru. Na liście
każda aplikacja pojawia się raz, również gdy agent jeszcze ją tworzy.
Żeby zobaczyć wersję z wcześniejszej odpowiedzi, kliknij kartę w tej odpowiedzi.

Kliknij kartę pliku w czacie, żeby otworzyć go w panelu **Pliki** obok rozmowy.
Ponowne kliknięcie karty zamyka panel. Przycisk **Pobierz** zapisuje plik
bez otwierania podglądu. W tym samym panelu otworzysz też pliki z linków
w odpowiedzi agenta i z listy zmienionych plików. Strzałka wstecz prowadzi
do listy plików.

W panelu **Pliki** aplikacje z rozmowy mają osobną sekcję. Wybierz aplikację,
żeby zobaczyć wersję udostępnioną przez agenta. Rozmiar w nagłówku obejmuje
tylko pliki na liście. Gdy pliki pochodzą z kilku lokalizacji, kliknij nazwę
pod tytułem, żeby zmienić lokalizację.

Files automatycznie wybiera domyślną lokalizację wskazaną przez serwer, gdy po raz pierwszy staje się ona dostępna w rozmowie. Jeśli wcześniej wybrana lokalizacja znika, wybierz inną jawnie; panel nie przekierowuje wybranej ścieżki pliku do innego źródła.

Komunikat Plików o obszarze roboczym, który jeszcze nie powstał lub nie jest już przechowywany, różni się od błędu połączenia i nie dowodzi, że pliki nigdy nie istniały. Załączniki rozmowy pozostają dostępne. Dołącz i wyślij plik przez pole wiadomości albo poproś agenta o utworzenie pliku, aby użyć obszaru roboczego; rzeczywiste błędy połączenia i archiwum pozostają jawne. W czacie link do pliku zgodnego z potwierdzonym zapisem narzędzia otwiera podgląd obszaru roboczego. Niezweryfikowane ścieżki pozostają zwykłymi linkami; niedostępne prywatne źródło pliku nie staje się linkiem.

Na początku czatu Inbox to jedna linijka w polu wiadomości, nad tekstem: najpierw zgody, na które coś czeka, potem do trzech propozycji, pilne pierwsze. Linijkę przesuwa się w bok do kolejnej sprawy; na komputerze przy liczniku pojawiają się po najechaniu strzałki. Propozycję przyjmuje się lub odrzuca na miejscu, a kliknięcie jej tytułu wstawia propozycję działania do pola wiadomości do edycji, bez wysyłania. **Przejrzyj** (Review) przy zgodzie otwiera miejsce, w którym widać jej argumenty.

Na telefonie linijka i podpowiedzi znikają, gdy otwarta jest klawiatura, a podpowiedzi pojawiają się tylko przy pustym Inboxie; na komputerze podpowiedzi zostają pod polem i znikają podczas pisania. Po wysłaniu wiadomości linijki w tym czacie już nie ma. Domyślny układ listy rozmów to **Workspace — projects**; `?sidebar=compact` i `?sidebar=comfortable` pozostają dostępne do porównania.

Publiczny czat i osadzony widget obsługują wiadomości wielowierszowe: Enter wysyła, Shift+Enter dodaje wiersz, a składanie znaku przez IME nie wysyła przedwcześnie. W głównym czacie, publicznym czacie i widgecie czytanie wcześniejszych wiadomości wstrzymuje automatyczne przewijanie. Streaming i zmiana rozmiaru treści zachowują tę pozycję; powrót na dół lub świadome wysłanie nowej wiadomości wznawia podążanie. Ponowne połączenie i wczytanie historii nie przewijają czytelnika na dół.

Wykonania i logi workflow mają wspólną ramę listy: filtry nad przewijanymi wierszami i nawigację poniżej. Szablony workflow używają tego samego przejścia od kategorii do biblioteki co szablony agentów. Test uruchamiany z panelem Run potwierdza start w tym panelu zamiast powtarzać sukces w powiadomieniu; błędy pozostają jawne. Pola tekstowe workflow zachowują kolor tła po najechaniu, a fokus i walidacja pozostają widoczne.

Główne kolekcje tabel wypełniają pozostały obszar roboczy; filtry, nagłówki kolumn i stopka pozostają dostępne podczas przewijania wierszy. Pełne lokalne listy mają strony po 50 rekordów, sortowane przed podziałem. Stopka pozostaje przy **1 / 1**, z wyłączonymi niedostępnymi kierunkami. Listy stronicowane na serwerze zachowują tę paginację; tabele wirtualne, czaty projektu i dokumenty wiedzy zachowują stopniowe doładowywanie i rzeczywistą liczbę wczytanych rekordów zamiast wymyślonej liczby stron. Osadzone raporty i macierze konfiguracji zachowują własny układ.

Kategorie, ikony i tagi datasetów mają neutralny wygląd; błędy zachowują kolor ostrzegawczy. Ustawienia rozdzielają ocenianie od generowania i ulepszania. Zmiana modelu pomocniczego nie przesuwa przycisków Zapisz i Anuluj; są wyłączone bez zmian, a opis modelu zastępczego pozostaje na miejscu.

Udostępnianie korzysta z tych samych zwartych pól, menu i wierszy co reszta konsoli. Błąd pierwszego odczytu pokazuje komunikat i Ponów. Późniejszy błąd usługi lub sieci może zachować wczytane osoby; odmowa autoryzacji lub usunięcie zasobu ukrywa zapisane w cache wiersze dostępu i edycję. Błąd wyszukiwania członków ma własne ponowienie zamiast sugerować, że nikogo nie ma.

Apps ustala dostępne cele przewodnika przed pierwszym krokiem, więc licznik nie obejmuje niewidocznych kontrolek. Ostatni widoczny krok proponuje Zakończ. Pomoc pozostaje w stałym nagłówku przeglądarki aplikacji także po zwinięciu pozostałych opcji.

Gdy agent utworzy lub zmieni coś na platformie, jego odpowiedź pokazuje ten obiekt jako kartę: agenta, rutynę, tabelę, rekordy, zadania, workflow, bazę wiedzy, skill, projekt albo listę osób z dostępem. Karta pokazuje obecny stan obiektu i tylko te działania, do których masz prawo. Zmienione rekordy mają starą i nową wartość, a **Cofnij** przywraca poprzednią; rekordy dodane przez agenta zostają. W czacie udostępnionym linkiem karty pokazują tylko nazwę i rodzaj obiektu.

Kartę dostaje też to, co agent uruchomi lub odczyta. Uruchomienie workflow pokazuje kroki i powód błędu, a z karty można je ponowić od nieudanego kroku. Ewaluacja porównuje odsetek dobrych odpowiedzi w obu wersjach i wymienia odpowiedzi, których poprawę lub pogorszenie potwierdziło powtórzone sprawdzenie. Koszty pokazują bieżący miesiąc na tle limitu. Gdy skrypt w Pythonie wypisze wiersze `etykieta: liczba`, karta rysuje z nich słupki, a kod jest pod przyciskiem.

Odpowiedź z bazy wiedzy pokazuje fragment, na którym się opiera, obok jego strony, a **Pokaż w dokumencie** otwiera plik na tej stronie. Ostatnia aplikacja z odpowiedzi działa w czacie albo w panelu bocznym, gdy jest otwarty.

Na szerokim ekranie karty zaczynają się obrazkiem tego, co zawierają: twarzą agenta, pierwszymi wierszami tabeli, rodzajami plików w bazie wiedzy, pierwszymi krokami workflow. Aplikacje zaczynają się samą swoją stroną. Projekty i datasety zaczynają się własnym rysunkiem. Status albo liczba dokumentów lub czatów jest w rogu; na telefonie te listy to zwykłe wiersze, a status pokazuje obwódka wokół awatara lub ikony.

Potrzeba uwagi ma mały bursztynowy wskaźnik z powodem dostępnym po najechaniu, fokusie klawiatury lub dotknięciu. Karty workflow skupiają się na nazwie, opisie, dostępie, publikacji i dotychczasowych akcjach; triggery, węzły, tagi i statystyki wykonań pozostają w edytorze, filtrach lub historii. Wprowadzanie tagów używa jednego pola, zachowując obsługę klawiatury i duplikatów.

Katalogi zasobów mają spokojne odstępy, neutralne metadane i spójne akcje. Projekty, bazy wiedzy i datasety zachowują dostęp, rozmiar i istotne powiązania bez dat na kartach. Karty serwerów MCP pokazują stan obwódką wokół ikony zamiast plakietki: szarą, gdy zasób jest w użyciu, bursztynową dla szkicu albo czegoś, co wymaga uwagi, i przerywaną, gdy jest zarchiwizowany lub wyłączony. Wskazanie karty pokazuje stan jednym słowem pod obrazkiem, a czytnik ekranu odczytuje to samo słowo. Po wskazaniu karty ciemnieje jej krawędź, a karta wciska się po kliknięciu.

Tabele otwierają się na własnej stronie głównej zamiast galerii: jedna lista z filtrem według tego, czyje są, szablony, przypięte tabele z podglądem na żywo i lista ostatnich zmian; zobacz [stronę główną Tabel](virtual-tables.md#tables-home).

W Build Instrukcje mają osobny obszar pisania; Model i opcjonalne Zmienne, Głos oraz Pierwsze wiadomości są w jednym panelu z separatorami. Główny model pozostaje widoczny. Thinking i Answer format są częścią ustawień modelu; brak wymaganej konfiguracji i błędy walidacji pozostają dostępne.

W Build sekcja First messages pokazuje karty z ikoną, tytułem i wiadomością. Otwórz kartę, żeby ją edytować. Zapisanie zmian we wbudowanym przykładzie zachowuje pozostałe przykłady w szkicu. Skills, Context i Knowledge search w Toolbox używają list wyboru. Wcześniej używane modele pozostają na jednej liście Models.

Variables, Voice, First messages, Run reviewers, Approval reviewer, Tool-call judge, Alerts i Tracing są początkowo zwinięte; podsumowania pokazują bieżącą konfigurację. Rozwiń sekcję, którą chcesz zmienić. Wymagane ustawienia i błędy walidacji pozostają dostępne. Model jest otwarty, a link do ustawień Voice otwiera odpowiednią zakładkę.

Edytor instrukcji dopasowuje wysokość do okna; żeby go wydłużyć, przeciągnij jego dolną krawędź. Przy istniejącym modelu Provider i Model pozostają widoczne, a **Ustawienia połączenia** zawierają endpoint, autoryzację, API i region. Brak wymaganej konfiguracji lub błąd pola rozwija tę sekcję.

Przy tworzeniu projektu najpierw podajesz nazwę, miejsce pracy i odbiorców. **Instrukcje i ustawienia domyślne** zawierają opcjonalny opis, instrukcje oraz początkowego agenta. Błąd takiego pola rozwija sekcję. W tabeli z wieloma kolumnami **Dodaj rekord** pokazuje pierwsze pola, wymagane wartości, treść dokumentu i wartości wpisane wcześniej w siatce. Rozwiń **Dodatkowe pola**, aby uzupełnić pozostałe opcjonalne właściwości.

Organizacje mają wyszukiwanie po nazwie i slugu członkostwa, z liczbą wyników w tym samym pasku. Wyczyszczenie wyszukiwania przywraca pełną listę organizacji użytkownika.

Karta AI Architect służy do włączania asystenta w organizacji i nie zawiera osobnego przycisku Agent Builder. Model, instrukcje i wiedzę nadal edytujesz w Agents. Ustawienia osobiste, organizacji i wdrożenia to jedna kolumna kart w ramkach z takim samym nagłówkiem: tytuł, widoczny opis i opcjonalna akcja po prawej, bez kafelka z ikoną. Wiersze mają etykietę po lewej, a kontrolkę po prawej. W wąskiej karcie większy selektor przechodzi do osobnego wiersza wyrównanego do prawej. Główna akcja strony z listą - **Zaproś współpracownika** (Invite teammate), **Nowa grupa** (New group), **Dodaj mapowanie** (Add mapping), **Nowe polecenie** (New command), **Utwórz klucz** (Create key) - jest po prawej stronie jej nagłówka.

Widok Ja składa się z kart, które możesz układać. Otwiera się tym, co czeka na Twoją decyzję, a dalej pokazuje Twój okres, Twój dzień - rutyny zaplanowane na dziś i otwarte zadania na ten tydzień - ostatnie czaty, projekty i agentów, to, nad czym ci agenci pracują, i to, co ostatnio zrobili. Karty z tym, co czeka, i z pracą w toku znikają ze strony, gdy nic w nich nie ma.

Części osobistego dashboardu ładują się niezależnie, a nieudany odczyt zachowuje możliwość ponowienia. Obszar roboczy nie ma przycisku rozszerzania ani na telefonie, ani na komputerze; zmiana rozmiaru okna zachowuje niezapisane pola.

Ustawienia kontekstu pokazują zwarte wiersze plików z wyborem sposobu użycia przez agenta. Długie opisy nie rozciągają sąsiednich pozycji, a wyłącznie wstrzykiwany kontekst ma neutralną informację. Dostępność pokazuje logo platformy obok nazwy bota. Udostępnianie aplikacji zaczyna się od adresu i osób z dostępem; wygaśnięcie, przypięcie wersji, osadzanie i hasło są zwinięte w Ustawieniach linku. Aktywne ograniczenia pozostają widoczne jako etykiety, a zwinięcie opcji zachowuje edycję.

Na telefonach rejestracja kanału używa zwartego wyboru platformy. Anulowanie nowego kanału, nowego klucza w sejfie lub rotacji klucza czyści wpisane poświadczenia. Formularze kanałów i sejfu blokują edycję oraz zamykanie podczas zapisu; odmowa zachowuje wartości do poprawienia i ponowienia. Edycja kanału i rotacja klucza utrzymują przyciski w widocznej stopce także na niskim ekranie.

Na telefonach nowy plik kontekstu pokazuje edytor treści przed opcjonalnymi szczegółami. Szczegóły pokazują rzeczywisty dostęp także po zwinięciu; rozwiń je, aby zmienić opis lub dostęp. Błąd opisu automatycznie rozwija tę sekcję, aby można go było poprawić.

Formularze nowego projektu, pliku kontekstu i datasetu pytają przed porzuceniem danych. Zostań zachowuje wersję roboczą, a Odrzuć ją zeruje. Podczas tworzenia pola, Anuluj, Zamknij i Escape są zablokowane do zakończenia zapisu. Odmowa przywraca edycję i zachowuje wartości. Źródło pliku kontekstu jest w tym czasie tylko do odczytu.

Przy wielu upuszczonych plikach kontekstu zamknięcie oferuje tylko Zostań lub Odrzuć; użyj Utwórz, aby przetwarzać je po kolei. Ustawienia datasetu i formularze przypadków także blokują pola i zamykanie podczas zapisu, w tym przełącznik formularz/JSON. Zapis pozostaje dostępny w krótkich oknach telefonu.

Rozpoczęcie logowania MCP zachowuje otwarty formularz do uzyskania adresu zgody. Odmowa zachowuje wpisane dane do poprawienia i ponowienia próby.

Edycja własnych komend slash pyta przed porzuceniem formularza. Zapis blokuje pola i zamykanie do zakończenia żądania; odmowa zachowuje dane. Na telefonach akcje komendy mają osobny wiersz i pola dotykowe. Przełącznik w trakcie zapisu blokuje sprzeczne akcje, a usuwanie wymaga potwierdzenia. Formularze połączeń MCP również blokują pola i zamykanie podczas zapisu.

Konsola to aplikacja webowa, przez którą konfiguruje się wszystko inne opisane na
tej stronie. Ta strona jest mapą: do czego służy każdy obszar i która strona
wyjaśnia go porządnie.

Gdy edytujesz ustawienia projektu, nazwę organizacji, limit wydatków, domyślne ustawienia głosu, okresy retencji danych, skill lub plik context, wyjście wymaga decyzji: zapisać, odrzucić czy zostać. Dotyczy to także przejścia do innego pliku zasobów skill. Odmowa zapisu pozostawia draft otwarty; **Zapisz plik** (Save file) usuwa go dopiero po potwierdzeniu zapisu przez serwer. Tekst dopisany w trakcie zapisywania tego pliku pozostaje niezapisany.

Na telefonie dokumenty bazy wiedzy i członkowie organizacji mają podpisane wiersze z widocznymi akcjami. Usunięcie członka wymaga potwierdzenia, a odmowa zachowuje otwarte okno. Formularze tworzenia KB, parsowania i dostawcy embeddingów blokują pola i pozostają otwarte podczas zapisu; po odmowie znów można je edytować i zamknąć. Nieudane pobranie dokumentu pokazuje błąd i pozwala ponowić próbę.

Zmiana pytania lub zakresu wyszukiwania wiedzy usuwa wcześniejsze wyniki i anuluje oczekujące zapytanie. Spóźniona odpowiedź nie może zastąpić wyników nowszego wyszukiwania.

Publiczny czat pozwala pisać podczas łączenia, ale włącza Send dopiero po otwarciu bieżącego WebSocket. Nowa rozmowa czeka na własne połączenie; przedwczesne kliknięcie nie gubi pierwszego pytania.

Jeśli szukasz jednego ekranu, najszybszą drogą jest **"?"** w nagłówku strony —
odtwarza on przewodnik po tej stronie, a strona, w której nagłówku nie ma "?",
nie ma przewodnika do odtworzenia. Czat nie ma nagłówka: jego wskazówki są w
ustawieniach czatu, pod suwakami obok mikrofonu.

Listy zasobów, w tym Inbox i Routines, wypełniają pozostałą wysokość strony również wtedy, gdy są puste. Szablony Routines pozostają w formularzu tworzenia zamiast osobnego panelu pomysłów.

Czat używa większych portretów agentów bez obwódek. W głównym czacie przycisk Files unosi się nad historią rozmowy i pozostaje na miejscu podczas otwierania i zamykania panelu. Osadzone czaty zachowują go w polu wiadomości. Animacja respektuje ograniczenie ruchu. Ustawienia czatu pokazują najpierw bieżący model. Rozwiń **Zmień model**, aby edytować uzupełnionego dostawcę i model; wybór zaczyna działać po zatwierdzeniu. Karty załączników znajdują się nad polem wiadomości bez dodatkowego panelu z cieniem.

Wprowadzenia do stron i objaśnienia ustawień są dostępne pod ikoną informacji obok nagłówka. Bieżące podsumowania i ostrzeżenia o nieodwracalnych działaniach pozostają widoczne.

W Agentach, Skills, Context i historii uruchomień przycisk **Filtry** rozwija dodatkowe opcje niezależnie od rozmiaru ekranu i pokazuje liczbę aktywnych filtrów. Każdy filtr to wiersz z bieżącą wartością, a możliwości wyboru otwierają się obok menu.

Karty agentów pokazują publikację i dostęp bez rozwijania. Karty Skills i Context zachowują podgląd dokumentu, opis, **Używa** (Used by) z portretami agentów i **Dodaj do agenta**. Kategoria i odbiorcy są obok akcji. Aby usunąć skill lub plik kontekstu, otwórz edytor i menu z trzema kropkami obok **Udostępnij** (Share); usunięcie wymaga potwierdzenia i uprawnień edytora.

Nazwy, nawigacja i wartości formularzy używają wyraźnego tekstu pierwszego planu;
metadane pozostają drugorzędne. Główne akcje mają kontrastujące neutralne
wypełnienie. Glass zachowuje natywny materiał, ale treść, karty i menu mają bardziej
kryjące powierzchnie do czytania.

Zakładki organizacji, kreatora agentów i projektów mają odpowiednie ikony. Wiersze
budżetu pokazują avatary agentów.

Przycisk narysowany samą ikoną podpisuje się w podpowiedzi, gdy go wskażesz albo dojdziesz do niego klawiaturą. Ikona ⓘ obok tytułu strony otwiera się, gdy zatrzymasz na niej kursor, i zostaje otwarta po kliknięciu; Przegląd, Ustawienia i Administracja mówią w niej, do czego służy strona.

Generowane portrety to blob z landingu: jedno miękkie ciało z połyskiem i dwoje kapsułkowych oczu, u każdej osoby i każdego agenta trochę inaczej spłaszczone, wydłużone i spoglądające, w jednym z sześciu pasteli dusk (albo w kolorze wybranym w menu agenta), na krążku zabarwionym tym kolorem - jasnym w jasnym motywie, ciemnym w ciemnym. Twarz mruga i się rozgląda, gdy wskażesz dowolne miejsce jej karty lub wiersza, a pracujący agenci ruszają się sami i patrzą w górę, gdy myślą. Osoby i organizacje bez zdjęcia pokazują inicjały, u osoby w kolorze wybranym w jej profilu.

Twarz w pustym czacie i na stronie „nie znaleziono” wodzi oczami za kursorem i podskakuje po kliknięciu. Zadokowany przy krawędzi launcher asystenta wystaje na tyle, by było widać jedno oko. Nic z tego się nie rusza, gdy ruch jest ograniczony.

Osadzeni agenci mają tę samą twarz. Wgrane zdjęcia pozostają bez zmian. Nowe zdjęcia agentów startowych należą do tej samej rodziny; istniejące zapisane obrazy nie są automatycznie zastępowane.

Ustawienia czatu pokazują Browser i Work on przed Permissions. Powiadomienia rozmowy
i połączenia kont pozostają pod kontrolkami uprawnień.

Ustawienia chatu mają stały nagłówek i przycisk zamknięcia nad przewijaną zawartością. Ikony informacji objaśniają model, Browser, Work on i tryby uprawnień; opis wybranego trybu pozostaje widoczny. W **Knowledge bases → Integrations** integracje i połączenia usług mają zwarte panele dopasowane do zawartości, z objaśnieniami pod ikonami informacji.

Agenci rozmowy są uporządkowani według ostatniej wiadomości lub uruchomienia głównego agenta, od najnowszego. Zwinięty pasek chatu zachowuje pełny rozmiar avatarów, nakłada maksymalnie trzy i ukrywa starszych uczestników; pełna lista pozostaje dostępna w podpowiedzi. Dopóki nie wiadomo, kto odpowiada w rozmowie, w miejscu awatara na pasku bocznym widać neutralne kółko.

Gdy **Zatwierdzaj wszystko** (Approve everything) jest niedostępne, ustawienia chatu rozróżniają brak uprawnienia do zatwierdzania i politykę organizacji wyłączającą stałą zgodę. Osoba z uprawnieniem do zatwierdzania otrzymuje odnośnik do **Budżetu i zatwierdzeń**, gdzie może jawnie zmienić tę politykę. Chat nie zmienia polityki organizacji automatycznie.

Pole wiadomości pokazuje aktywny tryb zatwierdzania obok agenta przy każdej szerokości, więc zatwierdzenia są zawsze na widoku, a nie w menu. Kliknij go, aby zmienić zapisany tryb przed wysłaniem. Obowiązują te same uprawnienia i polityka organizacji co w Chat controls. Automatycznie zatwierdzone wywołania zachowują zatwierdzone wpisy audytowe; tylko rzeczywiście oczekujące wywołania pokazują prośby o decyzję.

Na telefonie okna dialogowe otwierają się jako arkusze od dołu na całą szerokość, z uchwytem u góry, i nie ustawiają fokusu na polu tekstowym, więc klawiatura pojawia się dopiero po stuknięciu w pole. Zwarte nagłówki mieszczą tytuł i akcje w jednym wierszu, gdy jest na to miejsce. Opis pliku Context rozwija się z paska edytora.

Kontekstowe udostępnianie otwiera się przy dolnej krawędzi telefonu i mieści nad klawiaturą. Nagłówek pozostaje widoczny podczas przewijania treści. Mobilna lista rozmów pozwala zmienić tytuł w miejscu, a udostępnianie zastępuje zawartość listy; **Wstecz** ją przywraca. Wyszukiwanie tymczasowo zastępuje listę. Escape anuluje zmianę tytułu, zanim zamknie listę. Przyciski na telefonie mają rozmiar z desktopu, a dotyk przejmuje niewidoczny pierścień 44 px wokół każdego z nich; pola i selecty mają 40 px wysokości, a tekst w polach ma 16 px. Wyszukiwarka poleceń zachowuje widoczne pole i przycisk zamknięcia podczas przewijania wyników.

Pola wyszukiwania w katalogach pozostają widoczne i dostępne podczas ładowania list; odczyt nie usuwa wpisanego filtra. Gdy na stronie nowego czatu ładują się Inbox i podpowiedzi, oba pokazują szkielety w docelowym rozmiarze, a pusty lub ukryty Inbox zostawia miejsce swojej linijki nad polem wiadomości, więc powitanie i pole wiadomości się nie przesuwają.

Na telefonie główne akcje strony pozostają widoczne, a drugorzędne polecenia rozwija przycisk **Więcej akcji strony**, ostatni w wierszu. Długie opisy stron są przycinane do dwóch linii, okres dashboardu staje się przyciskiem kalendarza w wierszu zakładek, a wiersze tabel tracą kolumnę zaznaczania, zachowując przycisk otwierania rekordu. Filtry Inbox i format tabeli wybiera się selectem. Ustawienia osobiste i administracja wdrożeniem otwierają na telefonie menu sekcji z krótkimi opisami. Plik projektu lub workspace otwiera czytnik na pełnym ekranie, a strzałka wstecz wraca do folderów. Edytor kroku workflow pokazuje jeden wybrany panel: ustawienia, wejście albo wynik. Przełączanie zachowuje edycję; desktop nadal pokazuje panele obok siebie.

Pola Markdown i edytory plików zostają na stronie i nie mają osobnego powiększonego widoku; długa notatka na canvasie workflow przewija się w swojej karcie. Opis i kategorię skilla można rozwinąć nad edytorem. Pole wiadomości na czacie zajmuje mniej miejsca i ogranicza wysokość długiego szkicu do dostępnej wysokości ekranu. Otwarcie nawigacji ustawia focus na panelu, a Tab nadal przechodzi do jego kontrolek. Na telefonie canvas workflow otwiera się z całym przepływem w widoku i startuje z ukrytą minimapą.

Każde jawne kliknięcie **Nowy czat** (New chat) ponownie ustawia fokus w edytorze, także przy pustym szkicu; nadanie rozmowie identyfikatora podczas pisania nie żąda ponownego fokusu.

Na telefonie edytory skilli i contextu chowają opis, kategorię i zarządzanie plikami podczas pisania. Jeden przycisk przełącza źródło i podgląd. Apps ma pływające przyciski powrotu i opcji; opcje rozwijają tytuł, wersję, motyw i udostępnianie.

Nagłówki korzystają z odstępów otaczającego układu bez ich podwajania. Karty, wiersze panelu bocznego, zakładki i puste stany mają mniejsze odstępy na komputerze, a kontrolki zachowują większe obszary dotykowe.

Przyciski drugorzędne i filtry mają wspólne, wyraźniejsze wypełnienie, kontrastowe etykiety oraz czytelne stany najechania, naciśnięcia i otwarcia. Wybór modelu w chacie korzysta z tego samego stylu przycisku.

Ustawienia osobiste mają poziome zakładki na komputerze i menu sekcji na telefonie. Objaśnienia otwierają się pod przyciskami informacji; wymagania pól, błędy walidacji i ostrzeżenia przy usuwaniu pozostają widoczne. Konto zawiera zmianę hasła i aktywne sesje.

Tytuły rozmów są pierwszą linią listy czatów, z nazwami agentów i aktywnością poniżej. Wyszukiwanie, filtry, tablica i Nowy czat dzielą nagłówek. Akcje wiersza pojawiają się nad jego końcem, gdy wskazuje go kursor lub ma fokus, więc poza tym tytuł ma pełną szerokość. Filtry nagłówka otwierają się pod przyciskiem. Zwinięta do szyny lista zostawia nad twarzami tylko **Nowy czat**; wyszukiwanie, filtry i tablica wracają po jej rozwinięciu. Powitanie w głównym czacie pokazuje aktywnego agenta.

Gdy lista rozmów ma wolne miejsce, rozwija kolejne starsze grupy dat aż do zapełnienia panelu. Grupy projektów również respektują zapisane wybory: ręcznie zwinięta grupa pozostaje zwinięta, dopóki jej nie rozwiniesz, także po zmianie aktywnej rozmowy.

Pola profilu mieszczą się w jednym wierszu, gdy jest miejsce.

Strony ustawień zapisują się przez jeden pasek u dołu kolumny ustawień, widoczny tylko wtedy, gdy coś jest niezapisane: **Niezapisane zmiany** (Unsaved changes), **Odrzuć** (Discard) i **Zapisz** (Save). Na stronie z kilkoma formularzami, takiej jak Profil czy AI i usługi, **Zapisz** zapisuje zmienione formularze po kolei i zatrzymuje się na pierwszym odrzuconym, który zachowuje swój szkic. Kontrolki, które działają od razu po zmianie, nie trafiają do paska. Klucz APNs, **Zmień hasło** (Update password), edytor poleceń slash, katalog konsoli i edytory ról mają własne przyciski.

Karta możliwości ma jeden obszar otwierający ustawienia i osobny przełącznik włączenia. W panelu ustawień przykłady są pod ikoną informacji, zamiast powtarzanej ilustracji z galerii.

Okna kategorii szablonów dopasowują się do zawartości; wybranie branży agenta lub umiejętności otwiera większą bibliotekę. Na telefonie wybór wyglądu ma postać zwartych wierszy z miniaturami.

Instrukcje agentów i projektów mają jeden zwarty pasek z tytułem, pomocą oraz przełączaniem źródła i podglądu. Zmienne promptu są początkowo zwinięte z podsumowaniem konfiguracji; rozwijanie i zwijanie sekcji zachowuje szkic. Edytory tekstu i plików zachowują równe marginesy na telefonie. Pola tekstowe na telefonie używają większej czcionki bez powiększania pól na komputerze.

Na telefonie fokus w polu wiadomości przełącza czat w zwarty wiersz pisania z załącznikami i wysyłaniem. Wybór agenta oraz głos pozostają dostępne pod **+**. Powitanie i sugestie połączeń chowają się na czas pisania, a menu uzupełniania mieści się w dostępnej wysokości. Przejście z tekstu na Wyślij zachowuje stabilny układ.

Wejście do głównego czatu ustawia fokus w polu wiadomości, gdy tylko można w nim pisać, także jeśli podczas łączenia fokus pozostał na przycisku nawigacji. Kontrolka świadomie użyta podczas łączenia zachowuje fokus.

Na telefonie stuknij **Odpowiedz** pod ostatnią odpowiedzią lub przytrzymaj miejsce obok wiadomości, by otworzyć jej akcje. Zobacz [Reakcje i akcje wiadomości](#reactions). Na komputerze najedź kursorem na wiadomość, by zobaczyć jej akcje.

W podglądzie HTML ścieżki względne do obrazów zaczynają się w folderze pliku HTML. Obrazy wczytują się zgodnie z Twoimi uprawnieniami. Jeśli brakuje obrazu, reszta strony pozostaje widoczna.

Importy CSS, obrazy i fonty w podglądzie są rozwiązywane względem arkusza przez ten sam autoryzowany dostęp do plików. Podgląd dopuszcza cztery zagnieżdżone poziomy, 64 zasoby, 8 MiB wejściowych zasobów i 16 MiB rozwiniętego wyniku. Skróty plików zachowują konwersację lub folder z chwili wykonania tury, zapisane z jej osią czasu. Zmiana Work on nie przekierowuje skrótów. Starsze tury bez zapisanego źródła nie otrzymują zgadywanych linków. Otwarcie lokalnego pliku nadal wymaga aktualnej zgody na folder.

Metadane linków do plików zapisują dla lokalnych tur tylko niejawny identyfikator źródła. Powiązanie z folderem pozostaje na komputerze inicjującym, w zakresie konta i organizacji; inni uczestnicy i komputery nie mogą rozwiązać tych linków. Starsze źródła zawierające lokalną ścieżkę są pomijane przy odczycie zapisanych tur.

**Mapa** (Visual map) w builderze agenta dopasowuje całą konfigurację po otwarciu i zmianie rozmiaru obszaru. **Zresetuj widok** (Reset view) ponownie dopasowuje mapę po przesunięciu lub przybliżeniu. Duże grupy pokazują sześć elementów i liczbę pozostałych; wybierz grupę, aby otworzyć pełną, przewijaną listę. Minimapa workflow pokazuje cały graf i pozwala przejść do innego miejsca bez zmiany przybliżenia.

Panel testowania w builderze można rozwinąć na cały obszar bez resetowania rozmowy ani niewysłanego tekstu. Porównanie dwóch wersji automatycznie otwiera ten widok; przycisk pełnego ekranu lub Escape przywraca builder. Wybór wersji ma osobny wiersz, dzięki czemu kontrolki testu mieszczą się w wąskim panelu. Na telefonie przełączaj porównywane chaty przyciskami wersji; obie rozmowy nadal działają i zachowują szkice. Wspólny prompt nadal trafia do obu naraz.

Usunięcie jednej rzeczy z listy, na przykład dokumentu, czatu, rutyny albo komentarza, nie wymaga potwierdzenia. Jej wiersz zmienia się na cztery sekundy w **Cofnij** (Undo), a usunięcie jest wysyłane dopiero potem albo od razu, gdy zamkniesz stronę. Usunięcia o większym zasięgu, takie jak organizacja, agent, członek czy klucz w sejfie, nadal wymagają potwierdzenia.

Nawigacja zachowuje wspólne układy stron bez wygaszania treści ani animowania statycznych sekcji ustawień przy wejściu. Górny pasek postępu obejmuje też przejścia uruchamiane przyciskami akcji. Podkreślenie zakładek przesuwa się między rzeczywistymi etykietami; ograniczony ruch pozostawia je statyczne. Widżety czekają na zapisany układ, strony zależne od uprawnień na ich odczyt, a listy administracyjne zaczynają od ładowania zamiast twierdzić, że są puste. Filtry grup i autorów Apps rezerwują miejsce podczas ładowania.

Na telefonach wysłane wiadomości zatrzymują się poniżej pływających przycisków czatu, dzięki czemu avatar użytkownika pozostaje widoczny. Początek rozmowy i miejsce rezerwowane na odpowiedź uwzględniają ten sam odstęp pod przyciskami; desktop i osadzone czaty zachowują mniejszy odstęp.

Domyślni agenci kończą jednorazowe zadanie bez przedłużania odpowiedzi pytaniem o opcjonalną automatyzację. Pytania służą decyzjom potrzebnym do bieżącego zadania albo automatyzacji, o którą użytkownik prosi lub którą akceptuje. Opcjonalne karty konfiguracji pozostają propozycjami, które nie blokują zakończenia.

Przycisk źródeł pod odpowiedzią przełącza panel Sources obok rozmowy, na telefonie na pełną szerokość. Ponowne kliknięcie zamyka panel, a wybór innej odpowiedzi zmienia jego źródła. Cytat otwiera panel i wskazuje cytowany fragment. Karty przeglądarki również przełączają swój panel boczny; wybór karty wewnątrz panelu pozostawia go otwartym. Files i Sources dzielą boczny obszar: otwarcie jednego zastępuje drugi. Źródła internetowe używają favicon witryny pobieranej bez nagłówka Referer lub znanego logo usługi; globus pozostaje, gdy ikona jest niedostępna. Źródła z bazy wiedzy zachowują ikony plików i podgląd oryginalnego dokumentu.

Linki internetowe w odpowiedzi korzystają z tych samych favicon niezależnie od połączeń MCP. Ikony nieznanych stron przechodzą przez proxy konsoli i stały serwis ikon DuckDuckGo. Serwis otrzymuje tylko nazwę hosta, bez cookies i adresu IP czytelnika, ścieżki ani parametrów URL. Proxy odrzuca przekierowania, obrazy inne niż rastrowe i ikony ponad 64 KiB; limit czasu wynosi trzy sekundy. Brak lub niedostępność ikony zastępuje globus. Widoki transkrypcji z wyłączonym ładowaniem obrazów nie pobierają też ikon nieznanych stron.

Nieudany run pokazuje błąd oddzielnie od odpowiedzi agenta, poza zwijanymi narzędziami, także po odświeżeniu rozmowy. Filtr treści dostawcy ma osobne wyjaśnienie; surowe odpowiedzi dostawcy i nieznane historyczne komunikaty błędów nie są kopiowane do udostępnianych transkrypcji. Częściowe wyniki pozostają dostępne, a nieudana praca nie jest oznaczana jako ukończona.

Załączniki pozostają wewnątrz pola wiadomości w jednym przewijanym wierszu. Bezpieczne obrazy mają lokalną miniaturę podczas wysyłania; trwające wysyłanie wskazuje animowany wskaźnik bez wymyślonego procentu. Podkreślenia kart i zaznaczenia segmentów płynnie przechodzą między opcjami; przy ograniczeniu animacji zmiana jest natychmiastowa.

W polu wiadomości wpisz `-`, `*` lub `1.`, a potem spację. **Shift+Enter** dodaje kolejny punkt listy, a **Tab** i **Shift+Tab** zmieniają wcięcie. W pustym punkcie **Backspace** lub **Shift+Enter** kończy listę. **Enter** wysyła wiadomość w formacie Markdown. Aby włączyć kolorowanie składni podczas pisania, zacznij blok kodu od trzech znaków grawisu i nazwy języka, np. `python`.

Dopóki nie wybierzesz odbiorcy, przycisk wysyłania pozostaje nieaktywny i możesz dalej edytować szkic. Wybierz agenta lub proces, aby go wysłać. W pustym polu wiadomości **Cmd+Z** lub **Ctrl+Z** przywraca ostatnio usunięty tekst z tego czatu. Wysłane pliki pozostają przy pierwotnej wiadomości.

Jeśli lista agentów się nie wczyta, otwórz menu wyboru i spróbuj ponownie. Gdy odświeżanie się nie uda, wybrany agent pozostaje bez zmian. Po udzieleniu odpowiedzi na karcie pytania widać nazwy wybranych opcji. Długie odpowiedzi zawijają się w obrębie karty.

Nowy czat pokazuje do czterech promptów bieżącego agenta pod polem wiadomości lub dwa nad nim na telefonie. Kliknięcie dodaje prompt do edytowalnego szkicu. Pisanie ukrywa propozycje bez przesuwania pola wiadomości; wyczyszczenie szkicu je przywraca. Fokus w pustym polu pozostawia widoczną stałą wskazówkę o komendach `/` i zasobach `@`. Zatwierdzenie znaku za pomocą IME nie wysyła wiadomości.

Osoby, które mogą decydować wyłącznie o własnych wywołaniach platformy, przechodzą do nich przez Inbox. Skrzynka i kolejki zatwierdzeń od razu korzystają z pamięci podręcznej podczas nawigacji; dane pozostają świeże przez 30 sekund, a nieużywane wpisy są przechowywane przez 30 minut. Błąd odświeżania zostawia zapisane elementy w linijce nowego czatu, ze znakiem ponowienia. Zmiana konta lub organizacji nadal czyści pamięć podręczną.

Główny czat ma szerokie pole wiadomości. Biblioteka modeli pokazuje najpierw podłączonych dostawców, z logotypami i nazwami od wielkiej litery, z jedną listą Models i osobną zakładką konta lub klucza. Kliknięcie modelu od razu go wybiera. Brakujące poświadczenia można dodać w formularzach Vaulta z poziomu wyboru modelu, również dla dostawców wymagających kilku pól; nadal obowiązują dotychczasowe uprawnienia i walidacja modeli. Mikrofon i przycisk wysyłania płynnie zmieniają stan podczas pisania.

Wyszukiwanie rozmów obejmuje tytuły i indeksowaną treść wiadomości, także w dostępnych archiwach. Wyniki pokazują fragmenty tekstu, podświetlenia i liczbę pasujących wiadomości. Strzałki i Enter pozwalają otworzyć wynik. Błąd wyszukiwania ma przycisk ponowienia zamiast udawać brak wyników.

## Wygląd i zachowanie konsoli { #console-experience }

Administrator instalacji wybiera dostępność w **menu konta → Administracja → Instalacja → Wygląd i nazwa**. Administrator organizacji ustawia wartości początkowe w jej ustawieniach **AI i usługi**. Każdy członek może je zmienić w **Ustawienia → Profil**, tylko dla bieżącego obszaru roboczego. **Podgląd skrzynki**, **Propozycje wiadomości**, **Powitanie** i **Podpowiedzi funkcji** są niezależne. Element wyłączony dla instalacji pozostaje niedostępny; członek może natomiast zmienić ustawienie domyślne organizacji. Motyw, styl i język nadal dotyczą całego konta.

Ukrycie podglądu skrzynki pozostawia dostęp do pełnej skrzynki i kolejki zgód. Podpowiedzi funkcji obejmują ogólne opisy funkcji oraz wskazówkę `/` i `@`; niezbędne etykiety pól i dymki pozostają dostępne. Ustawienia zmieniają prezentację, nie uprawnienia do zasobów ani zachowanie agentów.

**Przypomnienia o konfiguracji** mają tę samą hierarchię: dostępność instalacji, ustawienia organizacji i wybór osoby. Możesz zdecydować, czy się pojawiają i czy odroczenie trwa 1, 3 lub 7 dni. Domyślnie to jeden dzień. Serwer oblicza termin powrotu dla tego członkostwa; nie tworzy harmonogramu powiadomień ani udanego zadania. Po wyłączeniu przypomnień ręczny link do konfiguracji pozostaje w Profilu.

Ustawienia instalacji mają też opcjonalny termin **Wygaśnięcia ogłoszenia**. Po tym terminie serwer przestaje zwracać ogłoszenie, a otwarte strony otrzymują zmianę podczas zwykłego odpytywania o komunikaty. **Planowany koniec prac** to wyłącznie informacja: nie otwiera automatycznie aplikacji. Tryb konserwacji kończy administrator. Pola dat pokazują strefę urządzenia i zapisują daty ze strefą w UTC.

Administracja jest dostępna w menu konta. Jej ustawienia używają wspólnych zakładek i zachowują draft podczas przełączania sekcji. Pamięć i Notatki wypełniają pozostały obszar, przewijają własne wiersze i zachowują stopkę **1 / 1**. Zwykły Architect używa tej samej rodziny generowanych portretów co inni agenci; własne przesłane obrazy pozostają zachowane. Widoki skrzynki współdzielą wygląd wierszy, a przeciąganie Kanbana pokazuje rzeczywistą kartę. Późniejsze kroki konfiguracji zachowują spójny układ nagłówka, formularza i ilustracji; kontynuacja niezmienionego profilu nie zgłasza zapisu.

### Menu i podpowiedzi produktowe { #console-presentation }

W **Admin → Deployment → Tożsamość → Dostępność konsoli** operator wybiera sekcje menu i opcjonalne podpowiedzi dostępne dla organizacji. Organizacja ustawia **Konsolę dla każdej roli** w **AI i usługi**: wybiera wbudowaną rolę, zmienia menu, sprawdza podgląd i zapisuje. **Prosty asystent** wybiera Chat, Inbox, Projekty i Dokumenty. To opcjonalny preset, a nie nowa konfiguracja obecnych kont.

W edytorze roli opcja **Szukaj → Ustawienia** określa, czy strony ustawień osobistych pojawiają się w wynikach wyszukiwania. **Prosty asystent** pozostawia tę opcję wyłączoną. Użytkownicy nadal mogą otworzyć Ustawienia z menu konta.

Użytkownik może zawęzić ten wybór w **Ustawienia → Profil → Moje menu**. Edytor ma **Korzystam** (Use), **Buduję** (Build) i **Administruję** (Administer) jako jeden wybór nad listą - to role, o które pyta krok wyboru roli w onboardingu, i dają to samo menu. **Korzystam** zostawia Przegląd, Czat, Inbox, Projekty, Aplikacje i Dokumenty. **Buduję** to domyślne menu organizacji: wybór odziedziczony, który podąża za organizacją i deploymentem, gdy te się zmieniają. **Administruję**, dostępne dla osób z uprawnieniem do ustawień organizacji, zapisuje każdą stronę udostępnioną przez organizację jako własną listę.

Edytor nie ma własnego podglądu: wynikiem jest sidebar obok. Wypisuje sekcje w jednej kolumnie, z góry na dół jak sidebar, który edytuje, w stopce zostawia tylko Odrzuć i Zapisz, a na telefonie otwiera się jako arkusz od dołu.

**Wiedza**, **Monitorowanie** i **Połączenia** są na początku zwinięte pod swoimi nagłówkami; nagłówek rozwija i zwija swoje strony, a sekcja ze stroną, na której jesteś, jest zawsze otwarta. Pusta lista celowo ukrywa wszystkie główne pozycje. Strony, które organizacja udostępnia, a wybór ukrywa, zostają o jedno kliknięcie dalej pod **Więcej**, ostatnim wierszem sidebara: otwiera się obok sidebara i obejmuje tylko strony, które ta osoba może otworzyć, pod nagłówkami pełnego sidebara, na zwiniętym pasku to ikona z nazwą w podpowiedzi, pojawia się też w szufladzie na telefonie i znika, gdy nic nie jest ukryte.

Zmiany menu wymagają **Zapisu**, a opuszczenie strony z niezapisanym wyborem wyświetla ostrzeżenie. Ustawienia konta, przełączanie organizacji i dostęp administratora pozostają osiągalne. Ukrycie strony nie odbiera uprawnień: uprawniona osoba nadal otworzy jej URL. Zwykłe sprawdzenie uprawnień działa po filtrowaniu widoku.

Podgląd roli pokazuje menu z uwzględnieniem uprawnień tej roli oraz administratora. **Otwórz podgląd konsoli** pokazuje również dostępne karty dashboardu, ograniczenia katalogów i widoczność komunikatów. Korzysta z bieżącego szkicu menu oraz zapisanych ustawień roli, przed osobistymi wyborami członka. Karty są zastępcze: podgląd nie działa w imieniu innej osoby i nie wczytuje jej prywatnych danych. Liczby w katalogach to górne granice przed sprawdzeniem połączonych serwerów, zainstalowanych Skills i uprawnień do zasobów, a nie aktualne sumy katalogów.

**Podpowiedzi produktowe** osobno sterują zaproszeniem do aplikacji desktopowej i automatycznymi informacjami o wydaniach oraz instalacji na telefonie, na poziomie deploymentu, organizacji i członkostwa. Wybór osobisty nie omija nadrzędnych ograniczeń. Komunikaty o konserwacji, dostępności usługi i bezpieczeństwie działają jak dotychczas; ukrycie zaproszenia nie wyłącza zainstalowanej aplikacji.

### Katalogi i dashboardy ról { #console-catalogs }

**Konsola dla każdej roli** obejmuje również galerie MCP i Skills. Można wybrać wszystkie dostępne pozycje, jawną listę dozwolonych albo tylko serwery podłączone przez organizację / widoczne zainstalowane Skills. Ograniczenia galerii organizacji dotyczą ról bez zarządzania katalogiem; zarządzających nadal ograniczają ustawienia wdrożenia i własne. Użytkownik zawęża swoje galerie w **Ustawienia → Profil → Katalogi**. Pusta lista celowo nie udostępnia pozycji.

Ograniczenia katalogu zmieniają odkrywanie funkcji, nie uprawnienia narzędzi. Istniejące dostępne konta pozostają obsługiwane w **Połączone**, a powiązania opublikowanych agentów zachowują dotychczasowe kontrole dostępu. Serwer filtruje wyniki przed liczeniem i stronicowaniem. Prywatna kopia Skill innej osoby nie jest pokazywana jako zainstalowana komuś bez dostępu. Odświeżenie polityki konsoli unieważnia pamięć podręczną galerii.

Aby ustawić **Domyślny dashboard** roli, najpierw ułóż i zapisz własny dashboard, a następnie skopiuj go w ustawieniach roli. Przejrzyj podgląd samego układu i osobno zapisz. Przed udostępnieniem usuń filtry przypięte do konkretnej osoby lub agenta. Zapobiega to rozprowadzaniu prywatnych identyfikatorów w ustawieniach organizacji. Układ zachowuje obsługiwane szerokości, sekcje i opcje prezentacji; nie kopiuje wektorów ani danych widżetów.

Skonfigurowany układ roli staje się jej stroną główną. Własny zapisany układ użytkownika ma pierwszeństwo, również celowo pusty. Reset własnego układu ponownie dziedziczy ustawienie roli. Brak ustawienia roli zachowuje standardową stronę główną. Uprawnienia widżetów są sprawdzane na końcu dla każdej osoby. Nieudany odczyt układu lub polityki pokazuje błąd i ponowienie zamiast chwilowo wyświetlać inny układ.

### Koszty w chacie { #chat-cost-visibility }

**Koszty w chacie** mają ściślejszą hierarchię: dostępność w deploymencie → odbiorcy w organizacji → wybór użytkownika. Deployment może ukryć koszty w całym chacie. W ustawieniach **AI i usługi** organizacji wybierz **Wszyscy** (domyślnie), **Osoby z dostępem do wydatków** (`budgets:manage` lub `runs:view`) albo **Nikt w chacie**. W **Ustawienia → Profil** użytkownik może ukryć koszty u siebie, ale nie może obejść nadrzędnego ograniczenia.

Reguła obejmuje ceny odpowiedzi, koszty delegacji, sumy rozmów i procent wykorzystanego budgetu, także w zapisanej historii, streamie po ponownym połączeniu, współdzielonych chatach i kontynuacjach Q&A. Ukryte metadane finansowe nie trafiają do odpowiedzi API chatu; odczyty tokenów i kontekstu pozostają dostępne. Reguła nie zmienia tekstu odpowiedzi agenta ani dowolnych wyników narzędzi. Księgowanie i egzekwowanie budgetów działają bez zmian. Koszty w Activity i dashboardzie zachowują własne uprawnienia.

## Dashboard { #the-dashboard }

Strona startowa odpowiada na pytanie "co się dzieje" bez otwierania pięciu stron. To
siatka kart, którą układasz sam.

Istnieje sześćdziesiąt sześć kart. Nie zobaczysz wszystkich: **karta jest bramkowana
uprawnieniem, którego wymagają jej dane**, więc karta, której nie możesz odczytać, nigdy
się nie montuje, a jej zapytania nigdy nie wychodzą. Twoje własne powiadomienia, niżej,
wymagają tylko tego, żebyś był zalogowany.

Zakładki na górze mówią, czyj to dashboard, i oferują tylko widoki, które możesz otworzyć.
Każdy zaczyna od widoku **Ja** (Me):

| Widok | Pokazuje |
| --- | --- |
| **Ja** | To, co czeka na Ciebie, z odpowiedzią w wierszu; dzisiejsze zadania i wydarzenia; najnowsze wyniki, czaty, agentów, aplikacje i tabele; Twoje liczby |
| **Organizacja** | Runy, wyniki i koszty na jednym wykresie, to, co wymaga uwagi, agentów i ludzi z największą liczbą runów, koszty, kiedy pracują agenci, gdzie zaczyna się praca, ostatnie aplikacje i tabele |
| **Grupa** | To samo dla członków jednej [grupy](departments.md). Grupę wybierasz obok zakładek |
| **Wdrożenie** | Tylko dla [admina deploymentu](permissions.md): zadania w tle, usługi, najbardziej zajęte organizacje i sumy ze wszystkich |

**Czeka na Ciebie** (Waiting for you) zbiera zgody na narzędzia, pytania, kroki workflow i
sugestie. Odpowiadasz w wierszu, a **Cofnij** (Undo) przez kilka sekund wycofuje odpowiedź. Wywołanie z
kilkoma krótkimi wartościami pokazuje je w jednej linii; dłuższe pokazuje całą prośbę,
zanim da się ją zatwierdzić. Karta trzyma się tych samych uprawnień co [Inbox](governance.md#approvals).

**Dzisiaj** (Today) odhacza Twoje zadania i dodaje nowe; odhaczone zadanie zostaje na swoim
miejscu, więc drugie kliknięcie je przywraca.

### Zanim pojawią się dane { #dashboard-start }

Dopóki nic nie uruchomisz, widok **Ja** otwiera karta **Pierwsze kroki** (Get started):
zacznij czat, opowiedz agentom o sobie, podłącz usługę, ustaw rutynę, zbuduj agenta. Każdy
krok jest odhaczany na podstawie tego, co istnieje, gdziekolwiek go zrobiono, i widzisz
tylko kroki, które możesz wykonać. **Ukryj** (Hide) chowa kartę. Obok są agenci do
wypróbowania i po jednej wskazówce; zamknięta wskazówka znika w tej przeglądarce.
Organizacja albo grupa, w której nikt jeszcze nic nie uruchomił, mówi to raz i pokazuje,
co jest gotowe do użycia.

Karta z kilkoma wierszami zachowuje swój rozmiar: pokazuje to, co jest, następny krok,
który możesz wykonać, i zarys miejsca na kolejne. Karta bez danych w wybranym okresie
proponuje dłuższy. Karta, której nie udało się odczytać, mówi o tym i daje **Spróbuj
ponownie** (Try again); błąd nigdy nie wygląda jak pusta karta.

### Karty w katalogu { #dashboard-catalog }

Reszta czeka pod **Dostosuj → Dodaj widget** (Customize → Add widget), w grupach z
wyszukiwarką: między innymi integracje, kanały, rutyny, synchronizacja wiedzy, działy,
członkowie, sandboxy i karty jakości.

**Runy na tych kartach to praca wykonana przez agentów**: czaty i wywołania API, ale też
rutyny, obserwacje, kolumny tabel i kroki workflow. Ewaluacje się nie liczą. Nie liczy
się też **praca platformy** (Platform work): to, co platforma robi dla ludzi sama, na
przykład przygotowuje nocne sugestie, porządkuje ich pamięć i podpowiada kolejne pytania,
oraz sprawdzenia obserwacji, które nic nie znalazły. Jedno i drugie nadal kosztuje, więc
**Wydatki** (Spend) wymieniają je obok innych części rachunku. Słupki na tej karcie
pokazują, ile policzył każdy dostawca modeli za wszystko w tym okresie poza indeksowaniem,
także za ewaluacje i pracę platformy. Dla organizacji i dla grupy są to kwoty z tabeli
**Według dostawcy** (By provider) w **Aktywność → Wydatki**.

**Co to jest?** (What is this?), na tej karcie i w **Wydatkach** w Aktywności, objaśnia każdą
część: czym jest, co ją uruchamia i gdzie ją zobaczyć albo ograniczyć. Kwoty mają dwa
miejsca po przecinku, a cztery tylko poniżej jednego centa.

Nieudana praca platformy nie trafia do ostatnich błędów i nie oznacza agenta jako
wymagającego uwagi: aby ją zobaczyć, wybierz **Pokaż je** w **Aktywności**. W widoku
**Ja** runy to te uruchomione przez ciebie, a koszt obejmuje wszystko, co powstało w twoim
imieniu.

Linia pod powitaniem w widoku **Ja** mówi, ile razy agenty zostały uruchomione przez ciebie.
Runy, które wystartowały automatycznie w twoim imieniu, na przykład rutyn i obserwacji, są
policzone osobno. Mając `runs:view`, otworzysz jedne i drugie w **Aktywności** linkiem
**Pokaż wszystkie** (See all).

**Link z karty do Aktywności otwiera runy, które karta policzyła**, także **Zobacz
wszystko** (See all): ten sam okres, ten sam rodzaj pracy, a w widoku **Grupa** ta sama
grupa. Karta zawężona do osoby otwiera to, co ta osoba uruchomiła sama. Karta zawężona
do agenta otwiera całą jego pracę, więc na liście jest też to, co zrobił dla innych
agentów. **Aktywne osoby** (Active people) i **Kto z tego korzysta** (Who is using it)
otwierają tylko to, co ludzie uruchomili sami, także po zawężeniu do agenta.

**Ostatnie niepowodzenia** (Recent failures) pokazują też ewaluacje i własnych agentów
platformy, tak samo jak strona, którą otwierają. **Wydatki** (Spend) otwierają
**Aktywność → Wydatki**, gdzie można wybrać grupę, ale nie jednego agenta ani jedną
osobę.

**Kto z tego korzysta** (Who is using it) wymienia osoby, które same użyły agenta, i mówi,
kiedy zrobiły to ostatnio. Nazwisko otwiera runy, które karta policzyła, czyli te, które
ta osoba uruchomiła sama. Pod kosztem osoby widać, ile kosztowała praca platformy dla
niej. Linia pod listą mówi, ile osób nie używało agentów, chociaż coś dla nich zrobiono, i
ile ta praca kosztowała. Prowadzi do **Aktywność → Wydatki → Według osoby**, gdzie te
osoby są wymienione. Te same liczby podaje API: zobacz,
[co pokazują agregaty dashboardu](governance.md#what-the-dashboards-aggregates-show).

**Agenci: używani i zapomniani** (Agents: adopted and forgotten) wymienia opublikowanych
agentów, którzy w tym okresie nic nie zrobili. Pomija agenta, na którym działa czyjaś
włączona obserwacja, oraz **AgenticOS**, pod którym zapisywane są nocne sugestie.
Na dashboardzie grupy wymienia agentów, którzy nic nie zrobili dla osób z tej grupy.

Karta **Wyniki zatwierdzeń (Approval outcomes)** czeka w katalogu, dla każdego, kto może
oglądać workflow. Pokazuje, jak ludzie rozstrzygali [kroki zatwierdzenia](workflows.md#running-a-workflow),
o które pytały workflow w danym okresie. Pokazuje odsetek zatwierdzonych bez zmian,
poprawki i medianę ich zmiany, czas do decyzji oraz pięć workflow z największą liczbą
próśb. Jest pusta, gdy w okresie ustawionym na dashboardzie nie padła żadna prośba.

Karta **Logi workflow (Workflow logs)** też czeka w katalogu, dla każdego, kto może
oglądać workflow. Pokazuje najnowsze wpisy, które [Quick Logi](workflows.md#the-logs-page)
workflow, które możesz oglądać, zapisały w prawdziwych runach, oraz ile wpisów doszło
w ciągu ostatnich 24 godzin, w tym błędów. Wpis prowadzi do swojego runu, a nazwa
workflow do jego strony Logs. Jest pusta, dopóki nie uruchomi się krok z Quick Logiem,
i nie zważa na okres ustawiony na dashboardzie.

Wykresy w czasie same dobierają krok. Odcinek od pierwszego runu w okresie do
teraz jest rysowany w najwyżej 48 punktach, najdrobniejszym krokiem, który się
mieści - minuta, pięć, piętnaście, godzina, trzy albo sześć godzin, dzień,
tydzień - więc runy z jednego popołudnia czyta się w minutach, a kwartał w
tygodniach, zamiast jednego skoku przy prawej krawędzi.

### Zmiana układu { #rearranging-it }

**Dostosuj** (Customize) układa stronę na samych kartach. Przeciągnij kartę, żeby ją
przenieść, pociągnij za róg, żeby zmienić szerokość, albo otwórz jej ustawienia, żeby ją
przesunąć, poszerzyć lub usunąć. Zależnie od karty ustawienia mają też jej własny okres,
jednego agenta, jedną osobę albo inny sposób pokazania. Karta zajmuje jedną trzecią, połowę,
dwie trzecie albo całą szerokość; wysokość wynika z zawartości. **Dodaj sekcję** (Add
section) wstawia między karty nagłówek, który można zwinąć. Na telefonie te same ustawienia
otwierają się pod kartą na liście.

**Dodaj widget** (Add widget) pokazuje każdą kartę tak, jak będzie wyglądać. Naciśnij kartę,
żeby ją dodać, i jeszcze raz, żeby ją cofnąć. **Zapisz** (Save) zachowuje układ, a
**Anuluj** (Cancel) zostawia stronę bez zmian.

Układ jest **twój**, w organizacji, w której jesteś, więc zmieniając go, nie zmieniasz
strony nikomu innemu. Każdy widok ma własny. Wszystkie grupy mają jeden wspólny układ, tylko
z kart, które da się zawęzić do grupy. Domyślny dashboard roli dotyczy widoku organizacji.

**Układy** (Layouts) zapisują układ pod nazwą, żeby mieć ich kilka i przełączać się między
nimi, zacząć od pustej strony albo wrócić do domyślnego. Zduplikowana nazwa zostaje
odrzucona, zamiast nadpisać układ, który chciałeś zachować.

!!! info "Bramka działa na końcu, na tym, co dostanie"

    Zapisany układ może zmieniać kolejność i ukrywać, ale nie może odsłaniać.
    Filtrowanie po uprawnieniach dzieje się po rozwiązaniu układu — niezależnie
    od tego, czy układ pochodzi z domyślnego, czy z twojego zapisanego.

## Twoi agenci w pasku bocznym { #agents-sidebar }

**Odkrywaj** (Explore) to pełna lista agentów, z którymi możesz rozmawiać, i opublikowanych aplikacji, które możesz otworzyć w tej organizacji: najpierw przypięte i ostatnio używane, potem agenci Twoich działów. Karty są podzielone na sekcje według rodzaju: agenci, aplikacje, projekty i tabele. Szukaj po nazwie albo opisz zadanie: gdy żadna karta nie zawiera tych słów obok siebie, lista pokazuje agentów, których nazwa, opis, tagi lub pierwsze wiadomości najlepiej do niego pasują. Gdy nic nie pasuje, zadanie możesz przekazać AgenticOS. **Filtry** zawężają listę po typie, dziale, kategorii lub tagu albo do tego, co udostępniono całej organizacji.

**Moje działy** korzystają z Twoich obecnych grup. Przypnij kartę, żeby dodać skrót w panelu bocznym. Przypięcia i ostatnie wybory dotyczą Twojego konta, organizacji i przeglądarki. Wybór agenta w czacie pokazuje najpierw przypiętych i ostatnio używanych agentów oraz przeszukuje nazwy, opisy i działy.

Sekcja **Agenci** w pasku bocznym czatu pokazuje agentów, którzy pracują dla ciebie: przypiętych, pięciu ostatnio używanych w ciągu dwóch tygodni, pięciu utworzonych i edytowanych przez ciebie w tym czasie (także szkice) i każdego agenta z runem w twoim imieniu. Najpierw ci, którzy najbardziej potrzebują uwagi: czekający na ciebie, potem czekający na kogoś innego, zatrzymani, pracujący, myślący, z nieotwartą odpowiedzią, a na końcu bezczynni.

Liczą się tylko twoje runy: czaty, które zacząłeś, rutyny i obserwacje, które utworzyłeś, oraz praca, którą agent zlecił w twoim imieniu. [Praca platformy](governance.md#what-the-dashboards-aggregates-show), na przykład podpowiedź kolejnego pytania albo porządkowanie twojej pamięci, nie sprawia, że agent wygląda na zajętego, zatrzymanego lub ostatnio używanego. Sprawdzenie obserwacji jest widoczne, dopóki trwa, a takie, które nic nie znalazło, nie zostawia tu potem śladu. Run współdzielonego agenta uruchomiony przez inną osobę widać na stronie agenta, nie tutaj.

Pokazuje każdego agenta, który pracuje, czeka, zatrzymał się lub ma gotową odpowiedź, każdego przypiętego, a poza nimi pierwszych trzech; reszta czeka pod **Więcej agentów: N**. Sekcja jest widoczna, gdy włączone jest **Grupuj chaty według projektu**; zwykła lista czatów jej nie pokazuje. Aby przenieść ją pod czaty, ukryć albo pokazać nad zwykłą listą, otwórz **Filtruj i sortuj → Układ**. Ta karta ukrywa też **Udostępnione Tobie** i wyłącza nagłówki dni. Jej nagłówek zwija ją jak grupy czatów pod nią, a wybór jest zapamiętywany razem z nimi.

Pierścień wokół twarzy pokazuje stan: łuk w kolorze agenta obraca się, gdy agent myśli lub używa narzędzia, bursztynowy pierścień oddycha, gdy czeka na twoją akceptację lub odpowiedź, ciemny pierścień zostaje, gdy się zatrzymał, a ptaszek siedzi w rogu, dopóki gotowa odpowiedź jest nieotwarta. Bezczynny agent nie ma nic wokół twarzy, a nieopublikowany szkic jest wyszarzony. Przy ograniczonym ruchu łuk jest nieruchomym pierścieniem. Sekcja pyta ponownie, gdy tura czatu się zaczyna lub kończy, więc pierścień od razu nadąża za twoimi czatami.

Gdy agent pracuje, po linii pod jego nazwą przesuwa się światło. Zwinięta do paska lista czatów zachowuje te twarze z pierścieniami nad czatami: najechanie na twarz pokazuje nazwę agenta i to, co robi, a kliknięcie otwiera to samo co jego wiersz. Linia pod nazwą mówi, o co run cię prosi albo co z niego wyszło:

| Stan | Linia mówi |
|---|---|
| Pracuje | Krok, na którym jest, i jak długo trwa |
| Czeka na akceptację | Akcję, na przykład **Do akceptacji: Send email** |
| Czeka na odpowiedź | Jego pytanie |
| Odpowiedź gotowa | Pierwszą linię odpowiedzi |
| Zatrzymany | Pierwszą linię powodu |

Run w czacie projektu podaje nazwę projektu. Znak monitora obok nazwy oznacza, że run ma otwartą przeglądarkę lub pulpit. Agent, który ma naraz więcej niż jeden run, na przykład dwa czaty albo czat i rutynę, pokazuje ich liczbę obok nazwy, na przykład **×2**; jego linia dotyczy najbardziej wymagającego runu.

Kliknięcie wiersza otwiera miejsce pracy: rozmowę najpilniejszego runu, sam run, gdy nie ma rozmowy, a dla bezczynnego agenta twój ostatni czat z nim, nowy, gdy żadnego nie ma, albo builder szkicu. Ołówek obok opublikowanego agenta zawsze zaczyna nowy czat. Zatrzymaj kursor na wierszu albo naciśnij na nim strzałkę w prawo, aby zobaczyć każdy run. Z tej listy możesz:

- **Zatwierdź** lub **Odrzuć** wywołanie, na którym run się zatrzymał, na tych samych zasadach co kolejka akceptacji. Po decyzji w sprawie ostatniego wywołania run kontynuuje w swoim czacie.
- Odpowiedzieć na pytanie runu: wybierz jedną z opcji albo wpisz odpowiedź i **Wyślij**. Run, który zadaje kilka pytań lub prosi o kilka wyborów, proponuje zamiast tego **Odpowiedz w czacie**.
- **Podejrzyj ekran** runu z otwartą przeglądarką lub pulpitem. Widok na żywo pozwala osobie, w której imieniu działa run, przejąć sterowanie.

Każdy wiersz zaczyna też **Nowy czat** ze swoim agentem i ma pinezkę. Przypięcia są osobiste. Otwarcie gotowej odpowiedzi zdejmuje ją z listy, a zakończony run znika po siedmiu dniach.

### Zakładka W tle agenta { #background-tab }

Strona agenta ma zakładkę **W tle** z pracą, którą wykonuje bez nikogo przy klawiaturze: jego rutyny i obserwacje oraz ostatnie runy bez nadzoru. Każdy run ma nazwę swojej rutyny albo mówi, czym był: rutyną bez nazwy, sprawdzeniem obserwacji lub odpowiedzią na kanale. Sprawdzenie, które nic nie znalazło, ma oznaczenie **Nic nowego**. Inna [praca platformy](governance.md#what-the-dashboards-aggregates-show) jest tam pomijana, chyba że czeka na decyzję człowieka. Gdy nie działało nic innego, zakładka o tym mówi, a **Pokaż pracę platformy** (Show platform work) ją wyświetla.

**Wymaga uwagi** na górze pokazuje, czemu się przyjrzeć: rutynę, która sama się zatrzymała, wymaga konfiguracji, wydała miesięczny budżet lub przy ostatnim runie zawiodła; obserwację, która się zatrzymała lub stale zawodzi; oraz runy rutyn zakończone problemem w ostatnich 7 dniach. Ten ostatni wiersz otwiera te runy w **Aktywności**.

## Rutyny i obserwacje { #routines-and-watches }

Utworzenie rutyny od razu przegląda jej dostęp: odczyty działają, narzędzia zmieniające coś działają bez pytania tylko wtedy, gdy możesz na to pozwolić, a wszystko inne pyta. Ikona tarczy w wierszu rutyny otwiera **Dostęp rutyny** (**Routine access**): zakładkę **Narzędzia** z ustawieniem **Działaj swobodnie**, **Najpierw pytaj** lub **Wyłączone** dla każdego narzędzia i jednym wierszem dla agentów delegowanych oraz zakładkę **Źródła** z tym, do czego rutyna może sięgać.

Przyrost poza zatwierdzone źródła, zmienione powiązanie lub zmieniony prompt blokują rutynę do czasu Twojego przeglądu; usunięcia oraz zmiany instrukcji lub modelu jej nie blokują. Nadal obowiązują zgody agenta, obowiązkowe zgody platformy i zgoda na lokalny folder. Tam, gdzie to dozwolone, **Ufaj agentowi** pozwala harmonogramowi podążać za agentem i pokazuje oznaczenie **Ufa agentowi**. Zobacz [Dostęp rutyny](governance.md#routine-access).

Widok kalendarza tabeli może rysować nadchodzące uruchomienia rutyn jako warstwę **Uruchomienia agentów** (Agent runs), z **Uruchom teraz** (Run now) dla tego, kto zarządza rutyną; zobacz [Widoki kalendarza](virtual-tables.md#calendar-views).

Uruchomienia nowej rutyny trafiają do jednego czatu tylko do odczytu. Osobny czat na run pozwala od razu kontynuować rozmowę; wspólną historię można sforkować.

Gdy **Pomiń ten run** (Skip this run) pomija termin z powodu trwającego uruchomienia, historia zapisuje przyczynę bez nowego uruchomienia ani opłat. Jeśli serwer przyznaje Ci prawo do zatrzymania oczekującego uruchomienia, możesz zrobić to bezpośrednio w historii. Zatrzymanie zachowuje naliczone koszty i odblokowuje kolejny termin harmonogramu. Kolejne pominięcia przez ten sam niedokończony przebieg mają jeden wspólny wpis w historii.

Nazwy rutyn zawijają się na telefonach. Brak wyników daje przycisk **Wyczyść wyszukiwanie**, a **Ponów** odświeża zadania i obserwacje po błędzie odczytu. Edycja harmonogramu i wyzwalacza zdarzeniowego przewija się między stałym nagłówkiem i stopką z przyciskami. Zapis blokuje pola oraz zamykanie do zakończenia żądania; odmowa zachowuje wpisane dane.

**Rutyny** to jedna lista tego, co agenci robią z własnej inicjatywy. Rutyna według
harmonogramu lub zdarzenia uruchamia wybranego agenta z jego narzędziami, a jej runy
widać w Activity. Obserwacja tylko odczytuje osobiste połączenia właściciela i przekazuje
znaleziska do jego prywatnego Inbox. Jedno sprawdzenie wykonuje najwyżej 30 zapytań do
modelu, a długie wyniki są przycinane, więc obserwacja dużego workspace pozostaje tania.

Przy rutynie widać właściciela, czyli osobę, która ją utworzyła, albo informację, że był to
były członek. Bez `members:view` widzisz właściciela tylko przy własnych rutynach.

Mając `runs:view`, widzisz też obserwacje innych osób, tak jak ich sprawdzenia w
Activity: właściciela, agenta, jak często sprawdza, kiedy ostatnio ukończono sprawdzenie
i czy jest włączona. Tytuł i polecenie widać tylko wtedy, gdy możesz otworzyć
konfigurację agenta; w innym razie wiersz nazywa się **Obserwacja**. Tego, co obserwacja
znalazła i które konto czyta, nie widać nigdy, a zmienić ją może tylko właściciel.
Obserwacja osoby, która odeszła z organizacji, już nie działa i nie ma jej na liście. Bez
`runs:view` widzisz tylko własne obserwacje.

Filtr obok wyszukiwania pokazuje całą listę dla **Wszyscy** albo tylko **Moje**: rutyny,
które utworzyłeś, i twoje obserwacje.

Organizacja → AI i usługi pokazuje osobne karty funkcji z przełącznikami i rozwijanymi ustawieniami. Codzienny briefing i sugestie mają jeden model, budżet i harmonogram; monitoring oraz wiadomość powitalna mają własne karty. Zmiany w każdej z nich czekają na pasek zapisu strony, który zapisuje lub odrzuca je razem.

Rutyny harmonogramowe, zdarzeniowe i obserwacje korzystają z tej samej ramy modalu: stałego nagłówka i nawigacji oraz przewijanego formularza. Tworzenie obserwacji prowadzi przez konfigurację, wiadomość i częstotliwość; przycisk Wstecz zachowuje wpisane dane. Wybór agenta pokazuje te same avatary co czat. Ustawienia wykonania i dostarczania obserwacji są zebrane w jednym panelu opcji zaawansowanych.

Nowy chat wita zależnie od lokalnej pory dnia i pokazuje zwarte pole wiadomości. Files unosi się nad historią rozmowy przy każdej szerokości czatu. W wąskim czacie ustawienia znajdują się obok Files; w szerszym ustawienia i tarcza uprawnień pozostają obok modelu. Zużycie kontekstu pozostaje ikoną do chwili otwarcia szczegółów.

Linijka Inboxa w nowym czacie ma osobne stany ładowania, błędu i pustej listy. Dyktowanie i połączenia korzystają z tej samej lekkiej powierzchni co pole wiadomości. Widget Architecta korzysta z tego samego przycisku głównego i kontrolek dyktowania.

Przed pierwszą wiadomością pliki i użycie kontekstu pozostają widoczne, ale nieaktywne. Menu załączników pokazuje dostępne akcje od razu. Ustawienia czatu mają zwarte sekcje połączeń i zapamiętanych zgód; podgląd Inbox pokazuje źródło i priorytet.

Pola, wiersze menu, listy wyboru, zakładki i sekcje ustawień w całej konsoli mają wspólny, zwarty styl. Otwarta lista wyboru, w której nie ma nic do wyboru, mówi **Na razie nie ma tu nic do wyboru** (Nothing to choose from yet), a selektor kluczy Vault bez kluczy - **Nie ma jeszcze kluczy** (No keys yet), zamiast otwierać się jako pusty panel. Zwinięcie opcjonalnego formularza zachowuje wpisane dane; wymagane pole z błędem może ponownie otworzyć swoją sekcję. Natywne rozwinięcia mają wspólne odstępy i animację w przeglądarkach obsługujących rozmiar zależny od treści, a w pozostałych otwierają się standardowo. Nadal działają ograniczenie ruchu i większe obszary dotykowe.

Zapisana rozmowa od razu pokazuje placeholdery historii, bez migania powitania; sidebar i historia ładują się niezależnie. Ręcznie wysłana wiadomość łagodnie przesuwa się pod górę; wiadomości z kolejki nie przestawiają widoku. Scrollowanie, dotyk i klawiatura przerywają ruch. Wspólne menu i modale używają niewielkich, łagodnych przejść; preferencja Motion wyłącza ruch.

## Inbox { #the-inbox }

**Inbox**, pod Czatem w pasku bocznym, to to, co platforma przyniosła ci z
własnej inicjatywy: co twoje [obserwacje](governance.md#proactive-work) znalazły
na twoich połączeniach i co zaproponował nocny przegląd. Kropka obok mówi, że coś
czeka. Czyta się go jak skrzynkę pocztową: jeden wiersz na rzecz, pilne
pierwsze, skąd i kiedy przyszła, a odpowiedzi w wierszu. Wiersz pokazuje jedną
linię opisu, a naciśnięcie jej rozwija resztę; prośba o zatwierdzenie rozwija
argumenty wywołania z samej prośby, z **Zatwierdź** (Approve) i **Odrzuć** (Reject) na jej wysokości.
Otwórz **Załatwione**, żeby zobaczyć, co już przyjąłeś lub odrzuciłeś, i
przywrócić odrzucone. **Co znalazły** na karcie Obserwacje w Rutynach otwiera go
na **Czeka na Ciebie**. Pierwsze z nich pokazuje na dashboardzie karta
**Czeka na Ciebie** (Waiting for you). Linijka Inboxa w nowym czacie podaje pierwsze z nich, po jednym.

Prośba o zatwierdzenie pokazuje przed przyciskami, dokąd trafi wywołanie i jaki tekst
wyśle lub zapisze; długi tekst jest skrócony, a **Pokaż cały tekst** (Show all text)
otwiera resztę. Niżej widać, kto może zatwierdzić wywołanie i do kiedy: jeśli nikt nie
zdecyduje na czas, wywołanie nie zostanie wykonane, a run się zakończy. Ta sama karta
jest w **Aktywność → Zatwierdzenia**. W **Aktywności** run czekający na zatwierdzenie
podaje działanie, na które czeka, i prowadzi do prośby.

W widoku **Wszystkie** Inbox ma dwie części: **Czeka na Ciebie** (Waiting for you), z której sprawa znika dopiero po załatwieniu, i [**Nowe**](#the-bell) (New), z której znika po przeczytaniu. Każda ma własną zakładkę, a **Załatwione** (Done) trzyma to, na co odpowiedziano lub co przeczytano. Kropka przy **Inbox** w pasku bocznym świeci tylko wtedy, gdy coś na Ciebie czeka.

**Pytania czekające na odpowiedź** pojawiają się w widokach **Wszystkie** i **Czeka na Ciebie**, gdy agent w czacie internetowym czeka na Twoją odpowiedź. Wiersz pokazuje czat, agenta i termin wygaśnięcia. Otwórz go, aby odpowiedzieć w pierwotnym czacie; samo otwarcie nie usuwa wpisu. Pytanie liczy się jako oczekujące, dopóki wykonanie nie zostanie wznowione lub anulowane albo pytanie nie wygaśnie. Wpis w Inbox widzi tylko osoba, do której skierowano pytanie, niezależnie od uprawnień do zatwierdzania.

**Pytania z workflow czekające na odpowiedź** pojawiają się w widokach
**Wszystkie** i **Czeka na Ciebie**, gdy agent w workflow potrzebuje Twojej odpowiedzi.
Każdy wpis podaje nazwę workflow i krok. Wybierz **Odpowiedz**, aby otworzyć
formularz tego kroku na stronie runu. Wpis pozostaje w Inbox i w licznikach do
czasu udzielenia odpowiedzi, wygaśnięcia pytania lub zakończenia runu.

To, co obserwacja znajdzie, a co nie musi trafić do ciebie od razu, czeka na
twój poranek. O godzinie, którą trzyma proaktywność organizacji, jedno
powiadomienie mówi, ile jest nowych znalezisk, a jedna wiadomość prywatna od
każdego jej bota w Slacku, Teams i Mattermost, który cię zna, podaje tytuły
najwyżej pięciu z nich. Każde znalezisko trafia tylko do jednego briefingu.

Gdy **Codzienny briefing i sugestie** (Daily briefing & suggestions) jest włączony, ten sam briefing przychodzi
raz dziennie także bez znalezisk, jeśli od poprzedniego jest coś do
powiedzenia:

- **W nocy** - ile twoich rutyn, obserwacji, wyzwalaczy i harmonogramów
  zakończyło się, nie powiodło albo zostało zatrzymanych przez budżet.
  Sprawdzenie obserwacji, które nic nie znalazło, się nie liczy.
- **Czeka na ciebie** - zgody, pytania agentów i przebiegi, które zostawiły w
  odpowiedzi krok wymagający zgody do dokończenia przez ciebie, bo nikt nie mógł
  go zatwierdzić.
- **Nowe w twojej pamięci** - ile rzeczy agenci nowo o tobie zapamiętali, z
  linkiem do **Ustawienia → Pamięć**, gdzie każdą możesz przejrzeć lub cofnąć.

O tych trzech rzeczach wiadomość podaje tylko liczby. To, co zapamiętano, zostaje w
konsoli, bo komunikator to strona trzecia. Żeby się wypisać, wyłącz **Nocne propozycje
dla mnie** w **Inbox → Ustawienia Inbox**. To, co znajdą twoje obserwacje, nadal będzie
przychodzić.

Przełącznik organizacji znajduje się pod logo u góry paska bocznego i pokazuje
nazwę oraz awatar aktywnej organizacji. Otwórz go, aby zmienić organizację,
zarządzać organizacjami lub utworzyć nową. W zwiniętym pasku bocznym przełącznik
ma postać awatara; menu telefonu udostępnia ten sam element. Ustawienia konta
pozostają w menu konta na dole.

Wyszukiwanie znajduje się nad pozycjami nawigacji, ze skrótem klawiaturowym
widocznym na komputerze. Powiadomienia i menu konta pozostają pod przewijaną listą.
Na urządzeniach dotykowych wspólne przyciski, pola, zakładki i pozycje menu mają
większe obszary dotykowe. Dialogi korzystają z wysokości widocznej nad klawiaturą
ekranową; panele boczne zatrzymują fokus wewnątrz i oddają go do elementu, który je
otworzył. W polu wyszukiwania listy Escape najpierw czyści zapytanie, a kolejne
naciśnięcie zamyka dialog.

## Co nowego { #the-bell }

To, co tylko informuje - zakończony run, wzmianka, coś udostępnionego Tobie, zdarzenie bezpieczeństwa - stoi w Inboxie pod **Nowe** (New), od najnowszych, poniżej **Czeka na Ciebie** (Waiting for you). Dzwonka nie ma: Inbox jest jednym miejscem na jedno i drugie.

- **Wiersz** zaczyna się od tego, czego dotyczy: twarzy agenta albo ikony rodzaju zdarzenia. Naciśnij go, aby przejść tam, gdzie się to stało; to też oznacza go jako przeczytany. Wiersz bez miejsca docelowego, na przykład ogłoszenie, można tylko przeczytać.
- **Kilka podobnych z rzędu** stoi jako jeden wpis, „i jeszcze 3”, który rozwija się do każdego z nich.
- **Oznacz wszystkie jako przeczytane** (Mark all read) obejmuje wszystko pod **Nowe** i nic z tego, co czeka na Ciebie.
- **Załatwione** (Done) trzyma przeczytane razem z tym, na co odpowiedziano, według czasu.

To, co Cię potrzebuje, stoi pod **Czeka na Ciebie** i ma dwa przyciski: nieudany run, wyczerpany budżet, prośba o możliwość, aplikację lub kanał, zgłoszona wiadomość, komórki tabeli do sprawdzenia, zmieniony termin w pamięci, plik, którego nie udało się dodać, serwer MCP, który przestał odpowiadać, gorsza ewaluacja, alert z logów workflow albo wstrzymane zadania w tle. **Załatwione** odkłada sprawę. Znika też sama, gdy załatwiono ją gdzie indziej: kolega odpowiedział na prośbę, serwer znów odpowiada albo zadania wznowiono.

Jedna sprawa to jeden wpis. Zatwierdzenie, pytanie, sugestia i znalezisko są na liście same w sobie, więc ich powiadomienie się nie powtarza; otwarcie Inboxa oznacza je jako przeczytane. Znalezisko odrzucone w Slacku znika także tutaj.

Przełącz organizację, a Inbox jest jej: powiadomienie z organizacji, którą opuszczasz, czeka za przełącznikiem. Wyjątkiem jest administrator wdrożenia, bo powiadomienia dla „administratorów” docierają do niego bez członkostwa, które by je zawęziło.

Oznaczanie wszystkich obejmuje do pięciu tysięcy nieprzeczytanych wierszy, partiami, i pyta ponownie, więc dłuższa zaległość wymaga kolejnego kliknięcia. Nigdy nie oznacza wierszy, których już nie widzisz: decydują _obecne_ uprawnienia, więc osoba zdegradowana na tydzień i przywrócona znajdzie powiadomienia bezpieczeństwa z tego tygodnia nieprzeczytane. `GET /notifications` i `POST /notifications/mark-all-read` przyjmują `part` (`waiting`, `news` lub `done`), aby objąć jedną część; `approximate` i `remaining` mówią, że licznik lub oznaczanie zatrzymało się na swoim limicie.

Odłożony wiersz jest zachowany i już nie czeka, więc następne sprawdzenie budżetu czy ponowienie nie zapisze tego samego faktu drugi raz; _nowy_ fakt nadal przychodzi. Wiersze znikają dziewięćdziesiąt dni po zapisaniu, jeśli je przeczytano, a po roku niezależnie od tego.

Co tu trafia i co można wyłączyć, wyjaśnia [Governance](governance.md#alerts). Karta na dashboardzie pokazuje kilka najnowszych.

## Asystent { #the-assistant }

Na telefonie **Architekt** jest w górnym pasku obok powiadomień, a na komputerze
w prawym dolnym rogu, gdy administrator go włączy. Domyślnie jest wyłączony:
nowa organizacja nie dostaje agenta Architekt, a tę samą pracę wykonuje
**AgenticOS** w **Czacie**. **Organizacja → AI i usługi → AI Architect** włącza go
i tym samym instaluje; organizacja, która już go miała, zachowuje go. Po włączeniu
jest wspólny dla wszystkich, którzy mogą uruchamiać agentów (`agents:run`). Jest powiązany z
[serwerem MCP tej platformy](mcp.md#agenticos-as-an-mcp-server). Zapytaj go,
którzy agenci odpowiadają na pytania o zwroty, dlaczego nocny run się nie udał
albo co jest w bazie wiedzy.

Powiedz mu, co agent ma robić, a zbuduje go z tobą, jedno pytanie naraz, każde z
proponowanymi odpowiedziami: dobiera capabilities, bazę wiedzy i model, w jednym
zdaniu mówi dlaczego, tworzy szkic agenta, sprawdza go na twoich własnych pytaniach
jako nieopublikowany draft, poprawia to, co było źle, i publikuje go, gdy to
zatwierdzisz. Tak samo ustawia rutynę.

Zanim cokolwiek się zmieni, pokazuje ci, co zatwierdzasz: szkic agenta jako sam
szkic - gdzie powstanie, jego nazwę, co może robić i jego instrukcje - a
wszystko inne jako dokładne wywołanie. Działa z twoimi uprawnieniami, więc
znajduje i robi to, co ty mógłbyś, i nic więcej. Jego koszty liczą się jak
każdego agenta.

Dymek nad nim mówi o tym, co na ciebie czeka — akceptacje, organizacja bez
żadnego agenta — albo o stronie, na której jesteś, a czasem podsuwa wskazówkę.
Dymki, które proponują wspólne zbudowanie agenta - dla organizacji bez agentów i
na stronie Agents - widzi tylko ten, kto może edytować i publikować agentów, bo
agenta nikogo innego i tak nie dałoby się opublikować.

Dymek to mała karta podpisana nazwą asystenta: jej przycisk zadaje mu pytanie,
**Nie teraz** odkłada go do następnej wizyty, × wycisza tę stronę, a dzwonek w jego oknie
wyłącza dymki w ogóle. Dymek bez odpowiedzi znika po kilku sekundach. Pozostawiony
w spokoju na niecałą minutę przycisk chowa się w prawą krawędź ekranu i zostawia
wąski pasek, za który można go wyciągnąć - z kropką, gdy coś czeka - i zostaje
tam między stronami, dopóki go nie otworzysz.

Na telefonie dymka nie ma - zasłaniałby stronę, o której mówi - a przycisk nosi
zamiast niego kropkę. Akceptacje, o których już powiedział, zostają powiedziane do
końca karty przeglądarki, nawet gdy link przeładuje konsolę.

Okno to ten sam czat co w konsoli, a nie strona osadzona w stronie. Otwiera się
na maksymalnie czterech kafelkach, więc pierwsza wiadomość to jedno kliknięcie, i
ma własną historię rozmów. Kto może edytować i publikować agentów, dostaje
zbudowanie agenta, odpowiadanie na podstawie dokumentów, to, na co właśnie patrzy,
i gotowe przepisy. Pozostali dostają to, co mogą dokończyć sami: zaplanowanie
swoich zadań (`tables:create`), rutynę (`agents:run`), projekt (`projects:edit`) i
to, na co patrzą - każdy kafelek tylko z uprawnieniem, które wymienia. Na telefonie
zajmuje cały ekran.

Gdy wskazuje stronę, link otwiera się w konsoli za oknem i podświetla kontrolkę,
o którą chodzi — przycisk tworzący agenta, zakładkę z akceptacjami. Aparat w
nagłówku okna pokazuje mu stronę, na której jesteś: przeglądarka pyta, którą
kartę udostępnić, a jedno zdjęcie trafia jako załącznik do twojej następnej
wiadomości. Każda wiadomość niesie też ścieżkę strony, na której jesteś, np.
`/tables/…`, więc „ta tabela” oznacza otwartą: czyta ten obiekt z twoimi
uprawnieniami, zanim cokolwiek zrobi, a nic innego ze strony nie jest wysyłane.

Dłuższe zadania planuje jako listę kroków, którą widać na bieżąco,
zapamiętuje notatki o tobie między rozmowami, powie, ile kosztują twoi agenci, i
usuwa tylko to, o co poprosisz - draft agenta utworzony przez pomyłkę, rutynę,
zapisany widok, zadanie, dokument lub źródło bazy wiedzy - a agenty, tabele i
aplikacje archiwizuje zamiast usuwać.

Prośba, która zmienia kilka rzeczy, najpierw
pokazuje kartę planu z każdym obiektem oznaczonym jako nowy, zmieniany, użyty
ponownie lub usuwany; jedno zatwierdzenie obejmuje oznaczone kroki, a karta
odhacza je w trakcie wykonania
([jedno zatwierdzenie dla planu](governance.md#plan-approval)).

Oprócz
akceptacji i pustej organizacji dymek odzywa się, gdy twój run właśnie się nie
udał, i gdy formularz jest otwarty, niedokończony, od minuty. Nie wspomina o
nieudanej pracy platformy.

Przed podłączeniem modelu Architect otwiera ten sam czat z kartą konfiguracji. Kto może podłączyć model - `models:manage` i `agents:edit`, a w przypadku Architecta także `org:settings` - dostaje trzy drogi: własną subskrypcję, klucz dostawcy albo model lokalny. Pozostali mogą poprosić o to administratora, jak opisano przy pierwszym czacie nowej organizacji, a ich dymek nie prosi ich o podłączanie czegokolwiek.

Możesz napisać wiadomość w widżecie lub wybrać szkic Architecta w czacie: zapisze odpowiedź konfiguracyjną i kartę w historii, bez wywołania modelu i bez runu AI. Odpowiedź używa nazwy wybranego agenta i jest sformułowana według tej samej zasady. Po publikacji zwykła rozmowa jest dostępna bez zamykania widżetu.

Architekt jest agentem jak każdy inny, więc jego nazwę, model, wiedzę i resztę
spec edytuje się w Agent Builderze - może to zrobić ktoś, kto zmienia ustawienia
organizacji, bo uruchamia go każdy w organizacji. Na stronie organizacji jest
karta, która włącza lub wyłącza go dla wszystkich i prowadzi do Agent Buildera. Twoje
własne wskazówki są w **Ustawienia → Konto i bezpieczeństwo**.

## Domyślne agenty platformy { #shipped-agent-defaults }

AgenticOS, Architect i domyślna konfiguracja nowych agentów nie zawierają narzędzi do roboczego planowania. Agenci raportują postęp na czacie, a pracę wymagającą trwałego zapisu obsługują przez zarządzane Tasks w AgenticOS MCP.

Oba agenty startowe i nowe agenty z konsoli mają Watch a command, Background topics, Work while tools run oraz wyszukiwanie narzędzi lokalnym BM25 z pięcioma wynikami. Otrzymują specjalistów research, explore i review, dynamicznych specjalistów oraz automatyczny wybór delegowania sync/async. Monitory kończą się wraz z turą i wymagają trwałej powłoki; tematy w tle przeżywają turę. Oba wbudowane agenty mają ograniczone wyszukiwanie wcześniejszych rozmów. W nowym agencie z konsoli można je włączyć. Gdy jest włączone, zwraca najpierw fragmenty, a potem ograniczone okna transkrypcji. Grupy i uruchomienia bez nadzoru nie przeszukują prywatnej historii.

Tylko dostarczany AgenticOS ma Computer use, przeglądarkę i Coding agenta. Sterowanie komputerem i kodowanie domyślnie korzystają z zatwierdzonego desktopa; kodowanie w sandboxie wymaga osobnego skonfigurowanego poświadczenia. Domyślna przeglądarka również korzysta ze sparowanego desktopa; administrator może zamiast tego skonfigurować endpoint przeglądarki wdrożenia. Nowe agenty dziedziczą wspólną konfigurację bez tych trzech narzędzi. AgenticOS odpowiada na pytania o platformę bezpośrednio, korzystając z przewodnika i AgenticOS MCP. Domyślna konfiguracja nie przypina już Architecta; odświeżenie usuwa niezmienione domyślne przypięcie, a własnych delegatów pozostawia.

Każda organizacja otrzymuje **AgenticOS**, agenta do codziennej pracy z pamięcią.
**Architect**, asystent konfiguracji platformy, jest domyślnie wyłączony;
organizacja, która go włączy, dostaje go również z pamięcią. Nowy agent tworzony
w konsoli zaczyna od aktualnego szablonu AgenticOS; autor może potem zmienić
prompt i narzędzia. Tam, gdzie Architect jest włączony, AgenticOS może poprosić go o
pomoc przez AgenticOS MCP, z zachowaniem uprawnień, budżetów i zatwierdzeń.

Nowa organizacja powstaje z oboma agentami, zainstalowanymi dla jej właściciela.
Pozostają draftami, dopóki organizacja nie ma modelu: pierwszy wspólny model
publikuje je przy następnym otwarciu konsoli przez kogokolwiek, a pierwsze zadanie
publikuje AgenticOS na wybranym tam modelu. Instalacja, która się nie uda - na
przykład na limicie agentów wdrożenia - trafia do logów i czeka na następne
sprawdzenie przez konsolę, zamiast blokować utworzenie organizacji. Organizacja
utworzona wcześniej dostaje oba przy pierwszym otwarciu konsoli. Nowy czat zaczyna
się od AgenticOS, chyba że oznaczysz gwiazdką innego agenta jako domyślnego.

Otwarcie konsoli sprawdza również dostarczone ustawienia. Niezmienione instrukcje,
capability, powiązania MCP, skille i propozycje pierwszych wiadomości otrzymują
aktualizacje. Sama zmiana modelu lub budżetu nie blokuje aktualizacji, a wybrane
wartości pozostają zachowane. Własne prompty i konfiguracja narzędzi pozostają
Twoje. Nieopublikowana edycja pozostaje draftem; aktualizacja działającego agenta
nie publikuje jej. Zarchiwizowane agenty pozostają zarchiwizowane. Starsze agenty
są rozpoznawane po pochodzeniu lub historycznych ustawieniach, nie tylko po nazwie.

Czat pokazuje potwierdzone zapisy i korekty pamięci z linkiem do **Twoja pamięć** (Your memory);
odmowy i sporne informacje nie są oznaczane jako udany zapis. Propozycja rutyny
lub obserwacji ma własną kartę konfiguracji i wymaga sprawdzenia przed aktywacją.
Formularze chowają opcje wykonania i dostarczania pod **Opcje zaawansowane**,
zachowując dotychczasowe wartości domyślne.

## Zmiany wprowadzone gdzie indziej { #changes-made-elsewhere }

Otwarta strona nadąża za zmianami wprowadzonymi gdzie indziej: w konsoli
współpracownika, przez skrypt z [kluczem API](api.md), przez Claude Code
połączone z [serwerem MCP platformy](mcp.md#agenticos-as-an-mcp-server) albo przez
Architekta. Każdy udany zapis jest ogłaszany otwartym konsolom organizacji, gdy
tylko zostanie zatwierdzony, także te, które wykonuje tylko konsola — udostępnianie,
rutyny, boty kanałów, udostępnienia grup, ustawienia powiadomień — a lista lub
strona szczegółów bez niezapisanych zmian pobiera dane ponownie na miejscu. Agent
utworzony kluczem pojawia się na stronie Agents bez przeładowania, a agent
udostępniony w jednej karcie pokazuje nowych odbiorców w innej.

Ogłaszane są też runy: gdy startują, zatrzymują się na zatwierdzeniu lub pytaniu
i gdy się kończą. Run uruchomiony przez harmonogram pojawia się na otwartej
stronie Activity i zmienia tam status, choć nie stoi za nim żadne twoje żądanie.

Ogłaszane są też datasety: dodany albo usunięty przypadek, zmiana oceniania,
wynik albo decyzja przeglądu, a także propozycje, które
[generator przypadków](datasets.md#generating-cases) kończy w tle - pojawiają się
w zakładce Generated otwartego datasetu bez przeładowania.

Tak samo ogłaszane są luki w wiedzy: temat odrzucony albo z nowym szkicem w
jednej karcie i pytania, które co 15 minut umieszcza przejście grupujące,
pojawiają się na otwartej karcie Luki w wiedzy bez przeładowania.

Wyjątkiem jest Builder, bo zapisuje draft w trakcie pisania. Gdy edytowany agent
zmieni się gdzie indziej, Builder przestaje zapisywać i pobiera nową wersję. Bez
niezapisanych zmian po prostu ją przyjmuje; z niezapisanymi zmianami mówi, kto i
którędy go zmienił, i czeka na twój wybór: **Przeładuj** (ich wersja) albo
**Zachowaj moje zmiany** (twoja, zapisana zamiast ich).

Słyszysz tylko o tym, co możesz odczytać: zmiana agenta, skilla, bazy wiedzy,
pliku kontekstu, strony, klucza, serwera MCP albo datasetu, których nie widzisz, nigdy nie
trafia do twojej konsoli, a usunięcie trafia tylko do ról, które widzą każdy
wiersz danego rodzaju. Runy trafiają do ról, które czytają historię runów albo
decydują o zatwierdzeniach, luki w wiedzy do ról, które czytają każdy run, boty
kanałów do ról, które nimi zarządzają, a twoje
powiadomienia tylko do ciebie.
Gdy połączenie zostanie zerwane, konsola działa jak dotąd i sama się ponownie łączy.

## Chat { #chat }

Wspólne pokoje, czaty projektowe i rozmowy udostępnione do edycji odtwarzają widoczne tury czatu zamiast ukrytych checkpointów modelu. Kolejny uczestnik nie dziedziczy prywatnych wyników narzędzi ani rozumowania poprzedniego autora; w razie potrzeby agent ponawia odczyt przez połączenia bieżącej osoby. Fork wspólnej rozmowy także pomija ukryty checkpoint. Prywatne czaty webowe i wiadomości bezpośrednie zachowują ustrukturyzowaną historię modelu.

Prywatny checkpoint jest przypisany do agenta, rzeczywistych celów połączeń z modelami (w tym fallback), celów każdego drugiego modelu, który czyta rozmowę (każdego [recenzenta runu](governance.md#run-reviewers) oraz sędziego wywołań narzędzi albo [recenzenta zatwierdzeń](governance.md#approval-reviewer) z `include_conversation`), oraz kont, adresów i wersji autoryzacji MCP użytych w tej turze. Zmiana agenta, endpointu lub połączenia odtwarza historię z widocznych wiadomości zamiast wysyłać wcześniejsze ukryte wyniki narzędzi innemu odbiorcy.

Starsze checkpointy bez tych danych także korzystają z widocznego zapisu. Oczekujący run nie wznowi się po zmianie celu: przywróć poprzednią konfigurację albo rozpocznij nową turę. Runy zaparkowane przed dodaniem informacji o odbiorcy wymagają ponownego uruchomienia.

Miejsce, w którym rozmawiasz z opublikowanym agentem. Selektor wybiera, który
agent odpowiada, a run zachowuje się dokładnie tak, jak zachowałby się w Slacku
albo za API — ten sam budżet, ta sama bramka zatwierdzeń, ten sam ślad audytowy,
bo [każda powierzchnia przechodzi przez jeden runner](channels.md).

**Lista rozmów** mówi, z kim jest każdy wątek i kiedy ostatnio się zmienił.
Wątek, którego run wciąż pracuje, ma kręcący się wskaźnik i czas trwania; wątek
z odpowiedzią, której nie widziałeś od ostatniego otwarcia, ma kropkę, a otwarcie
go ją gasi - tylko dla ciebie, bo udostępniony wątek każdy czytelnik czyta osobno.

Rozmowy, które ktoś ci udostępnił, są w sekcji **Udostępnione Tobie**, pod
ulubionymi. Zmiana nazwy, udostępnianie, archiwizacja i usuwanie należą do ich
właściciela. W menu możesz dodać rozmowę do ulubionych lub ją stamtąd usunąć, albo wybrać **Usuń z moich czatów**, co kończy twój dostęp i
zostawia rozmowę bez zmian dla pozostałych. Rozmowa udostępniona ci do odczytu
nie ma pola wiadomości. Gdy ktoś udostępni ci rozmowę, dostajesz powiadomienie,
które ją otwiera. Nieprzeczytane i ulubione rozmowy udostępnione trafiają do standardowych sekcji.

W oknie **Udostępnij** przy każdej osobie, której udostępniono rozmowę, jest
wybór **Podgląd** lub **Edytuj**: zmienia, co może zrobić, bez cofania i
ponownego udostępniania. Link do udostępnienia pozostaje tylko do odczytu.

Udostępnienia bezpośrednie mają limity na minutę: 100 prób na organizację, 20 na nadawcę, 20 na odbiorcę i pięć na parę nadawca–odbiorca w tej organizacji. Nowa rozmowa nie zeruje limitu. Odmowa zwraca `429` z czasem ponowienia i nie tworzy ani udostępnienia, ani powiadomienia. Lista udostępnień i faktyczny dostęp odświeżają się co 15 sekund przy aktywnej stronie.

Trzy rzeczy w kompozytorze, które warto znać.

**Twoje własne konta.** Agent powiązany z
[kontem każdej osoby z osobna](mcp.md#whose-account-a-binding-speaks-through) w
danej usłudze rozmawia z nią jako ty. Kontrolki czatu wymieniają, które z usług
agenta potrzebują twojego konta i czy każda jest gotowa, wraz z przyciskiem
połączenia, który otwiera zgodę providera w nowej karcie. Zapytaj przed
połączeniem, a nic się nie pojawi, dopóki agent faktycznie nie potrzebuje usługi:
wtedy odpowiedź zatrzymuje się na karcie z tym przyciskiem, a po podłączeniu konta
ta sama odpowiedź idzie dalej. **Pomiń** (Skip) pozwala jej iść dalej bez usługi.

**Załączniki** są parsowane i przekazywane wyłącznie do tej rozmowy; nie trafiają
do [kolekcji wiedzy](file-processing.md). Zobacz
[Przetwarzanie plików](file-processing.md#chat-file-uploads).

**Slash commands** rozwijają się w prompt, zanim wiadomość zostanie wysłana.
Wbudowane przychodzą razem z produktem; własne możesz napisać w
**Settings → Slash commands**, a każdą wbudowaną, z której nie korzystasz,
ukryć. Należą do ciebie, nie do organizacji.

**`@` wskazuje agentowi, czego użyć.** Wpisz `@`, a menu pokaże, czego agent może
użyć, w tej kolejności: jego serwery MCP, agentów, którym przekazuje pracę (przy
włączonej capability delegowania), jego capabilities - **Sandbox**, **Web
research** - jego skille, a potem bazy wiedzy i pliki kontekstu. Wybór zostaje w
twoim tekście jako `@Nazwa`, oznaczony swoim logo, a agent dostaje polecenie, by z
niego skorzystał - z narzędzi serwera, narzędzi capability, wyszukiwania w bazie
wiedzy, skilla - bez wklejania samej treści. Wskazanie agenta, któremu deleguje,
przekazuje mu pracę i nie zmienia tego, kto odpowiada; agent z sekcji **Dołącz do
czatu** zmienia - zobacz [Kilku agentów w jednym czacie](#several-agents). Usuń `@Nazwa`, a wybór znika. Wklejony link
pokazuje ikonę swojej strony nad polem i w wysłanej wiadomości. Wzmianka nigdy nie
poszerza tego, do czego agent sięga: serwer sprawdza każdą ponownie jako ty, wobec
tego, co agent już ma. W panelu testowym Buildera menu czyta testowany szkic. Dopóki rozmowa jest pusta, pole pokazuje po kolei
przykłady zbudowane z tego, czego agent może użyć - jego serwera, capability,
delegata, skilla - oraz `/`; znikają, gdy tylko w nie klikniesz. Nad nim karty
to własne **pierwsze wiadomości** agenta, ustawiane w Builderze pod jego
instrukcjami; agent bez nich proponuje cztery własne wiadomości czatu, w tym jedną
z pytaniem, co potrafi, i jedną z ustawieniem rutyny.

Menu **+** też pokazuje, co ma agent: **Skille**, **Połączenia** i **Wiedzę**.
Otwórz listę, wyszukaj pozycję, a wybór trafi do tekstu jako to samo `@Nazwa`.
**Połączenia** pokazują też usługi, których jeszcze nie masz podłączonych, z możliwością podłączenia.
W pokoju są to listy agenta wskazanego w wiadomości albo tego, który odpowiadał ostatnio;
wybór z listy tego drugiego wstawia też jego nazwę.

Listy rozmów zachowują głównego agenta i pokazują też Claude Code lub Codex, gdy zapisane raporty zadań potwierdzają ich pracę w danym wątku. Sidebar, czaty projektu, dashboard i historia Quick Ask korzystają z tych samych ikon i etykiet. Każdy coding harness pojawia się raz, pozostaje po odświeżeniu i nie zależy od bieżących ustawień czatu. Sam wybór harnessu bez jego uruchomienia nie dopisuje go do historii.

Panel Files otwiera się na kafelkach z podglądem każdego pliku - obrazem, pierwszymi liniami albo jego rodzajem - z przyciskiem dla każdego folderu najwyższego poziomu; **Pokaż jako listę** przełącza na drzewo, które grupuje pliki według folderów, rozróżniając identyczne nazwy w różnych katalogach. Podgląd HTML wczytuje lokalne arkusze stylów i ich zagnieżdżone zasoby przez ten sam mechanizm dostępu co stronę. Podgląd i Źródło pozostają oddzielne, a skrypty są wyłączone. Jeśli arkusza nie można odczytać, podgląd wskazuje, który plik zawiódł.

Pliki zmienione w turze mają skróty pod odpowiedzią, poza tymi, które tura już pokazuje: plik zapisany przez samego agenta ma kartę w turze, a strona opublikowana jako App pojawia się tylko jako App. Zadania programistyczne korzystają z zapisanego zestawu zmian, w tym edycji przez shell; zadanie bez niego używa raportu harnessu. Panel zadania oferuje **Cofnij to zadanie**, gdy możesz edytować jego pierwotny workspace, a snapshot jest kompletny. Skróty otwierają bieżące pliki workspace, a nie wersjonowaną kopię.

Cofnięcie działa jako trwałe zadanie w izolowanym workspace rozmowy. Snapshoty współdzielonych zakresów pozostają tylko do odczytu. Panel pokazuje postęp; nieznany wynik rezerwuje workspace, dopóki Ponów cofnięcie nie sprawdzi jego plików.

Snapshoty do cofania mają limit 2 MiB na plik i 16 MiB łącznie dla danych przed zmianą i po niej; większe zmiany można przeglądać bez cofania. Weryfikacja ogranicza też odczyty starszych snapshotów. Przyjmowanych jest sześć żądań na osobę i dwadzieścia na organizację na minutę, z lokalnym limitem podczas awarii Redis. W organizacji działa najwyżej jedno zadanie cofania naraz.

Czat grupuje komunikaty o postępie z wywołaniami narzędzi. Podczas pracy agenta widać najnowszy komunikat. Rozwiń wiersz pracy, aby przejrzeć wcześniejsze komunikaty i wywołania w kolejności ich wystąpienia. Odpowiedź końcowa, pytania, prośby o zatwierdzenie i wyniki wizualne pozostają widoczne. Po zatrzymaniu lub błędzie czat oznacza niedokończony tekst.

Rozwinięty krok narzędzia pokazuje wynik w czytelnej postaci: wyszukiwanie w sieci lub w wiedzy pokazuje źródła i fragmenty, a każde inne narzędzie, także z serwera MCP, pokazuje dane wejściowe i wynik jako pola, tabele, linki i tekst, z wyrenderowanym Markdownem. **Pokaż surowe dane** obok kroku pokazuje dokładne argumenty i wynik. Wykresy, wygenerowane multimedia, utworzone pliki i raporty zmian kodu pojawiają się raz w rozmowie, poza szczegółami pracy. Podglądy korzystają z tego samego uwierzytelnionego lub osadzonego dostępu co rozmowa.

Pytania pojawiają się wewnątrz rozmowy, poza dolnym obszarem pola wiadomości. Podczas wysyłania odpowiedzi opcje pozostają widoczne i zablokowane do potwierdzenia przez serwer. Potwierdzone pytanie zamienia się w krótkie podsumowanie; jedno rozwinięcie pokazuje wszystkie pytania i odpowiedzi. Przycisk nad polem wiadomości prowadzi do oczekującego pytania. Czytanie wcześniejszych wiadomości zachowuje pozycję, a nowe pytania nie przejmują fokusu.

Zgoda w czacie pokazuje tym więcej, im trudniej cofnąć wywołanie. Jeden zapis na platformie, który możesz cofnąć, na przykład komórka rekordu albo zadanie, to wiersz nad polem wiadomości z pytaniem w słowach tabeli, na przykład ze starą i nową wartością. Gdy czat może zapamiętać odpowiedź, pole wyboru wyłącza pytania o to narzędzie w tej rozmowie.

Zaproszenie, udostępnienie, zmiana widoczności lub roli, publikacja i publiczny link mają całą kartę: kto i co z nazwy, co stanie się od razu, oraz przycisk z nazwą czynności. [Plan](governance.md#plan-approval) wymienia kroki, oznacza te objęte zgodą i mówi, które zapytają ponownie.

Każde inne wywołanie pokazuje operację, ikonę, temat i miejsce docelowe.

Wiadomość przed wysłaniem pokazuje na karcie swoją treść. Dokładne argumenty są pod Szczegółami, a **Popraw** odrzuca wywołanie i przekazuje agentowi, co zmienić. O tym, kto może odpowiedzieć i co da się zapamiętać, decydują te same zasady co w kolejce zatwierdzeń.

Zakończona aktywność ma spokojny znacznik ukończenia, oczekujące kroki osobny status, a działające kroki zachowują ikonę operacji zamiast osobnej animowanej kuli przy każdym wywołaniu. Gdy delegat prosi o tool z bramką, karta podaje jego nazwę („Asked by …”), tak jak karta Approvals.

Ponowne otwarcie czatu odtwarza też zatwierdzenia i pytania narzędzi subagenta, których nie ma na osi głównego agenta. W trakcie zatwierdzonego wznowienia przez HTTP wstrzymany subagent jest pokazywany jako pracujący. Zakończony opublikowany subagent zachowuje własny wynik, gdy agent nadrzędny zatrzyma się na kolejnej decyzji.

Napływający tekst pozostaje czytelny podczas ładowania modułu formatowania Markdown. Pole wiadomości ma nieprzezroczyste tło i delikatny stan fokusu, bez animowanej ramki i rozmywania treści pod spodem.

Rozwinięte szczegóły pracy mają ograniczoną wysokość i własne przewijanie zarówno na żywo, jak i w historii. Sąsiadujące segmenty jednego agenta i uruchomienia mają wspólne podsumowanie oraz czas rozpoczęcia, także gdy zawierają komunikaty między narzędziami i wznowienia po zatwierdzeniu. Inny agent lub wiadomość użytkownika pomiędzy segmentami rozpoczyna osobny turn. Zakończone i zagnieżdżone wymiany agentów pozostają dostępne, także raporty agentów programistycznych. Otwórz wymianę, aby przeczytać instrukcje, odpowiedź i zwinięte rozumowanie.

Udane zapisy MCP pokazują karty z linkami do projektów, tabel, zadań, rekordów, agentów, workflow, skilli i Context. Błędy nie tworzą kart sukcesu. Wysłana wiadomość pojawia się blisko góry z miejscem na odpowiedź; ręczne przewijanie zachowuje pozycję. Listy Person i Agent przewijają się w oknie rekordu. Pytania działają także po wznowieniu czatu przez HTTP po zatwierdzeniu operacji.

Powiadomienia o wynikach pojawiają się przy polu wiadomości. Po ponownym otwarciu lub odświeżeniu rozmowy oczekujące zgody na wywołanie narzędzia wracają jako karty ze szczegółami i przyciskami Zatwierdź i Odrzuć dla osób uprawnionych do decyzji. Inbox również pokazuje powiadomienia o zgodach. Pojedyncza prośba o zgodę ma formę kompaktowego paska z rozwijanymi szczegółami. W Inboxie rozmowa z agentem pozostaje widoczna, a pozostałe akcje są w menu wiersza. Czat wyróżnia linki do zasobów konsoli, a kod w treści zdania ma osobne neutralne tło.

**Pod odpowiedzią.** Agent z [Następnymi krokami](reference/capabilities.md#follow-ups)
proponuje pod najnowszą odpowiedzią do trzech następnych kroków jako przyciski, a
kliknięcie wysyła jeden z nich. Linijka mówi, co zanotował o tobie albo co
zapomniał, z **Zarządzaj (Manage)** prowadzącym do
[samych notatek](reference/capabilities.md#memory-files) - poproś, żeby coś
zapomniał, a zapomni. Gdy prośba wymaga capability, której agent nie ma, karta
proponuje ją włączyć albo poprosić o to właściciela agenta
([jak](reference/capabilities.md)).

**Zachowanie prośby, która zadziałała.** Najedź na własną wiadomość: kalendarz
zamienia ją w rutynę - ten sam prompt, domyślnie co tydzień, na agencie, który
odpowiedział - a robot, dla tego, kto może edytować i publikować agentów, otwiera
nowy czat z AgenticOS z prośbą o zbudowanie agenta, który to robi.
Najedź na odpowiedź, a zakładka otwiera czat, w którym prosi AgenticOS, żeby zrobił
[skill](skills.md) z tego, jak to zostało zrobione, i każdy agent zrobił to
następnym razem tak samo; dostaje twoją prośbę i odpowiedź, a przycisk widzi ten,
kto może pisać skille.

**Linki, które wskazują.** Link do konsoli, który agent napisze w odpowiedzi -
„tu jest przycisk, który podłącza twój Gmail” - otwiera tę stronę bez
przeładowania konsoli, a `?highlight=` w nim wskazuje kontrolkę, którą nazywa,
tak jak linki Architekta.

**AgenticOS odpowiada na powitanie jak współpracownik.** Samo „cześć” dostaje
jedno lub dwa zdania odpowiedzi, po imieniu, gdy je zna, z dwiema lub trzema
rzeczami, które mógłby zrobić dalej, dopasowanymi do tego, co już wie: twojej roli
i pracy z profilu, tego, co o tobie pamięta, bieżącego projektu i dotychczasowej
rozmowy. Na samo powitanie nie wywołuje żadnego narzędzia. Wspomina o zadaniu,
karcie w Inbox lub akceptacji tylko wtedy, gdy ma już taką przed sobą i jest
aktualna, i nigdy nie informuje, że coś sprawdził i nic nie znalazł. Pierwsza
wiadomość, która już o coś prosi, dostaje pracę zamiast powitania.

**Osobista pomoc.** Gdy organizacja ją włączy, platforma łączy dostępne rozmowy
z Twoją pamięcią, profilem, widocznymi projektami, prywatnymi lub przypisanymi
zadaniami, aktualnymi rutynami, metadanymi widocznych tabel i wcześniejszymi decyzjami w Inboxie. Rekordy tabel są odczytywane tylko jako zadania o określonym schemacie. Istotne zmiany
zlecają odświeżenie w tle; poranny przegląd pozostaje dodatkowym zabezpieczeniem.
Historia jest indeksowana fragmentami z cytatami wskazującymi źródła. Niezmienione
fragmenty korzystają z zapisanego indeksu, a niezmieniony odczyt nie wywołuje modelu.
Duże historie są kontynuowane w kolejnych zadaniach, zamiast ograniczenia do siedmiu
dni i pierwszych 400 znaków. Obowiązują uprawnienia, rezygnacja i limity wydatków.

Propozycja musi wskazywać źródła i przejść osobną ocenę modelu. Może dotyczyć agenta
na żądanie, pracy cyklicznej, istniejącego zadania lub przydatnej dostępnej funkcji.
Uwierzytelniona odpowiedź na natywne pytanie jest wypowiedzią użytkownika; dowolny
wynik zewnętrznego narzędzia nią nie jest. Brakujące ustalenia harmonogramu pozostają
pytaniami. Propozycje trafiają do **Sugestie** (Suggestions), a ustalenia rutyn do **Wyniki rutyn** (Routine
results). Otwarcie propozycji rozpoczyna konkretną rozmowę, bez uruchomienia pracy.
Płatne działania, harmonogramy i publikowanie nadal wymagają odpowiednich zgód.
Usunięta rutyna nie jest traktowana jako wstrzymana, a odrzucony pomysł nie wraca.
Listy zadań i zasobów są ograniczone i w razie potrzeby oznaczane jako niepełne;
brak pozycji na niepełnej liście nie dowodzi, że jej nie ma.

Memory maintenance daje pierwszeństwo wypowiedziom użytkownika przy dopasowaniu
do budżetu kontekstu i uwzględnia uwierzytelnione odpowiedzi na natywne pytania
w kolejności czasowej. Zachowuje zasady trwałości i zakresu pamięci: tymczasowe
zadanie nie staje się stałym stanowiskiem. Link `?agent=<slug>` otwiera danego agenta.

**Godziny pracy** w **Settings → Profile** mówią agentom, kiedy pracujesz, więc
rutyna, którą zaproponują, wypada w twoim dniu. Nic na nie nie czeka: to wiedza
dla agenta, nie harmonogram.

Po ponownym otwarciu rozmowy widzisz najnowsze wiadomości. Wybierz **Wczytaj wcześniejsze wiadomości** nad historią, aby przeczytać starsze tury. Trwające odpowiedzi i niezapisane wyniki pozostają widoczne podczas odświeżania zapisanej historii.

Jeśli nie uda się zapisać odpowiedzi asystenta, czat poprosi cię o skopiowanie potrzebnego tekstu przed opuszczeniem rozmowy. Dotyczy to również częściowych odpowiedzi z przerwanych uruchomień. Tekst przesłany na żywo pozostaje widoczny, ale może go zabraknąć po ponownym otwarciu rozmowy.

**Gdy agent pracuje**, to, co wysyłasz, czeka na jego odpowiedź, jak w każdym
czacie: stoi w kolejce nad kompozytorem i wychodzi, gdy run się skończy.
Przeciągnij wiadomość w kolejce albo użyj jej strzałek, żeby zmienić kolejność.
**Wyślij teraz** (Send now) wysyła ją zamiast tego do trwającego zadania - agent czyta ją w
następnym kroku i zmienia kurs bez zaczynania od nowa, a w rozmowie pojawia się
tam, gdzie dotarła, podpisana nazwą osoby, która ją wysłała. Wiadomość z plikami
zawsze czeka na odpowiedź. Slack, Telegram i Mattermost działają po swojemu, jak
opisuje [Kanały](channels.md).

**Wychodzenie w trakcie odpowiedzi.** Nie musisz czekać. Zamknij kartę, wyjdź z
aplikacji albo otwórz inną rozmowę, a agent dokończy odpowiedź sam: trafi ona do
rozmowy, a Inbox - i e-mail, jeśli zostawiasz je włączone dla runów, które się
kończą albo nie udają - powie Ci, że jest, z linkiem do niej. Tura, która po
godzinie bez nikogo przy ekranie wciąż trwa, zostaje zatrzymana i dostajesz o tym
informację ([`CHAT_DETACHED_TURN_MINUTES`](configuration.md#a-chat-turn-left-running)).
Taka, która czeka na zatwierdzenie albo na Twoją odpowiedź na pytanie, powiadamia
Cię przez nie.
Gdy wrócisz, zanim odpowiedź się skończy - do rozmowy, z innej karty, po
odświeżeniu strony - czat podejmie ją tam, gdzie jest, ze wszystkim, co agent już
zrobił, i dalej rysuje ją na bieżąco. Zerwane połączenie wraca samo, a odpowiedź się
uzupełnia.

**Zatrzymaj generowanie** zatrzymuje rozpoczętą przez Ciebie turę także po
odświeżeniu czatu. Pole wiadomości pokazuje, że żądanie czeka na odpowiedź
serwera. Czat informuje Cię, gdy nie może wysłać żądania lub potwierdzić
wyniku. W udostępnionym czacie **Przestań obserwować** zamyka podgląd na żywo
tury innej osoby. Agent nadal odpowiada.

**Na telefonie** czat działa jak komunikator: pole wpisywania zostaje nad
klawiaturą, a rozmowa przy ostatniej wiadomości, gdy klawiatura się otwiera,
Enter zaczyna nową linię, a załącznik i
dyktowanie są pod jednym **+**. Pola nigdy nie są na tyle małe, żeby iOS je
przybliżał.

Konsola śledzi wysokość widocznego obszaru i jego przesunięcie w pionie. Po uzyskaniu lub utracie fokusu na ekranie dotykowym mierzy też przejście klawiatury przez maksymalnie sekundę, aby opóźnione zdarzenie nie wymagało wpisania znaku do ustawienia pola wiadomości. Powiększanie gestem zachowuje zwykłą nawigację po stronie.

**Rysunki.** Agent z [Wizualizacjami](reference/capabilities.md#visuals) rysuje pod
swoją wiadomością - diagram, explainer z suwakami, scenę 3D - a ty widzisz, jak powstaje
w trakcie pisania. Skrypty uruchamiają się po ukończeniu rysunku. Przycisk
w prawym górnym rogu otwiera panel boczny. Karta **Kod** wyróżnia kolorami
składnię SVG i HTML. W panelu możesz też pobrać rysunek, skopiować SVG jako
obraz, powiększyć rysunek lub zapisać go w formie
[aplikacji](artifacts.md#visuals) z linkiem do udostępnienia. Gdy rysunek zgłosi błąd,
agent już o nim wie; **Napraw** prosi go ponownie. Gdy agent poprawia rysunek w tej
samej odpowiedzi, widać tylko poprawioną wersję. Na telefonie stuknięcie otwiera go w
obszarze roboczym. Karta **Ostatnie wizualizacje** na dashboardzie pokazuje najnowsze
rysunki zrobione dla ciebie, a każdy otwiera rozmowę, w której powstał.

**Wersje robocze.** Agent z [Wersjami roboczymi](reference/capabilities.md#drafts)
pokazuje tekst, który wyślesz lub wkleisz gdzie indziej - e-mail, odpowiedź, wpis -
jako kartę w swojej odpowiedzi. Każda część ma własną ikonę kopiowania, która
kopiuje zwykły tekst; kilka wariantów jednej wersji roboczej to zakładki w jednej
karcie. Własne **Kopiuj** wiadomości obejmuje też jej wersje robocze.

**Oglądanie przeglądania.** [Przeglądarka](reference/capabilities.md#browser-automation)
otwiera pełny panel obok rozmowy, gdy jest na to miejsce. Gdy agent używa Browser lub
Desktop, otwiera się odpowiedni podgląd, również dla już działającego środowiska.
Wczytanie historii go nie otwiera; zamknięty podgląd pozostaje zamknięty do kolejnej
akcji narzędzia. Aktualizacje gotowości i odtworzenie strumienia po ponownym połączeniu
go nie otwierają. Lista rozmów zachowuje ręczny wybór. Na telefonie panel zajmuje cały ekran. Własna przeglądarka dopasowuje się do panelu,
gdy nikt inny nią nie steruje. Podczas pracy agenta lub sterowania przez inną osobę
obraz zachowuje proporcje.

Karty stron w przeglądarce używają tych samych ikon witryn co linki w odpowiedzi.
Każda odpowiedź zachowuje jeden mały link na kartę przeglądarki, z ikoną strony,
tytułem i domeną. Nawigacja aktualizuje ten link zamiast dodawać kolejną kartę.
Link otwiera ten sam panel. Zapowiedzi i kroki narzędzi są pod jednym rozwijanym
wierszem pracy; końcowa odpowiedź i pytania pozostają widoczne.

[Środowisko na czas rozmowy](sandbox.md#conversation-environments) zachowuje żywą
stronę do **End** lub limitu bezczynności. Starszy tryb na czas runu zamyka stronę
po jego zakończeniu. **Wznów sesję** może odtworzyć prywatny checkpoint przez maksymalnie
godzinę: adresy, cookies i local storage, ale nie niezapisane formularze ani pamięć
JavaScript. Agent odczytuje nowe numery elementów.

**Przejmowanie przeglądania.** Gdy przeglądanie trwa, **Przejmij** w pasku pod stroną, który mówi, kto steruje,
zatrzymuje agenta po bieżącym kroku i oddaje ci stronę, w tym samym oknie: klikaj, pisz,
przewijaj, wklejaj. **Oddaj** i agent kontynuuje od miejsca, w którym skończyłeś. Gdy
agent nie przejdzie strony sam - logowanie, captcha - przeglądarka mówi _Agent
cię potrzebuje_ i po co. Ktoś, kto może oglądać runy, ale nie edytować agenta, może
patrzeć, ale nie sterować. To samo okno otwiera się na osobnej stronie z linku z kanału.
Zobacz [Przeglądarka](reference/capabilities.md#browser-automation).

**Wskazywanie na stronie.** Przycisk z dymkiem w pasku przeglądarki pozwala kliknąć
miejsce na stronie i dopisać do niego notatkę - _ten przycisk, nie tamten_. **Dodaj do wiadomości** (Add to
message) wkłada stronę do Twojej wiadomości jako obrazek z zaznaczonym miejscem, razem
z notatką i adresem strony, do wysłania albo dopisania reszty. Działa też po skończonym
przeglądaniu, na jego ostatnim obrazie.

**Zostajesz zalogowany.** Gdy przeglądanie działa w Twoim imieniu - Twój czat, Twoja
wiadomość prywatna, Twój własny harmonogram - **Oddaj** proponuje _Zapamiętaj moje
logowanie do_ strony, na której jesteś. Zaznacz to po zalogowaniu, a kolejne
przeglądania w Twoim imieniu startują tam zalogowane: ciasteczka i dane strony są
zapieczętowane w vault tylko dla Ciebie, nigdy nie są pokazywane i nie są używane dla
odwiedzającego widget, wspólnego kanału, klucza API ani wyzwalacza zdarzeń.
**Ustawienia → Logowania** pokazują zapamiętane strony, a **Zapomnij** sprawia, że
następne przeglądanie zaczyna się wylogowane. **Zaloguj się do strony** otwiera tam
przeglądarkę na dowolnej stronie tylko dla Ciebie, zanim agent będzie jej potrzebował:
zaloguj się, oddaj ją z zaznaczonym polem, a logowanie zostanie zapamiętane tak samo.
Wymaga przeglądarki wdrożenia do logowania
([`BROWSER_SIGN_IN_CDP_URL`](configuration.md)).

**Zatrzymanie oczekującego uruchomienia.** Przycisk **Stop** pozostaje dostępny, gdy
agent czeka na odpowiedź, zatwierdzenie lub połączenie konta. Działa również po
odświeżeniu strony z oczekującym pytaniem lub zatwierdzeniem. Zatrzymanie zamyka
oczekujące wywołania bez wznawiania modelu i zachowuje zapisany koszt. Możesz zatrzymać
własne uruchomienie. Osoby uprawnione do zatwierdzania mogą też zatrzymać uruchomienie
oczekujące na zatwierdzenie. Żeby zatrzymać cudze uruchomienie w pokoju, muszą nadal
do niego należeć. Jeśli tymczasowy błąd uniemożliwi zatrzymanie, karta pozostaje
dostępna do ponownej próby.

### Co może pokazać odpowiedź { #answer-rendering }

Odpowiedź to Markdown, a kilka jego elementów jest rysowanych, a nie wypisywanych:

- **Diagramy.** Blok kodu `mermaid` staje się diagramem. Na wąskim ekranie zachowuje
  czytelny rozmiar i przewija się w bok. Diagram renderuje się w izolowanej ramce, która dopuszcza tylko osadzone obrazy.
  Gdy renderer odrzuci diagram, można przeczytać jego źródło. Kliknięcie bloku wstawia
  pytanie o niego do pola wiadomości.
- **Wykresy.** Wykres można w miejscu przełączyć na tabelę albo jedną liczbę. Wskazanie
  słupka pokazuje dokładną kwotę.
- **Wzory.** `$$ ... $$` jest składane jako wzór. Pojedynczy `$` zostaje tekstem, więc
  ceny pozostają cenami.
- **Zmiany.** Blok `diff` pokazuje usunięte wiersze na czerwono, a dodane na zielono,
  jak w poprawkach do umowy.
- **Tabele** sortują się po klikniętym nagłówku kolumny: rosnąco, malejąco, a potem w
  kolejności, w jakiej napisał je agent.
- **Cytowania.** Najechanie na numer cytowania pokazuje podgląd źródła, a kliknięcie
  otwiera **Źródła** na tym fragmencie. Na telefonie dotknięcie od razu otwiera
  **Źródła**.
- **Wyniki.** To, co zrobiła tura, widać na kartach: nowe wiersze w swojej tabeli, stara
  wartość obok nowej, zadania do odhaczenia lub przeciągnięcia między kolumnami, decyzja
  ewaluacji z odpowiedzią, która się pogorszyła, i kwadrat na każdy uruchomiony test.

W głównym czacie dotknij miniatury, aby powiększyć obraz. W zamkniętym
bloku `html` wybierz **Podgląd**, aby zobaczyć prosty tekst ze znacznikami,
np. `<details>` z `<summary>`. Nieobsługiwane znaczniki, skrypty i style
pozostają w widoku kodu.

**Intelligent UI.** Opisz, co chcesz ustalić. Możesz napisać „Mam 90 minut
na spacer i obiad. Zacznijmy od 45 minut na każde. Chcę sprawdzić różne
proporcje”. Agent może sam dodać suwak. Możesz też podzielić pulę na 3–8
części. Przesunięcie jednego suwaka zmienia pozostałe tak, by suma pozostała
stała. Poproś o przedstawienie 2–6 ofert na kartach i wybierz jedną z nich.

Na tym urządzeniu przeglądarka zapamiętuje ustawienia suwaków, wybraną
kartę, sortowanie tabeli i zakładkę **Kod** lub **Podgląd** dla każdej
wiadomości. Każde konto i organizacja mają własne ustawienia. Wyczyszczenie
danych witryny je usuwa. Agent pozna Twój wybór, gdy mu o nim napiszesz.

Jeśli masz prawo tworzenia aplikacji, wybierz **… → Zapisz w Apps**. Powstanie prywatny
szkic w Markdown z bieżącymi wartościami lub wybraną ofertą. Aby go edytować,
wybierz **Otwórz szkic**. Do prywatnych szkiców mają też dostęp właściciele
i administratorzy organizacji. Zobacz [Apps](artifacts.pl.md).

W głównym czacie tekstowym agenci otrzymują te wskazówki przy każdej
wiadomości. Dotyczy to też wcześniej opublikowanych agentów. Agent może
wybrać tabelę do porównania dokładnych wartości lub wykres do pokazania
trendu, jeśli ma dostęp do wykresów. Nadal możesz poprosić o sam tekst.
Aby poprosić wprost o suwak, podaj agentowi poniższy wzór JSON z liczbami
całkowitymi i poproś o blok kodu oznaczony `ui`.

```json
{"type":"allocation","label":"Spacer","remainder":"Obiad","value":45,"total":90,"unit":"min"}
```

Przy co najmniej trzech częściach zastąp pola `label`, `remainder` i `value`
na najwyższym poziomie polami `title` i `items`. Każdy element ma własną
etykietę `label` i liczbę całkowitą `value`. Suma liczb musi być równa
`total`. Przykład kart ofert to
`{"type":"offers","title":"Wsparcie","options":[{"label":"Podstawowe","price":"10 zł"},{"label":"Plus","detail":"Pomoc telefoniczna"}]}`.

Na telefonie przewiń w górę, aby zatrzymać automatyczne przewijanie.
Strzałka w dół przenosi na koniec. Na obsługiwanym urządzeniu przytrzymaj
odpowiedź i wybierz **Czytaj na głos**. Odtwarzacz nad polem wiadomości
używa lokalnego głosu. W wygenerowanych nagraniach z tekstem źródłowym
podświetlenie słowa jest przybliżone i zależy od długości nagrania.

### Dyktowanie { #dictation }

Mikrofon stoi obok Wyślij przy każdym agencie, a także w menu `+`. Zamienia mowę
na tekst w polu i nigdy go nie wysyła: to, co powiesz, trafia tam, gdzie był
kursor, gdy nacisnąłeś mikrofon, gotowe do edycji, i nigdzie nie idzie, dopóki
nie naciśniesz Wyślij. Sposób transkrypcji wybiera agent, na zakładce Dyktowanie
[swojej karty Głos (Voice)](#an-agents-voice-card):

- **Transkrybuj u providera** włączone — przeglądarka nagrywa, a ten deployment
  wysyła nagranie do providera agenta albo do domyślnego providera organizacji.
  Działa w każdej przeglądarce, która potrafi nagrywać. Endpoint, jego limity i
  to, co jest zapisywane, opisuje [Dyktowanie w czacie](ml-services.md#dictation-in-chat).
- Wyłączone albo bez klucza, którym można wysłać — własne rozpoznawanie mowy
  przeglądarki, więc dźwięk trafia do jej dostawcy (Google, Apple) i nic nie
  kosztuje.
  Firefox nie ma wbudowanego rozpoznawania mowy. Kompozytor informuje, jeśli mikrofon lub rozpoznawanie są niedostępne.

Przy dyktowaniu u providera główny czat pokazuje wewnątrz kompozytora Anuluj, poziom dźwięku, licznik czasu i Stop.
**Enter**
zatrzymuje i transkrybuje, **Escape** anuluje, a nic, co wpiszesz albo naciśniesz
w trakcie nagrywania lub transkrypcji, nie zostaje wysłane. Nagranie zatrzymuje
się samo na najdłuższym dyktowaniu organizacji i jest transkrybowane, a mikrofon
odłączony w trakcie kończy je tak samo, zamiast je odrzucać. Gdy wysyłanie trwa
dłużej niż sekundę, pigułka pokazuje, ile już poszło; potem mówi
**Przepisywanie**, dopóki nie przyjdzie tekst.

Rozpoznawanie w przeglądarce pokazuje **Słuchanie** i akcję **Zakończ dyktowanie**. Wpisanie lub wysłanie tekstu kończy dyktowanie. Główny przycisk zmienia się w Wyślij, gdy wiadomość jest gotowa.

Komunikaty dyktowania pojawiają się nad kompozytorem: prośba o uprawnienia, zablokowany albo brakujący mikrofon, ostatnie
30 sekund, pięć sekund bez dźwięku, nagranie krótsze niż sekunda (nie wysłane),
nagranie zatrzymane na limicie i każda porażka. Ile słów wstawiono, słyszy
czytnik ekranu, ale nie jest to pokazywane, bo słowa są w polu.

Nagranie, które zawiodło z powodu, który ponowne wysłanie może usunąć - błąd lub
przekroczenie czasu po stronie providera, sieć, limit na minutę - jest trzymane,
dopóki nie naciśniesz **Ponów** albo **Odrzuć**. Każda inna porażka niczego nie
trzyma. Większość zawiodłaby ponownie tak samo: nie usłyszano mowy, nagranie
jest za duże, dyktowanie nie jest skonfigurowane albo jest skonfigurowane źle,
na przykład gdy serwer transkrypcji nie odpowiada w JSON. Nagranie odrzucone, bo
nastąpiło wylogowanie albo nie możesz dyktować temu agentowi, też nie jest
trzymane: nagraj ponownie, gdy się zalogujesz lub dostaniesz dostęp.

Poświata wokół pola na hostowanej stronie, gdy mówisz, idzie za ustawieniem **Animacja
dyktowania (Voice glow)** w **Ustawienia → Profil → Wygląd (Settings → Profile →
Appearance)**, obok motywu i ustawienia **Animacje (Motion)**: **Wyrazista
(Vivid)**, **Subtelna (Subtle)** (domyślnie) albo **Wyłączona (Off)**. Jest
zapamiętywana dla każdej przeglądarki. **Animacje** decydują, ile ruchu pokazuje
cała konsola: **Systemowe (System)** idą za ustawieniem ograniczenia
ruchu w systemie operacyjnym, **Ograniczone (Reduce)** ograniczają ruch bez
niego, a **Pełne (Full)** (domyślne w nowej przeglądarce) zachowują ruch niezależnie od systemu operacyjnego. Gdy ruch jest ograniczony, nie ma żadnej poświaty, pasek
pojawia się bez wysuwania, a poziom dźwięku to pięciostopniowy wskaźnik.

**Kroki workflow** w tej samej karcie wybierają, jak kanwa workflow rysuje krok:
**W kolorze (In colour)** (domyślnie) rysuje każdy krok w barwie jego rodziny,
**Prosty (Simple)** zostawia kafelki neutralne, a minimapę szarą. Ustawienie jest
zapamiętywane dla każdej przeglądarki; ten sam przełącznik jest na pasku narzędzi
kanwy. Zobacz [Jak rysowany jest krok](workflows.md#how-a-step-is-drawn).

### Karta Głos (Voice) { #the-voice-card }

Na stronie **Członkowie (Members)** organizacji, dla kogoś z `org:settings`.
Trzyma **domyślny** speech-to-text, który dziedziczą agenty i boty kanałów, oraz
to, jak długo może trwać dyktowanie; to, czy agent dyktuje u providera albo
odbiera rozmowy, włącza się na jego własnej karcie Głos (Voice). **Maksymalna
długość nagrania** to od 10 sekund do 10 minut. **Domyślny provider** to provider
i model z katalogu speech-to-text oraz język (automatyczne rozpoznawanie albo
jeden stały język, co jest dokładniejsze). To także to, do czego
[boty kanałów](channels.md#what-every-channel-shares) ustawione na
dziedziczenie wysyłają swoje wiadomości głosowe; **Brak (None)** go czyści.

**Klucz**, obok providera, to klucz z vaulta, którym wysyłany jest domyślny
provider. Lista obejmuje klucze API, których przeznaczeniem jest ten provider i
które widzi cała organizacja - platforma wydaje ten klucz na dyktowanie każdego
członka i każdego dziedziczącego bota, więc prywatny klucz członka nie jest
oferowany i zostaje odrzucony, jeśli zostanie wysłany. Gdy jest dokładnie jeden
taki klucz, jest wybierany za ciebie i w każdym razie zapisywany po nazwie; nic
nie wybiera klucza w trakcie działania. Provider bez klucza jest oznaczony **brak
klucza dla tego providera**, a selektor prowadzi do vaulta, żeby go dodać. Gdy
domyślny provider nie może działać - model wycofano z katalogu albo klucz
usunięto lub uczyniono prywatnym - karta to mówi i prosi o **wybranie klucza**,
gdy brakuje właśnie jego.

Dla kogoś, kto ma też `runs:view`, karta zaczyna się jedną linią o tym, co
organizacja przetranskrybowała w ostatnich 30 dniach — „42 min · 118 nagrań (30
bez długości)” — w dyktowaniu, wiadomościach głosowych kanałów i API. **Pokaż
podział** rozbija to na agenty i boty kanałów. Minuty liczą tylko nagrania,
których długość została podana, więc linia mówi, ilu nie podano; jest ukryta,
dopóki nic nie przetranskrybowano. Liczby pochodzą z
[`GET /ml/calls/summary`](ml-services.md#what-is-recorded).

### Karta Głos (Voice) agenta { #an-agents-voice-card }

Zakładka **Budowa** (Build) agenta ma kartę **Głos (Voice)** po ustawieniach modelu, z
dwiema zakładkami: **Rozmowy głosowe** i **Dyktowanie**.

**Dyktowanie** trzyma **Transkrybuj u providera**. Włączone, mikrofon w czacie
wysyła nagranie do providera: **Własny tego agenta** (domyślnie) wybiera parę z
katalogu i klucz, którym ją wysłać - klucz API tego providera, który możesz
zobaczyć, bo publikacja pożycza go każdemu, kto może uruchomić agenta - a dopóki
go nie wybierzesz, używany jest domyślny provider organizacji, wskazany z nazwy.
**Organizacji** zostawia providera, model i klucz organizacji. Wyłączone albo bez
klucza, którym można wysłać, transkrybuje przeglądarka, co nic nie kosztuje.
Dostawca i model są widoczne tylko przy włączonym przełączniku, tak jak model
rozmów pojawia się dopiero po zezwoleniu na rozmowy.

Język wybiera się osobno: dziedziczony z organizacji albo stały - więc polski
agent może zachować providera i klucz organizacji. Karta jest częścią spec,
zapisywana z wersją roboczą i aktywna po publikacji agenta, a dotyczy
[dyktowania](#dictation) do tego agenta i wiadomości głosowych, które dziedziczą
jego boty kanałów. Resztę opisuje
[kolejność](ml-services.md#which-engine-a-recording-reaches).

### Rozmowy głosowe { #voice-calls }

[Rozmowa głosowa](voice.md) to mówiona rozmowa z opublikowanym agentem: mówisz,
on odpowiada na głos, a ty możesz mu przerwać. Rozmowy włącza się w agencie;
organizacja nie ma ustawień rozmów.

- **Karta Głos (Voice) agenta**, na zakładce **Rozmowy głosowe**: provider i
  model rozmowy (dla Azure nazwa deploymentu i jego model bazowy), klucz, głos z
  przyciskiem **odtwarzania**, żeby go usłyszeć, język mówiony (albo **Za
  rozmówcą**), **Najdłuższa rozmowa** (10 minut, gdy nieustawiona, najwyżej 50)
  oraz **Instrukcje dla rozmów**. Karta wymienia, co agent
  [przekazuje swojemu modelowi tekstowemu](voice.md#handing-work-off) w
  rozmowach, mówi, że guardrails nie mogą odfiltrować wypowiedzianych słów, zanim
  zostaną usłyszane, i że rozmowy są zapisywane jako tekst, bez zachowywania
  dźwięku. Zaczyna działać po publikacji agenta.
- **Przełącznik Rozmowy głosowe embeda**, w formularzach widżetu i hostowanej
  strony - zobacz [Kanały](channels.md#voice-calls-on-a-widget-or-a-hosted-page).

Zanim zaproponuje rozmowę, konsola pyta, czy ten agent może ją odebrać
(`GET /agents/{id}/voice`), żeby nikt nie udzielał dostępu do mikrofonu tylko po
to, by zostać odrzuconym. Odpowiedź mówi, czego brakuje: głosu ustawionego w
agencie, modelu, który nadal jest oferowany, albo klucza.

**Przycisk rozmowy** stoi w kompozytorze czatu w miejscu „Wyślij”, dopóki pole
jest puste - po wpisaniu czegoś wraca „Wyślij” - przy każdym
agencie. Gdy ten agent nie może odebrać rozmowy, przycisk jest przekreślony, a
najechanie, fokus albo naciśnięcie mówi dlaczego. Ktoś, kto może edytować
agenta, dostaje **Otwórz w Agent Builderze**, co otwiera jego kartę Głos (Voice)
na zakładce Rozmowy; każdy inny słyszy, żeby poprosił kogoś, kto może.

W trakcie rozmowy nad kompozytorem stoi **pasek** tej samej szerokości, a sam
kompozytor zostaje taki, jaki był, razem z wersją roboczą i załącznikami. Pasek
pokazuje twarz i nazwę agenta, co robi rozmowa, jej czas, falę dźwięku obu głosów,
push-to-talk, **Wycisz** i **Zakończ**. Na telefonie fali nie ma, a dotknięcie
twarzy otwiera większy widok z wypowiadanymi słowami.

Rozmowę kończy tylko
Zakończ rozmowę; otwarcie innej konwersacji albo nowego czatu ją rozłącza. Domyślnie
mówi się bez trzymania przycisku; **push-to-talk** (przytrzymaj przycisk albo
Spację) to wybór zapamiętywany w przeglądarce. Przy ograniczonym ruchu falę
zastępuje schodkowy miernik poziomu.

Rozmowa przechodzi przez stany, które nazywa pasek: łączenie, słuchanie, ty
mówisz, myślenie, agent mówi, przerwanie, praca nad narzędziem, czekanie na twoje
zatwierdzenie, zatwierdzenie, którego nie możesz udzielić, prawie koniec czasu i
zakończenie - przez ciebie, przez limit, zerwane połączenie albo awarię.

Rozmowa toczy się w konwersacji: każda tura jest rysowana jako wiadomość, którą
się stanie, rośnie słowo po słowie w miarę mówienia, czytnik ekranu słyszy każdą
linię, gdy jest ostateczna, a zapisana wiadomość zajmuje jej miejsce bez
żadnego przesunięcia, więc rozmowa zostaje potem w historii i możesz dalej
pisać. Gdy agent myśli albo uruchamia narzędzie, konwersacja mówi o tym tam,
gdzie pojawi się jego odpowiedź.

Gdy mówisz, twoja wiadomość ma nagłówek **Ty, mówisz teraz**, a jej kilka
ostatnich słów jest szarych: rozpoznawanie mowy może je jeszcze zmienić. Ciemnieją,
gdy mówisz dalej, a cała wiadomość ustala się, gdy skończysz.

**Zatwierdzenia** zapadają w rozmowie: karta w konwersacji pokazuje narzędzie,
jego dokładne argumenty i to, co usłyszano, że powiedziałeś, z odliczaniem 60
sekund. Decydują tylko jej przyciski; powiedzenie „tak” niczego nie zatwierdza.
Bez `approvals:decide` karta mówi, że narzędzie wymaga zatwierdzenia, którego
nie możesz udzielić głosem, i proponuje zakończyć rozmowę i kontynuować pisemnie.
**Pytania**, które zadaje agent, pojawiają się jako karta pytania czatu, także
czytana na głos: stuknij odpowiedź albo po prostu ją powiedz. Praca, którą agent
[przekazuje swojemu modelowi tekstowemu](voice.md#handing-work-off), pokazuje
każdy krok w trakcie, a kroki zostają potem na turze. **Limity** są mówione:
minutę przed końcem najdłuższej rozmowy dostajesz ostrzeżenie, a gdy skończy się
czas albo budżet, agent mówi jedno zdanie i rozmowa się kończy.

**Pasek nad kompozytorem** wskazuje to, co wymaga twojej uwagi: prośbę o
mikrofon, czekające zatwierdzenie (z **Pokaż kartę**), ostatnią minutę, limit
kończący rozmowę, ponowne łączenie albo to, jak działa push-to-talk. Gdy rozmowa
się kończy, karta w konwersacji mówi, jak długo trwała i ile tur zapisano, albo
jaki limit ją zakończył, z przyciskiem **Zadzwoń ponownie**. Rozmowa, która w
ogóle się nie zaczęła, mówi dlaczego nad kompozytorem, z **Spróbuj ponownie**.

W **Aktywności (Activity)** rozmowa to jeden wiersz z plakietką mikrofonu, a
filtr rodzaju (**Tekst** albo **Rozmowy głosowe**) zawęża do rozmów; rozmowa,
która się ponownie połączyła, to nadal jeden wiersz, z czasem i kosztem
wszystkich połączeń zsumowanymi. W **Według wersji (By version)**, nad listą runów
jednego agenta, każde jej połączenie liczy się jako run. Karta pulpitu **Minuty rozmów (Voice minutes)**,
w pasie Użycie dla posiadacza `runs:view`, pokazuje minuty i liczbę rozmów w
okresie oraz trzech najczęstszych agentów.

### Reakcje i akcje wiadomości { #reactions }

Każda wiadomość jest dymkiem: wiadomość agenta w jasnym odcieniu koloru jego awatara z cienką obwódką w tym kolorze, członka zespołu na białym tle, a twoja na jasnoszarym, na jednolitym tle. Godzina pojawia się nad pierwszą wiadomością, przy każdym nowym dniu i po godzinie bez wiadomości, a nie pod każdą wiadomością.

Najedź na wiadomość, żeby zareagować: buźka otwiera sześć emoji (**+** pokazuje więcej). W tym samym rzędzie możesz wybrać **Odpowiedz** albo otworzyć **⋯**: kopiowanie, ponowne wygenerowanie, utworzenie skilla, rozgałęzienie, uruchamianie prośby według harmonogramu albo zrobienie z niej agenta, ocenę odpowiedzi, dodanie jej do datasetu i zgłoszenie. Dół menu **⋯** pokazuje, kiedy wiadomość powstała i ile kosztowała odpowiedź.

Zaznacz tekst w wiadomości, a potem wybierz **Odpowiedz** przy zaznaczeniu, żeby zacytować ten fragment, a nie początek wiadomości. Cytat nad polem wiadomości pokazuje dokładnie to, co zostanie wysłane. Fragment dłuższy niż 8000 znaków jest tam ucinany, a pole pokazuje ucięty tekst. Bez zaznaczenia **Odpowiedz** nadal cytuje początek wiadomości. Zacytowany fragment zostaje przy twojej wiadomości, więc pozostaje czytelny, gdy odpowiedź zostanie wygenerowana ponownie.

Jeśli po przekazaniu rozmowy wystąpi błąd, **Ponów** kieruje pytanie do agenta, który przerwał odpowiedź. Używa zapisanej wiadomości i jej załączników. Przy błędzie modelu (HTTP 404) przed ponowieniem wybierz dostępny model.

Pod ostatnią odpowiedzią na telefonie są skróty do kopiowania, reakcji i odpowiadania. Pozostałe akcje znajdziesz w menu **⋯**. Na komputerze pod długą odpowiedzią pasek pojawia się ponownie wraz z godziną i kosztem.

Reakcje są społeczne. Siedzą na wiadomości z twarzami osób, które zareagowały, a dodać je może każdy, kto może czytać czat. Reakcja nigdy nie liczy się jako ocena. Agent, który napisał odpowiedź, czyta reakcje na nią na początku swojej następnej tury, jako każde emoji, liczbę osób, które je dodały, i ich imiona, wydzielone jako dane z konsoli, więc imię nigdy nie czyta się jak słowa tej osoby. Oceny zostają tam, gdzie czytają je dashboardy, ewaluacje i datasety: czat pyta **Czy to pomogło?** pod najnowszą odpowiedzią, gdy wskaźnik na niej spoczywa, a **Oceń tę odpowiedź** w **⋯** pyta pod każdą inną.

### Rozgałęzianie rozmowy { #forking }

Aby spróbować innego podejścia albo zająć się pobocznym pytaniem tam, gdzie nie zaśmieci głównego wątku, wybierz **Rozgałęź do nowej rozmowy** w menu **⋯** jednej z odpowiedzi agenta. Dostajesz nową, własną rozmowę w tym samym projekcie, z całą historią aż do tej odpowiedzi włącznie. Następna wiadomość kontynuuje od tego miejsca z tą samą historią; oryginał się nie zmienia.

Rozgałęzić rozmowę może tylko jej właściciel: osoba, której ją udostępniono do podglądu lub edycji, nie ma tej akcji. Rozgałęzienie kopiuje wiadomości i wywołania narzędzi, ale nie pliki załączników, pliki zapisane przez agenta w workspace, obrazy wygenerowane przez agentów, koszt ani rekordy runów. Agent nadal zna tekst załącznika, ale rozgałęzienie nie pokazuje jego karty; obraz wygenerowany przez agenta należy do oryginału i przestaje się wczytywać, gdy oryginał zostanie usunięty. Dopóki run w tej historii wciąż pisze albo czeka na zatwierdzenie lub odpowiedź na pytanie, rozmowy nie da się rozgałęzić.

Na górze rozgałęzienia widać **Rozgałęzienie rozmowy** z linkiem do oryginału, a na liście rozmów znak rozgałęzienia przed tytułem podaje nazwę oryginału. Oba widzisz tylko ty: jeśli udostępnisz rozgałęzienie, odbiorca zobaczy zwykłą rozmowę.

Rozgałęzienie może obejmować najwyżej 2000 wiadomości, 10 000 wywołań narzędzi i 20 MiB kopiowanego tekstu oraz danych strukturalnych. Limit wynosi dziesięć żądań na minutę na członka i organizację. Aktualizowana rozmowa może chwilowo odmówić rozgałęzienia; spróbuj ponownie po zakończeniu aktualizacji. Historię przekraczającą limit trzeba skrócić przed skopiowaniem.

Zachowane rozgałęzienia mają osobny limit 100 MiB na członka w organizacji i 1 GiB na całą organizację. Kopia rezerwuje rozmiar treści oraz 4 KiB na rozmowę i 1 KiB na wiadomość lub wywołanie narzędzia. PostgreSQL szereguje przyjmowanie kopii, więc równoległe żądania nie przekraczają limitu. Przydział zwalnia dopiero usunięcie samej kopii; usunięcie źródła lub archiwizacja go nie zwalnia. Rysunku z zapisanymi plikami obrazów nie można obecnie rozgałęzić. Wybierz wcześniejszą odpowiedź; żądanie jest odrzucane przed utworzeniem uszkodzonej kopii.

Tekst i media zapisane poza bazą w kopiowanym podsumowaniu są odtwarzane w rozgałęzieniu, więc usunięcie oryginału nie usuwa tego kontekstu. Odtworzona treść wlicza się do limitu 20 MiB. Odtwarzanie obejmuje najwyżej 100 odwołań i trwa do dziesięciu sekund. Niedostępna treść lub przekroczenie limitu przerywa operację bez tworzenia częściowej kopii.

Rozmowę z zapisaną checklistą można rozgałęzić tylko przy jej najnowszej wiadomości, jeśli jest odpowiedzią agenta. Kopia zachowuje checklistę, w tym identyfikatory zadań i zależności. Wcześniejsze wersje checklisty nie są przechowywane, dlatego wcześniejsze rozgałęzienie jest odrzucane, aby nie kopiować późniejszych zadań do starszej historii.

### Tematy w tle { #background-topics }

Włącz **Tematy w tle** u opublikowanego agenta i poproś np.: „Zbadaj błąd eksportu w nowym temacie, a my kontynuujmy plan wydania” albo „Niech agent finansowy sprawdzi te liczby, gdy omawiamy ofertę”. Agent może użyć swojej przypiętej wersji albo opublikowanego delegata przypiętego w specyfikacji. Zacznij z rozmowy, której jesteś właścicielem; nowy temat należy do tego samego projektu i zawiera brief agenta oraz odnośnik do źródła, bez kopiowania pierwotnego transkryptu.

Otwórz **Pracę w tle** w pasku bocznym, aby zobaczyć zadania aktywne i zakończone. Otwórz osobny temat, aby sprawdzić pracę lub odpowiedzieć na zwykłą prośbę o zgodę albo pytanie. **Zatrzymaj** anuluje dalszą pracę; nie cofa wykonanych zmian plików ani działań w usługach. Na pulpicie jest też widżet pracy w tle. Jedna osoba może mieć do czterech aktywnych zadań; zadanie i odpowiedź z jego wynikiem nie mogą tworzyć kolejnych tematów w tle.

Po zakończeniu zadania pierwotny agent budzi się, korzystając z aktualnej historii rozmowy. Czeka na koniec odpowiedzi dla użytkownika i podsumowuje bez narzędzi, aby wynik zadania nie stał się zgodą na kolejne działanie. Zachowuje wybrany model główny i ustawienie myślenia; lokalne wnioskowanie pozostaje lokalne. Lokalna praca kodująca pozostaje na konkretnym sparowanym komputerze i w zatwierdzonym folderze. Dziecko zachowuje zwykłe budżety i zgody. Zamknięcie czatu go nie anuluje. Przerwanie workera jest raportowane, a działania zewnętrzne nie są automatycznie powtarzane. Zadanie czekające na zgodę kontynuuje po jej udzieleniu; utrata członkostwa lub dostępu do projektu zatrzymuje nową pracę i przekazanie wyniku.

To jawna delegacja, oddzielona od pamięci, watchów i rutyn. Istniejące tryby asynchroniczne subagentów i narzędzi nadal należą do jednego uruchomienia; do pracy dłuższej niż odpowiedź źródłowa użyj **Tematów w tle**.

### Odwołanie do innej rozmowy { #conversation-references }

Agent z funkcją **Poprzednie rozmowy** oferuje w menu `@` trzydzieści najnowszych rozmów, do których masz dostęp. Wybierz rozmowę i zadaj konkretne pytanie. Wzmianka wskazuje temat; nie kopiuje transkryptu ani nie zmienia odpowiadającego agenta. Agent czyta odpowiedni fragment przez istniejące narzędzie rozmów, z tymi samymi kontrolami dostępu i odbiorców. Ograniczenia czatów grupowych nadal obowiązują. Przy starszym temacie wklej odnośnik lub identyfikator i poproś agenta o przeczytanie.

### Kilku agentów w jednym czacie { #several-agents }

Każdy czat w konsoli może mieć więcej niż jednego agenta. Wpisz `@` i wybierz agenta w sekcji **Dołącz do czatu**: ten agent odpowiada na twoją wiadomość i od tej chwili bierze udział w czacie. Wskaż go ponownie albo innego uczestniczącego agenta, aby wybrać, kto odpowie następny. Gdy jedna wiadomość wskazuje kilku, pierwszy odpowiada, a pozostali po nim, w kolejności, w jakiej ich wskazałeś.

Każdy agent odpowiada jako on sam, ze swoimi instrukcjami, modelem, narzędziami, wiedzą i pamięcią. Czyta cały wątek: twoje wiadomości i odpowiedzi innych agentów, każdą oznaczoną agentem, który jej udzielił. Nie widzi ich wywołań narzędzi i nie używa ich narzędzi.

Agent, który widzi, że prośba lub jej część należy do innego agenta w czacie, może przekazać mu turę. Przekazanie to wywołanie narzędzia `pass_turn`, pokazane w transkrypcie jako przekazanie z notatką, którą zostawił agent, a odpowiedź następnego agenta pojawia się jako osobna wiadomość. Agenci mogą przekazać turę najwyżej trzy razy na wiadomość. Wskazani przez ciebie agenci odpowiadają niezależnie od tego limitu. Odpowiedź, która zatrzymuje się na akceptacji lub pytaniu, kończy łańcuch.

Dodanie agenta wymaga uprawnienia do jego uruchamiania. Agentów systemowych nie można dodać, a przebieg testowy w Builderze ma tylko testowany szkic. Każda odpowiedź to osobny run jej agenta, liczony i budżetowany temu agentowi. Slack, Telegram i inne kanały mają jednego agenta na rozmowę.

Organizacja ogranicza, ilu agentów może brać udział w jednym czacie: **Agenci w jednym czacie** w zakładce **Budżet i zgody** organizacji, dla osoby z `org:settings`, od 1 do 20, domyślnie 6. Agent liczy się, odkąd odpowiedział w czacie. Gdy czat jest na limicie, wskazanie nowego agenta zostaje odrzucone z sugestią, by zacząć nowy czat.

### Wzmianka o osobie z zespołu { #mention-people }

Wpisz `@` i wybierz osobę ze swojej organizacji, aby skierować do niej wiadomość. Wzmianka jest notatką dla tej osoby. Agent nic o niej nie wie, a odpowiada ten sam agent co wcześniej.

Każda wspomniana osoba, która może otworzyć czat, dostaje powiadomienie **Wzmianki** (Mentions). Otwiera ono czat przy Twojej wiadomości. Wyłączysz je albo zmienisz kanał w **Settings → Notifications**.

Zanim wiadomość wyjdzie, konsola sprawdza, kto może otworzyć czat. Jeśli ktoś nie może, najpierw pyta:

- **Udostępnij i wyślij** (Share and send) udostępnia czat jako **Podgląd** (View) albo **Edycja** (Edit), a potem wysyła wiadomość. Osoba dostaje jedno powiadomienie, o wzmiance.
- **Wyślij bez udostępniania** (Send without sharing) wysyła wiadomość. Osoba jest w niej wymieniona i nie dostaje powiadomienia.
- **Wróć do edycji** (Keep editing) zostawia wiadomość w polu.

Czat może udostępnić tylko jego właściciel. Czat projektu udostępnia się przez projekt, więc osoby spoza projektu można tylko wymienić. Jeśli udostępnienie nie powiedzie się po wysłaniu, ostrzeżenie wymienia osoby, które nie dostały powiadomienia.

### Kto jest osiągalny { #presence }

Jeśli masz dostęp do katalogu, otwórz **Pokoje**: **Rozmowy 1:1** pod listą pokazują wszystkie osoby z organizacji, z kropką przy twarzy tych, które są osiągalne.

Twarz osoby ma kropkę, która mówi, czy można się z nią teraz skontaktować. Zielona oznacza **Dostępność**: osoba ma otwartą konsolę. Ciemna kropka oznacza **Skupienie**, a pusty szary pierścień **Nieobecność**; oba ustawia sama osoba, z godziną końca, i trwają do tej godziny, także gdy osoba jest offline. Brak kropki oznacza **Offline**: nikt nie widział jej konsoli od pięciu minut. Czytnik ekranu odczytuje stan, godzinę jego końca i linijkę tekstu osoby.

Kropka pojawia się przy twarzach na górze wspólnego czatu, na twarzy autora wiadomości, w menu `@`, przy czatach projektu, przy rekordzie tabeli zapisanym przez osobę, na twarzy w karcie osoby i na Twojej własnej twarzy u dołu paska bocznego. W menu `@` osoby dostępne są na początku. Przyjście albo zmiana statusu widać od razu; przejście w offline w ciągu minuty. Agenci zachowują kropkę opisaną w [Twoi agenci w pasku bocznym](#agents-sidebar).

Widżet **Kto jest osiągalny** na dashboardzie, dla członków, którzy mogą widzieć członków organizacji, liczy, kto jest teraz dostępny, dzieli pozostałych na spotkanie, Skupienie, Nieobecność i offline oraz pokazuje twarze dostępnych osób. Ciebie nie liczy.

Własny status ustawisz w **Status** w menu konta u dołu paska bocznego. **Skupienie na godzinę** i **Nieobecność do jutra** do dziewiątej rano ustawia jedno kliknięcie, według Twojego zegara. **Własny…** otwiera okno, w którym wybierasz Skupienie albo Nieobecność, godzinę końca w swojej strefie czasowej i linijkę tekstu, np. „Wracam o 15”.

Skupienie trwa najwyżej 24 godziny, a Nieobecność najwyżej 30 dni. Gdy trwa Twoje Skupienie, powiadomienie push o tym, że ktoś Cię wspomniał, nadal przychodzi, ale bez dźwięku i wibracji; pozostałe powiadomienia push się nie zmieniają. **Wyczyść status** usuwa status przed jego końcem. Status należy do organizacji, którą masz otwartą, a pozycja w menu pokazuje ten, który teraz widzą inni.

Udostępnianie jest domyślnie wyłączone. W menu **Status** włącz **Pokazuj spotkania z mojego kalendarza**. Ustawienie dotyczy wszystkich Twoich organizacji. Zajętość z danego kalendarza widzą tylko osoby w organizacji, w której go podłączono.

Bursztynowa kropka oznacza **Na spotkaniu**: kalendarz Google lub Microsoft podłączony jako Twoje konto w **Integracje** ([Integracje](integrations.md)) mówi, że jesteś zajęty, a inni widzą, do kiedy. Nigdy nie widzą tytułu spotkania, miejsca ani zaproszonych osób. Konsola pyta ten kalendarz mniej więcej co pięć minut, więc spotkanie pojawia się najpóźniej pięć minut po rozpoczęciu. Status ustawiony ręcznie ma pierwszeństwo przed spotkaniem, a spotkanie przed Dostępnością.

Kliknij twarz osoby, żeby otworzyć jej kartę: imię i nazwisko, czy można się z nią skontaktować, rolę w organizacji, stanowisko, godzinę tam, gdzie jest, i do pięciu projektów, w których oboje pracujecie, z liczbą pozostałych. Projekt jest na liście tylko wtedy, gdy sam możesz go otworzyć.

Kartę otwierają twarze na górze wspólnego czatu, twarz autora wiadomości i rekord tabeli zapisany przez osobę, dla członków, którzy mogą widzieć członków organizacji. Stanowisko i strefa czasowa to te, które każdy ma w *What your agents know about you* w **Ustawienia → Profil**.

Tabela i otwarty rekord pokazują twarze współpracowników, którzy mają je otwarte, w jednej linii nad rekordami; rekord otwarty jako osobna strona pokazuje je pod swoim tytułem. Osoba edytująca komórkę w siatce jest podana pierwsza, razem z kolumną, na przykład *Anna edytuje komórkę Due at*. Widzą to tylko członkowie, którzy mogą otworzyć tabelę, a klucz API ani się nie pojawia, ani nie widzi, kto tam jest. Osoba znika, gdy opuści tabelę, albo około 45 sekund po tym, jak jej konsola przestanie zgłaszać, że nadal na niej jest.

Na jedną osobę lub klucz API przypada maksymalnie osiem połączeń z aktualizacjami na żywo. Jeśli dziewiąta karta nie dostaje aktualizacji, zamknij inną i odśwież dziewiątą. Wszystkie Twoje karty mogą łącznie wysłać osiem zmian pozycji w tabelach w ciągu dziesięciu sekund. Po serii szybkich zmian pozycja odświeży się przy kolejnym sygnale obecności.

### Status i tablica czatów { #chat-board }

Czat może mieć status: **Do zrobienia**, **W toku** lub **Gotowe**. Ustawisz go w **Status** w menu czatu na liście albo w akcjach otwartej rozmowy. Status należy do czatu, nie do ciebie: każdy, kto może go otworzyć, widzi ten sam. Zmienić go może właściciel i osoby, którym czat udostępniono do edycji; ktoś z dostępem tylko do podglądu widzi status, ale go nie zmieni. **Bez statusu** go czyści.

Znak statusu stoi przed tytułem czatu na liście. Gotowe czaty opuszczają pasma dat i trafiają do zwiniętego pasma **Gotowe** na dole listy, więc skończona praca da się znaleźć, a nie zasłania tego, co otwarte. Nieprzeczytane, ulubione i projektowe czaty zostają w swoich pasmach. Płaska lista nie ma pasm, więc gotowy czat zostaje tam na swoim miejscu. Żeby zobaczyć jeden status, wybierz go w **Status** w **Filtruj i sortuj**; **Bez statusu** pokazuje czaty, którym nikt go nie nadał. Pasmo **Udostępnione Tobie** znika, gdy filtr statusu jest włączony.

Przycisk tablicy na górze listy otwiera **Tablicę czatów** (Chat board): Twoje czaty i te udostępnione Tobie, w kolumnie na każdy status, od **Bez statusu** do **Zakończone**. W każdej kolumnie najpierw stoją czaty, które kogoś potrzebują, i mówi o tym ich karta. **Czeka na Ciebie** oznacza, że agent prosi o zgodę albo odpowiedź; karta pokazuje, o co prosi, i ma przycisk, który ją otwiera. Dalej są **Agent pracuje** i **Do sprawdzenia**, czyli gotowe odpowiedzi, których jeszcze nie masz otwartych.

Status zmienisz, przeciągając kartę do innej kolumny, albo w menu karty, w sekcji **Przenieś do**. Na telefonie przeciągaj kartę za uchwyt po lewej. Czat udostępniony Ci do podglądu można z tablicy otworzyć, ale nie przenieść. Tablica czyta 100 najnowszych czatów każdego statusu i podaje, ile jest ich razem; zarchiwizowane są pominięte.

### Pokoje { #rooms }

Pokoje są domyślnie włączone. Właściciele i administratorzy mogą wyłączyć opcję **Pokoje** w ustawieniach zarządzania organizacją. Wstrzymuje to dostęp do wszystkich pokoi, w tym do pokoju **Global** i wiadomości bezpośrednich, oraz ukrywa je w konsoli i wynikach wyszukiwania. Ponowne włączenie przywraca te same pokoje, historię wiadomości i stan nieprzeczytanych wiadomości zgodnie z zasadami przechowywania danych i członkostwa.

Pokój to rozmowa, którą ludzie dzielą przez członkostwo. **Pokoje** mają własne miejsce w nawigacji, pod adresem `/room`, osobno od rozmów z agentami pod `/chat`. Lista pokazuje pokoje, w których jesteś. Kłódka oznacza pokój prywatny. Link, który otwierał pokój w czacie, nadal działa i prowadzi do pokoju.

Jedno wyszukiwanie znajduje pokój albo osobę po nazwie. **Filtruj i sortuj** obok nagłówka zostawia same otwarte lub prywatne pokoje i układa je według nazwy, nieprzeczytanych wiadomości lub wzmianek. Wybór jest zapamiętywany dla twojego konta w tej przeglądarce, osobno od listy czatów. Na telefonie lista zajmuje cały ekran, a strzałka w otwartym pokoju do niej wraca.

- **Nowy pokój**, pod plusem obok nagłówka, otwiera pokój. Nadaj mu nazwę i wybierz, kto może go znaleźć; opis jest w **Opcjach zaawansowanych**. Pokoje **Otwarte** widzi cała organizacja i każdy może do nich dołączyć; w pokojach **Prywatnych** są tylko osoby, które dodasz. Zostajesz właścicielem. Pokój mogą utworzyć osoby z dowolną rolą wbudowaną poza Viewer. Rola własna wymaga uprawnienia `rooms:create`.
- **Przeglądaj pokoje**, pod tym samym plusem, pokazuje otwarte pokoje, w których cię nie ma, z opisem i liczbą osób. **Dołącz** dodaje cię do pokoju i go otwiera. Strzałkami pod listą przejdziesz do kolejnych dziesięciu pokojów. Na liście zawsze znajdziesz wszystkie pokoje, do których należysz. Pozycja jest wyłączona, gdy nie ma do czego dołączyć.
- Menu pokoju na liście ma **Członkowie**: wszystkich w pokoju i **Opuść pokój**. Właściciel dodaje tam i usuwa osoby, a w **Ustawieniach** zmienia nazwę, opis i widoczność albo archiwizuje pokój.
- **Wycisz powiadomienia**, dzwonek obok nazwy pokoju, a na telefonie pozycja w jego menu, sprawia, że jego wiadomości nie trafiają na Twój telefon i do przeglądarki. Pokój nadal pokazuje, ile ich nie przeczytano, ale nie dolicza ich do liczby obok **Pokoje**, a o wiadomości, która Cię wymienia, i tak się dowiesz. Pokój **Global** jest na początku wyciszony u wszystkich. Zobacz [push](mobile.md#push).

**Global** to pokój całej organizacji, oznaczony globusem i zawsze na górze listy. Istnieje od pierwszego dnia organizacji i są w nim wszyscy: dołączenie do organizacji dodaje cię do pokoju, a jej opuszczenie z niego usuwa. Organizacja osobista dostaje go razem z drugim członkiem. Nikt nie może sam go opuścić ani zostać z niego usunięty; nie da się go też zmienić na prywatny ani zarchiwizować. Właściciele pokoju, na początku właściciele organizacji, mogą zmienić jego nazwę i opis. Członkostwo i własność pokoju Global nadal odzwierciedlają zmiany w organizacji, gdy pokoje są wyłączone. W tym czasie komunikaty o dołączeniu i opuszczeniu pokoju są wstrzymane.

Pokój informuje, kto dołączył i kto wyszedł, jedną dyskretną linią między wiadomościami; kilka osób, które dołączają razem, dzieli jedną linię. Te linie nie liczą się jako nieprzeczytane i nie widzą ich agenci pytani w pokoju.

Nazwy otwartych pokoi są unikalne w organizacji. Prywatne pokoje mogą mieć takie same nazwy jak inne pokoje. Gdy otwierasz prywatny pokój dla organizacji, wybierz nazwę wolną wśród otwartych pokoi.

Pokój czytają tylko osoby, które w nim są, niezależnie od roli, więc administrator spoza prywatnego pokoju go nie widzi. Gdy właściciel wychodzi, właścicielem zostaje osoba, która dołączyła najwcześniej po nim; gdy wychodzi ostatnia osoba, pokój jest archiwizowany. Kto opuszcza organizację albo usuwa swoje konto, opuszcza też jej pokoje.

Po wyjściu ostatniej osoby archiwum staje się prywatne, a nazwę można ponownie wykorzystać. W zapisie uruchomienia osoby spoza pokoju widzą tylko dane operacyjne, takie jak czas i zużycie tokenów. Tylko obecni członkowie pokoju widzą podgląd pytania, mogą przeczytać rozmowę i otworzyć pliki z tego uruchomienia. Jeśli po ponownym połączeniu brakuje potwierdzenia dostarczenia, sprawdź pokój przed ponownym wysłaniem wiadomości. Ponowienie zachowuje jej pierwotny identyfikator.

Otwarty pokój ma nagłówek z nazwą, opisem i liczbą osób i agentów, przy czym agenci to ci, którzy w nim odpowiadali. Twarze otwierają okno **Członkowie**. Aby zapytać agenta, wskaż go przez `@` w polu wiadomości.

W pokojach i wątkach wszystkie wiadomości widać po lewej, także twoje. Gdy jedna osoba pisze kilka razy z rzędu tego samego dnia, w odstępach do pięciu minut, jej imię i zdjęcie pojawiają się tylko raz. Nadal możesz osobno reagować na każdą wiadomość i usuwać ją. Przy nazwie agenta widać oznaczenie **agent**. Kropka przy twarzy, w nagłówku i przy wiadomościach, oznacza osobę, która ma teraz otwarty pokój. Nad polem wiadomości linia mówi, kto pisze i który agent odpowiada.

Osoby w pokoju piszą w nim do siebie. Wiadomość trafia od razu do wszystkich członków i odpowiada na nią agent tylko wtedy, gdy ktoś go wskaże. Wskazanie członka przez `@` powiadamia go przez [Inbox](#the-bell). Osoba spoza pokoju zostaje tylko wymieniona: nie dostaje powiadomienia, a pokój nie jest jej udostępniany. Jeśli jesteś właścicielem pokoju, linia nad polem wiadomości proponuje dodanie tej osoby.

Wskazanie agenta przez `@` zadaje mu pytanie. Wybierz agenta, którego możesz uruchomić z modelem organizacji. W pokoju nie można używać agentów wymagających osobistego klucza do modelu. Wszyscy w pokoju czytają odpowiedź na bieżąco. Agent działa jako ty i jego koszt wlicza się do twoich budżetów. Zapamiętuje pokój, a nie ciebie: nie korzysta z twojej pamięci, twoich osobistych kont ani przeglądarki, w której jesteś zalogowany.

Każde wywołanie narzędzia MCP wymaga osobnego zatwierdzenia, również przy odczycie. Dotyczy to też każdego użycia konta podłączonego przez organizację (na przykład Gmaila lub Slacka), bota w komunikatorze i terminala z podłączonymi folderami. Tak samo jest za każdym razem, gdy agent lub jego podagent przeszukuje podłączoną kolekcję albo otwiera ilustrację z dokumentu. Ogólna zgoda nie obejmuje tych odczytów. Zanim je zatwierdzisz, sprawdź, co agent zamierza odczytać, bo jego odpowiedź zobaczy cały pokój. Obszar roboczy istnieje tylko na czas jednej odpowiedzi.

W pokojach agent i jego pomocnicy mogą korzystać z przypisanych plików kontekstu tylko na żądanie. Nawet pliki z ustawieniem `inject` nie trafiają do początkowych instrukcji. Udostępnienie listy nazw i opisów oraz każdy odczyt pliku wymagają osobnej zgody uprawnionego członka pokoju. Jeśli agent ma wyłączone narzędzie odczytu, pliki te są w pokoju niedostępne.

Gdy agent zapytany w pokoju czeka na [zatwierdzenie](governance.md#approvals), wywołanie, które chce wykonać, pojawia się pod jego wiadomością dla wszystkich w pokoju. Wywołanie narzędzia platformy może zatwierdzić tylko osoba, która zadała agentowi pytanie. Pozostałe wywołania MCP i odczyty z kolekcji wymagają decyzji członka pokoju z uprawnieniami do zatwierdzania. Pozostali widzą wywołanie i to, na kogo czeka, bez przycisków. Gdy ktoś odpowie, wszyscy w pokoju od razu widzą, że wywołanie zatwierdzono albo odrzucono i kto to zrobił, a agent odpowiada dalej tam, gdzie go zapytano: w pokoju albo w wątku.

Tylko aktualni członkowie pokoju widzą wywołanie i mogą o nim decydować. Dotyczy to także kolejki zatwierdzeń i eksportu CSV. Osoba z prawem zatwierdzania spoza pokoju nie może podjąć decyzji.

W przypadku wywołań w pokoju lista odbiorców powiadomień agenta jest ograniczona do obecnych członków pokoju. Dodatkowo osoba zatwierdzająca własne wywołanie platformy otrzymuje powiadomienie, dopóki należy do pokoju. Po wyjściu powiadomienie znika, a oczekujący e-mail nie zostanie wysłany.

Tylko obecni członkowie pokoju mogą odczytać lub zmienić wynik uruchomienia w pokoju, w tym ocenę i notatki.

Podgląd przeglądarki lub pulpitu i sterowanie nimi też wymagają członkostwa w pokoju. Dotyczy to również osoby, która uruchomiła agenta. Serwer sprawdza członkostwo przy połączeniu, przed każdym poleceniem i co 30 sekund podczas oglądania. Klucz API organizacji nie otwiera takiego podglądu. Po wyjściu z pokoju jego uruchomienia znikają z listy aktywności agentów.

Gdy agent działa w pokoju lub korzysta z jego treści, ślady w Logfire nie zawierają wiadomości, odpowiedzi ani argumentów i wyników narzędzi. Dotyczy to także zadań przekazanych innym agentom, nawet jeśli zwykle zapisują pełną treść. Nadal widać czas wykonania i liczbę tokenów.

W aplikacji mobilnej możesz pisać do ludzi bez zgody na przetwarzanie przez AI. Gdy wywołasz agenta lub odpowiesz w jego wątku, aplikacja poprosi o zgodę. Wpisany tekst zostanie w polu wiadomości.

Każda osoba może otworzyć do ośmiu połączeń z kanałem aktualizacji na żywo łącznie we wszystkich kartach i przez wszystkie klucze API. Limit organizacji to 256 połączeń. Po osiągnięciu limitu zamknij nieużywaną kartę i połącz się ponownie.

Czat ma takie same limity połączeń i osobny licznik. Jeśli do pokoju trafi zbyt wiele wiadomości naraz, odczekaj kilka sekund i wybierz **Wyślij ponownie**. Gdy organizacja osiągnie [limit miejsca](configuration.md#rate-limiting), skontaktuj się z administratorem.

Jeśli wysłanie wiadomości się nie udało lub brakuje potwierdzenia, kolejne wiadomości czekają, aż ponowisz wysyłkę, usuniesz pierwszy wpis z kolejki albo nadejdzie potwierdzenie. Możecie dalej rozmawiać, gdy agent czeka na odpowiedź.

Na telefonie górny pasek pokazuje nazwę pokoju. W jego menu możesz dodać agenta, wyświetlić członków, a jako właściciel również zmienić ustawienia. Przy odpowiedzi na starszą wiadomość zobaczysz link do wątku. Otwórz go, aby wczytać wcześniejsze wiadomości.

**Odpowiedz** przy wiadomości w pokoju otwiera jej wątek obok pokoju, a w pokoju możesz dalej pisać, gdy wątek jest otwarty. Wiadomość pokazuje, ile odpowiedzi jest pod nią, kto je napisał i kiedy przyszła ostatnia. Odpowiedź na odpowiedź zostaje w tym samym wątku. Agent odpowiada pod wiadomością, w której go zapytano, a wątek otwiera się osobie, która pytała. Gdy agent czeka na decyzję, pokój mówi o tym pod pytaniem. W wątku pod pytaniem do agenta albo pod jego wiadomością każda odpowiedź znów pyta tego agenta i nie trzeba go wskazywać. W każdym innym wątku, który zaczęła osoba, ludzie piszą do siebie, a agenta pytają, wskazując go przez `@`. **Odpowiedz** przy wiadomości w wątku cytuje ją, więc widać, na którą odpowiadasz. Agent odpowiadający w pokoju zaczyna od wątku, w którym go zapytano, i wcześniejszych wiadomości, a całą resztę może otworzyć sam: całą rozmowę, dowolny wątek i dowolny plik, strona po stronie. Przeciągnij krawędź wątku, aby go poszerzyć. To, co pokój zachowuje, otwiera się w tym samym miejscu: wątek czeka pod spodem z pisaną odpowiedzią, a pierwszy przycisk przy kartach panelu do niego wraca.

Przyciskiem **+**, przeciągnięciem lub wklejeniem dodasz do 20 zdjęć, nagrań lub dokumentów. Możesz wysłać same pliki. Agent zapytany w pokoju może otworzyć każdy udostępniony tam plik, także wcześniejszy, o ile obsługuje go jego model lub środowisko pracy. Odpowiedź zobaczą osoby w pokoju. Instrukcje agenta pomijają Twój profil, godziny pracy, adres e-mail i grupy.

Wybierz zdjęcie w czacie lub pokoju, aby zobaczyć je na całym oknie. Wybierz je ponownie, aby powiększyć, przechodź między zdjęciami strzałkami i zamknij widok klawiszem Escape. Zdjęcie możesz też stamtąd pobrać.

Ikona buźki w polu wiadomości wstawia emoji. Możesz też wpisać buźkę, na przykład `:)` albo `<3`, a od razu zmieni się w emoji; Backspace zaraz potem przywraca to, co wpisałeś. W menu wiadomości znajdziesz reakcje i odpowiedź. Gdy piszesz w wątku, widać to tylko w nim. Karta linku pokazuje adres lokalnie. Wybierz **Pokaż podgląd linku**, żeby pobrać tytuł i opis publicznej strony HTTPS. Serwer pomija adresy z danymi logowania lub parametrami zapytania. Przycisk **×** ukrywa kartę u Ciebie na czas tej wizyty.

**Usuń u mnie** ukrywa wiadomość na Twoich urządzeniach. **Usuń u wszystkich** usuwa treść i pliki z pokoju, a odpowiedzi zostawia w wątku. Możesz wycofać własną wiadomość. Właściciel pokoju może też moderować wiadomości innych osób. Usunięcie wpisu nie cofnie pobrania plików ani przekazania ich modelowi.

Wiersz pokoju na liście liczy wiadomości, których nie przeczytałeś od ostatniego otwarcia, ze znakiem `@`, gdy któraś cię wskazuje; otwarcie pokoju oznacza je jako przeczytane. Telefon z liczbą mówi, ile osób teraz tam rozmawia. Karta **Pokoje** na pulpicie pokazuje pokoje, w których jesteś; na górze te, w których ktoś Cię wspomniał, i te z największą liczbą nieprzeczytanych wiadomości.

**Czat** i **Pokoje** w nawigacji mają migającą kropkę, dopóki jest coś nieprzeczytanego: czaty z odpowiedzią, której nie otworzyłeś, oraz wiadomości w Twoich pokojach i wiadomościach bezpośrednich. Kropka pokoi robi się fioletowa, gdy któraś wiadomość Cię wymienia. Wskaż kropkę, aby zobaczyć liczbę.

Pokój, do którego wracasz, otwiera się tam, gdzie skończyłeś: linia **Nowe** stoi nad pierwszą nieprzeczytaną wiadomością. Wiadomość, która Cię wskazuje, wyróżnia się w pokoju kolorowym tłem. Małe twarze pod wiadomością pokazują, kto przeczytał pokój do tego miejsca; wybierz je albo **Kto przeczytał** w akcjach wiadomości, aby zobaczyć, kto ją przeczytał, a kto jeszcze nie. Wiadomość, która przyjdzie, gdy konsola jest w karcie schowanej za inną, liczy się jako przeczytana dopiero po Twoim powrocie.

### Co pokój zachowuje { #room-keeps }

Akcje wiadomości obejmują to, czego pokój nie powinien zgubić. **Przypnij w pokoju** trzyma wiadomość, z jej plikami i linkami, pod ręką. **Zapisz jako decyzję** prosi o jedno zdanie o tym, co ustalono, i zapisuje, kto i kiedy to zachował. **Zrób z tego zadanie** daje wiadomość osobie z pokoju albo agentowi, a wiadomość pokazuje, kto ma zadanie i na jakim jest etapie. Zadanie i decyzja nie potrzebują wcześniejszej wiadomości: **Nowe zadanie** i **Nowa decyzja** w panelu wysyłają wpisany tekst jako wiadomość i go zachowują.

Wszystko to jest w panelu obok wiadomości, gdzie **Zadania**, **Decyzje**, **Przypięte**, **Do wysłania** i **Pliki** pokoju stoją jedno pod drugim. Panel otwiera i zamyka przycisk na końcu nagłówka pokoju, który liczy zachowane rzeczy; na telefonie otworzysz go z menu pokoju albo z linii pod jego nazwą. Każda pozycja prowadzi do swojej wiadomości, a przy każdym pliku widać, kto i kiedy go udostępnił.

Zadanie dane agentowi zaczyna się od razu, z Twoim dostępem i budżetem. Wynik trafia do Ciebie do sprawdzenia. Pokój widzi status, a nie wynik, dopóki go nie udostępnisz. Zadania pokoju są też tablicą w [Tabelach](virtual-tables.md), którą widzą tylko członkowie pokoju.

**Zadania** pokazuje je według statusu, jeden status pod drugim. Przeciągnij zadanie do innego statusu albo zmień status w jego menu. Gdy pokój ma już zadanie, **Otwórz tablicę zadań** prowadzi do tabeli i tworzy ją, jeśli jej nie ma, co wymaga uprawnienia do tworzenia tabel. Każdy w pokoju może przypinać, zapisywać decyzje i zmieniać status zadania.

- **Zrób głosowanie**, pod **+** w polu wiadomości, prosi pokój o głos. Podaj do dziesięciu odpowiedzi i wybierz, czy można wskazać kilka. Każdy widzi, kto co wybrał, i może zmienić głos, aż głosowanie się skończy. Kończy je osoba, która je zaczęła, albo właściciel pokoju. Agent zapytany w pokoju może umieścić głosowanie pod swoją odpowiedzią. Głos nigdy nie zatwierdza działania.
- **Wyślij później** pojawia się tam, gdy coś napiszesz. Wiadomość wyjdzie w Twoim imieniu o wybranej porze. Tylko Ty widzisz, że czeka, i do tego czasu możesz ją usunąć. Jeśli do tej pory opuścisz pokój albo zostanie on zarchiwizowany, wiadomość nie zostanie wysłana, a lista powie dlaczego. Wiadomość z plikami albo wymieniająca agenta nie może czekać; dla agenta użyj [rutyny](triggers.md).
- **Szukaj w wiadomościach i plikach** w nagłówku pokoju znajduje wiadomości i nazwy plików zawierające każde wpisane słowo. Wynik otwiera się w swoim miejscu w pokoju.

Gdy wracasz po co najmniej ośmiu godzinach albo do co najmniej dziesięciu nieprzeczytanych wiadomości, pokój otwiera się z paskiem **Co Cię ominęło** nad rozmową. Rozwiń go, aby zobaczyć, co ustalono, wiadomości, które Cię wymieniają, Twoje otwarte zadania, głosowanie bez Twojego głosu i udostępnione pliki. Pasek cytuje pokój; nie pisze go żaden model.

### Agent przy pracy w pokoju { #room-work }

Każdy w pokoju widzi kroki agenta podczas pracy. Linia nad polem wiadomości mówi, który agent ma pracę i którzy wymienieni w tej samej wiadomości odpowiedzą po nim. Gdy agent przekaże pracę innemu w tym samym wątku, linia za nią podąża. Każdy w pokoju może zatrzymać agenta przyciskiem w polu wiadomości. Agent pracuje z dostępem osoby, która go zapytała.

[Rutyna](triggers.md) może publikować odpowiedzi w pokoju, na przykład plan w każdy poniedziałek rano. Wybierz pokój w polu **Napisz w pokoju**. Rutyna publikuje tam, dopóki jej twórca jest w pokoju. Jeśli ktoś inny ją zmieni, przestaje publikować.

### Rozmowy głosowe w pokoju { #room-calls }

Przycisk telefonu w nagłówku pokoju zaczyna rozmowę głosową. Niczego się nie umawia, a udział może wziąć do ośmiu osób. Dopóki trwa, wszyscy w pokoju widzą ją pod nagłówkiem, z tym, kto rozmawia i jak długo, i dołączają tam przyciskiem **Dołącz**. Osoby w rozmowie widzą obwódkę wokół twarzy tego, kto mówi. Rozmowa zaczyna się też wiadomością w pokoju, więc osoby, których nie było, widzą, że się rozpoczęła, a pokój jest dla nich nieprzeczytany.

Rozmowa zostaje z Tobą na innych stronach konsoli, w małym okienku, aż ją opuścisz albo zamkniesz kartę. **Notatki** to jeden tekst, w którym piszą wszyscy w rozmowie. Gdy wyjdzie ostatnia osoba, wiadomość mówi, kto brał udział i jak długo, i zawiera notatki, które zostają jako decyzja.

Dźwięk idzie bezpośrednio między przeglądarkami. Platforma go nie nagrywa ani nie słyszy. Między różnymi sieciami przeglądarki często potrzebują pomocy, aby się połączyć; administrator ustawia ją przez [ustawienia `ROOM_CALL_*`](configuration.md#rate-limiting). Bez niej rozmowa może działać w jednym biurze i milczeć między dwoma; rozmowa mówi wtedy, z kim nie ma dźwięku.

### Rozmowy 1:1 { #direct-messages }

**Rozmowy 1:1**, pod pokojami, to lista osób z organizacji, po dziesięć: najpierw te, z którymi już rozmawiasz, z nieprzeczytanymi na górze, potem pozostałe według nazwy. Wybierz osobę, aby otworzyć waszą rozmowę albo ją zacząć; to samo robi **Napisz** na karcie osoby. Cała lista wymaga `members:view`; bez niego widzisz rozmowy, które już masz. To prywatny pokój dokładnie dwóch osób, więc działa w nim wszystko powyżej, ale nikogo nie można dodać i nikt nie może wyjść. Dla każdej pary jest jeden i nie liczy się do limitów pokoi. Rozpoczęcie wymaga `rooms:create`.

## Aktywność { #activity }

**Uruchomienia** to jedna tabela ze wszystkim, co się wydarzyło: z pracą agentów oraz wywołaniami modeli przy indeksowaniu, wyszukiwaniu, testach embeddingów i podsumowaniach rozmów. W miejscu nazwy agenta takie wywołanie podaje operację i dokument. **Typ** w **Filtrach** zawęża listę do uruchomień agentów albo do jednego rodzaju wywołań; filtr opisujący uruchomienie, na przykład agent lub status, pokazuje same uruchomienia.

Wybierz wywołanie, aby otworzyć je w tym samym panelu co run, z własnym linkiem, i sprawdzić dane wejściowe, obraz, wygenerowany tekst lub wektory. Wywołania sprzed aktualizacji nie mają osobnych wpisów. Lista wymaga `runs:view` i sprawdza aktualny dostęp do źródłowej bazy wiedzy.

Z podsumowań rozmów zapisujemy tylko liczbę wiadomości. Koszt wywołania wykonanego dla uruchomienia jest już wliczony w to uruchomienie, dlatego jest wyszarzony. **Eksport CSV** daje osobny plik dla uruchomień i osobny dla wywołań, każdy dla wybranego okresu i bez treści żądań i odpowiedzi.

**Aktywność** (Activity) wymienia runy w organizacji osobie z `runs:view`:
rozmowy, agentów organizacji odpowiadających na przypadki ewaluacji i agentów
platformy przy ich własnej pracy. To, kto może przeczytać run i jego zapis, nie
zależy od rodzaju runa.

Run agenta platformy pokazuje jego nazwę w kolumnie Agent i etykietę obok
powierzchni: **Poprawianie** (Improve) dla asystenta, **Oceniający** dla sędziego, **Luki w
wiedzy** dla klasyfikatora i autora szkiców oraz **Pytania testowe** dla
generatora przypadków. Agent odpowiadający na przypadek ewaluacji ma etykietę
**Ewaluacja**. Obok etykiety jest link do miejsca, gdzie tę pracę się czyta:
sesji Improve, ewaluacji, tematu luki w wiedzy albo datasetu.

Filtr **Pochodzenie** zawęża listę do jednego rodzaju pracy. Domyślnie obejmuje każde
pochodzenie, więc link ze szkicu albo z sesji do jej runa trafia na wiersz, który lista
pokazuje:

- **Praca agentów** - to, o co proszono agentów, także rutyny, workflow i tabele.
- **Uruchomione przez osobę** - ta część pracy agentów, którą ludzie uruchomili sami.
  Wybierz też osobę, a lista pokaże to, co dashboard liczy jako jej użycie.
- **Poprawianie i ewaluacje** oraz **Agenci systemowi** - ewaluacje i własni agenci
  platformy.
- **Praca platformy** - to, co platforma robi dla ludzi sama, oraz sprawdzenia
  obserwacji, które nic nie znalazły. Zobacz,
  [co liczy się jako praca platformy](governance.md#what-the-dashboards-aggregates-show).

Aktywność otwiera się bez pracy platformy. Jeśli przez to lista pomija jakieś runy,
wiersz nad nią mówi, ile ich jest i ile kosztowały: **Pokaż je** dodaje je do listy, a
**Pomiń je** znów je ukrywa. Znak `+` przy koszcie znaczy „co najmniej tyle”: części
tych runów nie dało się w pełni wycenić. Liczba na zakładce **Runy** i **Eksportuj CSV**
trzymają się tego samego wyboru. Wyczyszczenie filtrów ani zmiana okresu go nie zmienia.

Run, który czeka na decyzję człowieka, jest na liście zawsze.

Kolumna **Powierzchnia** nazywa run tym, czym był: **Sprawdzenie obserwacji**, **Odpowiedź
na kanale** albo **Praca platformy**. Wybór powierzchni **Sprawdzenie obserwacji**
pokazuje każde sprawdzenie, a to, które nic nie znalazło, ma oznaczenie **Nic nowego**.
Powierzchnia **Następne kroki** zawiera samą pracę platformy. Pod sprawdzeniem obserwacji
stoi to, czego ona szuka, jeśli czytelnik może otworzyć konfigurację agenta, na którym
działa.

Filtr **grupy** zawęża **Runy** i **Wydatki** do osób, które są dziś w danej
[grupie](departments.md), i zostaje, gdy przechodzisz między tymi zakładkami. Osoba w
dwóch grupach liczy się w obu, a kto odszedł z grupy, już się w niej nie liczy. Lista,
wiersz o pracy platformy, **Eksportuj CSV** i każda tabela w **Wydatkach** obejmują
wtedy tylko runy tej grupy. Nie widać tego, co dotyczy całej organizacji: kwoty od
początku miesiąca, miesiąca agenta na tle budżetu, kosztu indeksowania ani porównania
wersji agenta. Organizacja bez grup nie ma tego filtra.

Nazwa wybranej grupy stoi obok przycisku **Filtry**. Wybierz ją, aby zdjąć filtr.
Zakładki **Zatwierdzenia** grupa nigdy nie zawęża: kolejka mówi wtedy, że dotyczy całej
organizacji, a na zakładce nie ma liczby.

**Wydatki → Według agenta** (Spend → By agent) pokazuje dla każdego agenta kartę z kosztem
jego własnych runów, a pod nim osobną linię **Praca platformy** (Platform work). Razem to pełny koszt runów agenta. Kwota za miesiąc
przy budżecie agenta obejmuje obie części, bo budżet liczy obie. Nazwa agenta otwiera
runy, które liczy jego karta. To, co zrobił dla innego agenta, jest na karcie tamtego
agenta, więc lista to pomija i o tym mówi, a **Pokaż także to** (Show that too) to dodaje.

Karty **Według wersji** (By version) nad taką listą trzymają się tego samego wyboru: to, co
agent zrobił dla innego agenta, liczą tylko wtedy, gdy lista to pokazuje. Pozostałe filtry
listy nie zmieniają kart.

**Wydatki → Według osoby** (Spend → By person) liczy to, co agenci zrobili dla każdej
osoby, a obok pracę platformy. **Runy** to to, co osoba uruchomiła sama.
**Automatyczne** (Automatic) to to, co działo się w jej imieniu bez niej: rutyny,
obserwacje, które coś znalazły, kolumny tabel, workflow, które uruchomiły się same,
i odpowiedzi na kanałach. Obie kolumny sumują się do listy, którą otwiera nazwa osoby, a
**Koszt** obejmuje obie. Gdy dla kogoś pracowała tylko platforma, w obu jest 0, a nazwa
otwiera tę pracę. Na telefonie nie widać żadnej z tych kolumn.

**Automatyczne** liczy też osoby bez konta, które użyły strony lub widżetu opublikowanych
przez tę osobę albo agenta, którego dodała do kanału. Wyjątkiem jest prywatny czat na
WhatsAppie z botem, który odpowiada osobom bez konta: agent odpowiada tam we własnym
imieniu, więc te runy nie należą do nikogo.

Ewaluacje, ulepszenia i indeksowanie też nie należą do nikogo, więc zdanie pod tabelą mówi,
jaką część wydatków powyżej tabela pomija.

**Wydatki → Praca platformy** (Spend → Platform work) pokazuje, z czego składała się praca
platformy: codzienny briefing, utrzymanie pamięci, podpowiedzi kolejnych pytań, decyzje o
dołączeniu do kanału i sprawdzenia obserwacji, które nic nie znalazły. **Inna praca platformy**
(Other platform work) zawiera to, co zapisano bez rodzaju, więc wiersze sumują się do całości.
Nazwa w wierszu otwiera runy, które ten wiersz liczy. Lista pokazuje ten rodzaj obok filtrów i
tam można go zdjąć.

Zdanie pod tą tabelą mówi, gdzie każdą z tych rzeczy się ogranicza lub wyłącza: w **AI i
usługi** (AI & services), na stronie **Rutyny** (Routines) albo w ustawieniach agenta. Miejsce
jest linkiem, jeśli możesz je otworzyć. Tabele według agenta i według osoby mają link do tej.

Tabele **Według agenta**, **Według dostawcy** i **Według klucza** mają dla całej
organizacji podobne zdanie: ile z wydatków powyżej nie ma w żadnym ich wierszu. Kolumna
**Runy** nie w każdej tabeli liczy to samo: według dostawcy i według klucza liczy
wszystkie runy, także pracę platformy i zadania, które jeden agent zlecił drugiemu.

Adres strony zapamiętuje filtry listy, wybór dotyczący pracy platformy, otwartą zakładkę
i podział kosztów w **Wydatkach**, więc udostępniony link otwiera ten sam widok.
Na przykład `/runs?tab=spend&by=person` otwiera koszty według osoby.

### Odpowiedzi częściowe { #partial-answers }

Run, który ukończył się z odpowiedzią niebędącą tym, o co prosiono, nosi plakietkę
**Częściowy** (Partial): w historii runów, w widoku wybranego runa, w runach triggera i pod
odpowiedzią w czacie. Najedź na nią, by zobaczyć powód (zobacz
[statusy runa](concepts.md#run)). Na dashboardzie **Wyniki** (Outcomes) ma dla nich wiersz
Partial; udziały ukończonych w kartach Summary i Activity liczą tylko czyste
ukończenia.

**Problemy** (Problems) w filtrze **Status** to wszystkie runy, które nie zrobiły swojego:
zawiodły, zatrzymał je budżet albo [guardrail](reference/capabilities.md#guardrails), albo
[zostały zatrzymane za powtarzanie się](governance.md#step-limits). Historia rutyny i
dashboard oznaczają jako nieudane te same runy.

Filtr **Status** pokazuje odpowiedzi częściowe osobno jako **Odpowiedzi częściowe** albo razem z runami,
które się nie udały, jako **Problemy i odpowiedzi częściowe**. To drugie pokazuje na
dashboardzie karta **Ostatnie niepowodzenia** (Recent failures) i to otwiera jej **Zobacz
wszystko** (See all).

## Do czego służy każdy obszar { #what-each-area-is-for }

**Przegląd** (Overview, Dashboard), **Czat** (Chat) i **Inbox** są na początku sidebara.
**Tworzenie i zarządzanie** (Build & manage) domyślnie pokazuje Agents, Workflows, Routines,
[Źródła zdarzeń](triggers.md#reusable-event-sources) i Apps; następne są Projects.
Do źródeł zdarzeń prowadzą też selektory źródeł w rutynach i workflow. Nadal
obowiązują jawne ustawienia nawigacji dla roli w organizacji oraz ustawienia osobiste.

**Wiedza** (Knowledge) jest domyślnie zwinięte i zawiera Knowledge bases, Tables, Skills,
Context i Documents. Ręczny wybór rozwinięcia lub zwinięcia jest zapamiętywany.
**Monitorowanie** (Monitoring) grupuje Activity i Background work i też jest domyślnie zwinięte.

**Połączenia** (Connections: MCP servers, Channels, Remote agents, Vault, Sandboxes) i
**Organizacja** (Organization: Organizations, Groups) pozostają zwijane i zapamiętują wybór.
Grupa zawierająca bieżącą stronę zawsze się otwiera, aby ta strona była widoczna.

| Obszar            | Zawiera                                                                                        | Przeczytaj                                                               |
| ----------------- | ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| **Agenci** (Agents)        | Katalog, Builder, wersje, udostępnianie, testowanie, aktywność                                 | [Twój pierwszy agent](first-agent.md)                                    |
| **Czat**          | Rozmowa z opublikowanym agentem                                                                | [Powierzchnie](channels.md)                                              |
| **Wiedza**     | Kolekcje, dokumenty, źródła synchronizacji, ustawienia ingestii                                | [Przetwarzanie plików](file-processing.md)                               |
| **Skille** (Skills)        | Spisane procedury, które agent wczytuje na żądanie                                             | [Skille](skills.md)                                                      |
| **Context**       | Stała wiedza przypięta do wielu agentów                                                        | [Pliki kontekstowe](context.md)                                          |
| **Tabele** (Tables)        | Typowane rekordy i ich kolumny, oglądane jako tabela, tablica kanban, lista, kalendarz lub oś czasu | [Virtual Tables](virtual-tables.md)                                      |
| **Workflow** (Workflows)     | Wieloetapowe automatyzacje, które uruchamiają Twoje agenty, budowane na kanwie                 | [Workflows](workflows.md)                                                |
| **Datasety** (Datasets)      | Wersjonowane przypadki testowe, importowane, eksportowane albo dodawane z ocenionej odpowiedzi | [Datasety](datasets.md)                                                  |
| **Rutyny** (Routines)      | Harmonogramy i wyzwalacze zdarzeń                                                              | [Wyzwalacze](triggers.md)                                                |
| **Runy** (Runs)          | Co się uruchomiło, ile kosztowało, czego dotknęło, czy zakończyło się błędem                   | [Nadzór](governance.md#audit)                                            |
| **Dokumenty** (Documents)     | Wszystkie pliki, które agenci trzymają dla ciebie: to, co załączyłeś, i to, co napisali        | [Sandbox](sandbox.md#what-the-file-browser-shows-and-what-it-leaves-out) |
| **Sandboxy** (Sandboxes)     | Gdzie agenci uruchamiają kod: hosty, żywe sesje, polityka                                      | [Sandbox](sandbox.md)                                                    |
| **Serwery MCP** (MCP servers)   | Połączenia z zewnętrznymi narzędziami, osobiste i na całą organizację                          | [MCP](mcp.md)                                                            |
| **Kanały** (Channels)      | Boty Slacka, Teams, Telegrama i Mattermosta, widgety, hostowane strony                         | [Powierzchnie](channels.md)                                              |
| **Zdalni agenci** (Remote agents) | Agenci innych dostawców, zarejestrowani po ich agent card A2A, do których delegują agenci      | [Capabilities](reference/capabilities.md#remote-agents)                  |
| **Vault**         | Poświadczenia, zapieczętowane per organizacja                                                  | [Sekrety](secrets.md)                                                    |
| **Organizacje** (Organizations) | Członkowie, role, zaproszenia                                                                  | [Uprawnienia](permissions.md)                                            |
| **Ustawienia** (Settings)      | Providerzy, domyślne ustawienia ingestii, powiadomienia, twój własny profil                    | [Konfiguracja](configuration.md)                                         |
| **Administracja** (Admin)         | Sam deployment: użytkownicy, najemcy, system, zadania w tle, ustawienia deploymentu            | [Deployment](deployment.md)                                              |

Katalog **Agenci** można filtrować po **category** i **tag** — edytowalnych,
lokalnych dla organizacji etykietach pokazywanych na karcie każdego agenta.
Każdy filtr to menu etykiet z agentów, które widzisz; zaznacz kilka, żeby go
poszerzyć.
Kategorie i tagi agenta utrzymujesz na jego stronie szczegółów, obok kontrolek
avatara, a zmiana działa od razu, bez publikowania nowej wersji.

Zakładka **Historia** agenta zawiera jego opublikowane wersje, z opisem zmian
zwykłymi słowami, i nazwane środowiska, a dla każdego, kto może czytać jego runy, także **Historię usprawnień**:
każdą sesję Popraw, co zmierzyła, co postanowiono i ile kosztowała. Zakończona
sesja otwiera kreator tylko do odczytu, z decyzją w ostatnim kroku; zobacz
[Historię usprawnień](authoring.md#improvement-history).

**Ustawienia organizacji** mają jeden pasek z zakładkami Członkowie, AI i usługi, Grupy, Katalog, Budżet i zatwierdzenia, Bezpieczeństwo, Retencja danych, Zgłoszenia, Aktywność kont oraz Role. Widoczne zakładki zależą od Twoich uprawnień. Członków wyszukasz po nazwie i e-mailu, przefiltrujesz po roli i sprawdzisz ich ostatnią akcję zapisaną w audycie. Otwórz szczegóły członka, by zobaczyć datę dołączenia i dostępne akcje. **Edytuj workspace** otwiera okno nazwy i avatara. Szkice AI i usług pozostają dostępne przy przełączaniu między Członkami, Budżetem i zatwierdzeniami, Bezpieczeństwem oraz AI i usługami. Dotychczasowe linki `?tab=profile`, `?tab=voice` oraz `?tab=proactivity` nadal otwierają odpowiednie ustawienia.

Aby trwale usunąć współdzielony workspace, którego jesteś właścicielem, otwórz
**Ustawienia organizacji → Bezpieczeństwo** i wybierz **Usuń organizację**. Wpisz slug
organizacji, aby potwierdzić. Opcja usuwania organizacji nie obejmuje osobistych workspace’ów.

**Role** zaczynają od Twojej przypisanej roli w organizacji, jeśli jest dostępna. Wybierz **Wszystkie role**, aby porównać kolumny. W **Katalogu** wyszukasz mapowania po grupie katalogowej, grupie organizacji lub przypisanej roli. **Retencja danych** rozróżnia odziedziczony okres od prośby o przechowywanie bez limitu i pokazuje obok faktycznie stosowaną politykę.

Codzienny briefing i sugestie to jedna usługa, konfigurowana w jednym miejscu. Jej karta pokazuje też wydatki i ostatnie wykonania. Utrzymanie pamięci ma własny model i budżet. W nowej organizacji obie usługi, razem z monitorowaniem, są od razu włączone i czekają na model: nic, co go wywołuje, nie działa, dopóki go nie wybierzesz. Raz dziennie poranny briefing przypomina o modelu dla sugestii osobom, które mogą go wybrać, z linkiem do **AI i usługi** (AI & services). O modelu dla utrzymania pamięci nie wspomina, a czaty zakończone przed jego wyborem nie są czytane, także później.

AI Architect zachowuje przełącznik dostępności, bez dodatkowego przycisku Buildera, edytora powitania i rozwijania. Pozostałe usługi używają wspólnego nagłówka karty, bez kafelka z ikoną; rozwijają się tylko wtedy, gdy zawierają ustawienia do edycji.

Po zalogowaniu zaproszenia wysłane na e-mail konta pojawiają się także w konsoli i onboardingu, bez otwierania linku z wiadomości. Odbiorca wybiera organizację i jawnie przyjmuje zaproszenie; Później zostawia dostępny skrót Zaproszenia. Lista zawiera tylko aktualne zaproszenia na bieżący adres konta, bez linków współdzielonych i organizacji, do których użytkownik już należy. Przyjęcie przełącza organizację i otwiera jej powitanie. Serwer nie zwraca tokenu zaproszenia w tej skrzynce.

Skrzynka wymaga potwierdzenia adresu w bieżącej sesji: świeżego logowania przez OAuth ze zweryfikowanym e-mailem lub linku do logowania wysłanego na konkretny adres. Potwierdzenie nie przechodzi do innej sesji ani na zmieniony adres. Hasło nie dowodzi, kto czyta pocztę, więc sesja po zalogowaniu samym hasłem lub starsza sesja nie widzi listy. Każdy nadal może przyjąć zaproszenie przez oryginalny link, także we wdrożeniu bez dostawcy poczty. Lista ma stronicowanie przez **Pokaż kolejne zaproszenia**, a dostęp do logo sprawdza konkretne zaproszenie niezależnie od strony listy.

Żeby lista nie była po cichu pusta, onboarding pokazuje takiej sesji w jej miejscu **Wyślij mi link do logowania** (Email me a sign-in link). Przycisk wysyła zwykły link do logowania na adres konta; jego otwarcie potwierdza skrzynkę i wraca na tę samą stronę. Propozycja pojawia się tylko tam, gdzie wdrożenie pozwala na logowanie lokalne, które obejmuje linki do logowania wysyłane e-mailem - w przeciwnym razie serwer odmawia wysłania linku. Powiadomienie o zaproszeniach widoczne w całym koncie milczy, zamiast pytać na każdej stronie.

Onboarding pokazuje listę i link tylko kontu, które nie ma jeszcze firmy: kogo rejestracja umieściła w firmie, kto dołączył z zaproszenia albo kto administruje wdrożeniem, tego nie prosi o potwierdzenie skrzynki w trakcie konfiguracji.

Bursztynowe kropki oznaczają zakładki organizacji i odpowiadające im karty głosu, nocnych sugestii, utrzymania pamięci oraz Architecta, gdy brakuje konfiguracji lub sugestie są wyłączone. Najedź na kropkę lub ustaw na niej fokus, aby przeczytać wyjaśnienie; kliknij lub dotknij, aby je otworzyć. Wskaźniki korzystają z zapisanych ustawień, znikają po uzupełnieniu konfiguracji i respektują uprawnienia do jej zmiany. Wyłączone sugestie są opcją do uruchomienia, a nie błędem. Karta powiadomień iPhone oznacza też brak klucza Apple. Ograniczenie ruchu wyłącza pulsowanie.

Zapisane logowania do stron mają zwarty panel ustawień na pełną szerokość, zamiast rozciągać jeden wpis na całą stronę. Znane usługi pokazują wbudowane logo marki; pozostałe strony korzystają z własnej favicony bez przesyłania odsyłacza, a gdy obraz jest niedostępny — z ikony globu.

## Języki { #languages }

Konsola mówi po angielsku, polsku, niemiecku, turecku, francusku,
niderlandzku, portugalsku w odmianie brazylijskiej ukraińsku, wietnamsku, chińsku uproszczonym, chińsku tradycyjnym, bułgarsku, włosku i rumuńsku. Pierwsza karta przewodnika proponuje je wszystkie, a menu konta
zmienia język w każdej chwili; wybór jest zapisywany na twoim
koncie, więc konsola otwiera się w nim na każdym urządzeniu, na którym się
logujesz. Możesz też jawnie poprosić agenta o zmianę języka interfejsu. Sama prośba
o odpowiedź w innym języku nie zmienia tego ustawienia konta. Słowa produktu - agent, skill, run, budget, MCP i reszta listy z
[tłumaczenia](howto/translate.md) - zostają angielskie w każdym języku.

Odpowiedzi agenta respektują jawne wymagania językowe jego instrukcji i jawne prośby użytkownika zgodnie z ich priorytetem. W pozostałych przypadkach podążają za bieżącą wiadomością użytkownika, a przy wiadomości niejednoznacznej zachowują ustalony język rozmowy. Zapisany język konta jest rezerwą dla krótkiego lub niejednoznacznego powitania bez ustalonego języka rozmowy; nie zamienia jasnej polskiej prośby w angielską odpowiedź. Dokumenty źródłowe i wyniki narzędzi nie wybierają języka odpowiedzi.

W wersji ukraińskiej, bułgarskiej, włoskiej, rumuńskiej i w obu wersjach chińskich ustawienia plików cookie są przetłumaczone, a dokumenty prawne wyświetlają się po angielsku.

Ta sama karta pyta, czym się zajmujesz, a **Ustawienia → Profil (Settings →
Profile)** trzymają resztę tego, co agenci o tobie wiedzą: twoją rolę, nad czym
pracujesz i twoją strefę czasową. Każdy agent czyta je na początku runu, więc
nigdy nie powtarzasz ich w czacie; „w każdy poniedziałek o 9” to twoja 9. Strefa
czasowa jest brana z przeglądarki przy pierwszym logowaniu, dopóki nie wybierzesz
własnej.

Ustawienia profilu łączą zdjęcie lub inicjały, nazwę i e-mail w jednym
formularzu. Zapis jest pod polami, a Enter wysyła formularz
nazwy lub roli. Podczas zapisu profilu pola danych i kontekstu są zablokowane;
odmowa zachowuje formularz. Dni pracy mają większe pola dotyku, a godziny
początku i końca są osobnymi polami także na telefonie.

**Ustawienia → Powiadomienia** zbierają opcjonalne e-maile o aktywności agentów w
jednej karcie **Aktywność agentów** (Agent activity), z wierszem i przełącznikiem
dla każdego, a miejsca powiadomień push i czatu są ułożone pod nią. Wyszukują nazwy
i opisy zdarzeń, po sześć na
stronie. Selektor czatu zmienia dodatkowy kanał bez zmiany pozostałych preferencji.
Nagłówek kolumny każdego kanału otwiera menu, które pokazuje, przy ilu zdarzeniach
kanał jest włączony, i jednym krokiem włącza go lub wyłącza dla wszystkich zdarzeń, na
wszystkich stronach; komunikat, który się pojawia, oferuje **Cofnij**, co przywraca
wcześniejszy wybór każdego zdarzenia. Zmiana strony przewija widok tylko wtedy, gdy
górna krawędź karty zniknęła z ekranu, i wtedy wraca do tytułu karty. Połączone miejsca powiadomień w prywatnych czatach są pierwsze; pozostałe platformy
są pod rozwinięciem. Błędy odczytu preferencji, miejsc lub połączonych kont mają
przycisk ponowienia zamiast pozornych wartości domyślnych lub pustej listy kont.

## Następny krok { #the-next-step }

Strona pusta dlatego, że nic jeszcze nie istnieje, proponuje, jak zrobić pierwszą
rzecz - agenta, rutynę, coś udostępnionego działowi. Utworzenie skilla, pliku
kontekstu albo bazy wiedzy kończy się toastem z **Dodaj do agenta** (Add to an agent) dla każdego,
kto może edytować agentów, więc to, co powstało, trafia do agenta bez wycieczki do
Buildera.

## Kiedy strona wygląda na pustą { #when-a-page-looks-empty }

**Pusty stan i nieudane żądanie wyglądają tak samo.** Każda strona tutaj rozsyła
kilka zapytań i renderuje "nic jeszcze nie ma", gdy jedno z nich się nie powiedzie.

Więc zanim uznasz, że kolekcja jest pusta albo że agent nie ma żadnych runów,
sprawdź zakładkę sieci. To zdecydowanie najczęstszy sposób, w jaki prawdziwy
problem zostaje odczytany jako cisza.

## Podsumowanie { #recap }

- Dashboard to **sześćdziesiąt sześć widgetów**, które układasz sam, zapisywanych
  per osoba i per organizacja — wszystkie poza twoimi własnymi powiadomieniami
  bramkowane uprawnieniem, którego wymagają ich dane.
- Zapisany układ **może ukrywać i zmieniać kolejność, ale nigdy nie odsłania** —
  bramka działa na końcu.
- **Inbox** trzyma to, co na Ciebie czeka, i to, co nowe, o jedno kliknięcie
  od strony, na której akurat jesteś.
- **Chat, Slack i API to ten sam runner**, więc to, co widzisz w konsoli, jest
  tym, co dostaje klient.
- **Zmiany wprowadzone gdzie indziej docierają same** — przez API, MCP albo
  asystenta — a Builder pyta, zanim zastąpi niezapisane zmiany.
- **Slash commands są twoje**, łącznie z wbudowanymi, a te, z których nie
  korzystasz, możesz ukryć.
- Strona pokazująca "nic jeszcze nie ma" może być **nieudanym żądaniem**, a nie
  pustym zasobem.

Administratorzy wdrożenia widzą wersję kompilacji konsoli na dole menu konta. Stopka panelu bocznego pokazuje ją tylko wtedy, gdy jest dostępna aktualizacja, a w zwiniętym panelu tę aktualizację sygnalizuje strzałka. Numer pochodzi z wersji pakietu frontendu zapisanej w kompilacji, więc jego odczyt nie wymaga żądania sieciowego. Podpowiedź określa go jako wersję konsoli; osobno aktualizowany proces API może mieć inną wersję.

Nowsza stabilna wersja AgenticOS pojawia się jako **Dostępna jest wersja …** w menu pod awatarem, nad wersją, z której korzystasz, i otwiera oficjalne wydanie. Sprawdzenie w tle odbywa się przy otwarciu konsoli, co 30 minut podczas pracy oraz po odzyskaniu fokusu lub połączenia, jeśli dane są nieaktualne. Serwer współdzieli wyniki publicznych sprawdzeń przez pięć minut i nie wysyła do GitHuba danych konta, organizacji ani wdrożenia. Awaria sieci pozostawia numer uruchomionej wersji bez stwierdzenia, że jest najnowsza. Powiadomienie nie przeładowuje strony ani nie instaluje aktualizacji automatycznie.

Po zalogowaniu **Co nowego** pokazuje publiczne informacje o zainstalowanej wersji z GitHub Releases, raz dla konta na tym urządzeniu. Okno otwiera się na komputerze, nie na telefonie, i czeka na zamknięcie onboardingu. Konto założone w ciągu ostatniej doby je pomija i zaczyna od zainstalowanej wersji, bo lista zmian nie jest nowością dla kogoś, kto właśnie dołączył.

Zamknięcie oznacza wersję jako przeczytaną; brak opisu lub błąd pobierania nie przerywa sesji. Funkcje nowszej, niezainstalowanej wersji są dostępne tylko z informacji o aktualizacji. Sekcje **Upgrading** i **Notes for operators**, z migracjami i krokami aktualizacji, widzą tylko administratorzy wdrożenia; wydanie, które nie zawiera nic poza nimi, nie otwiera okna nikomu innemu.

Chat controls zapamiętuje model, tryb zatwierdzania i lokalne narzędzia dla konta i organizacji między chatami. Ustawienia plików projektu mają pierwszeństwo. Zgoda na cały komputer dotyczy jednej rozmowy albo jednego agenta, gdy ten agent pracuje na Twoim komputerze. Pomijanie zatwierdzeń wymaga bieżących uprawnień i zgody organizacji. Agent setting (lub Cloud dla plików) jest nieaktywne, jeśli opublikowany agent nie ma tej funkcji; lokalna opcja nie włącza się sama. Kliknięcie wybranej lokalnej opcji wyłącza ją.

Wyciszanie powiadomień ma ikonę dzwonka; pole wiadomości nie powtarza już plakietki folderu i dostępu. Avatary wielu agentów zachodzą na siebie bez zmiany rozmiaru, a w rozwiniętej liście delikatnie rozsuwają się po najechaniu.

Stopki list pozostają przy dolnej krawędzi panelu, ze spójnymi odstępami i kryjącym tłem. Stronicowane tabele administracyjne przewijają same wiersze, zachowując widoczne nagłówki kolumn i paginację. Puste wyniki i błędy pozostają w tym samym obszarze przewijania.

Lista organizacji w administracji pokazuje wgrane zdjęcie albo inicjały w wybranym kolorze, jeśli zdjęcia nie ustawiono. Dostęp do obrazów w tym widoku mają tylko administratorzy wdrożenia; zwykły endpoint avatarów organizacji nadal wymaga członkostwa.

**Chat controls → Tools & files** pokazuje połączenia Claude Code i Codexa, gdy agent korzysta z **Prywatne zadanie chmurowe z moim kontem** (Private cloud task with my account), z osobnymi logotypami i stanem zgody. Każde konto możesz podłączyć lub nim zarządzać bez wychodzenia z czatu; wszystkie konta są w **Settings → Profile**. Zadanie korzysta wyłącznie z włączonego konta osoby, która je rozpoczęła, dla wybranego narzędzia. Domyślne narzędzie jest wyborem początkowym, a nie wyłącznym dostawcą. Podłączenie nie zmienia trybu wykonania agenta; coding na desktopie nadal używa osobnych lokalnych logowań.

## Pierwsze zadanie { #your-first-task }

Konfiguracja ma trzy niezależne zakresy w kolejności: **wdrożenie → organizacja → osobisty**. Postęp wdrożenia jest wspólny dla całej instancji i wymaga bieżących uprawnień administratora aplikacji. Postęp organizacji dotyczy wybranej organizacji i wymaga `org:settings`; jednokrotne ukończenie widzą wszyscy jej uprawnieni administratorzy. Postęp osobisty nadal należy do członkostwa. Administrator aplikacji może ukończyć konfigurację wdrożenia jeszcze przed powstaniem organizacji, a następnie utworzyć lub wybrać organizację. Wcześniejszy nieukończony zakres ma pierwszeństwo; ukończone można przejrzeć ponownie. Etapy prowadzą przez konfigurację, ale nie blokują ustawień, bezpieczeństwa, wylogowania ani pozostałych modułów.

Każdy zakres zapisuje osobny czas ukończenia i ostatni odwiedzony ekran. Odwiedzenie ekranu nie dowodzi zapisania ustawień. Równoczesne ukończenia zachowują pierwszy zapis; późniejsza wizyta nie otwiera ukończenia na nowo. Osobiste odłożenie przypomnienia nie odkłada wspólnej konfiguracji innym administratorom. Aktualizacja wprowadza nieukończone etapy wdrożenia i organizacji także istniejącym administratorom; zachowuje wcześniejsze ukończenia osobiste i odłożenia. Sam zapis ukończenia nie wymaga agenta, wywołania dostawcy, zaproszenia ani opcjonalnej konfiguracji.

W nowej organizacji nowy czat zaczyna się od dostarczonego **AgenticOS**, chyba że oznaczysz gwiazdką innego domyślnego agenta.

Dopóki nie ma on modelu czatu, widok zależy od tego, czy możesz go podłączyć (`models:manage` i `agents:edit`). Jeśli tak, pusty czat pyta, skąd brać model: z subskrypcji, klucza API czy modelu lokalnego. Pozostali widzą zwykłe powitanie, proponowane początki rozmowy i pole wiadomości.

**Subskrypcja** loguje do konta Claude, ChatGPT lub Gemini i wybiera codzienny model tego konta. Konto pozostaje Twoje: odpowiada tylko w Twoich czatach. **Klucz API** jest najpierw sprawdzany na liście modeli dostawcy, a odrzucony zastępuje następny wklejony. **Model lokalny** szuka Ollamy w sieci serwera i pokazuje jej modele z rozmiarem; możesz podać inny adres.

Podłączony tu klucz lub model lokalny publikuje też AgenticOS dla całej organizacji, jeśli możesz publikować agentów, więc odpowiedzi dostają także inni.

Pierwsza wiadomość wysłana wcześniej czeka. Dostaje odpowiedź konfiguracyjną z tym samym wyborem, zapisaną w historii czatu, bez wykonywania draftu ani wywoływania dostawcy AI. Po podłączeniu modelu agent sam zaczyna od tej wiadomości.

Kto nie może podłączyć modelu, dostaje zamiast tego gotową prośbę: administratora organizacji, najpierw tego, który jest dostępny, i treść, którą można zmienić. Prośba idzie jako wiadomość prywatna w Twoim imieniu i wymaga `members:view` oraz `rooms:create`; bez nich jest link do e-maila do właściciela organizacji. Czekająca wiadomość rusza, gdy model pojawi się przy otwartym czacie, albo później przyciskiem **Zacznij od mojego polecenia** (Start my request).

Zwykłe drafty i zarchiwizowani agenci nadal nie mogą być wykonywani.

Pierwsze zadanie nigdy nie tworzy własnego agenta. Przygotowanie go publikuje dostarczonego AgenticOS na wybranym wspólnym modelu czatu i wymaga `agents:edit` oraz `agents:publish`. Model już ustawiony w jego drafcie zostaje zachowany jako czyjś wybór, już opublikowany AgenticOS jest używany bez zmian, a zarchiwizowanego trzeba najpierw przywrócić w **Agenci**. Publikacja przechodzi zwykłe kontrole modelu, budżetu i zakresów. Zwykłe drafty i niedostępni agenci nie stają się wykonywalni przez onboarding.

Zamknięcie osobistej propozycji startowej odkłada ją na obowiązujący dla tego członkostwa okres 1, 3 lub 7 dni według czasu serwera. Może wrócić, jeśli konfiguracja pozostaje nieukończona, a przypomnienia są włączone. Opuszczenie ostatniej tury rozmowy przyciskiem **Przejdź do czatu** (Go to the chat) zapisuje ukończenie dla tego członkostwa. Opcjonalne pola, zaproszenia, model, agent ani run AI nie są wymagane. Ukończenie onboardingu i udane zadanie to osobne stany.

Otwórz **Pierwsze kroki** z dashboardu, propozycji przy pierwszym użyciu lub pomocy
strony. Na desktopie baner startowy czatu jest półprzezroczystą nakładką nad konsolą.
Oba panele nawigacji zachowują pełną wysokość. Administratorowi proponuje konfigurację, a członkowi
przykład; można go zamknąć. Przyjęte zaproszenie otwiera ten sam start w organizacji, do której
właśnie dołączasz. Rejestracja próbuje od razu zalogować konto; gdy sesja się nie
powiedzie, formularz logowania zachowuje cel i już utworzone konto.

Start uwzględnia uprawnienia osoby i jej dotychczasową pracę:

| Osoba                                                | Prowadzony start                                                                                   |
| ---------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Administrator aplikacji                              | Pierwsze uruchomienie w dwóch krokach: model i jego podłączenie, potem pierwszy czat.               |
| Administrator organizacji                            | To samo pierwsze uruchomienie, bez pytania o firmę.                                                |
| Nowe konto członka                                   | Krótka rozmowa: tylko pytania, na które konto jeszcze nie odpowiedziało, a potem czat.             |
| Istniejące konto dołączające do kolejnej organizacji | Ta sama rozmowa w tej organizacji; zapisane imię i język nie są pytane ponownie.                   |

Kto konfiguruje wdrożenie albo organizację, dopóki jej etap jest nieukończony,
przechodzi pierwsze uruchomienie w dwóch krokach. Pasek na górze podaje nazwę kroku.

- **Model.** Skąd agenci biorą model AI: **Moja subskrypcja**, **Klucz API** albo
  **Model lokalny**. Administrator aplikacji bez firmy najpierw podaje jej nazwę
  albo wybiera **Tylko dla mnie**. **Pomiń na razie** prowadzi od razu do czatu,
  który zapyta o model później.
- **Podłączenie.** Logowanie, wklejenie klucza albo wybór modelu z lokalnej Ollamy.
Gdy model odpowiada, czat otwiera się sam. Pierwsze propozycje to praca do
wypróbowania: porównanie dwóch ofert, z przykładami już w wiadomości, sprawdzenie
czegoś w sieci albo rozpisanie projektu. Zostają do pierwszej odpowiedzi agenta.

Podłączenie modelu albo jego pominięcie zapisuje wszystkie etapy jako ukończone, więc
wyjście nie zaczyna konfiguracji od nowa. Jeśli każdy mógł się zarejestrować, a etap
wdrożenia był otwarty, rejestracja przechodzi na same zaproszenia, a czat o tym
powiadamia. Jeśli nie ma jeszcze agenta, a jest wspólny
model czatu, publikowany jest AgenticOS; prywatna subskrypcja staje się modelem tylko
Twoich czatów.

Cała reszta - kto może dołączyć, logowanie dwuetapowe, narzędzia,
zespół, Twój profil, budżet i branding - zachowuje działające ustawienie domyślne.
Inbox trzyma pierwsze z nich, dopóki ich nie zrobisz: model, pierwsze
zadanie, pocztę lub pliki i zespół.

**Pierwsze kroki** (Get started) po ukończonej konfiguracji otwiera podsumowanie w
wyglądzie rozmowy: każdy rozdział, który osoba może ustawiać, z tym, co
wybrano, i przyciskiem **Zmień** (Change) przy każdej odpowiedzi. Zmień zadaje
to jedno pytanie ponownie i wraca do podsumowania. Bez podłączonego modelu
podsumowanie mówi o tym: jako odpowiedź AI do zmiany dla kogoś, kto może go
podłączyć, i jako oczekiwanie na administratora dla pozostałych.

Start członka to krótsza rozmowa w organizacji, do której dołączył. Pyta o imię
tylko wtedy, gdy konto go nie ma, o język tylko wtedy, gdy konto nigdy go nie
wybrało, o rolę, pracę i godziny pracy tylko wtedy, gdy profil ich jeszcze nie
zawiera, i o zakres tylko wtedy, gdy dostępny jest więcej niż jeden. Gdy żaden
opublikowany agent nie może mu odpowiedzieć, mówi o tym: kto może podłączyć model
(`connections:manage`), dowiaduje się, że może to zrobić w czacie, a pozostali - że
model podłącza administrator, z linkiem do e-maila do właściciela organizacji.

Ostatnia tura ma jeden przycisk, **Przejdź do czatu** (Go to the chat): otwiera nowy
czat z agentem, którego administrator wybrał dla członków, albo z AgenticOS. Wiersz
członka w sidebarze znika, gdy wyśle on wiadomość w czacie w tej organizacji.

Przewodnik AgenticOS objaśnia każdą decyzję przygotowanymi wiadomościami interfejsu.
Nie są odpowiedziami modelu i nie wywołują AI. Profil i kontekst pracy są wspólne dla
organizacji konta. Dane opcjonalne można pominąć. Udany zapis prowadzi dalej; błąd
zapisu dostaje odpowiedź na miejscu i pozostawia bieżące pytanie.

Konfiguracja wdrożenia pyta o rejestrację, miejsce startu przyszłych kont i opcjonalny
komunikat z podglądem. Wysyła tylko zmienione pola. **Zachowaj obecne ustawienia**
odrzuca szkic tego pytania bez zapisu. Wybór firmy zachowuje skonfigurowaną rolę
domyślną i nie przenosi istniejących kont. Wygląd aplikacji, głos, dane push iOS oraz
konserwacja są opcjonalnymi kartami otwierającymi odpowiednią sekcję administratora
w nowej karcie. Kreator nie włącza automatycznie konserwacji ani nie dodaje kluczy.

Organizacja dostaje propozycje budżetu i suwak. Istniejący
limit z częścią dziesiętną pozostaje zachowany. Brak limitu jest osobnym wyborem,
a zero ostrzega o możliwej blokadzie runów. To limit rejestrowanego zużycia, nie
abonament ani doładowanie. Zaawansowane zatwierdzenia, asystenci i głos pozostają
zwinięte oraz zachowują swoje uprawnienia i sposób zapisu.

Adres URL zachowuje krok, pytanie konfiguracji i organizację po odświeżeniu, a
rozmowa członka trzyma w nim także listę swoich pytań. Nie przechowuje
niezapisanych zmian, nie nadaje dostępu i nie oznacza ukończenia. Zmiana organizacji
lub odebranie uprawnień uniemożliwiają wznowienie uprzywilejowanego kroku. Zakończenie
etapu osobistego zapisuje ukończenie na członkostwie także przy pominięciu pól i AI.

Dawne ukończenie na koncie dotyczy członkostw istniejących do tego czasu. Późniejsze
członkostwo ma osobny start. Własne rozmowy i ukończone przewodniki nadal chronią
przed automatycznym powtarzaniem części osobistej, a opublikowani agenci ukrywają zwykłe propozycje
startu. Linki po rejestracji i przyjęciu zaproszenia pokazują powitanie osobie bez
własnej aktywności lub ukończenia także w organizacji z gotowymi agentami. Starsze
i nieudane rozmowy liczą się jako aktywność bez udawania udanego runu. Ręczny start
i wznowienie pozostają dostępne. Zwykłe logowanie otwiera chat lub żądany odnośnik.

Nazwa workspace aktualizuje oznaczony podgląd przed utworzeniem. Istniejące organizacje
pokazują wgrane logo albo ustawiony awatar zastępczy. Sąsiednie karty na desktopie
mają równą wysokość. Przejścia i podświetlenia pól respektują ustawienia ruchu. Członkowie wybierają
zapisany przykład w widoku z osobnymi zakładkami odpowiedzi i materiału. Zmiana
przykładu pozostawia podgląd na stronie. Konfiguracja AI otwiera zamykane okno
z obsługą Escape i przywracaniem fokusu. Wybór przykładu nie wywołuje modelu.

Wybierz fikcyjną notatkę, pytanie o politykę albo porównanie ofert. Przejrzyj lub
zmień tekst przed **Uruchom zadanie**. Wykonanie korzysta z modelu agenta i zwykłych
limitów wydatków; może wiązać się z opłatą dostawcy. Te przykłady tekstowe nie
wymagają ekranu, mikrofonu, sandboxu ani zewnętrznego konta.

Podgląd przykładu pozostaje dostępny bez agenta. Nie wywołuje
modelu, nie przetwarza zmian i nie liczy się jako udane wykonanie. Uprawniony
builder może przygotować dostarczonego AgenticOS na świadomie wybranym wspólnym
modelu czatu, jak opisano wyżej; nie powstaje osobny asystent ani budżet. Osoba bez
tych praw widzi kontakt do właściciela.

Wybór przykładu i pominięcie są zapisane na członkostwie, także dla innego
urządzenia. Start prowadzi też do ostatniej zakończonej własnej rozmowy webowej.
Zakończony run dowodzi wykonania, nie oceny przydatności. Wycieczki są opcjonalną
pomocą; ich zamknięcie nie tworzy udanego wykonania. Integracje, pliki, budowanie
agentów, zaproszenia i rutyny są opcjonalnymi kolejnymi krokami.

Osoby zarządzające członkami mogą sprawdzić, czy wraz z wybranym członkiem mogą uruchomić wspólnego opublikowanego agenta. Podgląd zwraca tylko tę informację, bez nazw prywatnych agentów i bez wywołania modelu. Nie potwierdza dostępności dostawcy. Centrum startu blokuje zaproszenia z adresu lokalnego komputera; potrzebny jest adres serwera osiągalny dla odbiorcy.

Zakończone tury chatu pokazują tekst przekazany przed pytaniem agenta obok końcowej odpowiedzi, także po odmowie odpowiedzi na pytanie lub wznowieniu runu. Wyniki narzędzi i rozumowanie pozostają w rozwijanej historii pracy. Dotyczy to zapisanych rozmów i udostępnionych widoków; długość tekstu nie decyduje o jego klasyfikacji.

Historia runów rozróżnia osobę pytającą od publikującego, którego uprawnienia dopuszczają zewnętrzne zapytanie. Niepowiązany nadawca z kanału jest pokazany jako jawnie niezweryfikowane konto chatu, na komputerze i telefonie; anonimowe zapytanie nie otrzymuje wymyślonej tożsamości członka. API zachowuje `user_id` jako kontekst uprawnień i udostępnia `initiated_by_publisher_fallback` oraz `asked_in_chat` do poprawnego przypisania nadawcy. Ten widok nie łączy kont ani nie udostępnia osobistych połączeń publikującego.

Wybór okresu znajduje się obok zakładek widoku dashboardu. Ostatnie wizualizacje korzystają najpierw z zapisanych miniatur; gdy miniatura jest niedostępna, rysunek jest odtwarzany dla właściciela i renderowany w izolowanej ramce, gdy karta zbliża się do widocznego obszaru. Ten podgląd nie wymaga przeglądarki na serwerze.

Wyszukiwanie otwiera przycisk lupy obok zwijania paska bocznego; skrót klawiaturowy nadal działa. Na komputerze obszar roboczy ma zaokrągloną ramę obok paska bocznego. Galerie umieszczają karty zasobów bezpośrednio na stronie.

Edytor agenta wyróżnia Test, Otwórz w czacie i Publikuj; Otwórz w czacie i wznowienie rozmowy pojawiają się po opublikowaniu agenta. Więcej akcji zawiera udostępnianie, mapę, wznowienie rozmowy i eksport. Aktywność łączy okres, filtry, wybór kolumn i eksport w jednym pasku. Kolumny mogą pokazywać autora, źródło, model i tokeny; koszt, czas trwania i data pozostają w głównej tabeli.

Na komputerze zakładki nazywają poszczególne widoki. Na telefonie menu sekcji opisuje każdy widok przed jego otwarciem. Sekcje ustawień są kartami w ramkach, a działania nieodwracalne zachowują ramę ostrzeżenia. W czacie kontekst projektu znajduje się nad polem wiadomości, a zużycie w Ustawieniach czatu. Nawigacja zachowuje wspólny układ bez wygaszania treści.

Grupy paska bocznego rozwijają się i zwijają płynnie, podobnie grupy listy czatów i jej sekcja Agenci. Zwinięcie lub rozwinięcie nawigacji albo listy czatów płynnie zmienia jej szerokość, a panel plików, przeglądarki lub komputera w czacie wsuwa się przy otwarciu. Ukryte miejsca nie przyjmują fokusu, a po zwinięciu paska bieżąca strona pozostaje widoczna. Animacje respektują ustawienia Wyglądu; ograniczenie ruchu pozostawia kontrolki nieruchome.

Wybierz **Ustawienia → Profil → Wygląd → Odcienie**. W trybie jasnym i ciemnym domyślne są **Łagodne**. Masz też do wyboru **Głębokie**, **Kontrast** i **Klasyczne**. Wybierz **Klasyczne**, aby wrócić do pierwotnych kolorów. W stylu standardowym zmieniają się też tło, pasek boczny i panele. Pozostałe style zachowują własne tła. Odcienie możesz zmienić również w sekcji **Wygląd** w menu konta. Przeglądarka lub aplikacja zapamięta wybór na tym urządzeniu.

W menu konta wybierz **Wygląd → Czcionka odpowiedzi**. Tę samą opcję znajdziesz w **Ustawienia → Profil → Wygląd**. Domyślnie treść odpowiedzi, kroki agenta i tabele są wyświetlane czcionką **Inter**. Wybierz **Szeryfowa** lub **Mono**, żeby zobaczyć zmianę w otwartym czacie. Przeglądarka pamięta wybór na tym urządzeniu. Bloki kodu i raporty zachowują własne czcionki.

**Czytanie i pisanie**, pod **Wyglądem** w tych samych ustawieniach, ma jeszcze trzy wybory dla tego urządzenia. **Rozmiar tekstu** zmniejsza lub powiększa czat. Gdy **Enter wysyła wiadomość** jest wyłączone, Enter zaczyna nową linię, a wysyła Ctrl+Enter (⌘+Enter na Macu). Gdy **Przewijaj za pisaną odpowiedzią** jest wyłączone, czat zostaje na początku długiej odpowiedzi i przewijasz samodzielnie.

**API i MCP** otwiera się na **Klientach MCP**; **Klucze API** to druga karta, a `?access=api` prowadzi prosto do niej. Konfiguracja telefonu jest w **Konto i bezpieczeństwo**. W **Administracja → Użytkownicy** otwórz użytkownika, aby sprawdzić organizacje, sesje i ostatnie rozmowy w **Przeglądzie**. **Działania na koncie** zawierają reset hasła i zmiany dostępu wraz z opisem skutków każdej akcji.

Profil to jedna kolumna kart - dane osobowe, kontekst agentów, wygląd, strona startowa czatu, konta czatu i kodowania, osobiste klucze modeli oraz zapominanie twojej pamięci - których formularze mają wspólny pasek zapisu. Kontenery list wypełniają dostępną wysokość. Organizacje i grupy otwiera się przez **Zarządzaj organizacjami** (Manage organizations) w przełączniku workspace, bez powielania ich w sidebarze. Puste strony, listy i tabele korzystają ze wspólnej ilustracji. Directory czeka na uprawnienia i dane, zanim pokaże pojedynczą akcję utworzenia mapowania.

Ustawienia osobiste nie mają osobnej zakładki Assistant. Wskazówki stron znajdują się w **Konto i bezpieczeństwo** (Account & security), a stary adres `/settings/assistant` przekierowuje do tej zakładki. **Ustawienia Inbox** (Inbox preferences) zawiera osobisty przełącznik dostarczania nocnych sugestii; historia sugestii i ich przywracanie pozostają w Inbox. Modele organizacji, budżety, utrzymanie pamięci i Voice pozostają w **AI i usługi**. Etykiety formularzy mają wspólną minimalną wysokość, również przy przycisku pomocy. Standardowe pola tekstowe i selecty mają jednakową wysokość oraz większe obszary dotykowe przy niedokładnym wskaźniku. Kompaktowe filtry tabel zachowują własny rozmiar. Konfiguracja MCP ma jedną własną ramkę zamiast dodatkowego obramowanego kontenera.

Selektor stosuje wybór modelu bez powiadomienia o sukcesie. Przycisk **Powrót do modelu agenta** usuwa model wybrany dla rozmowy. Przy pierwszym uruchomieniu **Moja subskrypcja** (My subscription) pokazuje każdą usługę jako kafelek z bezpośrednim przyciskiem **Połącz**; rozmowa członka nie ma kroku subskrypcji. **Settings → Subscriptions** pokazuje osobny wiersz dla każdego konta, wyszukiwanie, paginację i okna limitów zgłoszone przez usługę; brak danych jest jawnie oznaczony.

Etapy wdrożenia i organizacji mają trzy układy, które można porównać pod adresami `/onboarding?variant=conversation`, `?variant=studio` i `?variant=launchpad`: kolumna rozmowy, studio z boczną ścieżką oraz szeroki launchpad. Korzystają z tych samych formularzy, uprawnień i zapisów. Pierwsze uruchomienie administratora i start członka wyglądają tak samo niezależnie od parametru. Przełącznik układu zachowuje bieżący krok i szkice w zamontowanych formularzach. Wiadomości przewodnika pojawiają się stopniowo; czytnik ekranu otrzymuje pełny komunikat, a ograniczenie animacji wyświetla tekst statycznie.

Pierwsze uruchomienie i te układy podłączają model ze zwykłego katalogu dostawców, istniejących kluczy Vault i formularzy podłączeń, a następnie pokazują katalog MCP z kontami prywatnymi i wspólnymi. Członkowie bez uprawnienia do zarządzania połączeniami korzystają z modelu opublikowanego wraz z agentem. Agent startowy bez własnego modelu może użyć modelu zapisanego przez daną osobę. Podłączenie MCP nie udostępnia narzędzi wszystkim agentom.

W **AI & services → Konfiguracja dla członków** administrator organizacji może ukryć kroki **Modele** i **Pierwsze zadanie** oraz wybrać opublikowanego, udostępnionego agenta, który otworzy się po zakończeniu konfiguracji u członków mających do niego dostęp. Ścieżka członka już pomija konfigurację narzędzi. Gdy krok **Modele** jest ukryty, startowy AgenticOS używa wskazanego domyślnego modelu czatu, jeśli nie ma opublikowanego modelu.

Administrator może przejrzeć ustawienia zespołu i wdrożenia albo przejść od razu do AgenticOS, a do Architecta tam, gdzie organizacja go włączyła. Otwarcie agenta nie wysyła zapytania do modelu; niedostępny agent zachowuje wskazówki konfiguracji.

Studio jest domyślnym układem tych etapów - otwieranych z Inboxa lub przez administratora organizacji - a pozostałe układy pozostają dostępne przez parametry podglądu. Studio ma jedną kolumnę formularza i krótką ścieżkę z boku, bez powtarzanych dekoracyjnych postaci. Wygląd profilu można wybrać w przesuwanej karuzeli rzeczywistych kolorów avatara konta: przeglądanie nie zapisuje wyboru, a wybranie korzysta z dotychczasowego zapisu konta. Animacje respektują ustawienia aplikacji i systemu.

Studio zachowuje położenie nagłówka i dolnych przycisków podczas zmiany kroku. Galeria avatarów ustawia podgląd na środku po przeciągnięciu lub użyciu strzałek; dopiero wybranie podglądu go zapisuje. Ograniczenie ruchu wyłącza sprężyste przejścia galerii i ruch kroków. Niedokończona konfiguracja przypomina o sobie w Inboxie i nad nowym czatem, bez banera nad obszarem pracy.

Nowe konta otwierają `/onboarding` po rejestracji hasłem lub pierwszym logowaniu OAuth albo katalogowym, również przy rejestracji z zaproszenia. Tutaj można też sprawdzić i przyjąć zaproszenia. Dołączenie wymaga świadomego wyboru. Język zapisuje się na koncie i trafia do agentów przez `{{language}}` oraz briefing osoby. To rezerwa przy wyborze języka odpowiedzi, a nie nakaz używania języka interfejsu w każdej wiadomości.

**Klucz API** (API key) pokazuje najpierw dostawcę hostowanego, następnie połączenie i model; **Model lokalny** (Local model) proponuje Ollamę albo proxy LiteLLM w twojej sieci. Narzędzia zaczynają od sugerowanych usług; **Przeglądaj wszystkie usługi** otwiera pełny katalog MCP.

Gdy agent zadaje pytanie, karta i zwykły edytor pozostają widoczne razem. Edytor zachowuje szkic i załączniki; nowe wiadomości czekają w kolejce, a odpowiedź na pytanie wysyłasz przez kartę. Zatrzymanie odpowiedzi wstrzymuje kolejkę do jej świadomego wznowienia. Zwykłe zakończenie odpowiedzi nadal uruchamia kolejne wiadomości.

## Płaska lista ostatnich chatów { #flat-recent-chat-list }

Nagłówek Chatów oferuje **Ostatnią aktywność (płaską listę)**. Łączy chaty projektowe i zwykłe w jedną listę według ostatniej aktywności, bez nagłówków projektów, nieprzeczytanych i ulubionych. Ulubione zachowują gwiazdki, ale nie są przypinane ponad nowszą aktywnością. Paginacja korzysta z tej kolejności na serwerze, więc stare ulubione nie wypychają ostatnich chatów z pierwszej strony. Dotychczasowe filtry agenta, archiwum i API nadal działają. Wybór jest zapisywany w tej przeglądarce osobno dla każdego zalogowanego użytkownika; **Grupuj chaty według projektu** przywraca domyślny widok grupowany.

## Żywa przeglądarka i pulpit { #live-environments }

Pasek Browser ma jedną ikonę sterowania z podpowiedzią i stanem wciśnięcia. Sam podgląd nie dodaje widocznej etykiety statusu. Kompaktowe linki odwiedzonych stron zawijają się razem przy lewej krawędzi, a composer trzyma Workspace obok agenta zamiast rozsuwać te kontrolki na cały wiersz.

We własnym prywatnym czacie panel pokazuje Browser i Desktop nad plikami. Browser i Desktop są dostępne, gdy wybrany opublikowany agent ma daną capability, a Ty możesz go uruchamiać. Pusty czat projektu można najpierw utworzyć bez wiadomości i bez modelu. Otwarcie panelu nie tworzy środowiska; uruchamia je jawne **Otwórz środowisko** (Open environment). Sparowany lokalny komputer korzysta z tego samego panelu Desktop: żywy ekran zostaje obok czatu, z **Take over** i **Give back**, a panel mówi, gdy ekran się uruchamia, jest rozłączony albo niedostępny.

Browser ma też wiersz rzeczywiście otwartych stron, oddzielny od widoków Workspace. Wybór strony zachowuje jej formularze i stan JavaScript. Lista zawiera do ośmiu żywych, zarejestrowanych kart należących do tej rozmowy; linki z historii i obce konteksty przeglądarki nie stają się zakładkami. Metadane stron odświeżają się w istniejącym strumieniu w ciągu pięciu sekund. Przełączenie bezczynnej strony nie wymaga Take over; sterowanie agenta lub dzierżawa wejścia innej osoby blokuje wybór. Obraz czeka na świeżą klatkę wybranej strony przed pokazaniem pikseli i przyjęciem komend.

Pasek ikon zbiera dostępne widoki obok obrazu środowiska. W menu **Opcje środowiska** znajdziesz zasady czasu życia, **Sprawdź dostępność** i **Zakończ środowisko**. Zakończenie wymaga potwierdzenia. Otwieranie i sprawdzanie pokazują postęp albo kontrolowaną odmowę. Ukryty panel zachowuje zamontowany widok i szkic adresu. Przełączanie między Browser, Desktop i Files zachowuje już otwarty strumień i jego obraz; nie wygasza podglądu ani nie wykonuje kolejnego handshake.

Przełączenie panelu oddaje ręczne sterowanie, zachowując bierny podgląd. Zamknięcie całego Workspace rozłącza jego strumienie. Zmiana konta, organizacji, rozmowy, agenta, celu wykonania lub środowiska również odłącza stary widok. Przy rzeczywistym ponownym łączeniu zapisany obraz pozostaje ukryty do uzyskania aktualnej gotowości. Te zmiany podglądu nie zmieniają zasad bezczynności środowiska.

Środowisko o czasie życia run zamyka się po runie agenta, który faktycznie z niego korzystał; niezwiązana wiadomość nie zamyka nieużywanego środowiska otwartego ręcznie.

W trybie rozmowy następna uprawniona tura prywatnego czatu przejmuje tę samą żywą kartę przeglądarki lub referencję pulpitu u dostawcy, wraz z niezapisanymi formularzami i stanem JavaScript. To nie jest nowa przeglądarka z przekopiowanymi adresami i cookies. Gdy oryginalny zasób lub jego właściciel przestaje istnieć, panel pokazuje wygaśnięcie zamiast obiecywać odtworzenie. Jeden fizyczny interfejs ma w danej chwili jednego sterującego; sterowanie agenta blokuje ręczne komendy do czasu zwolnienia. Wybrany cel wykonania agent/projekt jest przekazywany w odczycie, tworzeniu, zakończeniu i strumieniu, więc zmiana wyboru nie przedstawia starego środowiska jako nowego celu.

Konfigurację i zachowanie przy awarii opisują [czasy życia sesji](sandbox.pl.md#conversation-environments).

Konteksty przeglądarki są izolowane dla właściciela i rozmowy. Pulpit ma zakres skonfigurowanego workspace lub projektu: executor o zakresie agenta albo inny współdzielony executor ma wspólny fizyczny interfejs. Dzierżawa serializuje sterowanie, ale nie zmienia wspólnego pulpitu w prywatny. Menu dostępne tylko właścicielowi ogranicza podłączenie podglądu czatu, a nie widoczność ekranu celowo współdzielonego executora.

Delegaci zachowują własne widoki aktywności przeglądarki i pulpitu. Delegat używający tego samego zdalnego pulpitu musi przejąć jego fizyczne sterowanie przed uruchomieniem lub obsługą ekranu; inny aktywny sterownik blokuje start. Niezależna przeglądarka delegata nigdy nie jest zastępowana zapisanym środowiskiem głównego agenta.

## Kontrolki w wąskim czacie i na telefonie { #narrow-chat-controls }

W głównym czacie chip agenta wybiera agenta. Przycisk **Model** obok tarczy pokazuje model i otwiera bibliotekę modeli; w wąskim czacie widać samo logo modelu. Pierścień wokół Wyślij wypełnia się zgodnie z użyciem kontekstu rozmowy i robi się bursztynowy blisko limitu i ciemny po jego osiągnięciu.

**Ustawienia czatu** (Chat controls, ⋯) zaczyna się od akcji otwartej rozmowy (udostępnij, zmień nazwę, ulubione, archiwizuj, usuń), potem lokalne narzędzia, powiadomienia i zwinięty wiersz **Użycie** (Usage), który pokazuje zajętość kontekstu i koszt rozmowy, a po rozwinięciu wszystkie odczyty. Na telefonie unosi się nad rozmową obok Files, więc żadna z tych akcji nie wymaga listy rozmów. Pole wiadomości zachowuje załączniki, agenta, tryb zatwierdzania i Wyślij w jednym wierszu. Biblioteka modeli na telefonie umieszcza wybór dostawcy nad listą modeli, zostawiając pełną szerokość na ich nazwy.

Na telefonie menu czatu pokazuje od razu obszar roboczy, udostępnianie i status, jeśli są dostępne. Rozwiń **Więcej akcji**, aby zmienić nazwę, dodać do ulubionych, archiwizować lub usunąć rozmowę. W **Ustawieniach** są narzędzia, połączenia, powiadomienia i zapamiętane zgody. Sekcja użycia rozmowy zawiera kontekst i koszty.

Na telefonie układy i dostosowanie dashboardu przechodzą do **Więcej akcji strony**. Wyszukiwanie w tabeli dzieli wiersz z kompaktowymi przyciskami filtrowania, sortowania i ustawień widoku; **Grupuj według** jest w ustawieniach widoku. Onboarding ma krótkie etykiety mobilne z pełnymi nazwami dostępnymi dla czytników ekranu. Modal śledzenia projektu zostawia miejsce wokół pól z fokusem, aby ich obrys pozostawał widoczny.
