---
source_sha: "cf4618753e99"
title: "Sandboxes auf einer eigenen Maschine betreiben"
description: "Verlagern Sie die Codeausführung der Agents auf einen eigenen sandboxd-Host hinter TLS und einer IP-Allowlist und registrieren Sie ihn als docker-Verbindung."
---

# Sandboxes auf einer eigenen Maschine betreiben { #run-sandboxes-on-their-own-machine }

Die Befehle der Agents laufen in Containern, die `sandboxd` startet. Standardmäßig
läuft er auf demselben Host wie die API, und jede Session kann beim Bauen bis zu
2 GB Speicher belegen. Ein Host, auf dem auch die Datenbank, die API und andere
Anwendungen laufen, hält nur wenige Sessions gleichzeitig.

Diese Arbeit lässt sich auf eine eigene Maschine verlagern. API und Datenbank
bleiben, wo sie sind, und die neue Maschine führt nur Code aus. Die lokale Sandbox
kann bleiben: Jeder Agent wählt seine Verbindung.

## Was Sie brauchen { #what-you-need }

- Eine Linux-Maschine mit Docker und Docker Compose. Für mehrere Projekte, die
  gleichzeitig bauen, sind 4 Kerne und 8 GB Speicher ein sinnvoller Anfang.
- Einen DNS-Namen, der auf sie zeigt, zum Beispiel `sandbox.example.com`.
- Die Ports 80 und 443 zum Internet geöffnet, damit das Zertifikat ausgestellt
  werden kann.
- Die öffentliche API-Adresse des Deployments, von dieser Maschine erreichbar.
- Die öffentlichen Adressen, von denen API und Worker des Deployments sich
  verbinden. Nur sie dürfen die Sandbox erreichen.

## Die Maschine einrichten { #set-up-the-machine }

1. Kopieren Sie `docker-compose.sandbox-host.yml`, `sandbox-host.env.example`
   sowie die Verzeichnisse `docker/browser-egress/` und `docker/sandbox-host/`
   aus dem Release, das das Deployment ausführt, auf die Maschine.
2. Legen Sie das Workspace-Verzeichnis an:

    ```bash
    sudo mkdir -p /var/lib/agenticos/sandbox-workspaces
    ```

3. Kopieren Sie `sandbox-host.env.example` nach `.env` und füllen Sie es aus:
    - `SANDBOX_DOMAIN`: der DNS-Name der Maschine.
    - `API_URL`: die öffentliche API-Adresse des Deployments, ohne Schrägstrich
      am Ende.
    - `SANDBOX_ALLOWED_IPS`: die Adressen aus der Liste oben, durch Leerzeichen
      getrennt. IPs und CIDR-Bereiche funktionieren beide.
    - `SANDBOXD_TOKEN`: ein neuer Wert aus `openssl rand -hex 32`. Verwenden Sie
      nicht den Token einer anderen Sandbox.
    - `DOCKER_GID`: die Ausgabe von `stat -c %g /var/run/docker.sock`.
    - `SANDBOX_MAX_SESSIONS`: die Höchstzahl laufender Sessions auf dem Host
      über alle Organisationen hinweg. Rechnen Sie mit bis zu 2 GiB pro Session
      und reservieren Sie Speicher für den Host und seine Dienste. Standard sind drei.
