"""What a channel bot says around an answer, in the language of whoever it says it to.

The agent already answers in the person's language: the model writes it. The words
the platform layer adds around that answer - the rating card, `/help`, the link
invitation, an apology for an empty answer - were English for everybody, so a team
working in French read a French answer framed by English buttons.

**Which language.** The linked member's console language (`users.locale`), the
choice the welcome direct message already reads; else the language the platform
reported for the sender, where an adapter passes one on (Discord's interaction
`locale`); else English.

**One catalog, English required.** Every phrase has its English text, and a
translation is looked up phrase by phrase: one the catalog lacks falls back to
English, as a console string missing from a locale's catalog does. A phrase is
written once with its placeholders, and `tests/test_channel_i18n.py` holds every
translation to the same placeholders as the English.

Only what the person in the chat reads belongs here. What the model reads (tool
results, prompt parts) stays English - the model answers in the person's language
regardless - and what an operator reads in the console is the console's to translate.
"""

from typing import get_args
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.channel_bot import ChannelBot
from app.repositories import channel_identity_repo, user_repo
from app.schemas.user import ConsoleLocale
from app.services.channels.identity_scope import identity_scope

DEFAULT_LOCALE: ConsoleLocale = "en"

LOCALES: frozenset[str] = frozenset(get_args(ConsoleLocale))
"""The console's languages - a channel phrase can be translated into any of them."""

