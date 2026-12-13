---
source_sha: "39c6bb22eb34"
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

Meist muss der Host den Bot einlassen. Ein Bot, der aus dem privaten Chat des
Mitglieds zu Google Meet geschickt wird, tritt als dessen Google-Konto bei, wenn
das Mitglied eine Google-Anmeldung gespeichert hat; die meisten anderen
automatisierten Gäste weist Google ab. In Teams ist der Bot immer Gast, und ein
Mandant, der anonyme Gäste ablehnt, lehnt ihn ab.

## Im Anruf { #in-the-call }

**Er sagt, was er ist.** Der Bot heißt wie sein Agent oder wie dessen
`guest_name`. Sobald er eingelassen ist, schreibt er einen Hinweis in den Chat des
Anrufs: Der Anruf wird für die Person transkribiert, die ihn geschickt hat, ob das
Audio aufgezeichnet wird und wie lange, und dass er nicht spricht. Hat der Host
den Chat abgeschaltet, gibt es keinen Hinweis, und der Bot geht, bevor er etwas
behält.

**Seine Kamera zeigt den Agenten.** Die Kachel zeigt den animierten Avatar des
Agenten und was der Bot gerade tut: auf Einlass warten, zuhören, nachdenken oder
antworten. Keine echte Kamera und kein Mikrofon werden benutzt. `show_avatar`
schaltet die Kamera ab.

**Er antwortet im Chat.** Jeder im Anruf kann `@<Name des Bots>` in den Chat
schreiben, um den Agenten etwas zu fragen, und die Antwort erscheint dort für
alle. Jede Antwort ist ein vollständiger Lauf des Agenten als das Mitglied, das
den Bot geschickt hat, auf dessen Kosten, mit den Werkzeugen und Freigaberegeln
des Agenten. Ein Schritt, der eine Freigabe braucht, wartet auf dieses Mitglied.
Weil jeder im Anruf fragen kann, schalte `answer_in_chat` für einen Agenten ab,
dessen Werkzeuge an etwas reichen, das der Anruf nicht hören soll. Ein Meeting
beantwortet höchstens `MEETING_CHAT_QUESTIONS_MAX` Fragen, in der Reihenfolge, in
der sie gestellt wurden, und bewahrt jede Antwort so auf, wie der Chat sie zeigte.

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
Meeting aus seiner Serie nehmen (**Aus der Serie nehmen** auf seiner Seite oder
`leave_series` in `PATCH /meetings/{id}`): spätere
Meetings lesen es nicht mehr als das vorige, und es kommt nie wieder in eine Serie.

**Vor dem nächsten Meeting** zeigt auf der Seite eines Meetings einer Serie, womit
das nächste Meeting der Serie beginnt, also das, was der Assistent dafür liest: die
Entscheidungen des letzten zusammengefassten Meetings, seine Aufgaben, die auf dem
Aufgabenboard noch offen sind, die seitdem dort geschlossenen und die Vorschläge,
die niemand hinzugefügt hat (`GET /meetings/{id}/preparation`). Jede Aufgabe wird
so gelesen, wie das Board sie jetzt hat, und sagt, was dort geändert wurde: Titel,
zuständige Person oder Fälligkeit. Wurde dieses Meeting irrtümlich der Serie
zugeordnet, nimmt sein Eigentümer es mit **Aus der Serie nehmen** auf der Karte
heraus, und sein Material verschwindet aus der Vorbereitung.

Auf der Seite eines Meetings setzt **Assistent** die Einstellungen des Meetings
selbst und zeigt bei jeder den geltenden Wert und ob er vom Meeting, seiner Serie,
seinem Projekt oder der Voreinstellung kommt. Die einer Serie und eines Projekts
werden über `PUT /meetings/series/{id}/assistant` und
`PUT /meetings/projects/{id}/assistant` gesetzt.

Wohin die erste Zusammenfassung geht, wird pro Meeting, pro Serie oder pro Projekt
eingestellt:

