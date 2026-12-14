---
source_sha: "00a071afb760"
---

# Meetings { #meetings }

Ein Agent kann einen Bot in einen Google Meet- oder Microsoft Teams-Anruf schicken.
Der Bot nimmt als sichtbarer Teilnehmer teil, führt ein Transkript, beantwortet
Fragen, die ihm im Chat des Anrufs gestellt werden, und hinterlässt eine
Zusammenfassung mit den Entscheidungen und Aufgaben, die er gehört hat. Alles, was
er aufbewahrt, gehört dem Mitglied, das ihn geschickt hat.

Diese Seite beschreibt, was ein Mitglied sieht und was ein Betreiber einstellt. Die
Werkzeuge, die ein Agent aufruft, und ihre Konfiguration stehen im
[Capability-Katalog](reference/capabilities.md#google-meet).

## Einen Bot schicken { #sending-a-bot }

Du brauchst die Berechtigung, den gewählten Agenten auszuführen. Das gilt auch
für den Standardagenten AgenticOS. Ist keiner installiert, erfordert ein Bot
für die reine Transkription weiterhin `agents:run`. Bei Kalendereinträgen
prüft das System die Berechtigung erneut, wenn der Bot beitreten soll.

Es gibt drei Wege:

- **Aus einem Chat.** Ein Agent mit der Capability _Meeting-Notizbot_
  (`google_meet`) schickt seinen Bot, wenn das Mitglied ihm einen Link gibt.
- **Aus der Konsole.** **Meetings → Bot senden** nimmt einen Google Meet- oder
  Teams-Link und den Agenten, dessen Bot beitritt, und auf Wunsch das Projekt, in
  das das Meeting kommt (`project_id`; ohne es das Projekt, das sich die Serie
  merkt). Ohne gewählten Agenten ist es
  der AgenticOS-Agent der Organisation; angeboten werden nur veröffentlichte
  Agenten. Vor dem Senden zeigt der Dialog, was den Bot aufhalten würde (kein
  sandboxd-Host, das Limit der Organisation oder des Deployments), und was er
  verpassen würde (kein Worker für den `meeting`-Pool, sodass er in der
  Warteschlange wartet; keine Spracherkennung für einen aufnehmenden Bot, mit einem
  Link, um sie für die Organisation oder den Agenten einzurichten).
  `GET /meetings/readiness` antwortet dasselbe und dazu, wie der Bot beitritt.
- **Aus dem Kalender.** **Meetings → Kalender** zeigt die Anrufe der kommenden
  Woche aus den verbundenen Google- und Outlook-Kalendern des Mitglieds, mit
  **Bot senden** und **Überspringen** bei jedem. Ist keiner verbunden, verbindet
  **Konto verbinden** einen Google- oder Outlook-Kalender direkt im Tab und fragt
  nur nach Lesezugriff. Eine Regel schickt einen Bot,
  ohne dass jemand fragt: zu jedem Anruf, zu jedem Anruf mit drei oder mehr
  Personen oder nur zu den Serien, denen das Mitglied folgt. Ein verschobener
  Anruf verschiebt seinen Bot, auch über die Tage hinaus, die die Regel
  vorausschaut, und ein vom Organisator abgesagter bekommt keinen Bot. Zu einem
  Anruf, den das Mitglied abgelehnt hat, schickt die Regel keinen, ein selbst
  gesendeter Bot geht aber trotzdem. Zu einem Anruf, den das Mitglied in einem
  seiner Kalender übersprungen hat, schickt seine Regel nie einen Bot, und eine
  geänderte Regel sagt die Bots, die sie nicht mehr schickt, sofort ab.

Die Kalender sind die eigenen [verbundenen Konten](integrations.md) des Mitglieds,
mit seiner Zustimmung gelesen. Ein Konto der Organisation wird nie benutzt.

Ein Administrator kann unter **Meetings → Google Meet-Konto** ein eigenes
Google-Konto für die Bots verbinden. Dafür braucht die Installation einen Browser zur
Anmeldung (`BROWSER_SIGN_IN_CDP_URL`) und einen zugelassenen Sandbox-Host. Melden Sie
sich mit dem Konto des Bots an und bestätigen Sie auf `meet.google.com` die Nutzung
durch alle Meet-Bots der Organisation. Der Tresor der Organisation schützt die
Anmeldung. Die Kalenderfreigabe über OAuth oder Bridge erfolgt separat.

In Konsole, Chat und Kalender verwenden Meet-Bots standardmäßig dieses Konto. Wählen
Sie beim Senden **Beitreten als → Gast** oder bitten Sie im Chat um einen Gast. Ohne
Konto und in Teams tritt der Bot als Gast bei. Der Gastgeber muss ihn eventuell
zulassen. Nach einem gescheiterten Beitritt kann der Eigentümer das Formular mit Link
und Projekt erneut öffnen und die Einstellungen vor dem Senden prüfen.

Beim Trennen wird die Anmeldung gelöscht. Wartende Bots wechseln weder das Konto noch
in den Gastmodus. Bots im Gespräch bleiben bis zum Verlassen. Verbinden Sie das Konto
erneut, wenn Google eine neue Anmeldung verlangt.

## Im Anruf { #in-the-call }

**Er sagt, was er ist.** Meet zeigt den Namen des Bot-Kontos. Gäste verwenden den Agentennamen oder `guest_name`. Sobald er eingelassen ist, schreibt er einen Hinweis in den Chat des
Anrufs: Der Anruf wird für die Person transkribiert, die ihn geschickt hat, ob das
Audio aufgezeichnet wird und wie lange, und dass er nicht spricht. Hat der Host
den Chat abgeschaltet, gibt es keinen Hinweis, und der Bot geht, bevor er etwas
behält.

**Seine Kamera zeigt den Agenten.** Die Kachel zeigt den animierten Avatar des
Agenten und was der Bot gerade tut: auf Einlass warten, zuhören, nachdenken oder
antworten. Keine echte Kamera und kein Mikrofon werden benutzt. `show_avatar`
schaltet die Kamera ab.

**Er antwortet im Chat.** Alle Teilnehmer können mit `@<Name des Bots>`
im Chat eine Frage stellen. Die Antwort sehen alle im Anruf. Der Agent erhält
die letzten Untertitel und Chatnachrichten und antwortet ohne Zugriff auf Tools
oder persönliche Konten. Die Kosten pro Antwort trägt das Mitglied, das den Bot
geschickt hat. Schalte `answer_in_chat` aus, um Antworten zu deaktivieren. Der
Bot beantwortet bis zu `MEETING_CHAT_QUESTIONS_MAX` Fragen in der Reihenfolge
ihres Eingangs und speichert jede Antwort so, wie sie im Chat erschien.

**Er geht von selbst.** Der Bot geht, wenn der Anruf endet, wenn er entfernt wird,
wenn das Mitglied ihn abruft, nach seiner längsten Aufenthaltsdauer, zwei Minuten
nachdem alle anderen gegangen sind, und nach fünfzehn Minuten, in denen niemand
gesprochen hat.

## Das Transkript { #the-transcript }

Das Live-Transkript stammt aus den Untertiteln des Anrufs selbst, mit dem
Sprechenden jeder Zeile. Wo `record_audio` an ist (Standard), zeichnet der Bot
auch das Audio des Anrufs auf, Minute für Minute, und bewahrt es
`MEETING_AUDIO_RETENTION_DAYS` Tage nur zum Transkribieren auf:

- eine Minute, die aufgezeichnet wurde, während der Anruf keine Untertitel zeigte,
  wird sofort von der [Spracherkennung](models.md) des Agenten oder der
  Organisation transkribiert; eine Minute, die die Untertitel nur zum Teil
  abdeckten, bleibt dem Durchlauf nach dem Anruf überlassen, damit nichts doppelt
  geschrieben wird;
- nach dem Anruf wird die ganze Aufnahme noch einmal in eine zweite Version
  transkribiert. Sie wird nur dann die gelesene, wenn der Anruf gar keine
  Untertitel hatte; sonst wartet sie neben den Untertiteln, bis der Eigentümer
  wählt. Ihre Zeilen nennen einen Sprechenden nur dort, wo die Untertitel die
  ganze Minute über eine Person nannten. Schlägt sie fehl, kann sie nicht laufen
  oder hört sie nichts, wo die Untertitel Sprache hörten, nennt die Seite des
  Meetings den Grund, und der Eigentümer kann **Erneut transkribieren**, solange
  die Aufnahme aufbewahrt wird. Hat die Aufnahme Lücken, sagt das daraus
  geschriebene Transkript, wie lange, und ebenso das, was seine Zusammenfassung
  erfährt.

Eine Transkription oder Zusammenfassung, deren Job endgültig angehalten hat, wird
nicht aus der Liste der Hintergrundjobs erneut gestartet: Die Seite des Meetings
bietet sie wieder an, **Erneut transkribieren** oder eine weitere
Zusammenfassung, damit nichts doppelt geschrieben wird.

Sobald nichts mehr hineingeschrieben wird, kann der Eigentümer eine Zeile
korrigieren, sagen, wer ein Sprechender ist (mit einer E-Mail, die ihn mit diesem
Mitglied verknüpft; wer unter dieser E-Mail schon aufgeführt ist, etwa als
Eingeladener, wird zu diesem Sprechenden), und wählen, welche Version gelesen wird. Eine Korrektur nach
der neueren Änderung eines anderen wird abgelehnt, und das Eingetippte bleibt zum
erneuten Speichern. **Änderungen** auf der Seite des Meetings listet jede Korrektur
mit dem, was sie geändert hat. Ein Transkript ist Spracherkennung, also können
Namen und Wörter falsch sein.

## Zusammenfassungen und Aufgaben { #summaries }

Wenn sich das Transkript nicht mehr ändert, schreibt der Meeting-Assistent eine
Zusammenfassung, die getroffenen Entscheidungen und die Aufgaben, die er gehört
hat, jede mit der Zeile, in der sie fiel. Er läuft als Eigentümer des Meetings auf
dem Modell und dem Budget der Organisation, und sein Lauf steht in der Aktivität.
Bei einem Meeting einer Serie liest er auch die Zusammenfassung des vorigen
Meetings, mit dessen Aufgaben, die auf dem Aufgabenboard noch offen sind; die,
die niemand hinzugefügt hat, stehen getrennt als Vorschläge. Ein Transkript, das für eine Zusammenfassung zu lang ist, behält Anfang
und Ende.

Eine Serie ist das wiederkehrende Meeting eines Mitglieds. Ein Vorkommen eines
wiederkehrenden Kalenderereignisses gehört ab seinem ersten Meeting zur Serie
dieses Ereignisses, welchen Link jedes Vorkommen auch hat; ein Raum, den andere
Ereignisse mitbenutzen, verbindet sie also nie. Jeder andere Link wird zur Serie,
wenn das Mitglied zum zweiten Mal einen Bot dorthin schickt. Der Eigentümer kann ein
Meeting aus seiner Serie nehmen (**Aus der Serie nehmen** unter **Serie** auf seiner Seite oder
`leave_series` in `PATCH /meetings/{id}`): spätere
Meetings lesen es nicht mehr als das vorige, und es kommt nie wieder in eine Serie.

Die gelesene Zusammenfassung beginnt dort, wo die Serie aufgehört hat. **Seit dem
letzten Meeting** listet die Aufgaben des vorigen zusammengefassten Meetings der
Serie so, wie das Aufgabenboard sie jetzt hat: erledigt, noch offen, dort geändert
(Titel, zuständige Person oder Fälligkeit) oder vorgeschlagen und nie hinzugefügt,
mit einem Link zu jenem Meeting. Der Assistent hat dasselbe für die
Zusammenfassung gelesen, und die Liste kommt mit der gelesenen Zusammenfassung
(`since_last` in `GET /meetings/{id}/summary`). Ein Meeting, das irrtümlich der
Serie zugeordnet wurde, wird auf seiner eigenen Seite herausgenommen, und das
nächste greift es nicht mehr auf.

Die erste Zusammenfassung sagt ihrem Eigentümer, dass sie fertig ist, und merkt
sich ihre Entscheidungen im Gedächtnis des Projekts oder im Gedächtnis des
sendenden Agenten über seinen Eigentümer. Ihre Aufgaben sind Vorschläge: Der
Eigentümer fügt sie mit einer Schaltfläche einem Aufgabenboard hinzu, einzeln oder
die eindeutigen auf einmal. Nichts wird in einem Chat gepostet.

Der Assistent befolgt zuerst die Anweisungen des Projekts, dann die der Serie
und schließlich die des Meetings. Die Anweisungen für die Serie und das Projekt
legst du über `PUT /meetings/series/{id}/assistant` und
`PUT /meetings/projects/{id}/assistant` fest.

Im Dialog **Bot senden** kannst du Anweisungen für ein neues Meeting eingeben.
Wenn du die Anfrage wiederholst oder einen Bot erneut zu einem laufenden Meeting
schickst, an dem dein Bot bereits teilnimmt, bleiben die Anweisungen unverändert.
Zum Ändern wählst du über der Zusammenfassung **Anweisungen hinzufügen** oder
**Anweisungen für den Assistenten**. Dort siehst du auch die Anweisungen aus dem Projekt und der Serie.

Die erste Zusammenfassung merkt sich nichts und sagt auf der Seite des Meetings,
warum, wenn die Transkription der Aufnahme fehlschlug oder nicht laufen konnte oder
wenn sich Projekt, Anweisungen, Anhänge oder Transkript des Meetings während des
Schreibens geändert haben. Sie ist trotzdem lesbar, und ihr Eigentümer fügt ihre
Aufgaben von Hand hinzu.

Am Ende der ersten Zusammenfassung sagt die Seite des Meetings, was sie von selbst
tat: Benachrichtigung und Gedächtnis, jeweils zugestellt oder mit Grund
übersprungen, und ein fehlgeschlagenes mit seinem Fehler. Eine Ablehnung hält das andere nicht auf. Der
Eigentümer kann ein fehlgeschlagenes erneut versuchen (**Erneut versuchen** oder
`POST /meetings/{id}/summaries/{number}/redeliver`): Nur das wird versucht, der
Assistent läuft nicht erneut, und nichts schon Zugestelltes wird doppelt gesendet.

Auf der Seite des Meetings bearbeitet der Eigentümer die gelesene Zusammenfassung
(ihren Text und ihre Entscheidungen), fordert eine weitere an, korrigiert Titel, verantwortliche Person oder Fälligkeitstag einer
Aufgabe und fügt Aufgaben einem Aufgabenboard hinzu oder verwirft sie. Nur die
erste Zusammenfassung wird von selbst die gelesene: Eine spätere wartet daneben,
und der Eigentümer kann beide vergleichen, bevor er sie wählt. Eine
Zusammenfassung, die fehlschlug, wird mit ihrem Grund gezeigt, auch wenn es die
erste war.

**Vergleichen** stellt eine spätere Zusammenfassung neben die gelesene, bevor der
Eigentümer sie wählt (`GET /meetings/{id}/summaries/{number}/comparison`): die
Zeilen, die die Transkriptversionen, aus denen sie entstanden, anders fassen, etwa
nach einer Korrektur oder dem Durchgang über die Aufnahme; die Entscheidungen, die
nur eine hat; und die Aufgaben, die anders gehört wurden, mit geändertem Titel,
zuständiger Person oder Fälligkeitstag. Jede Entscheidung und jede Aufgabe verlinkt
die Zeile, in der sie fiel. Eine Aufgabe, die schon auf dem Board ist, zeigt sie so,
wie das Board sie hat, denn die Wahl einer der beiden Zusammenfassungen lässt diese
Aufgabe so, wie die Leute sie gelassen haben.

Jede Aufgabe verlinkt die Zeile, in der sie fiel, in der
Transkriptversion, die ihre Zusammenfassung gelesen hat, und ebenso die Aufgabe,
die daraus wird. Der Tag, an dem eine Aufgabe fällig ist, ist auf dem
Aufgabenboard derselbe Tag, wo auch immer ihr Eigentümer ist. Hört eine weitere
Zusammenfassung des Meetings eine Aufgabe, die schon auf dem Board steht, und sagt
der Assistent, dass es dieselbe Handlung ist, verlinkt sie diese Aufgabe, statt
eine zweite hinzuzufügen.

## Die Seite Meetings { #the-meetings-page }

**Meetings** listet die Anrufe, an denen die Bots des Mitglieds teilgenommen haben,
und die, die mit ihm geteilt wurden. Die Seite eines Meetings ist eine Spalte. Unter
dem Titel stehen die Plattform, wann der Anruf war, und die Gesichter der Personen,
die bekanntermaßen dabei waren, dann Projekt und Serie neben den Tabs.

Die Tabs zeigen die **Zusammenfassung** mit den Aufgaben, **Transkript**, **Chat**
mit den Antworten des Agenten, **Dateien** mit den Notizen des Eigentümers für den
Assistenten und **Verlauf** mit den Einstellungen des Bots und jeder Korrektur.
Solange der Bot im Anruf ist, öffnet die Seite das Transkript, und ein Link auf eine
Zeile öffnet das Transkript an ihr. Eine eingeladene Person aus dem Kalender, die
niemand gehört hat, ist als **Eingeladen** markiert, und der Meeting-Assistent
erfährt, dass nicht bekannt ist, ob sie kam. **Anruf verlassen** ruft den Bot ab,
solange er im Anruf ist.

Ein Meeting gehört seinem Eigentümer. Nur er korrigiert, teilt oder ergänzt es.
Andere lesen es, wenn der Eigentümer es mit ihnen teilt oder wenn es in einem
Projekt liegt, das sie sehen. Unter dem Titel legt **Projekt** das Meeting in ein
Projekt oder übernimmt das vom Assistenten vorgeschlagene, auch für spätere Meetings
der Serie.

Mit **Teilen** können Eigentümer Mitglieder suchen, erkannte Teilnehmer auswählen
und direkte Leserechte entziehen. Der Link vergibt keine Rechte. Der Projektzugriff
gilt unabhängig davon.

Nur der Eigentümer sieht den Link zum Beitritt. Wer Zugriff auf das Meeting
oder das Projekt erhält, kann das Protokoll lesen, erhält aber keinen
wiederverwendbaren Link für Google Meet oder Teams.

Notizen für den Assistenten kommen unter **Dateien**; Dateien und frühere Meetings
werden über die API angehängt. Das Dashboard-Widget **Anstehende Meetings** zeigt
die nächsten Anrufe und welche davon einen Bot bekommen.

**Agent fragen** öffnet allen, die das Meeting lesen, einen privaten Chat, in dem
der Agent antwortet, dessen Bot im Anruf war. Sein erster Zug gibt dem Agenten die
Zusammenfassung, den Chat des Anrufs und das Transkript als Daten zum Lesen, nicht
als Anweisungen, und sagt den Lesenden, wann sie abgerufen wurden, aus welcher
Transkriptversion und wie viele ihrer Zeilen; ein langes Transkript behält Anfang
und Ende. Der Chat wird nicht aktualisiert, während das Meeting weiterläuft: Jeder
Klick öffnet einen neuen Chat mit dem, was dann aufgezeichnet ist, und ein
späteres Löschen des Meetings lässt die daraus geöffneten Chats bestehen.

## Löschen und Aufbewahren { #deleting }

**Löschen** auf der Seite eines Meetings lässt seinen Eigentümer endgültig löschen:

- die **Aufnahme**, während das daraus erstellte Transkript bleibt;
- **Transkript und Chat**: jede Version, den Chat des Anrufs und ihre Korrekturen;
- die **Zusammenfassungen und Aufgaben** und die Entscheidungen, die sie im
  Gedächtnis gespeichert haben;
- die **Teilnehmenden und Anhänge** samt Titel- und Projektänderungen und der
  Angabe, wer jeder Sprechende war;
- oder **alles**, was das Meeting selbst löscht.

Ein gelöschter Teil bleibt gelöscht: Eine Transkription oder Zusammenfassung, die
noch läuft, wenn er verschwindet, schreibt nichts zurück. Aufgaben, die schon
einem Aufgabenboard hinzugefügt wurden, bleiben dort, ebenso schon gesendete
Benachrichtigungen. Der Bot muss den Anruf vorher verlassen
haben. Ein Teil, der nach dem Löschen neu entstand, etwa eine angeforderte
Zusammenfassung oder eine hinzugefügte Person, lässt sich wieder löschen.

Vor dem Löschen zeigt der Dialog, was anderswo bleibt: Aufgaben auf einem
Aufgabenboard, ein mit
**Agent fragen** geöffneter Chat und was er bekam, schon gesendete
Benachrichtigungen, der Kalendereintrag und eine gefolgte Serie mit dem Titel
des Anrufs sowie die Backups des Deployments, bis sie ablaufen.

Die Zeilen gehen sofort; die Dateien der Aufnahme gehen danach aus dem
Dateispeicher. Der Dialog, danach die Seite des Meetings oder die
Meetings-Liste, sagt, ob sie noch entfernt werden, weg sind oder nicht entfernt
werden konnten, mit **Erneut versuchen**: bis dahin sind die Dateien noch
gespeichert. `GET /meetings/file-removals` listet die Entfernungen, die nicht
abgeschlossen sind.

Die Aufnahme wird nach `MEETING_AUDIO_RETENTION_DAYS` von selbst gelöscht. Eine
Administratorin oder ein Administrator kann eine
[Aufbewahrungsfrist](governance.md#retention) für Meetings setzen: Ein Meeting,
das länger her ist, wird dann ganz gelöscht. Ein
[Export personenbezogener Daten](data-protection.md) enthält jedes Meeting, zu dem
eine Person einen Bot geschickt hat, mit Transkript, Zusammenfassungen, Chat,
Teilnehmenden und ihren Kalenderregeln. Jede Zusammenfassung darin nennt die
Transkriptversion, aus der sie entstand und deren Zeilen der Export enthält, und eine
Bearbeitung nennt die Zusammenfassung, die sie kopiert hat. Eine Aufgabe, die als
eine von einer früheren Zusammenfassung angelegte Aufgabe erkannt wurde, nennt diese
Zusammenfassung.

## Für Betreiber { #for-operators }

Der Bot läuft im [Sandbox-Browser](sandbox.md) auf der Standard-Sandbox-Verbindung
der Organisation, die ein sandboxd-Host sein muss.

| Einstellung | Standard | Tut |
|---|---|---|
| `MEETINGS_MAX_ACTIVE_PER_ORG` | `3` | Bots einer Organisation gleichzeitig in Anrufen |
| `MEETINGS_MAX_ACTIVE` | `4` | Bots der Installation gleichzeitig in Anrufen |
| `MEETING_BOT_MAX_MINUTES` | `480` | Die längste Aufenthaltsdauer, was immer ein Agent verlangt |
| `MEETING_AUDIO_RETENTION_DAYS` | `7` | Wie lange eine Aufnahme aufbewahrt wird |
| `MEETING_CHAT_QUESTIONS_MAX` | `20` | Fragen, die ein Meeting in seinem Chat beantwortet |
| `WORKER_MEETING_CONCURRENCY` | `4` | Bots, die ein Worker gleichzeitig betreut; über alle Worker mindestens `MEETINGS_MAX_ACTIVE` |

Grenzen:

- Der Sandbox-Browser blockiert UDP, also muss der Anruf auf TCP-Medien
  ausweichen.
- sandboxd beendet einen Browser nach `SANDBOXD_INTERACTIVE_MAX_LIFETIME`. Die
  mitgelieferten Compose-Dateien setzen neun Stunden; ein Host, der eine Stunde
  behält, lässt den Bot vorher gehen, und sein Meeting sagt, warum.
- Der Bot liest die englische Weboberfläche der Plattformen. Eine Umgestaltung
  zeigt sich zuerst als Bot, der nie hineinkommt, oder als leeres Transkript.
- Der Teams-Beitritt, die Aufnahme und die Kamera wurden noch nicht in einem
  echten Anruf getestet.