PHRASES: dict[str, dict[str, str]] = {
    "bot.unavailable": {
        "en": "This bot is not available.",
        "fr": "Ce bot n'est pas disponible.",
        "it": "Questo bot non è disponibile.",
    },
    "ask.channel_unreadable": {
        "en": "Could not read this channel. Try again.",
        "fr": "Impossible de lire ce salon. Réessayez.",
        "it": "Impossibile leggere questo canale. Riprova.",  # codespell:ignore impossibile
    },
    "ask.not_posted": {
        "en": "Could not post your question. Try again.",
        "fr": "Impossible de publier votre question. Réessayez.",
        "it": "Impossibile pubblicare la tua domanda. Riprova.",  # codespell:ignore impossibile
    },
    "command.start": {
        "en": "Welcome! I'm {bot}. How can I help you today?\n\nUse /help to see available commands.",
        "fr": (
            "Bienvenue ! Je suis {bot}. Comment puis-je vous aider ?\n\n"
            "Envoyez /help pour voir les commandes disponibles."
        ),
        "it": "Ciao! Sono {bot}. Come posso aiutarti oggi?\n\nUsa /help per vedere i comandi disponibili.",
    },
    "command.help": {
        "en": "Available commands:",
        "fr": "Commandes disponibles :",
        "it": "Comandi disponibili:",
    },
    "command.start.about": {
        "en": "Say hello",
        "fr": "Dire bonjour",
        "it": "Saluta",
    },
    "command.agents.about": {
        "en": "Who answers here, and what it does",
        "fr": "Qui répond ici, et ce qu'il fait",
        "it": "Chi risponde qui e cosa fa",
    },
    "command.new.about": {
        "en": "Start a new conversation",
        "fr": "Commencer une nouvelle conversation",
        "it": "Inizia una nuova conversazione",
    },
    "command.status.about": {
        "en": "Show the state of your latest task in this thread",
        "fr": "Afficher l'état de votre dernière tâche dans ce fil",
        "it": "Mostra lo stato della tua ultima attività in questo thread",
    },
    "command.stop.about": {
        "en": "Stop your active task before its next model request",
        "fr": "Arrêter votre tâche en cours avant sa prochaine requête au modèle",
        "it": "Ferma la tua attività attiva prima della prossima richiesta al modello",
    },
    "command.link.about": {
        "en": "Connect your chat account to your account",
        "fr": "Relier votre compte de messagerie à votre compte",
        "it": "Collega il tuo account di chat al tuo account",
    },
    "command.unlink.about": {
        "en": "Disconnect your account",
        "fr": "Délier votre compte",
        "it": "Scollega il tuo account",
    },
    "command.help.about": {
        "en": "Show the commands",
        "fr": "Afficher les commandes",
        "it": "Mostra i comandi",
    },
    "command.status.latest": {
        "en": "Your latest task in this thread: {status}.",
        "fr": "Votre dernière tâche dans ce fil : {status}.",
        "it": "La tua ultima attività in questo thread: {status}.",
    },
    "run.status.running": {
        "en": "running",
        "fr": "en cours",
        "it": "in corso",
    },
    "run.status.completed": {
        "en": "completed",
        "fr": "terminée",
        "it": "completata",
    },
    "run.status.failed": {
        "en": "failed",
        "fr": "en échec",
        "it": "non riuscita",
    },
    "run.status.cancelled": {
        "en": "cancelled",
        "fr": "annulée",
        "it": "annullata",
    },
    "run.status.awaiting_approval": {
        "en": "waiting for approval",
        "fr": "en attente d'approbation",
        "it": "in attesa di approvazione",
    },
    "run.status.awaiting_answer": {
        "en": "waiting for an answer",
        "fr": "en attente d'une réponse",
        "it": "in attesa di una risposta",
    },
    "run.status.budget_exceeded": {
        "en": "stopped (budget exceeded)",
        "fr": "arrêtée (budget dépassé)",
        "it": "interrotta (budget superato)",
    },
    "run.status.guardrail_blocked": {
        "en": "blocked by a guardrail",
        "fr": "bloquée par un garde-fou",
        "it": "bloccata da un guardrail",
    },
    "run.status.loop_stopped": {
        "en": "stopped (it was looping)",
        "fr": "arrêtée (elle tournait en boucle)",
        "it": "interrotta (in loop)",
    },
    "command.stop.requested": {
        "en": (
            "Stop requested. I will stop before the next model request; "
            "an action already in progress may still finish."
        ),
        "fr": (
            "Arrêt demandé. Je m'arrêterai avant la prochaine requête au modèle ; "
            "une action déjà en cours peut encore se terminer."
        ),
        "it": "Interruzione richiesta. Mi fermerò prima della prossima richiesta al modello; un'azione già in corso potrebbe comunque terminare.",
    },
    "command.stop.not_running": {
        "en": "That task is {status}; it is not actively running.",
        "fr": "Cette tâche est {status} ; elle n'est pas en cours d'exécution.",
        "it": "Questa attività è {status}; non è attualmente in corso.",
    },
    "command.no_task": {
        "en": "You have no task in this thread.",
        "fr": "Vous n'avez aucune tâche dans ce fil.",
        "it": "Non hai alcuna attività in questo thread.",
    },
    "command.agents.none": {
        "en": "No agent answers on this bot yet - ask an administrator to add one.",
        "fr": "Aucun agent ne répond encore sur ce bot - demandez à un administrateur d'en ajouter un.",
        "it": "Nessun agent risponde ancora su questo bot - chiedi a un amministratore di aggiungerne uno.",
    },
    "command.agents.described": {
        "en": "I am {agent}: {description}\nAsk me anything, or send /new to start over.",
        "fr": (
            "Je suis {agent} : {description}\n"
            "Posez-moi votre question, ou envoyez /new pour recommencer."
        ),
        "it": "Sono {agent}: {description}\nChiedimi quello che vuoi, oppure invia /new per ricominciare.",
    },
    "command.agents.named": {
        "en": "I am {agent}.\nAsk me anything, or send /new to start over.",
        "fr": "Je suis {agent}.\nPosez-moi votre question, ou envoyez /new pour recommencer.",
        "it": "Sono {agent}.\nChiedimi quello che vuoi, oppure invia /new per ricominciare.",
    },
    "command.new": {
        "en": "New conversation started! How can I help you?",
        "fr": "Nouvelle conversation ! Comment puis-je vous aider ?",
        "it": "Nuova conversazione avviata! Come posso aiutarti?",
    },
    "command.failed": {
        "en": "A system error occurred. Please try again later.",
        "fr": "Une erreur système s'est produite. Réessayez plus tard.",
        "it": "Si è verificato un errore di sistema. Riprova più tardi.",
    },
    "command.unlinked": {
        "en": "Your account has been unlinked.",
        "fr": "Votre compte a été délié.",
        "it": "Il tuo account è stato scollegato.",
    },
    "link.invitation": {
        "en": "Connect your account to start: {url}\n\nThe link is yours alone and expires shortly.",
        "fr": (
            "Reliez votre compte pour commencer : {url}\n\n"
            "Ce lien n'est valable que pour vous et expire bientôt."  # codespell:ignore lien
        ),
        "it": "Collega il tuo account per iniziare: {url}\n\nIl link è personale e scade tra poco.",
    },
    "link.instruction": {
        "en": (
            "To connect your account, open a direct message with this bot and send `link` "
            "(without a slash). Open the private connection link while signed in to AgenticOS, "
            "then return here and ask again. Do not post the connection link in a channel."
        ),
        "fr": (
            "Pour relier votre compte, ouvrez une conversation privée avec ce bot et envoyez "
            "`link` (sans barre oblique). Ouvrez le lien de connexion privé en étant connecté "  # codespell:ignore lien
            "à AgenticOS, puis revenez ici et reposez votre question. Ne publiez pas ce lien "  # codespell:ignore lien
            "dans un canal."
        ),
        "it": "Per collegare il tuo account, apri un messaggio diretto con questo bot e invia `link` (senza barra). Apri il link di connessione privato dopo aver effettuato l'accesso ad AgenticOS, poi torna qui e rifai la domanda. Non pubblicare il link di connessione in un canale.",
    },
    "answer.needs_approval": {
        "en": "That needs approval before it can run - decide it here: {url}",
        "fr": "Cette action doit être approuvée avant de s'exécuter - décidez ici : {url}",
        "it": "Serve un'approvazione prima di procedere - decidi qui: {url}",
    },
    "answer.needs_approval_of_run": {
        "en": "That needs approval before it can run: {url}",
        "fr": "Cette action doit être approuvée avant de s'exécuter : {url}",
        "it": "Serve un'approvazione prima di procedere: {url}",
    },
    "answer.question": {
        "en": "I have a question for you before I go on.",
        "fr": "J'ai une question à vous poser avant de continuer.",
        "it": "Ho una domanda per te prima di continuare.",  # codespell:ignore te
    },
    "answer.budget": {
        "en": "This assistant has reached its usage limit.",
        "fr": "Cet assistant a atteint sa limite d'utilisation.",  # codespell:ignore limite
        "it": "Questo assistente ha raggiunto il proprio limite di utilizzo.",  # codespell:ignore limite
    },
    "answer.loop": {
        "en": (
            "I kept repeating the same steps without getting anywhere, so I stopped. "
            "Try asking in a different way."
        ),
        "fr": (
            "Je répétais les mêmes étapes sans avancer, alors je me suis arrêté. "
            "Essayez de formuler la demande autrement."
        ),
        "it": "Continuavo a ripetere gli stessi passaggi senza fare progressi, quindi mi sono fermato. Prova a formulare la richiesta in un altro modo.",
    },
    "answer.empty": {
        "en": "Sorry, I could not produce an answer to that. Please try again.",
        "fr": "Désolé, je n'ai pas pu produire de réponse. Réessayez.",
        "it": "Non sono riuscito a produrre una risposta. Riprova.",
    },
    "feedback.question": {
        "en": "Was this answer helpful? A linked AgenticOS account is required to rate.",
        "fr": "Cette réponse vous a-t-elle aidé ? Un compte AgenticOS relié est nécessaire pour noter.",
        "it": "Questa risposta è stata utile? Per valutarla serve un account AgenticOS collegato.",
    },
    "feedback.helpful": {
        "en": "Helpful",
        "fr": "Utile",
        "it": "Utile",
    },
    "feedback.not_helpful": {
        "en": "Not helpful",
        "fr": "Pas utile",
        "it": "Non utile",
    },
    "feedback.helpful.label": {
        "en": "This answer was helpful",
        "fr": "Cette réponse était utile",
        "it": "Questa risposta è stata utile",
    },
    "feedback.not_helpful.label": {
        "en": "This answer was not helpful",
        "fr": "Cette réponse n'était pas utile",
        "it": "Questa risposta non è stata utile",
    },
    "feedback.thanks": {
        "en": "Thanks for rating this answer.",
        "fr": "Merci d'avoir noté cette réponse.",
        "it": "Grazie per aver valutato questa risposta.",
    },
    "feedback.what_was_wrong": {
        "en": "What was wrong?",
        "fr": "Quel était le problème ?",
        "it": "Cosa non andava?",
    },
    "feedback.tell_builders": {
        "en": "Tell the agent's builders",
        "fr": "Dites-le à l'équipe qui construit l'agent",
        "it": "Segnala ai builder",
    },
    "feedback.comment_required": {
        "en": "Say what was wrong, or leave the card as it is.",
        "fr": "Dites ce qui n'allait pas, ou laissez la carte telle quelle.",
        "it": "Scrivi cosa non andava, oppure lascia la scheda così com'è.",
    },
    "feedback.send": {
        "en": "Send",
        "fr": "Envoyer",
        "it": "Invia",
    },
    "feedback.skip": {
        "en": "Skip",
        "fr": "Passer",
        "it": "Salta",
    },
    "feedback.comment_kept": {
        "en": "Thanks - that goes to the agent's builders.",
        "fr": "Merci - c'est transmis à l'équipe qui construit l'agent.",
        "it": "Grazie - il messaggio va a chi sviluppa l'agent.",
    },
    "feedback.comment_not_saved": {
        "en": "Your comment was not saved. A current thumbs-down is required.",
        "fr": "Votre commentaire n'a pas été enregistré. Il faut un pouce vers le bas actif.",
        "it": "Il tuo commento non è stato salvato. Serve un voto negativo attivo.",
    },
    "feedback.rating_saved": {
        "en": "Your rating was saved.",
        "fr": "Votre note a été enregistrée.",
        "it": "La tua valutazione è stata salvata.",
    },
    "feedback.rating_not_saved": {
        "en": "Your rating was not saved. This answer is no longer available to rate.",
        "fr": "Votre note n'a pas été enregistrée. Cette réponse ne peut plus être notée.",
        "it": "La tua valutazione non è stata salvata. Questa risposta non è più valutabile.",
    },
    "feedback.no_comment": {
        "en": "There was no comment to keep.",
        "fr": "Il n'y avait aucun commentaire à enregistrer.",
        "it": "Non c'era alcun commento da salvare.",
    },
    "feedback.comment_not_kept_discord": {
        "en": (
            "That comment could not be kept. If your Discord account is not linked yet, "
            "run /link and try again."
        ),
        "fr": (
            "Ce commentaire n'a pas pu être enregistré. Si votre compte Discord n'est pas "
            "encore relié, lancez /link et réessayez."
        ),
        "it": "Impossibile salvare il commento. Se il tuo account Discord non è ancora collegato, esegui /link e riprova.",  # codespell:ignore impossibile
    },
    # What the message being written says while the agent works and there is
    # nothing to read yet (`live_reply`). A tool's line is `status.tool.<tool id>`,
    # named after what it does rather than the tool: "create_chart" is our
    # vocabulary, not the person's. A tool without one says `status.working`.
    "status.thinking": {
        "en": "is thinking…",
        "fr": "réfléchit…",
        "it": "sta pensando…",
    },
    "status.on_it": {
        "en": "On it.",
        "fr": "Je m'en charge.",
        "it": "Ci penso io.",
    },
    "status.working": {
        "en": "Working on it…",
        "fr": "Je m'en occupe…",
        "it": "Ci sto lavorando…",
    },
    "status.summarising": {
        "en": "Summarising earlier messages… The conversation is approaching the model's context limit.",
        "pl": "Podsumowuję wcześniejsze wiadomości… Rozmowa zbliża się do limitu kontekstu modelu.",
        "fr": "Résumé des messages précédents en cours… La conversation approche de la limite de contexte du modèle.",  # codespell:ignore approche,limite
        "de": "Ältere Nachrichten werden zusammengefasst… Das Gespräch nähert sich dem Kontextlimit.",
        "nl": "Eerdere berichten worden samengevat… Het gesprek nadert de contextlimiet van het model.",
        "pt": "Resumindo mensagens anteriores… A conversa está chegando ao limite de contexto do modelo.",  # codespell:ignore limite
        "tr": "Önceki mesajlar özetleniyor… Sohbet, modelin bağlam sınırına yaklaşıyor.",  # codespell:ignore modelin
        "uk": "Підсумовую попередні повідомлення… Розмова наближається до межі контексту моделі.",
        "vi": "Đang tóm tắt các tin nhắn trước… Cuộc trò chuyện sắp đạt giới hạn ngữ cảnh của mô hình.",
        "it": "Sto riassumendo i messaggi precedenti… La conversazione si sta avvicinando al limite di contesto del modello.",  # codespell:ignore limite
    },
    "status.summarised": {
        "en": "Earlier messages summarised",
        "pl": "Podsumowano wcześniejsze wiadomości",
        "fr": "Messages précédents résumés",
        "de": "Ältere Nachrichten zusammengefasst",
        "nl": "Eerdere berichten samengevat",
        "pt": "Mensagens anteriores resumidas",
        "tr": "Önceki mesajlar özetlendi",
        "uk": "Попередні повідомлення підсумовано",
        "vi": "Đã tóm tắt các tin nhắn trước",
        "it": "Messaggi precedenti riassunti",
    },
    "status.summary_failed": {
        "en": "Couldn't summarise earlier messages",
        "pl": "Nie udało się podsumować wcześniejszych wiadomości",
        "fr": "Impossible de résumer les messages précédents",
        "de": "Ältere Nachrichten konnten nicht zusammengefasst werden",
        "nl": "Eerdere berichten konden niet worden samengevat",
        "pt": "Não foi possível resumir as mensagens anteriores",
        "tr": "Önceki mesajlar özetlenemedi",
        "uk": "Підсумок попередніх повідомлень створити не вдалося",
        "vi": "Không thể tóm tắt các tin nhắn trước",
        "it": "Impossibile riassumere i messaggi precedenti",  # codespell:ignore impossibile
    },
    "status.preparing_answer": {
        "en": "Preparing the answer…",
        "fr": "Je prépare la réponse…",
        "it": "Sto preparando la risposta…",
    },
    "status.elapsed": {
        "en": "{minutes}m {seconds}s · {steps} steps finished",
        "fr": "{minutes} min {seconds} s · {steps} étapes terminées",
        "it": "{minutes} min {seconds} s · {steps} passaggi completati",
    },
    "status.live_view": {
        "en": "Watch or take over",
        "fr": "Suivre ou prendre la main",
        "it": "Segui o prendi il controllo",
    },
    "status.needs_you": {
        "en": "Needs you: {detail}",
        "fr": "Action requise : {detail}",
        "it": "Serve il tuo intervento: {detail}",
    },
    "status.browser_held": {
        "en": "{who} has the browser",
        "fr": "{who} a la main sur le navigateur",
        "it": "{who} ha il controllo del browser",
    },
    "status.someone": {
        "en": "Someone",
        "fr": "Quelqu'un",
        "it": "Qualcuno",
    },
    "status.tool.search_knowledge": {
        "en": "Looking through the knowledge base…",
        "fr": "Je consulte la base de connaissances…",
        "it": "Consulto la base di conoscenza…",
    },
    "status.tool.web_search": {
        "en": "Searching the web…",
        "fr": "Je cherche sur le web…",
        "it": "Cerco sul web…",
    },
    "status.tool.create_chart": {
        "en": "Drawing a chart…",
        "fr": "Je trace un graphique…",
        "it": "Disegno un grafico…",
    },
    "status.tool.run_python": {
        "en": "Running some code…",
        "fr": "J'exécute du code…",
        "it": "Eseguo del codice…",
    },
    "status.tool.run_shell": {
        "en": "Running a command…",
        "fr": "J'exécute une commande…",
        "it": "Eseguo un comando…",  # codespell:ignore comando
    },
    "status.tool.search_documents": {
        "en": "Looking through the documents…",
        "fr": "Je consulte les documents…",
        "it": "Cerco nei documenti…",
    },
    "status.tool.read_document": {
        "en": "Reading a document…",
        "fr": "Je lis un document…",
        "it": "Leggo un documento…",
    },
    "status.tool.web_fetch": {
        "en": "Reading a web page…",
        "fr": "Je lis une page web…",
        "it": "Leggo una pagina web…",
    },
    "status.tool.browse_web": {
        "en": "Browsing the web…",
        "fr": "Je navigue sur le web…",
        "it": "Navigo sul web…",
    },
    "status.tool.generate_image": {
        "en": "Drawing an image…",
        "fr": "Je crée une image…",
        "it": "Creo un'immagine…",
    },
    "status.tool.generate_speech": {
        "en": "Recording the audio…",
        "fr": "J'enregistre l'audio…",
        "it": "Registro l'audio…",
    },
    "status.tool.generate_video": {
        "en": "Making the video…",
        "fr": "Je réalise la vidéo…",
        "it": "Creo il video…",
    },
    "status.tool.publish_artifact": {
        "en": "Building a page…",
        "fr": "Je construis une page…",
        "it": "Costruisco una pagina…",
    },
    "status.tool.search_conversations": {
        "en": "Looking through earlier conversations…",
        "fr": "Je consulte les conversations précédentes…",
        "it": "Cerco nelle conversazioni precedenti…",
    },
    "status.tool.read_context": {
        "en": "Reading the background notes…",
        "fr": "Je lis les notes de contexte…",
        "it": "Leggo le note di contesto…",
    },
    "status.tool.execute": {
        "en": "Running a command…",
        "fr": "J'exécute une commande…",
        "it": "Eseguo un comando…",  # codespell:ignore comando
    },
    "status.tool.read_file": {
        "en": "Reading a file…",
        "fr": "Je lis un fichier…",
        "it": "Leggo un file…",
    },
    "status.tool.write_file": {
        "en": "Writing a file…",
        "fr": "J'écris un fichier…",
        "it": "Scrivo un file…",
    },
    "status.tool.edit_file": {
        "en": "Editing a file…",
        "fr": "Je modifie un fichier…",
        "it": "Modifico un file…",
    },
    "status.tool.task": {
        "en": "Asking a specialist…",
        "fr": "Je consulte un spécialiste…",
        "it": "Chiedo a uno specialista…",
    },
    "status.tool.ask_user_question": {
        "en": "Preparing a question…",
        "fr": "Je prépare une question…",
        "it": "Preparo una domanda…",
    },
}