| Einstellung | Standard | Tut |
|---|---|---|
| Vorlage | Allgemein | Wie zusammengefasst wird: _Allgemein_, _Projekt_ oder _Vertrieb_ |
| Anweisungen | keine | Dauerhafte Hinweise; die eines Projekts, einer Serie und eines Meetings gelten alle |
| In die Unterhaltung posten | an | Postet die Zusammenfassung in den Chat, der den Bot geschickt hat |
| Benachrichtigen | an | Benachrichtigt das Mitglied, das den Bot geschickt hat |
| Entscheidungen merken | aus | Speichert die Entscheidungen im Gedächtnis des Projekts oder des Agenten |
| Klare Aufgaben hinzufügen | aus | Fügt die Aufgaben, bei denen sich der Assistent sicher ist, einem Aufgabenboard hinzu |

**Klare Aufgaben hinzufügen** fügt eine Aufgabe nur hinzu, wenn sich der Assistent
sicher ist, sie eine Zeile nennt, die der Assistent gelesen hat, und ihre
verantwortliche Person ein per E-Mail einem Konto zugeordneter Teilnehmer ist. Auf
dem privaten Board des Eigentümers kommen nur seine eigenen Aufgaben hinzu. Jede
andere wartet als Vorschlag.

Die erste Zusammenfassung tut nichts von selbst und nennt auf der Seite des
Meetings den Grund, wenn die Transkription der Aufnahme fehlschlug oder nicht
laufen konnte, oder wenn sich Projekt, Einstellungen, Anhänge oder Transkript des
Meetings geändert haben, während sie geschrieben wurde. Sie ist trotzdem lesbar,
und der Eigentümer fügt ihre Aufgaben von Hand hinzu.

Unter der ersten Zusammenfassung zeigt die Seite des Meetings, wohin sie ging: auf
das Aufgabenboard, in den Chat, in die Benachrichtigung und ins Gedächtnis, jeweils
zugestellt, mit Grund übersprungen oder mit dem Fehler fehlgeschlagen. Verweigert
ein Ziel, hält das die anderen nicht auf. Der Eigentümer kann ein fehlgeschlagenes
Ziel erneut versuchen (**Erneut versuchen** oder
`POST /meetings/{id}/summaries/{number}/redeliver`): Nur dieses Ziel wird versucht,
der Assistent läuft nicht noch einmal, und nichts bereits Zugestellte wird doppelt
gesendet.

Auf der Seite des Meetings bearbeitet der Eigentümer die gelesene Zusammenfassung
(ihren Text und ihre Entscheidungen), fordert eine weitere in einem beliebigen
Preset an, korrigiert Titel, verantwortliche Person oder Fälligkeitstag einer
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
und die, die mit ihm geteilt wurden. Die Seite eines Meetings zeigt seinen Status,
Zusammenfassung und Aufgaben, den Chat des Anrufs mit den Antworten des Agenten,
das Transkript, die Einstellungen des Bots und die Personen, die bekanntermaßen im
Anruf waren. Eine eingeladene Person aus dem Kalender, die niemand gehört hat, ist
als **Eingeladen** markiert, und der Meeting-Assistent erfährt, dass nicht bekannt
ist, ob sie kam. **Anruf verlassen** ruft den Bot ab, solange er im Anruf ist.

Ein Meeting gehört seinem Eigentümer. Nur er korrigiert, teilt oder ergänzt es.
Andere lesen es, wenn der Eigentümer es mit ihnen teilt oder wenn es in einem
Projekt liegt, das sie sehen. Auf der Seite des Meetings legt der Eigentümer es in
ein Projekt oder übernimmt das vom Assistenten vorgeschlagene, auch für spätere
Meetings der Serie. Er teilt es mit Mitgliedern, zuerst den im Anruf erkannten, und
fügt Notizen hinzu, die der Assistent liest; Dateien und frühere Meetings werden
über die API angehängt. Das Dashboard-Widget
**Anstehende Meetings** zeigt die nächsten Anrufe und welche davon einen Bot
bekommen.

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
einem Aufgabenboard hinzugefügt wurden, bleiben dort, ebenso eine schon in einer
Unterhaltung gepostete Zusammenfassung. Der Bot muss den Anruf vorher verlassen
haben. Ein Teil, der nach dem Löschen neu entstand, etwa eine angeforderte
Zusammenfassung oder eine hinzugefügte Person, lässt sich wieder löschen.

Vor dem Löschen zeigt der Dialog, was anderswo bleibt: Aufgaben auf einem
Aufgabenboard, eine in einer Unterhaltung gepostete Zusammenfassung, ein mit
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
