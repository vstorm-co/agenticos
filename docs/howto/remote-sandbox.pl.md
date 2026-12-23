---
source_sha: "cf4618753e99"
title: "Uruchamianie sandboxów na osobnej maszynie"
description: "Przenieś wykonywanie kodu agentów na osobny host sandboxd za TLS i listą dozwolonych adresów IP, a potem zarejestruj go jako połączenie docker."
---

# Uruchamianie sandboxów na osobnej maszynie { #run-sandboxes-on-their-own-machine }

Polecenia agentów działają w kontenerach, które uruchamia `sandboxd`. Domyślnie
działa on na tym samym hoście co API, a każda sesja może podczas budowania zużyć
do 2 GB pamięci. Host, na którym działa też baza danych, API i inne aplikacje,
utrzyma naraz tylko kilka sesji.

Tę pracę można przenieść na osobną maszynę. API i baza danych zostają na miejscu,
a nowa maszyna tylko uruchamia kod. Lokalny sandbox może zostać: każdy agent
wybiera swoje połączenie.

## Czego potrzebujesz { #what-you-need }

- Maszyny z Linuksem, Dockerem i Docker Compose. Dla kilku projektów budowanych
  jednocześnie rozsądnym początkiem są 4 rdzenie i 8 GB pamięci.
- Nazwy DNS wskazującej na nią, na przykład `sandbox.example.com`.
- Portów 80 i 443 otwartych na internet, aby można było wystawić certyfikat.
- Publicznego adresu API wdrożenia, osiągalnego z tej maszyny.
- Publicznych adresów, z których łączą się API i workery wdrożenia. Tylko one
  mogą dotrzeć do sandboxa.

## Przygotowanie maszyny { #set-up-the-machine }

1. Skopiuj na maszynę `docker-compose.sandbox-host.yml`,
   `sandbox-host.env.example` oraz katalogi `docker/browser-egress/` i
   `docker/sandbox-host/` z wersji, którą uruchamia wdrożenie.
2. Utwórz katalog na workspace'y:

    ```bash
    sudo mkdir -p /var/lib/agenticos/sandbox-workspaces
    ```

3. Skopiuj `sandbox-host.env.example` do `.env` i uzupełnij:
    - `SANDBOX_DOMAIN`: nazwa DNS maszyny.
    - `API_URL`: publiczny adres API wdrożenia, bez ukośnika na końcu.
    - `SANDBOX_ALLOWED_IPS`: adresy z listy powyżej, rozdzielone spacjami.
      Działają zarówno adresy IP, jak i zakresy CIDR.
    - `SANDBOXD_TOKEN`: nowa wartość z `openssl rand -hex 32`. Nie używaj tokenu
      innego sandboxa.
    - `DOCKER_GID`: wynik `stat -c %g /var/run/docker.sock`.
    - `SANDBOX_MAX_SESSIONS`: maksymalna liczba działających sesji na hoście dla
      wszystkich organizacji łącznie. Zostaw pamięć dla hosta i jego usług oraz do
      2 GiB na sesję. Domyślna wartość to trzy.
