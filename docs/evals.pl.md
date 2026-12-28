---
source_sha: "76f904cc15ec"
title: "Runy ewaluacji"
description: "Run ewaluacji odpowiada na każdy przypadek datasetu wersją agenta albo jego wersją roboczą, ocenia każdą odpowiedź i porównuje wynik z baseline'em."
---

# Runy ewaluacji { #eval-runs }

**Run ewaluacji** sprawia, że agent odpowiada na każdy przypadek wersji
[datasetu](datasets.md), ocenia każdą odpowiedź tak, jak mówi
[ocenianie](datasets.md#scoring) datasetu, i zachowuje to, co się stało.
Odpowiada na pytanie, które naprawdę ma osoba edytująca agenta: czy ta zmiana
poprawiła agenta, pogorszyła go, czy nic nie zmieniła - i ile to kosztowało.

Run składa się z czterech wyborów: **agent** i to, co z niego się uruchamia
(opublikowana wersja albo wersja robocza w obecnym stanie), **wersja datasetu**,
**środowisko**, którego testowych połączeń używają przypadki, i opcjonalnie
**kilka modeli** obok siebie. W tym samym runie może też działać **baseline** -
wcześniejsza wersja - żeby obie strony trafiły na tego samego providera tego
samego dnia.

## W konsoli { #in-the-console }

Zakładka **Ewaluacje** agenta pokazuje niewielki wykres odsetka zaliczeń nad historią runów, gdy są dostępne zmierzone wyniki. Wykres jest stale widoczny. Każdy wiersz podaje porównywane wersje, stan, werdykt, model, procent i liczbę zaliczonych przypadków względem wszystkich. Wykres pokazuje odsetek zaliczeń
run po runie, od najstarszego po lewej, z linią na każdy dataset, każdą z inną
kreską. Punkt jest czerwony, gdy run zepsuł przypadki, zielony, gdy je naprawił,
bursztynowy, gdy zrobił jedno i drugie, a pusty dla wersji roboczej; najechanie na punkt
mówi, co uruchomiono, z czym porównano i kiedy, a kliknięcie otwiera run.

Mniej niż trzy zmierzone runy to jeszcze nie trend: w miejscu wykresu jest ich
lista, każdy z odsetkiem zaliczeń i odnośnikiem, oraz informacja, ile runów jest na razie.

Oś pokazuje godziny, gdy historia mieści się w jednym dniu, także minionym. Przy historii obejmującej kilka dni pokazuje daty starszych runów i godziny dzisiejszych, bez powtarzania identycznych etykiet. Podpowiedź zachowuje pełną datę i godzinę startu. Powyżej 10 runów przełącznik nad wykresem
pokazuje ostatnie 10, ostatnie 30 albo wszystkie runy; otwiera się na ostatnich
10, a wybór zostaje w adresie strony, więc Wstecz i link go zachowują.

Tabela pokazuje runy od najnowszego, każdy z tym, co testowano
względem czego, z werdyktem - **Psuje: 2** (Breaks 2), **Gorszy ogólnie ·
zepsute: 4** (Worse overall · 4 broke), **Pierwszy wynik** (First result) albo
**W toku** (Pending) - i odsetkiem zaliczeń każdego modelu, a po najechaniu
kursorem - z odsetkiem pierwszych odpowiedzi.

**Uruchom ewaluację** (Run evals) otwiera dialog startu od razu na oczywistej
odpowiedzi: wersja robocza względem bieżącej opublikowanej wersji, gdy się od
niej różni, sama opublikowana wersja, gdy się nie różni, i sama wersja robocza
dla agenta, którego nikt nie opublikował. Dataset, na którym agent był ostatnio
mierzony - albo jedyny, jaki istnieje - jest już wybrany; środowisko, nagrania
i powtórki są pod **Zaawansowane** (Advanced). Koszt jest wyliczany, gdy pola
się ustalą, i mówi, co ocenia odpowiedzi oraz ile zostanie potem w budżecie
agenta i organizacji; run startuje dopiero z przycisku, który podaje tę kwotę.
**Wersja robocza różni się od wersji agenta vN** (Draft differs from agent vN) na stronie agenta -
vN to najnowsza opublikowana wersja, a gdy strażnicy produkcji trzymają ją na
starszej, drugi znaczek mówi na której, na przykład „produkcja na v1 (czeka na
ewaluacje)” - ma przycisk **Przetestuj wersję roboczą** (Test draft), który
otwiera ten sam dialog. Dialog publikacji mówi, co znalazł ostatni run wersji
roboczej - [sprawdzenie sugestii asystenta](authoring.md#check-with-evals)
liczy się, gdy zostaną przyjęte - albo że nie testowano jej od ostatniej
zmiany, albo że test, który miała, jest nieaktualny, nie wstrzymując publikacji.

Strona runa otwiera się jego werdyktem w kilku zdaniach - przypadki, które
kandydat psuje albo naprawia za każdym razem, gdy jest o nie pytany, jeden z
nich zacytowany z liczbą prób, które to powtórzyły, czy ogólnie jest lepszy,
czy gorszy, gdy potwierdzone zmiany pozwalają to stwierdzić, i odsetek zaliczeń
przed i po - razem z tym, co zrobić dalej: zobaczyć, co zmieniło się między
obiema wersjami (**Historia** (History) otwiera się na tym porównaniu, względem
speca, który run testował, a nie wersji roboczej w jej obecnym stanie), pokazać
przypadki, które się zepsuły, wrócić do zakładki **Budowa** (Build) albo
opublikować wersję roboczą.

**Opublikuj** (Publish) jest główną akcją tylko wtedy, gdy nie potwierdzono
żadnej regresji i żaden przypadek kandydata nie został bez odpowiedzi ani bez
oceny, a run wersji roboczej, która od tego czasu się zmieniła, proponuje
zamiast tego **Testuj ponownie** (Test again). Gdy run odpowiada, strona mówi,
ile pierwszych odpowiedzi już jest, a porównanie czeka na obie strony.
Odpowiedzi, których sędzia nie zdołał ocenić, mówią dlaczego i nie liczą się ani
jako zaliczone, ani jako niezaliczone, a **Oceń ponownie** (Grade again) w
nagłówku ocenia je ponownie bez pytania agenta, dla każdego, kto może uruchamiać
dataset i czytać odpowiedzi runu.

Pod werdyktem są obie strony obok siebie, to, jak wypadają w porównaniu, i
przypadki - każdy wiersz z kropką zaliczenia lub niezaliczenia dla każdej
strony, filtrowane po wyniku lub tagu, każdy otwierający się na to, czego
przypadek oczekuje, oraz na odpowiedzi, wywołania i uzasadnienia oceniających
każdej strony. Wybrany tag zawęża do siebie strony, zmiany i przypadki; werdykt
nadal obejmuje wszystkie przypadki.

Gdy są już powtórki, run wysyła do [kolejki przeglądu](datasets.md#review)
datasetu to, za czym może się opowiedzieć - każdą potwierdzoną regresję i każdą
odpowiedź, przy której ocenie jego sędzia zawiódł, po jednej na przypadek i
agenta - i podaje, ile ich jest (`routed_to_review`).
[Sprawdzenie propozycji asystenta](authoring.md#check-with-evals) samo z siebie
nie wysyła nic, bo nic nie zostało przyjęte. Pominięty sędzia nie wysyła nic:
jego odpowiedzi czekają na stronie runu na **Oceń ponownie**.

Gdy wysyłka
zostanie odrzucona, run i tak się kończy, a jego strona mówi dlaczego
(`routing_error`). **Wyślij niezaliczone przypadki do przeglądu**
(Send failed cases to review) wysyła resztę niezaliczonych odpowiedzi jednej
strony, dla każdego, kto może edytować dataset, a przypadek, którego ocenę osoba
uchyliła,
jest oznaczany jako
poprawiony.

W obu przypadkach odpowiedź zajmuje miejsce starszej odpowiedzi tego samego
przypadku i agenta, która jeszcze czeka, a ta opuszcza kolejkę bez decyzji - run
podaje, ile ich było, jako `routed_replacing` - a odpowiedź starsza od
czekającej nie jest wysyłana. Odpowiedź innego agenta na ten przypadek czeka
obok.

Widok **Wyniki → Testy agentów** datasetu pokazuje wszystkich mierzonych agentów na wspólnym wykresie i w tabeli runów. **Uruchom ewaluację** otwiera formularz na tym datasecie i pyta o agenta. Runy, w których wszystkie odpowiedzi zawiodły z tym samym błędem konfiguracji, pokazują **Nie udało się uruchomić** zamiast odsetka zaliczeń i są pomijane na wykresie jakości.

Karta **Runy ewaluacji** (Eval runs) na dashboardzie wymienia ostatnie runy
organizacji z ich agentem i werdyktem. Przypadki ewaluacji i ocenianie sędziego
nie wchodzą do żadnej innej liczby na dashboardzie. [Aktywność](console.md#activity)
wymienia je razem z innymi runami, z etykietą **Ewaluacja** albo
**Oceniający**, a jej filtr **Pochodzenie** zawęża listę do nich. Lista Aktywności pokazuje, o co zapytano każdy run - jego
pierwszą wiadomość użytkownika albo pytanie przypadku ewaluacji, a dla runa
sędziego to, co ocenił - żeby run dało się znowu znaleźć i zrobić z niego
przypadek. Przypadek ewaluacji otwiera tam swój run ewaluacji na tym przypadku,
a **Zobacz, co widział model** (See what the model saw) przypadku otwiera to, co
dostał jego model.

**Zobacz wszystko** na tej karcie otwiera **Runy ewaluacji** pod `/evals`: każdy
run ewaluacji, który możesz zobaczyć, ze wszystkich agentów, od najnowszego,
stronami. Gdy żadnego nie ma, strona mówi, czym jest ewaluacja i gdzie ją
uruchomić.

## Uruchamianie runa { #starting-a-run }

Uruchomienie to dwa wywołania, żeby nic nie zostało wydane, zanim ktoś zobaczy,
ile to będzie kosztować.

```text
POST /api/v1/agents/{agent_id}/eval-runs/estimate   the estimate, nothing written
POST /api/v1/agents/{agent_id}/eval-runs            the same body; starts the run
```

Body wskazuje dataset (`dataset_id`, `dataset_version`), kandydata
(`candidate: "version"` z opcjonalnym `version` albo `candidate: "draft"`),
`environment_id`, `model_profile_ids` do porównania oraz `paired_baseline`.
Szacunek to średni koszt runa agenta na każdym modelu, liczony z jego ostatnich
zakończonych runów, razy liczba przypadków, plus jedno wywołanie sędziego na
przypadek, gdy dataset wymaga oceniania modelem.

Szacunek uwzględnia ocenianie modelem zawsze, gdy wymaga go dataset, według modelu wybranego w Ocenianiu. Nie wyłącza go przełącznik organizacji.

Agent bez historii na danym modelu jest szacowany jako typowe żądania - każde
`EVAL_FALLBACK_INPUT_TOKENS` na wejściu i `EVAL_FALLBACK_OUTPUT_TOKENS` na
wyjściu - według ceny samego modelu, albo na `EVAL_FALLBACK_CASE_COST_USD` dla
modelu, którego ceny nic nie zna, a szacunek mówi, że to zgrubne zgadywanie
(`basis: "fallback"`). Odpowiedź to jedno żądanie albo
`1 + EVAL_FALLBACK_TOOL_ROUNDS`, gdy agent ma narzędzie: każde wywołanie
narzędzia dostaje odpowiedź w kolejnym żądaniu.

Sędzia bez historii jest wyceniany jako jedno żądanie, które czyta też ocenianą
odpowiedź, na modelu, który wskazuje jego opublikowany spec; szacunek ostrzega,
gdy to model, który jest testowany, a strona runa - gdy nim był. Koszt baseline'u wchodzi do sumy,
chyba że użyty zostanie niedawny pasujący baseline - wtedy jego pierwsze
odpowiedzi nic nie kosztują, a szacunek wskazuje run, z którego pochodzą.

### Budżet, który zostaje { #the-budget-it-leaves }

Ewaluacja korzysta z istniejących miesięcznych budżetów agenta i organizacji.
`total_usd` to pierwsze odpowiedzi i ich ocena, a `expected_usd` - ile run
najpewniej kosztuje: tyle, plus połowa `rerun_ceiling_usd` dla runa
porównywanego z baseline'em, bo taki run zwykle zadaje ponownie około połowy
przypadków, które może. Run stabilności zadaje ponownie każdy przypadek, a run
bez punktu odniesienia żadnego. Okno startu pokazuje `expected_usd`, a pod nim
najwyższy możliwy koszt, a strona runa - ile wydał wobec obu kwot.

Szacunek pokazuje kwoty pozostające w budżetach po pełnym przewidywanym wydatku
jako `agent_after_usd` i `org_after_usd`. Start zwraca `402`, gdy pierwszy przebieg
wraz z `rerun_ceiling_usd` przekracza którykolwiek budżet. Limit powtórek obejmuje
zmianę wyniku każdego przypadku, wszystkie próby potwierdzające, sędziego i
powtórzenia baseline'u, także użytego ponownie. Rzeczywisty koszt może się różnić.
Każde żądanie do modelu nadal podlega budżetom miesięcznym; wyczerpanie budżetu
kończy run jako `budget_exceeded`.

Start może odesłać `at_most_usd` z wyceny (pierwsze odpowiedzi, ocenę i wszystkie
powtórzenia) jako `quoted_usd`, a razem z nim `dataset_version` z wyceny. Start
odmawia wtedy kodem `409`, gdy run mógłby kosztować więcej niż ta kwota. Dialog
startu w konsoli i Architekt zawsze przekazują oba pola, a karta zatwierdzenia
Architekta pokazuje tę cenę. To porównanie szacunków, a nie twardy limit końcowego
rachunku dostawcy. Sprawdzenia aktualizacji skilla, szkice wiedzy i strażnicy
bramki promocji przyjmują `quoted_usd` tak samo, a `GET .../gate/estimate` wycenia
strażników, których uruchomiłby run bramki.

Run zachowuje tę cenę i zamraża koszt jednej odpowiedzi każdej strony, także
powtórek użytego ponownie baseline'u, oraz szacunek oceny. W sprawdzeniu wiedzy,
które przeszukuje szkic, cena odpowiedzi kandydata obejmuje jej część tych wyszukiwań. Pod blokadą organizacji
worker dodaje zapisany wydatek, rezerwacje trwających odpowiedzi i następną
odpowiedź z oceną. Trwająca odpowiedź rezerwuje cenę swojej strony albo swój
rzeczywisty zapisany koszt, jeśli jest większy, oraz ocenę.

Sędzia jest powiązany
z próbą przed pierwszym wywołaniem modelu. Jego zapisany koszt podnosi rezerwację
oceny ponad szacunek, gdy trzeba, i pozostaje kosztem runa również wtedy, gdy
ocenianie kończy się błędem przed zapisaniem oceny. Gdy retencja usunie zapis
kosztu sędziego, pozostała suma jest oznaczona jako częściowa.

Próby mogą działać
równolegle, dopóki suma rezerwacji mieści się w wycenie. Przed płatną oceną ta sama
blokada i rezerwacje obejmują razem rubrykę, referencję i kryteria sędziego w
przypadku. Powtórki potwierdzające muszą zmieścić się w całości. Zestaw używa tak
samo swojego progu, a etap sprawdzenia skilla kwoty pozostałej po poprzednim etapie.

Starsze runy z wyceną, ale bez zapisanych cen poszczególnych stron, kończą się
błędem przed dalszą płatną pracą i proszą o nową ewaluację ze świeżą wyceną. Zbiorczy
szacunek nie służy do wymyślania dokładnych cen stron. Starsze runy bez wyceny
zachowują wcześniejsze działanie.

Run zatrzymany na swojej wycenie kończy się jako `budget_exceeded`, zachowuje odpowiedzi i oceny,
a błąd i powiadomienie podają zaakceptowaną cenę. Już dopuszczone odpowiedzi i
oceny mogą kosztować więcej niż szacunek i zakończyć się ponad wyceną. Ograniczamy
rozpoczynanie prób, nie każde żądanie do dostawcy: jedna odpowiedź agenta może
zawierać kilka żądań do modelu lub narzędzi. Twardy limit pojedynczego żądania
do dostawcy nie jest częścią tej zmiany.

Szkic wiedzy w kolejce zachowuje uzgodnioną wycenę. Worker sprawdza ją ponownie
przed pobieraniem danych lub pracą modelu i odmawia przy cenie wyższej albo
nieznanej. Istniejący klienci i zadania bez wyceny zachowują wcześniejsze działanie.

Próg szacowanego wydatku zestawu także obejmuje powtórzenia i obie strony
porównania. Pierwszy szacunek publikacji uwzględnia istniejącą wersję jako
baseline następnej publikacji, nawet gdy jest tylko jedna wersja. Run zachowuje
ten próg jako swoją cenę i trzyma się go w trakcie działania, tak jak run z
wyceną. Każdy dodatni
wzrost kosztu zaliczonego przypadku lub opóźnienia od zera przekracza każdy
limit procentowy.

### Co jest odrzucane { #what-is-refused }

Run, który nikomu niczego by nie powiedział, jest odrzucany, zanim zostanie
oszacowany:

- wersja datasetu bez przypadków;
- ocenianie bez wymaganego mechanizmu, który może rozstrzygnąć choć jeden przypadek: dodaj regułę, oczekiwane narzędzie albo kryteria;
- agent, który nigdy nie został opublikowany, a poproszono o wersję - uruchom
  zamiast tego jego wersję roboczą;
- baseline dla pierwszej wersji, przed którą nic nie ma.

Wersja, w której tylko część przypadków nie ma czym ich ocenić, nadal się
uruchamia, a estymata najpierw je liczy (`ungraded_cases`): okno startu, check
sugestii i okno suity mówią „1 przypadek nie ma czym go ocenić. Wynik będzie nierozstrzygnięty.”

Nieznane środowisko zwraca 404. Równoległe tworzenie lub zmiana nazwy suity na zajętą zwraca 409 zamiast błędu serwera. Dataset, który możesz odczytać, lecz nie edytować lub uruchomić, zwraca 403 z nazwą brakującego uprawnienia; niedostępny dataset nadal zwraca 404 bez szczegółów uprawnień. Nieprawidłowy test wersji roboczej wyjaśnia, że nie można jej ocenić, i zachowuje szczegóły problematycznych pól.

### Sprawdzanie sugestii { #checking-suggestions }

**Uczy się wyłącznie na przypadkach treningowych.** Oprócz ocenionych rozmów asystent czyta błędne odpowiedzi treningowe, potwierdzone regresje, uzasadnienia sędziego i notatki przeglądu z dostępnych [datasetów](datasets.md). Dostaje skuteczność treningu według tagów i kryteriów sędziego oraz liczby napraw i regresji. Pytania kontrolne, odpowiedzi i oceny nigdy nie trafiają do jego promptu. Runy sędziego i samego asystenta nadal są pomijane.

Każdy przypadek ma stałe przypisanie do treningu albo kontroli, zachowane między wersjami datasetu. Ustawienia datasetu wybierają udział kontroli tylko dla przyszłych przypadków (domyślnie 50%); wszystkie własne pytania testowe skilla są kontrolne, a ich udziału nie można obniżyć. Sprawdzenia sugestii mierzą wyłącznie przypadki kontrolne; sesja poprawy dzieli pytania od nowa dla każdej próby, w proporcji, jaką dataset miał przy starcie sesji, i mierzy każdą próbę na jej własnej części kontrolnej. Oba wymagają co najmniej pięciu kontrolnych pytań z możliwością oceny.

Kopie pytań treningowych lub materiału źródłowego są wykluczane według znormalizowanej treści i identyfikatora runu, także po ręcznym wpisaniu lub wygenerowaniu. Poniżej minimum sesja zatrzymuje się z `no_data` albo odrzuca krok, który testowałby za mało pytań, i podaje liczbę brakujących pytań. Widok runu oznacza obie części i wykluczone kopie. Zwykłe suity i bramki promocji nadal liczą wszystkie przypadki.

Sesja poprawy przypina wersję datasetu, udział kontroli i identyfikatory rozmów źródłowych. Kolejna próba uczy się na wynikach treningowych własnego podziału, więc pytanie odłożone przez jedną próbę może pomóc napisać następną; nowe rozmowy, przypadki ani zmieniony udział kontroli nie zmieniają tego, co sesja mierzy. Próby mierzone na różnych pytaniach porównuje się po tym, co każda zmieniła względem własnej wersji wyjściowej, a nie po odsetku zaliczeń.

Kolejna próba uczy się na odpowiedziach, których udzielił sam agent - jego szkicu, z wersji wyjściowej ostatniego testu - a nigdy na wersji zaproponowanej przez wcześniejszą próbę, której szkic nie zawiera. Z każdej wcześniejszej próby czyta werdykt i tylko liczbę pytań odłożonych, które naprawiła i zepsuła, nigdy to, co próba zmieniła: każda próba odkłada własne pytania, losowane od nowa, więc wcześniejsza zmiana mogła powstać z pytań, na których mierzy się ta próba.

Kryteria, które przesunęła wcześniejsza próba, liczą się tylko na pytaniach treningowych tej próby; gdy jej test nie ocenił żadnego z nich, helper dostaje tę informację zamiast zer. Czytanych jest najwyżej sześć ostatnich zmierzonych prób.

Decyzja człowieka i **Wycofaj decyzję** unieważniają zależne porównania runów i przeliczają zapisane wyniki suit w tej samej transakcji. Run, suita, bramka środowiska i dialog promocji pokazują poprawiony werdykt oraz osobę, która go przejrzała. Audyt zapisuje poprzednie i nowe statusy oraz liczby; zmiana werdyktu suity wysyła nowe powiadomienie. Nazwy osób są odczytywane z aktualnego członkostwa organizacji, bez kopiowania do zachowanych wyników.

Wynik pozytywny uzyskany przez przegląd pozwala na ręczną promocję. Nigdy sam nie promuje ani nie przesuwa środowiska śledzącego publikacje, także podczas okresowego uzgadniania. Wiersz środowiska pokazuje rzeczywisty błędny albo poprawiony wynik bramki i link do sprawdzenia. Wcześniejszy wynik na innych pytaniach, ocenianiu, progach lub wobec innej obsługiwanej wersji pozostaje widoczny jako **Nieaktualny**, z linkiem do runu, zamiast **Niesprawdzony**.

## Jako co działa każdy przypadek { #what-each-case-runs-as }

Każdy przypadek to zwykły run agenta z powierzchnią `eval`. Jest sprawdzany
względem budżetów przed każdym żądaniem do modelu, a jego koszt jest
zapisywany. Nie wchodzi do liczb użycia na dashboardzie, które liczą tylko
produkcję i podają obok koszt ruchu ewaluacji (`cost.eval_usd`), a historia
runów go pomija, gdy się o to poprosi (`?exclude_surface=eval`). Odczyt
pojedynczego runa wskazuje run ewaluacji i przypadek, na który odpowiadał
(`eval_case`), czytającemu, który może widzieć dataset. Działa jako osoba, która
uruchomiła ewaluację, z jej obecną rolą, i nie czyta ani nie zapisuje jej osobistej pamięci.

Ta rola jest odczytywana ponownie przed każdym przypadkiem. Gdy osoba, która
uruchomiła ewaluację, opuściła organizację, straciła dostęp do agenta albo
datasetu albo jej klucz został unieważniony, run kończy się błędem, zanim
odpowie na kolejny przypadek.

Agent z [kontrolą ukończenia](reference/capabilities.md#completion-check) jest
sprawdzany także w swoich ewaluacjach, więc run przypadku ma te same rundy przeglądu i
może być zapisany jako częściowy.

Każdy przypadek działa **w izolacji**, jak opisują
[Środowiska](environments.md#in-an-eval): narzędzie z testowym połączeniem w
środowisku runa działa na nim, odczyt własnych danych tego wdrożenia działa na
zwykłym połączeniu, a wszystko, co zapisuje albo czyta spoza wdrożenia, nie jest
wykonywane - wywołanie i jego argumenty są zachowywane jako zamierzone
wywołanie, które ocenianie trajektorii nadal ocenia.

Dotyczy to także sieci. **Ewaluacja agenta, który pobiera strony, przeszukuje
sieć albo deleguje do agenta innego systemu, nie robi niczego z tego na żywo**:
model dowiaduje się, że narzędzie nie jest dostępne w runie w izolacji, i
odpowiada bez niego. Przypadek, na który odpowiada się z nagrania, opisany
niżej, nadal dostaje to, co pobrał oryginalny run. Sędziego to nie dotyczy:
czyta tylko bazy wiedzy, pliki kontekstowe i skille, które przekazuje mu
platforma, a wszystkie one zostają w środku.

Każda izolowana próba korzysta z tymczasowego workspace przypisanego do własnego
runu, nawet gdy agent zwykle współdzieli pliki według rozmowy, użytkownika lub
agenta. Nie wymaga rozmowy i nie używa ich trwałych plików. Workspace jest
zwalniany po zakończeniu runu.

Na przypadek wzięty z konwersacji można odpowiadać **z nagrania** runa, z
którego pochodzi (`from_recordings`): wywołanie zgodne z nagraniem dostaje
nagrany wynik, a niezgodne jest wstrzymywane i oznaczane jako rozbieżne.
Przypadek bez użytecznego nagrania działa w izolacji bez niego. Skrypt agenta w
trybie kodu działa ponownie, a każde jego wywołanie dostaje odpowiedź z nagrania;
przypadek wymienia te wywołania pod skryptem.

### Wersja robocza nigdy nie liczy się jako wersja { #a-draft-is-never-counted-as-a-version }

Wersja robocza przechodzi tą samą ścieżką, z dwiema różnicami. Najpierw jest
sprawdzana względem własnego dostępu osoby uruchamiającej - wszystkiego, co
sprawdziłaby publikacja - bo wersja robocza nigdy nie była walidowana przy
zapisie. A jej runy nie są przypisywane do żadnej wersji: nie pojawiają się w
użyciu wersji, a liczby wersji nigdy nie obejmują odpowiedzi, których udzieliła
wersja robocza.

Wersja robocza jest kopiowana przy starcie runa, więc każdy przypadek odpowiada na tę
samą treść, nawet jeśli ktoś dalej edytuje.

## Działanie i anulowanie { #running-and-cancelling }

Run wykonuje się w tle, jako osobne zadanie workera, więc przetrwa restart API.
Przypadki działają po kilka naraz: najwyżej `EVAL_RUN_CONCURRENCY` na run i
najwyżej `EVAL_ORG_CONCURRENCY` we wszystkich runach ewaluacji organizacji, więc
dataset z 500 przypadkami nie zajmie wszystkich żądań, na które provider
pozwala organizacji.

Anulowanie (`POST /api/v1/eval-runs/{id}/cancel`, przez osobę, która run
uruchomiła, albo każdego, kto może edytować agenta) zatrzymuje to, co się nie
zaczęło: przypadki, które już działają, kończą się i są zachowywane, a żaden
inny się nie zaczyna. Anulowanie zadania runu w **Administracja** (Admin) → **System** → **Zadania w tle** (Background jobs),
zanim przejął je worker, anuluje run tak samo, w ciągu kilku sekund.

Run, którego worker nie może dokończyć - bo na przykład w trakcie stracił bazę -
od razu kończy się jako `failed`, tak jak run agenta: jego działające przypadki
kończą się błędem, pozostałe są pomijane, a strona runu mówi, że zatrzymał się
na błędzie i trzeba go uruchomić ponownie. Run nie jest wznawiany. Tak samo od
razu kończy się jako `failed` run, którego zadaniu skończył się czas albo którego
worker został zamknięty w trakcie.

Worker może też umrzeć bez słowa. Worker działającego runu co
`EVAL_HEARTBEAT_SECONDS` daje znać, że żyje; run, którego worker milczy i którego
przypadki nie ruszyły się przez `EVAL_ABANDONED_AFTER_MINUTES`, kończy się błędem
w sweepie, który worker uruchamia co minutę i który zwalnia też jego miejsca.
Worker, któremu heartbeaty padają tak długo - na maszynie zbyt obciążonej, by
sięgnąć bazy - kończy się tak samo, choć jeszcze pracuje, i run trzeba uruchomić
ponownie.

Run w kolejce nie ma jeszcze workera, który dawałby znać, że żyje. Może czekać na
wolnego workera albo za wstrzymanym rodzajem zadań tak długo, jak jego zadanie
jest w kolejce; sweep kończy go błędem dopiero, gdy nie zostało żadne zadanie,
które by go uruchomiło. Przypadek, który martwy worker zostawił jako działający
w runie już zakończonym, kończy się błędem po tym samym
`EVAL_ABANDONED_AFTER_MINUTES`. Działający przypadek liczy się do
`EVAL_ORG_CONCURRENCY`, dopóki się nie skończy, także po anulowaniu jego runu.

Dopóki run czeka w kolejce albo działa, nie da się usunąć środowiska, które
wskazuje, ani profilu modelu, na którym działa któraś z jego stron: pozostałe
przypadki odpowiadałyby na połączeniach produkcji albo na innym modelu niż
przypadki przed nimi.

## Wyniki { #results }

Wynik pokazuje najpierw rezultat i odpowiedzi do sprawdzenia. Porównanie podaje liczbę poprawnych odpowiedzi przed i po. Otwórz pytanie, aby przeczytać odpowiedź i ocenę. **Jak przeprowadzono test** zawiera wyniki rodzin kryteriów, koszt i szczegóły wykonania; ich otwarcie nie ukrywa odpowiedzi. Filtr wyniku i wybrane pytanie pozostają w URL-u.

Każda próba zachowuje odpowiedź, wykonane wywołania - każde oznaczone jako
wykonane, zablokowane, odtworzone albo rozbieżne - werdykt i uzasadnienie
każdego oceniającego, swój koszt, tokeny i latencję. Odpowiedź i wywołania są
kopiowane do wyniku, bo run przypadku nie ma konwersacji, w której trzymałby
transkrypt.

Każde ramię runa jest podsumowane na dwóch osiach i per tag:

| Oś | Mierzy |
|---|---|
| Jakość | Odsetek zaliczonych wśród rozstrzygniętych przypadków, każdy według tego, jak wypadła większość jego prób; obok odsetek pierwszych odpowiedzi; ile zostało nierozstrzygniętych i dlaczego; **Spełnione kryteria** (`partial_credit`), średni udział kryteriów przypadku spełnionych przez jego pierwszą odpowiedź - sześć z siedmiu liczy się jako 6/7, gdy odsetek zaliczonych liczy przypadek jako niezaliczony - wraz z `criteria_passed` i `criteria_graded` |
| Efektywność | Koszt na zaliczony przypadek, tokeny na przypadek i latencję w p50 i p95 |

Każda próba kończy się na jeden z czterech sposobów (`state` w próbie):

- **zaliczona** albo **niezaliczona** według oceny;
- również **niezaliczona**, gdy run agenta się nie powiódł - narzędzie rzuciło
  wyjątek, przekroczył limit kroków, zapętlił się, zatrzymał go guardrail,
  provider odrzucił żądanie - co od razu oblewa suitę, nawet gdy ponowne próby
  tego przypadku przejdą;
- **niekompletna**, gdy provider zawiódł mimo ponowień (błąd 5xx, 408 albo 429,
  albo brak odpowiedzi), oceniający rzucił wyjątek, run anulowano, skończył się
  budżet albo run doszedł do ceny, z którą go uruchomiono, albo próby wyszły na
  remis;
- ocenianie bez wymaganego mechanizmu, który może rozstrzygnąć choć jeden przypadek: dodaj regułę, oczekiwane narzędzie albo kryteria;

Żaden z dwóch ostatnich stanów nie jest zaliczeniem; podsumowanie liczy je
osobno (`incomplete`, `ungraded`).

Nagłówek runu mówi „Odsetek zaliczeń 67% · 1 z 3 przypadków nierozstrzygnięty” i nazywa wynik
nierozstrzygniętym, dopóki każdy przypadek nie ma werdyktu. Provider, który
odrzuca dane uwierzytelniające, jest nazwany wprost, a strona, której każda
odpowiedź skończyła się tym samym błędem, mówi to zamiast werdyktu. Przypadek,
na którym agent się wysypał, a baseline przeszedł, jest regresją jak każda inna,
pokazaną z jej błędem.

Odpowiedź, której sędzia nie zdołał ocenić albo którą pominął, jest **nieoceniona**: run wymienia te oceny jako
`ungraded_score_ids`, a ponowne ocenienie
(`POST /api/v1/datasets/{id}/scores/rescore`) czyta odpowiedź zachowaną w
próbie, zamiast pytać agenta. Werdykt osoby w
[kolejce przeglądu](datasets.md#review) zastępuje wynik oceniających dla tego
przypadku, a liczby runa idą za nim, tak jak za nową oceną.

Sędzia, który przeszukuje - [Knowledge search](concepts.md#system-agent-spec)
na jego zakładce Narzędzia - sprawdza fakty w odpowiedzi względem baz wiedzy agenta, który
jej udzielił, a każda jego ocena wymienia pod uzasadnieniem, co tam znalazł:
dokument i początek fragmentu. Dopóki jego runy nie dadzą historii, wycena liczy
każde ocenianie jako tyle żądań, ile kroków ma sędzia. Sędzia startuje z
temperaturą 0, więc ta sama odpowiedź jest oceniana tak samo dwa razy, a jego
strona ostrzega, gdy ktoś ją podniesie.

Znaleziony fragment widzi tylko czytający, który może zobaczyć odpowiedź i
czytać bazę wiedzy, z której pochodzi, a dane uwierzytelniające są w nim
redagowane, zanim zostanie zapisany. Fragmentu, który nie wskazuje swojej bazy
wiedzy, nie widzi nikt, bo mógł pochodzić z czyjejś osobistej bazy wiedzy.

Zakończony run zachowuje werdykt, liczniki i odsetki zaliczeń swojego
pierwszego kandydata jako `outcome`, więc lista odczytuje je bez ponownego
porównywania każdego runa. Jest porównywany ponownie, gdy od tego czasu osoba
rozstrzygnęła którąś z ocen, na których się opiera, albo którąś oceniono
ponownie.

```text
GET /api/v1/agents/{agent_id}/eval-runs      an agent's runs, newest first; ?draft=current
GET /api/v1/datasets/{dataset_id}/eval-runs  a dataset's runs over the agents the reader may see
GET /api/v1/eval-runs/{id}                   one run, with each arm's summary and its outcome
GET /api/v1/eval-runs/{id}/cases             cases, what each expects, and every attempt;
                                             ?outcome=, ?tag=, ?arm_id=, ?case_id=
GET /api/v1/eval-runs/{id}/comparison        a candidate arm against its baseline
GET /api/v1/eval-runs/{id}/arms/{arm}/spec   the spec one side ran; needs agents:edit
```

`?draft=current` zostawia runy, które testowały wersję roboczą w obecnym stanie -
ten sam spec, niezależnie od kolejności, w jakiej zapisano jego klucze, a wśród
nich sprawdzenie sugestii, które potem przyjęto - i to właśnie czyta dialog
publikacji. `?draft=earlier` zostawia runy, które testowały inną wersję roboczą
od opublikowania najnowszej wersji - sprawdzenie dopiero wtedy, gdy przyjęto
którąś z jego sugestii: test, od którego wersja robocza już odeszła. Sprawdzenie
mierzone względem samej wersji roboczej nie liczy się w żadnym z nich.

Kryterium sędziego może dotyczyć wszystkich przypadków albo tylko przypadków z dowolnym wybranym tagiem. W **Ocenianie** (Grading) wybierz tagi i sprawdź liczbę objętych przypadków; przypadek z kilkoma pasującymi tagami liczy się raz. Niepasujące kryteria są całkowicie pomijane, więc nie mogą oblać przypadku ani pozostawić go nierozstrzygniętym. Notatka przeglądu może stać się kryterium dla wybranego tagu przypadku. Zmiana zakresu zmienia odcisk oceniania; strażnicy przyjmują ją dopiero po uprawnionym przesunięciu przypięcia.

## Porównanie z baseline'em { #comparing-with-a-baseline }

`criterion_change` to liczba potwierdzonych napraw kryteriów pomniejszona o potwierdzone pogorszenia, podzielona przez liczbę wszystkich ocen kryteriów porównanych parami. Jest obliczana przed ograniczeniem szczegółów odpowiedzi. Gdy całe pytania nie zmieniają wyniku, a kilka prób poprawia same kryteria, Improve wybiera większą znormalizowaną poprawę kryteriów; dokładny remis pozostawia wcześniejszą próbę. Nieporównywalne testy nie powodują agregacji ani zwracania zmian kryteriów. Nieporównywalny wynik bazowy nie uruchamia płatnych powtórzeń potwierdzających.

Nazwy kryteriów, oceny poszczególnych kryteriów i przypisania do skilli wymagają `runs:view`, dostępu do datasetu przypisanego do sesji i do każdego wskazanego skilla. Szczegóły sprawdzania skilla wymagają dostępu do wszystkich użytych datasetów. Ukryte lub usunięte źródła powodują ukrycie tych szczegółów bez zmiany zapisanych wyników. Powiadomienia o wynikach sprawdzają aktualny dostęp odbiorcy przed dołączeniem szczegółów kryteriów. Zapisane powiadomienia zawierające kryteria ponownie sprawdzają te źródła przy odczycie skrzynki i przed opóźnioną wysyłką; brak informacji o źródłach lub cofnięty dostęp ukrywa powiadomienie.

Zapisane źródła skilli używają stałych ID: zmiana nazwy zachowuje tożsamość skilla, a jego usunięcie i ponowne użycie nazwy nie przywraca dostępu do dawnych dowodów. Szczegóły kryteriów sesji wskazujące skill bez jego pierwotnego ID również pozostają ukryte. Opcjonalna nazwa wyświetlana skilla nie nadaje dostępu: pierwotne ID jest sprawdzane również bez etykiety.

Interaktywne odczyty porównań dopuszczają do 30 żądań na osobę i 60 na organizację na minutę, z jednym wykonywanym porównaniem na organizację jednocześnie. Konsola i API współdzielą te limity. Nadmiarowe lub równoległe żądania zwracają HTTP 429 z `Retry-After`; klient powinien odczekać przed ponowieniem. Wspólny Redis koordynuje workery, a podczas awarii każdy worker zachowuje lokalny limit. Ręczne zmiany oceny odpowiedzi pochodzących z ewaluacji korzystają z tego samego budżetu i blokady, po sprawdzeniu dostępu do datasetu, a przed zmianą oceny lub zapisanych wyników.

Odczyt runu porównuje go ponownie tylko wtedy, gdy ktoś zdecydował o jednej z jego ocen po zapisaniu werdyktu, i to porównanie korzysta z tej samej blokady i budżetu. Gdy blokada jest zajęta, lista runów oraz informacja w Builderze, czy zmianę modelu można zaakceptować, pokazują werdykt każdego runu w zapisanej postaci, a odczyt pojedynczego runu zwraca 429. Sama akceptacja zmiany nadal porównuje. Sprawdzenie na suicie ewaluacji przechowuje werdykt suity razem z werdyktem runu, więc kolejny odczyt niczego nie porównuje.

Odczyt wymaga `runs:view` przed zajęciem blokady współbieżności lub zużyciem limitu. Aktywne porównania odnawiają blokady; wygaśnięcie po 120 sekundach zwalnia blokady procesów, które przestały działać. Błąd odnowienia w Redisie jest logowany i pozostawia lokalną blokadę workera.

Odmowy z powodu zajętego porównania nie zużywają minutowych limitów odczytów. Konsola wstrzymuje polling do upływu `Retry-After`.

Porównanie dopasowuje obie strony przypadek po przypadku według stałego id
przypadku i podaje każdy jako **regresję** (był zaliczony, teraz nie jest),
**naprawiony** (nie był, teraz jest), bez zmian albo niepełny. Przypadki, na
które odpowiedziała tylko jedna strona, liczą się jako nieporównane. Tak samo
przypadek, którego wejście, historia, odpowiedź wzorcowa, kontrprzykład,
oczekiwane wywołania albo checki zmieniły się między stronami (`changed`):
zaostrzenie checku to zmiana przypadku, nie agenta, a strona runa podaje, ile
przypadków zmieniło się od baseline'u. Zmiana tagów albo notatki się nie liczy.

Baseline jest wybierany **przy starcie runa**, zapisywany w runie jako osobna
strona i nigdy nie jest wybierany ponownie: run otwarty po następnej publikacji
pokazuje to samo porównanie.

**Domyślny baseline jest tani**: ostatni zakończony run tego samego datasetu na
wersji przed kandydatem - dla wersji roboczej na opublikowanej wersji. Liczy się tylko
run tej wersji w opublikowanej postaci: na jej własnym modelu, bez proponowanej
treści skilla ani kontekstu, z odpowiedzią na każdy przypadek, oceniony tym
samym ocenianiem i uruchomiony w tym samym środowisku z tymi samymi
`from_recordings` i `live_reads`. Gdy takiego nie ma, run nie ma baseline'u;
oszacowanie to mówi (`missing_baseline_version`), a dialog startu proponuje
zamiast tego uruchomić tę wersję obok. Obie strony są opisane datą, modelem i
wersją datasetu, bo mogą się różnić w każdej z dwóch ostatnich.

Run może zamiast tego wskazać jako baseline **wcześniejszy run** tego samego
agenta na tym samym datasecie (`baseline_run_id`), taki, który się zakończył -
tak [suita ewaluacji](#suites) sprawdzająca codziennie tę samą wersję widzi dryf.

### Baseline w tym samym runie { #a-baseline-in-the-same-run }

Gdy od wyniku zależy decyzja - bramka promocji, proponowana zmiana sprawdzana
ewaluacją, porównanie modeli - baseline działa **w tym samym runie**
(`paired_baseline`, a zawsze dla `purpose: "gate"`). Providerzy zmieniają się
z dnia na dzień, a regresja zmierzona względem odpowiedzi z zeszłego tygodnia
może być winą providera, nie agenta.

Zakończone ramię baseline'u zastępuje uruchomienie nowego tylko wtedy, gdy
zgadzają się jego wersja, wersja datasetu, model, ocenianie i sędzia, działało
w tym samym środowisku z tymi samymi `from_recordings` i `live_reads`, a
skończyło się w ciągu `EVAL_BASELINE_CACHE_HOURS`. Żaden plik kontekstowy, który
agent wiąże, nie mógł się od tamtego runu zmienić: plik kontekstowy jest czytany
na żywo przy każdej odpowiedzi. Run mówi, który run
wykorzystał. Wykorzystywane są tylko jego pierwsze odpowiedzi: przypadek, który
się odwraca, jest mu w tym runie zadawany ponownie.

Baseline będący wersją roboczą agenta - tym, z czym sesja Improve porównuje
każdą próbę - jest dopasowywany po dokładnym odcisku wersji roboczej i tylko
wtedy, gdy wcześniejszy run pominął dokładnie te same przypadki. Tym runem może
być poprzednie sprawdzenie sesji albo run opublikowanej wersji, której spec
wersja robocza wciąż jest, więc sesja rozpoczęta od nieedytowanej wersji roboczej
wykorzystuje własną ewaluację tej wersji.

Sesja w każdym sprawdzeniu pomija własne dowody, więc dopóki wersja robocza się
nie zmienia, baseline odpowiada najwyżej raz na sesję. Run, który zadał więcej
przypadków, nigdy nie jest przycinany, bo odpowiedzi ponownie użytego ramienia
są czytane w całości. Ponownie użyty baseline nic nie kosztuje w szacunku.
Opublikowany baseline z pominiętymi przypadkami nigdy nie jest wykorzystywany
ponownie.

### Odwrócenie jest potwierdzane, zanim się liczy { #a-flip-is-confirmed-before-it-counts }

Przypadek, który się odwrócił, jest powtarzany `EVAL_RERUNS` razy (domyślnie
2), gdy są już pierwsze odpowiedzi. Regresja jest **potwierdzona**, gdy każda
powtórka kandydata znowu nie przechodzi, a przy baseline'ie w tym samym runie
każda powtórka baseline'u znowu przechodzi; w przeciwnym razie jest podawana
jako **niepotwierdzona**. Naprawa jest potwierdzana tak samo.

Każdy baseline jest powtarzany obok kandydata - taki, który odpowiadał tutaj,
albo taki, którego pierwsze odpowiedzi pochodzą z wcześniejszego runa - więc obie
strony potwierdzają odwrócenie tego samego dnia, a jedna szczęśliwa odpowiedź
baseline'u niczego nie potwierdza. Jedynym wyjątkiem jest baseline, który jest
samym kandydatem we wcześniejszym czasie - ten sam spec na tym samym modelu,
uruchomiony tak samo, jak ten, z którym porównuje się suita sprawdzająca
codziennie jedną wersję: jego powtórki byłyby znowu tylko powtórkami kandydata,
więc nie jest powtarzany, a dryf potwierdzają same powtórki kandydata.

Przypadek przechodzi dopiero wtedy, gdy spełnia każde kryterium, według którego
jest oceniany - każdy check, kryterium sędziego, oczekiwane wywołanie narzędzia i
ocenę względem odpowiedzi wzorcowej - więc zmiana, która naprawia jedno z kilku
niespełnionych kryteriów przypadku, nie odwraca żadnego przypadku. `criteria`
porównania podaje dla każdego kryterium, na ilu przypadkach obie strony je
oceniły, ile z nich każda strona spełniła w pierwszej odpowiedzi oraz naprawy i
zepsucia, które powtórzyła każda powtórka po obu stronach. Podaje najwyżej 200
kryteriów: powyżej tej liczby najpierw każde kryterium, które się zmieniło,
potem te, które najczęściej nie są spełnione.

Kryteria są też liczone według **rodziny**: checków i kryteriów sędziego, które
sprawdzają jedną rzecz w całym datasecie, nazwanej przez
[`family`](datasets.md#checks) checka. Kryterium, którego check nie nazywa
żadnej, jest osobną rodziną. Rodzina przechodzi w przypadku, gdy spełnione jest
tam każde jej kryterium, a `families` porównania podaje dla każdej rodziny
przypadki, które oceniły obie strony, ile z nich każda strona spełniła, i
przypadki, na których się odwróciła. Podaje najwyżej 200 rodzin: powyżej tej
liczby najpierw każdą gorszą lub lepszą, potem każdą inną, która się ruszyła,
a potem te, które najczęściej nie przechodzą.

Rodzina jest **rozstrzygnięta**, gdy jej
własne odwrócone przypadki wystarczą, by dokładny test McNemara wskazał, w którą
stronę się przesunęła; wtedy liczy się każde odwrócenie. W rodzinie, która
przesunęła się na dwóch przypadkach lub więcej, nie będąc rozstrzygniętą, te
przypadki są powtarzane i liczą się tylko odwrócenia, które powtórzyła każda
powtórka. Rodzina, która przesunęła się na jednym przypadku, niczego nie
rozstrzyga i nie wysyła niczego do ponownego zadania. Poza przypadkami, których
wynik się odwrócił, tylko te przypadki są powtarzane.

Run, który odkłada pytania dla sesji Improve, jest oceniany tylko na nich, więc
powtarzane są tylko jego odłożone przypadki, a rodziny rozstrzygają się na nich.
Jego przypadki treningowe nigdy nie są zadawane ponownie: następna próba czyta
ich pierwsze odpowiedzi, a powtórek nic nie czyta. Jego limit powtórek liczy
tylko odłożone przypadki.

Werdykt poniżej dotyczy nadal całych
przypadków; [sesja Improve](authoring.md#the-improve-wizard) i
[sprawdzenie skilla](skills.md#the-rule) czytają rodziny, gdy żaden przypadek się
nie odwrócił.

Run porównywany z baseline'em potrzebuje co najmniej jednej powtórki; run bez
baseline'u może je pominąć. Run porównany z wcześniejszym runem, któremu nigdy
nie zadał pytań ponownie - zapisany, zanim baseline'y były przechowywane w
runach, albo porównany ręcznie z innym runem - mówi o tym, i żadne z jego
odwróceń nie jest potwierdzone.

Powtórki podnoszą poprzeczkę, a nie ją obniżają: odwrócenie jest potwierdzone
tylko wtedy, gdy utrzyma się przy każdej powtórce, więc więcej powtórek
potwierdza mniej odwróceń. Mały lub tani model, który na ten sam przypadek
odpowiada inaczej przy kolejnych próbach, zostawia swoje odwrócenia
niepotwierdzone, a werdykt brzmi `no_difference`, nawet gdy odsetek zaliczeń się
zmienił - to znaczy, że model jest niestabilny na tych przypadkach, a nie że nic
się nie zmieniło. Pomaga więcej przypadków w datasecie, stabilniejszy model albo
niższa `temperature` w jego [ustawieniach modelu](models.md#model-settings) oraz
przejrzenie niepotwierdzonych przypadków w tabeli.

Strona runu mówi to wprost, gdy nic się nie utrzymało, a co najmniej trzy
przypadki zmieniły się raz albo odsetki zaliczeń dzieli 20 punktów lub więcej.

Ocena może się poruszać tak samo jak model. Sędzia, którego kryterium leży na
progu - skala od 1 do 5 zaliczana od 4, na przykład - ocenia prawie tę samą
odpowiedź na oba sposoby, więc ta sama wersja dostaje różne wyniki na tych samych
przypadkach. [Sesja Popraw](authoring.md#the-improve-wizard) odczytuje to z
własnych sprawdzeń, bez nowego wywołania modelu, a jej Wynik mówi o tym, gdy
odpowiedzi dostały obie oceny przy ponownym zadaniu w obrębie próby albo
dzisiejsza wersja przesunęła się między próbami na wspólnych dla nich odłożonych
pytaniach - mniej niż pięć wspólnych to za mało, by to ocenić.

Używaj jasnych kryteriów tak/nie, reguł formatu i długości oraz reprezentatywnego zestawu przypadków. Odpowiedni niezależny model oceniający wybierz jawnie w zakładce **Ocenianie** datasetu; cena modelu nie świadczy o jakości ocen.

### Jak stabilne są odpowiedzi { #how-steady-the-answers-are }

**Run stabilności** mierzy szum, zanim cokolwiek zostanie porównane. Zadaje
każdy przypadek datasetu, a potem każdy jeszcze raz - `reruns` razy, domyślnie
raz - i niczego nie porównuje. Run liczy przypadki ocenione raz jako zaliczone,
a raz jako niezaliczone: już dwa takie albo jedna piąta zadanych przypadków
znaczą, że porównanie na tym datasecie najpewniej nic nie pokaże, bo odpowiedzi
albo ich ocena zmieniają się same. Liczy się tylko przypadek z ocenioną pierwszą
odpowiedzią i ocenionym ponownym zadaniem.

Zanim zacznie się [sesja Popraw](authoring.md#the-improve-wizard), test tego, jak
agent odpowiada dziś, jest runem stabilności wersji roboczej, który zadaje każde
pytanie dwa razy: domyślnie dla datasetu z mniej niż 40 pytaniami, a na życzenie
dla większego, bo podwaja koszt. Gdy uzna odpowiedzi za niestabilne, ekran
startowy mówi, że sesja najpewniej nic nie pokaże, z linkiem do kryteriów oceny
i do ustawienia Model oceniający. Ostatni taki run wersji roboczej jest
pokazywany ponownie po przeładowaniu strony.

W API jest to `stability: true` na runie wersji roboczej albo wersji, bez
`paired_baseline` ani `baseline_run_id`; jego odczyt ma `purpose` `stability`
oraz `stability` z `asked`, `unstable` i `noisy`.

### Co mówi werdykt { #what-the-verdict-says }

Werdykt opiera się tylko na potwierdzonych odwróceniach. Jedna potwierdzona
regresja sprawia, że kandydat jest `worse` - przypadek, który psuje za każdym
razem, to wystarczający powód, żeby nie publikować - same potwierdzone naprawy
dają `better`, jedne i drugie dają `mixed`, a brak jakiegokolwiek
potwierdzonego odwrócenia to `no_difference`. Każde odwrócenie podaje pytanie
przypadku.

Osobno dokładny test McNemara na potwierdzonych odwróceniach daje `overall`:
`worse` albo `better`, gdy odróżnia obie strony na poziomie
`EVAL_SIGNIFICANCE`, i null, gdy odwróceń jest za mało, jak w większości
małych datasetów.

Odsetek zaliczeń liczy każdy przypadek według większości jego rozstrzygniętych
prób - samej pierwszej odpowiedzi, gdy nie był powtarzany, a werdykt osoby o
tej odpowiedzi przeważa nad jednym i drugim - więc zgadza się z potwierdzonymi
odwróceniami. Własny odsetek pierwszych odpowiedzi jest zachowywany obok jako
`first_pass_rate`.

### Inny sędzia unieważnia porównanie { #a-different-judge-invalidates-the-comparison }

Każda ocena zapisuje [sędziego, który ją wystawił](datasets.md#judge): jego
model, jego wersję, odcisk rubryki i wersję własnego promptu sędziego. Gdy obie
strony były oceniane innymi ustawieniami oceniania albo przez innego sędziego,
model, rubrykę lub prompt, porównanie jest `invalid` i nie daje werdyktu -
odwrócenie mówi wtedy coś o ocenianiu, nie o agencie. Baseline oceniony
wcześniejszym promptem sędziego mówi o tym i nie jest ponownie wykorzystywany
jako baseline z pamięci podręcznej.

Run, którego sędzia zmienił się w trakcie oceniania przypadków, też jest
`invalid`: przypadek, którego próby mają oceny dwóch sędziów, rozstrzyga się
według tego, który ocenił ich więcej.

### Dwie osie, najpierw jakość { #two-axes-quality-first }

Werdykt dotyczy jakości. Efektywność jest podawana obok niego i nigdy do niego
nie wchodzi: koszt na zaliczony przypadek, tokeny i latencja są każde `better`,
`worse` albo `unchanged`, gdzie zmiana w granicach
`EVAL_EFFICIENCY_TOLERANCE` to brak zmiany.

## Porównanie modeli { #comparing-models }

Podanie kilku `model_profile_ids` uruchamia kandydata raz na każdym modelu w
tym samym runie, każdy jako osobne ramię. Każde ramię podaje swój odsetek
zaliczeń, koszt i latencję obok pozostałych. Z baseline'em w tym samym runie
baseline działa na pierwszym podanym modelu, a każde ramię jest z nim
porównywane.

## Suity { #suites }

**Suita** to run ewaluacji, o którego uruchomieniu nikt nie musi pamiętać. Wskazuje
agenta, dataset, środowisko, którego wersję sprawdza, i próg, który musi spełnić
każdy wynik, a potem działa sama. Karta **Suity** stoi pod runami na zakładce
**Ewaluacje** agenta: dataset każdej suity, kiedy się uruchamia, jej próg i jak ostatnio
wypadła. Po otwarciu suita pokazuje każdy wynik, powód, dla którego nie
przeszedł, przypadki, które się zepsuły, i link do runa ewaluacji za nim; strona tego
runa podaje suitę, która go uruchomiła.

Na liście i w szczegółach suity adres e-mail właściciela widzą tylko osoby
z uprawnieniem `members:view`. Pozostałe osoby nadal widzą dostępne im suity,
a pole `owner_email` ma wartość `null`.

### Kiedy suita się uruchamia { #when-a-suite-runs }

Dowolne połączenie:

- **Według harmonogramu** - wyrażenie cron czytane na zegarze strefy czasowej,
  więc `0 6 * * *` w `Europe/Warsaw` to szósta w Warszawie po obu stronach
  zmiany czasu. Sprawdza wersję serwowaną przez swoje środowisko - wersja
  produkcyjna sprawdzana codziennie wyłapuje zmiany modelu u providera i
  zmiany w bazie wiedzy. Uruchomienie pominięte, gdy worker nie działał,
  odbywa się raz.
- **Po publikacji** - każda nowa wersja, z poprzednią wersją uruchomioną obok
  w tym samym runie ewaluacji.
- **Po promocji** - wersja wypromowana na środowisko suity (domyślne, gdy
  suita żadnego nie wskazuje), porównana z wersją, którą zastąpiła.
- **Po zmianie zależności** - edycja skilla albo pliku kontekstowego, z którego
  korzysta sprawdzana wersja, albo dodanie, ponowne przetworzenie lub usunięcie
  dokumentu w bazie wiedzy, którą przeszukuje. Specjaliści zdefiniowani w
  wersji liczą się jako ta wersja. Seria zmian to jeden run, należny
  `EVAL_SUITE_DEPENDENCY_DEBOUNCE_SECONDS` po pierwszej. Profilu modelu nie da
  się zmienić w miejscu - wskazanie agentowi innego to publikacja - a zmianę
  modelu po stronie providera wyłapuje harmonogram.
- **Uruchom teraz** - ręcznie, jako osoba, która to kliknie.

Zaplanowany run sprawdza coś nowego tylko wtedy, gdy wersja albo to, co czyta,
zmieniło się od ostatniego runu suity. Dlatego każda suita zapisuje, kiedy to
ostatnio nastąpiło - publikacja albo promocja, która przesuwa sprawdzaną
wersję, albo zmiana zależności czytanej przez tę wersję, niezależnie od tego,
czy suita uruchamia się na tę zmianę - a każdy zaplanowany wynik zapisuje, czy
poprzedziła go taka zmiana. Porządki podpowiadają **Uruchamiaj tylko po
zmianie** dla suity, której zaplanowanych runów zwykle nie poprzedziła żadna;
zobacz [Porządki](governance.md#housekeeping). Wyniki suity pokazują, ile jej
zaplanowanych runów w 30 dni poprzedziła zmiana.

Suita czekająca na sprawdzenie wersji wchłania następny trigger dla tej samej
wersji, więc publikacja, a po niej promocja tej wersji, to jeden run. Suita
prowadzi jeden run ewaluacji naraz; zmiana, która przyjdzie w trakcie, czeka na
następny. Wstrzymana suita nie uruchamia się ani z żadnego triggera, ani
ręcznie. Archiwizacja jej agenta też ją wstrzymuje, a przywrócenie agenta zostawia
ją wstrzymaną, aż ktoś ją wznowi (zobacz [Archiwizowanie agenta](concepts.md#archiving-an-agent)).

Suita, która **strzeże środowiska**, uruchamia się też przed promocją na nie -
na wersji, która ma zostać wypromowana, obok tej, którą środowisko serwuje - a
promocja czeka, aż przejdzie; zob.
[Strażnicy promocji z ewaluacji](environments.md#guarding-a-promotion-with-evals).
Jej wyniki noszą oznaczenie *Przed promocją* (`gate`). Suita, która strzeże
środowiska, jest przypięta do wersji datasetu i scoringu, które miała, gdy
została strażnikiem, więc edycja datasetu nie zmienia tego, co sprawdza, dopóki
przypięcie nie zostanie przesunięte. Nie da się jej usunąć, dopóki nie zostanie
tam zdjęta.

### Co musi spełnić wynik { #what-a-result-must-meet }

Bez minimalnego odsetka zaliczeń i wcześniejszego porównywalnego wyniku kompletny pierwszy pomiar ma stan **Ustalono wynik bazowy**, nawet gdy wszystkie przypadki są niezaliczone. To punkt odniesienia dla kolejnych porównań, nie zaliczenie: nie otwiera bramki promocji ani nie przesuwa podążającego środowiska. Ustaw minimum, jeśli suita ma wymagać bezwzględnego poziomu jakości. Aktualizacja zmienia klasyfikację wcześniejszych zaliczeń bez obu kryteriów; operator ocenia środowiska, które już zostały przesunięte.

Wynik **nie przechodzi**, gdy więcej przypadków, niż suita dopuszcza, psuje
się powtarzalnie względem baseline'u - domyślnie żaden, więc jedna
potwierdzona regresja go oblewa - albo gdy odsetek zaliczonych, liczony dla
każdego przypadku według większości prób, spada poniżej minimum suity.
Kierunek z testu McNemara jest pokazywany obok wyniku i nigdy o nim nie
decyduje. Dwa opcjonalne limity sprawdzają wydajność: wzrost kosztu na
zaliczony przypadek i opóźnienia p95 względem baseline'u; puste niczego nie
sprawdzają.

Wynik, którego porównanie jest
[nieważne](#a-different-judge-invalidates-the-comparison) albo w którym choć
jeden przypadek został niekompletny lub nieoceniony, jest **bez rozstrzygnięcia** -
nigdy zaliczony - chyba że coś wprost nie przeszło: potwierdzona regresja albo
minimum, którego odsetek zaliczonych nie osiągnie, nawet gdyby każdy
nierozstrzygnięty przypadek przeszedł. Podaje przypadki, które zostały
nierozstrzygnięte.

Blokada guardraila jest oceniana jak odmowa wraz z zapisaną przyczyną; treść zatrzymana przez guardrail wyjściowy nie jest oceniana. Oczekiwanie na zgodę lub odpowiedź człowieka, anulowanie i niedokończony run pozostawiają przypadek niekompletny. Run zakończony błędem, zatrzymana pętla lub limit kroków liczą się jako awaria. Licznik awarii dotyczy pierwszych odpowiedzi niezależnie od rozstrzygnięcia większości prób: każda taka awaria oblewa suitę, nawet jeśli powtórki przejdą lub dadzą remis.

Izolowany przypadek nigdy nie czeka na człowieka: zgoda lub pytanie, które dotrze do końca kroku, w agencie lub w dowolnym delegacie, zostaje rozstrzygnięte wewnątrz runu: zgoda jest odrzucana słowami, których używa strażnik izolacji, pytanie dostaje odpowiedź, że nikt nie może na nie odpowiedzieć, a odpowiedź jest oceniana z tym wynikiem.

Strażnik przypina publikację sędziego razem z datasetem i ocenianiem. Ponowna publikacja sędziego nie zmienia runów strażnika ani ich ponownej oceny. Przesunięcie przypięcia wymaga `promotions:override` i zapisuje starą oraz nową wersję sędziego w `agent.environment_guards_changed`. Brak przypiętego sędziego pozostawia ocenę niekompletną; nigdy nie wybiera automatycznie nowej publikacji. Po aktualizacji stare runy bez zapisanego przypięcia sędziego nie otwierają bramki.

Dla suity bez strażnika ponowna publikacja sędziego zmienia ocenianie, więc następne porównanie jest raz bez rozstrzygnięcia, a właściciel dostaje wiadomość. Odsetek zaliczonych poniżej minimum oblewa
wynik niezależnie od porównania: minimum nie potrzebuje baseline'u. Wynik, którego
run ewaluacji anulowano, też jest bez rozstrzygnięcia i mówi o tym; wynik runu, który
skończył się błędem, jest błędem.

Szacunek uwzględnia ocenianie modelem zawsze, gdy wymaga go dataset, według modelu wybranego w Ocenianiu. Nie wyłącza go przełącznik organizacji.

Runy z harmonogramu i po zmianie
zależności porównuje się z ostatnim zaliczonym runem suity na tej samej
wersji - ostatnim stanem znanym jako dobry, więc przypadek, który się zepsuł,
pozostaje zepsuty, dopóki ktoś go nie naprawi - i dzięki temu mierzą dryf;
publikacja i promocja uruchamiają baseline w tym samym runie. Po wyniku,
którego nie dało się porównać z tym runem - bo od tamtej pory zmieniło się
ocenianie - następny uruchamia obok siebie poprzednią wersję, ocenianą tak, jak
teraz, więc może znowu przejść i stać się runem, z którym porównuje się kolejne.

Gdy uruchomienie obu przekroczyłoby `max_run_usd` suity, a sam kandydat by go
nie przekroczył, kandydat uruchamia się bez poprzedniej wersji obok siebie:
porównuje się go z ostatnim porównywalnym runem tamtej wersji, jeśli taki
jeszcze jest, a w przeciwnym razie ocenia według własnych liczb. Gdy nie ma z
czym porównać, wynik mówi „Not compared: running the earlier version too would
exceed the suite's cost cap.”, a zaliczony wynik z tą informacją powiadamia
właściciela suity.

[Sprawdzenie sugestii asystenta tworzenia](authoring.md#check-with-evals)
uruchomione na suicie jest oceniane według tego samego progu, ale nie jest
wynikiem suity: nie trafia do jej historii i nikogo nie powiadamia.

### Jako kto działa i kto dostaje wiadomość { #who-it-runs-as-and-who-is-told }

Suita działa jako osoba, która ostatnio ją zapisała - jej **właściciel** - z
uprawnieniami, jakie ta osoba ma w chwili startu runa. Nikt nie patrzy, jak
startuje run z harmonogramu, więc zapisanie suity to zgoda na jej koszt, a
formularz najpierw pokazuje cenę jednego runa i miesiąca harmonogramu. Ktoś
inny, kto zmieni suitę, przejmuje ją. Suita, której właściciel opuści
organizację albo nie może jej już uruchomić, zostaje wstrzymana z podanym
powodem - tak samo jak suita, której środowisko usunięto, także już
wstrzymana, zamiast po cichu sprawdzać inną wersję. Wznowić ją można dopiero
po ponownym wybraniu środowiska.

Właściciel dostaje wiadomość, gdy wynik nie przechodzi, jest bez
rozstrzygnięcia albo się nie uruchamia - raz na serię takich wyników na danej
wersji, z nazwami przypadków, które się zepsuły albo zostały bez oceny - w
centrum powiadomień i mailem, jeśli go
włączył. Slack nie jest jeszcze kanałem powiadomień.

## Ustawienia { #settings }

| Ustawienie | Domyślnie | O czym decyduje |
|---|---|---|
| `EVAL_RUN_CONCURRENCY` | `3` | Ile przypadków jeden run wykonuje naraz |
| `EVAL_ORG_CONCURRENCY` | `6` | Ile przypadków jedna organizacja wykonuje naraz, we wszystkich runach |
| `EVAL_RERUNS` | `2` | Powtórki odwróconego przypadku; run może poprosić o 0 do 5 |
| `EVAL_BASELINE_CACHE_HOURS` | `24` | Jak stary może być pasujący baseline, żeby nadal go użyć |
| `EVAL_SIGNIFICANCE` | `0.05` | Poziom, poniżej którego potwierdzone odwrócenia są werdyktem |
| `EVAL_EFFICIENCY_TOLERANCE` | `0.05` | Względna zmiana kosztu, tokenów lub latencji liczona jako brak zmiany |
| `EVAL_FALLBACK_INPUT_TOKENS` | `2000` | Tokeny wejściowe, według których wyceniane jest żądanie na modelu bez historii |
| `EVAL_FALLBACK_OUTPUT_TOKENS` | `400` | Tokeny wyjściowe, według których wyceniane jest żądanie na modelu bez historii |
| `EVAL_FALLBACK_TOOL_ROUNDS` | `2` | Ile żądań ponad jedno zajmuje odpowiedź agenta z narzędziami na modelu bez historii |
| `EVAL_FALLBACK_CASE_COST_USD` | `0.05` | Szacunek na przypadek na modelu bez historii i bez znanej ceny |
| `EVAL_ESTIMATE_SAMPLE` | `50` | Ile ostatnich runów uśrednia szacunek |
| `EVAL_ABANDONED_AFTER_MINUTES` | `10` | Jak długo działający run może stać przy milczącym workerze, zanim sweep zakończy go błędem |
| `EVAL_HEARTBEAT_SECONDS` | `60` | Jak często pracujący run daje znać, że żyje |
| `EVAL_SUITE_DEPENDENCY_DEBOUNCE_SECONDS` | `600` | Jak długo suita czeka po zmianie skilla, pliku kontekstowego albo bazy wiedzy, żeby seria zmian była jednym runem |

## Dostęp { #access }

Uruchomienie runa - albo pytanie, ile by kosztował - wymaga najpierw
`runs:view`: za run się płaci, a kto nie mógłby go odczytać ani anulować, nie
może go uruchomić, jakiekolwiek granty ma. Tam, gdzie konsola zaproponowałaby mu
kontrolkę startu, pokazuje ją wyłączoną i mówi dlaczego. Każdy sposób startu
pyta o to samo: Uruchom ewaluację, suita, Przetestuj wersję roboczą i Sprawdź w ewaluacji asystenta.

Start wymaga następnie `datasets:run` na datasecie i `agents:run` na agencie,
każde rozstrzygane z grantami zasobu. Uruchomienie wersji roboczej wymaga też
`agents:edit` na agencie, bo wersja robocza to praca w toku edytorów. Sędzia, gdy ocenia
dataset, wymaga tego, co mówi [ocenianie](datasets.md#scoring).

Odczyt runa wymaga `runs:view` oraz tego, by czytający widział i agenta, i
dataset - run na datasecie, którego czytający nie może otworzyć, nie jest
wyświetlany, a prośba o niego po id odpowiada `404`, tak jak run innej
organizacji. Runy datasetu wymagają też `datasets:view` na nim i wymieniają
tylko agentów, których czytający może widzieć.

Decyzja w sprawie jednej z odpowiedzi runu albo jej ponowna ocena wymaga
`runs:view` i dostępu do agenta, który odpowiedział, oprócz własnego uprawnienia
datasetu - `datasets:edit`, by zdecydować, `datasets:run`, by ocenić. Każda z nich
zmienia werdykt runu i to, co na nim zbudowano: bramkę suity, sesję Improve,
sprawdzenie skilla. Sam grant na datasecie ich nie otwiera.

Utworzenie, zmiana, wstrzymanie albo uruchomienie suity wymaga `agents:edit` i
`agents:run` na agencie, `datasets:run` na datasecie i `runs:view`, a do tego
osoby zalogowanej
jako ona sama: suita wydaje jako ta, kto ją zapisze, więc nie może tego zrobić
ani klucz API, ani administrator działający w czyimś imieniu. Odczyt suit
agenta wymaga `runs:view` i dostępu do agenta; pytania przypadków wskazanych w
wyniku widzi tylko ktoś, kto może otworzyć dataset.

## Co run zachowuje { #what-a-run-keeps }

Wynik zawiera odpowiedź agenta i argumenty każdego wykonanego wywołania, więc
może zawierać dane osobowe z przypadku, na który odpowiadał, i z nagrania, z
którego odpowiadano. Jest usuwany razem ze swoim runem, a run razem z agentem
lub datasetem; usunięcie konwersacji, z której wzięto przypadek, nie usuwa
wyników już z niego uzyskanych. [Ochrona danych](data-protection.md) wymienia
go razem z innymi magazynami.

Rozpoznane sekrety w zapisanych odpowiedziach, danych wywołań narzędzi i błędach są zastępowane takimi samymi znacznikami jak w przeglądzie i przypadkach datasetu. Pierwsza ocena korzysta z oryginalnej odpowiedzi w pamięci przed zapisem; ponowna ocena używa zachowanych danych z usuniętymi sekretami. Aktualizacja usuwa również sekrety z istniejących wyników; wycofanie migracji ich nie przywraca.