def locale_or_default(locale: str | None) -> str:
    """A console language from what a person or a platform stated, else English.

    Takes a region-tagged tag as platforms send it (`fr-FR`, `pt_BR`) by its language.
    """
    if not locale:
        return DEFAULT_LOCALE
    language = locale.replace("_", "-").split("-", 1)[0].lower()
    return language if language in LOCALES else DEFAULT_LOCALE


def phrase(key: str, locale: str | None = None, **params: str) -> str:
    """A catalog phrase in `locale`, or in English where it is not translated.

    An unknown key raises `KeyError`: it is a typo in this repository, not a
    phrase a translator has yet to reach.
    """
    texts = PHRASES[key]
    template = texts.get(locale_or_default(locale)) or texts[DEFAULT_LOCALE]
    return template.format(**params) if params else template


async def member_locale(db: AsyncSession, user_id: UUID | None, reported: str | None = None) -> str:
    """The language a linked member chose for the console, else `reported`, else English."""
    user = await user_repo.get_by_id(db, user_id) if user_id is not None else None
    if user is not None and user.locale:
        return locale_or_default(user.locale)
    return locale_or_default(reported)


async def sender_locale(
    db: AsyncSession,
    bot: ChannelBot,
    platform: str,
    platform_user_id: str,
    reported: str | None = None,
) -> str:
    """The language of a chat account's linked member, else `reported`, else English.

    For a button press or a form, which arrives without the identity a message
    resolves: only the language is read, so no membership is required.
    """
    identity = (
        await channel_identity_repo.get_by_platform_user(
            db, platform, platform_user_id, **identity_scope(bot)
        )
        if platform_user_id
        else None
    )
    return await member_locale(db, identity.user_id if identity is not None else None, reported)