4. Odetnij sesje od usługi metadanych chmury. Na maszynie wirtualnej w chmurze
   sesja mogłaby inaczej poprosić `169.254.169.254` o poświadczenia samej
   maszyny. Gdy Docker używa iptables, odrzucaj ten ruch przed przekazaniem:

    ```bash
    sudo iptables -I DOCKER-USER -d 169.254.0.0/16 -j DROP
    ```

    Reguła znika po restarcie. Utrwal ją narzędziem swojej dystrybucji, na
    przykład `iptables-persistent` w Debianie i Ubuntu. Na AWS wymagaj też
    IMDSv2 z limitem przeskoków 1.

    Docker z nftables nie tworzy łańcucha `DOCKER-USER`. Zablokuj ten sam adres
    w łańcuchu przekazywania ruchu na hoście zgodnie z
    [instrukcją Dockera dla nftables](https://docs.docker.com/engine/network/firewall-nftables/).
    Wyłącz usługę metadanych, jeśli maszyna może działać bez niej. Przed
    uruchomieniem agentów zweryfikuj blokadę z sandboxa z dostępem do sieci.
5. Uruchom:

    ```bash
    docker compose -f docker-compose.sandbox-host.yml up -d
    ```

    Pierwsze uruchomienie buduje środowiska, co może potrwać kilka minut.

`sandboxd` nie publikuje własnego portu. Nasłuchuje tylko Caddy, na portach 80 i
443. Uzyskuje certyfikat dla `SANDBOX_DOMAIN` i odrzuca kodem 403 każdy adres
spoza `SANDBOX_ALLOWED_IPS`.

!!! warning
    Token uruchamia polecenia na tej maszynie. Trzymaj go w vaulcie wdrożenia i w
    pliku `.env` maszyny, i nigdzie więcej.

## Rejestracja połączenia { #register-the-connection }

1. W konsoli otwórz **Connections → Sandboxes** i dodaj połączenie.
2. Wybierz `docker`, wpisz `https://` i `SANDBOX_DOMAIN`, a jako poświadczenie
   zapisz `SANDBOXD_TOKEN`.
3. Formularz sprawdza host przed zapisaniem. Zgłasza host, który nie odpowiada,
   albo odrzucony token, a w **Domyślny runtime** (Default runtime) proponuje środowiska, na które
   host pozwala.

## Gdzie działa każdy agent { #choose-where-each-agent-runs }

Lokalny sandbox i nowa maszyna mogą działać obok siebie:

- **Jeden agent na nowej maszynie:** w capability Sandbox agenta wybierz nowe
  połączenie w polu **Połączenie sandbox** (Sandbox connection) i opublikuj.
- **Każdy agent bez wyboru:** ustaw nowe połączenie jako domyślne dla organizacji.
  Agenci, którzy wskazują połączenie, zachowują je.
- **Oba naraz:** zostaw lokalne połączenie jako domyślne i przenieś tylko agentów
  budujących duże projekty.

Istniejący workspace rozmowy zostaje na hoście, na którym go otwarto. Aby użyć
drugiego hosta, zacznij nową rozmowę. Stare pliki zostają tam, gdzie były.

## Pliki projektu na żywo { #live-project-files }

`docker-compose.sandbox-host.yml` włącza pliki projektu na żywo. Maszyna łączy się
z API wdrożenia pod `API_URL`, tak jak każdy klient. Rozmowa w projekcie na tym
połączeniu ma swój projekt w `$PROJECT_DIR`.

## Aktualizacja razem z wdrożeniem { #upgrade-with-the-deployment }

Klient w API i `sandboxd` zmieniają się razem. Gdy wdrożenie jest aktualizowane,
skopiuj na maszynę te same pliki z nowej wersji i uruchom:

```bash
docker compose -f docker-compose.sandbox-host.yml up -d
```

Host ze starymi plikami zostaje przy starym `sandboxd` i starych środowiskach.
Sprawdzenie połączenia zgłasza wtedy brakujące endpointy albo jego sesje
kończą się błędem. Zobacz
[Usługa i backend zmieniają się razem](../sandbox.md#the-service-and-the-backend-move-together).

Aktualizuj tę maszynę przed wdrożeniem, a wycofuj wdrożenie przed tą maszyną.
Klient nowszy niż usługa może wywołać endpointy, których usługa jeszcze nie ma,
więc usługa idzie pierwsza. Aktualizator hosta nie sięga tej maszyny; aktualizuje
tylko własny host wdrożenia. Przejście między `sandboxd` 0.3.0 a 0.4.0 zachowuje
zachowane workspace'y i profile Browser w obu kierunkach, więc przy każdej
kolejności pliki zostają na miejscu.

## Zobacz też { #see-also }

- [Sandbox](../sandbox.md) opisuje sesje, środowiska i izolację.
- [Konfiguracja](../configuration.md#running-the-service-on-another-host)
  wymienia, czego potrzebuje zdalny host.
- [Skalowanie](../scaling.md) opisuje inne usługi, które można przenieść.