4. Halten Sie Sessions vom Metadatendienst der Cloud fern. Auf einer Cloud-VM
   könnte eine Session sonst `169.254.169.254` nach den Zugangsdaten der VM
   fragen. Bei Docker mit iptables verwerfen Sie diesen Verkehr, bevor Docker
   ihn weiterleitet:

    ```bash
    sudo iptables -I DOCKER-USER -d 169.254.0.0/16 -j DROP
    ```

    Die Regel geht beim Neustart verloren. Machen Sie sie mit dem Werkzeug Ihrer
    Distribution dauerhaft, zum Beispiel `iptables-persistent` unter Debian und
    Ubuntu. Verlangen Sie auf AWS zusätzlich IMDSv2 mit einem Hop-Limit von 1.

    Docker mit nftables hat keine `DOCKER-USER`-Kette. Sperren Sie dasselbe Ziel
    in einer Weiterleitungskette des Hosts nach der
    [nftables-Anleitung von Docker](https://docs.docker.com/engine/network/firewall-nftables/).
    Deaktivieren Sie den Metadatendienst, wenn die VM ihn nicht benötigt. Prüfen
    Sie die Sperre aus einer Sandbox mit Netzwerkzugang, bevor Sie Agenten starten.
5. Starten Sie sie:

    ```bash
    docker compose -f docker-compose.sandbox-host.yml up -d
    ```

    Der erste Start baut die Umgebungen, was einige Minuten dauern kann.

`sandboxd` veröffentlicht keinen eigenen Port. Nur Caddy lauscht, auf 80 und 443.
Es bezieht das Zertifikat für `SANDBOX_DOMAIN` und weist jede Adresse außerhalb
von `SANDBOX_ALLOWED_IPS` mit 403 ab.

!!! warning
    Der Token führt Befehle auf dieser Maschine aus. Bewahren Sie ihn im Vault des
    Deployments und in der `.env`-Datei der Maschine auf, sonst nirgends.

## Die Verbindung registrieren { #register-the-connection }

1. Öffnen Sie in der Konsole **Connections → Sandboxes** und fügen Sie eine
   Verbindung hinzu.
2. Wählen Sie `docker`, geben Sie `https://` gefolgt von `SANDBOX_DOMAIN` ein und
   speichern Sie `SANDBOXD_TOKEN` als Zugangsdaten.
3. Das Formular prüft den Host vor dem Speichern. Es meldet einen Host, der nicht
   antwortet, oder einen abgelehnten Token und bietet unter **Standard-Runtime** (Default runtime)
   die Umgebungen an, die der Host erlaubt.

## Festlegen, wo jeder Agent läuft { #choose-where-each-agent-runs }

Die lokale Sandbox und die neue Maschine können nebeneinander laufen:

- **Ein Agent auf der neuen Maschine:** Wählen Sie in der Sandbox-Capability des
  Agents unter **Sandbox-Verbindung** (Sandbox connection) die neue Verbindung und veröffentlichen Sie.
- **Jeder Agent ohne eigene Wahl:** Machen Sie die neue Verbindung zur Standardverbindung
  der Organisation. Agents, die eine Verbindung nennen, behalten sie.
- **Beide behalten:** Lassen Sie die lokale Verbindung als Standard und verlagern
  Sie nur die Agents, die große Projekte bauen.

Der bestehende Workspace einer Unterhaltung bleibt auf dem Host, auf dem er
geöffnet wurde. Starten Sie eine neue Unterhaltung, um den anderen Host zu nutzen.
Die alten Dateien bleiben, wo sie waren.

## Live-Projektdateien { #live-project-files }

`docker-compose.sandbox-host.yml` aktiviert Live-Projektdateien. Die Maschine
erreicht die API des Deployments unter `API_URL`, wie jeder andere Client. Eine
Projektunterhaltung auf dieser Verbindung hat ihr Projekt unter `$PROJECT_DIR`.

## Mit dem Deployment aktualisieren { #upgrade-with-the-deployment }

Der Client in der API und `sandboxd` bewegen sich gemeinsam. Wenn das Deployment
aktualisiert wird, kopieren Sie dieselben Dateien aus dem neuen Release erneut
auf die Maschine und starten Sie sie:

```bash
docker compose -f docker-compose.sandbox-host.yml up -d
```

Ein Host mit den alten Dateien behält den alten `sandboxd` und die alten
Umgebungen. Die Verbindungsprüfung meldet dann fehlende Endpunkte, oder seine
Sessions schlagen fehl. Siehe
[Dienst und Backend bewegen sich gemeinsam](../sandbox.md#the-service-and-the-backend-move-together).

Aktualisieren Sie diese Maschine vor dem Deployment, und setzen Sie das
Deployment vor dieser Maschine zurück. Ein Client, der neuer als der Dienst ist,
kann Endpunkte aufrufen, die der Dienst noch nicht hat, daher geht der Dienst
zuerst. Der Host-Updater erreicht diese Maschine nicht; er aktualisiert nur den
eigenen Host des Deployments. Der Wechsel zwischen `sandboxd` 0.3.0 und 0.4.0
behält aufbewahrte Workspaces und Browser-Profile in beiden Richtungen, sodass
die Dateien bei jeder Reihenfolge erhalten bleiben.

## Siehe auch { #see-also }

- [Die Sandbox](../sandbox.md) erklärt Sessions, Umgebungen und Isolation.
- [Konfiguration](../configuration.md#running-the-service-on-another-host)
  nennt, was ein entfernter Host braucht.
- [Skalierung](../scaling.md) behandelt die anderen Dienste, die sich verlagern
  lassen.
