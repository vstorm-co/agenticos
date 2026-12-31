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
        "bg": "Този бот не е наличен.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Questo bot non è disponibile.",
        "ro": "Acest bot nu este disponibil.",
    },
    "ask.channel_unreadable": {
        "en": "Could not read this channel. Try again.",
        "fr": "Impossible de lire ce salon. Réessayez.",
        "bg": "Каналът не можа да бъде прочетен. Опитайте отново.",
        "it": "Impossibile leggere questo canale. Riprova.",  # codespell:ignore impossibile
        "ro": "Canalul nu a putut fi citit. Încearcă din nou.",
    },
    "ask.not_posted": {
        "en": "Could not post your question. Try again.",
        "fr": "Impossible de publier votre question. Réessayez.",
        "bg": "Въпросът ви не можа да бъде публикуван. Опитайте отново.",
        "it": "Impossibile pubblicare la tua domanda. Riprova.",  # codespell:ignore impossibile
        "ro": "Întrebarea ta nu a putut fi publicată. Încearcă din nou.",
    },
    "command.start": {
        "en": "Welcome! I'm {bot}. How can I help you today?\n\nUse /help to see available commands.",
        "fr": (
            "Bienvenue ! Je suis {bot}. Comment puis-je vous aider ?\n\n"
            "Envoyez /help pour voir les commandes disponibles."
        ),
        "bg": "Добре дошли! Аз съм {bot}. С какво мога да ви помогна днес?\n\nИзползвайте /help, за да видите наличните команди.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Ciao! Sono {bot}. Come posso aiutarti oggi?\n\nUsa /help per vedere i comandi disponibili.",
        "ro": "Bun venit! Sunt {bot}. Cu ce te pot ajuta astăzi?\n\nFolosește /help pentru a vedea comenzile disponibile.",  # codespell:ignore te
    },
    "command.help": {
        "en": "Available commands:",
        "fr": "Commandes disponibles :",
        "bg": "Налични команди:",
        "it": "Comandi disponibili:",
        "ro": "Comenzi disponibile:",
    },
    "command.start.about": {
        "en": "Say hello",
        "fr": "Dire bonjour",
        "bg": "Поздрав към бота",
        "it": "Saluta",
        "ro": "Salută",
    },
    "command.agents.about": {
        "en": "Who answers here, and what it does",
        "fr": "Qui répond ici, et ce qu'il fait",
        "bg": "Кой отговаря тук и какво прави",
        "it": "Chi risponde qui e cosa fa",
        "ro": "Cine răspunde aici și ce face",
    },
    "command.new.about": {
        "en": "Start a new conversation",
        "fr": "Commencer une nouvelle conversation",
        "bg": "Започване на нов разговор",
        "it": "Inizia una nuova conversazione",
        "ro": "Începe o conversație nouă",
    },
    "command.status.about": {
        "en": "Show the state of your latest task in this thread",
        "fr": "Afficher l'état de votre dernière tâche dans ce fil",
        "bg": "Показване на състоянието на последната ви задача в тази нишка",
        "it": "Mostra lo stato della tua ultima attività in questo thread",
        "ro": "Arată starea ultimei tale sarcini din acest fir",
    },
    "command.stop.about": {
        "en": "Stop your active task before its next model request",
        "fr": "Arrêter votre tâche en cours avant sa prochaine requête au modèle",
        "bg": "Спиране на активната ви задача преди следващата заявка към модела",
        "it": "Ferma la tua attività attiva prima della prossima richiesta al modello",
        "ro": "Oprește sarcina activă înainte de următoarea cerere către model",
    },
    "command.link.about": {
        "en": "Connect your chat account to your account",
        "fr": "Relier votre compte de messagerie à votre compte",
        "bg": "Свързване на профила ви в чата с вашия акаунт",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Collega il tuo account di chat al tuo account",
        "ro": "Conectează contul de chat la contul tău",
    },
    "command.unlink.about": {
        "en": "Disconnect your account",
        "fr": "Délier votre compte",
        "bg": "Прекъсване на връзката с акаунта ви",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Scollega il tuo account",
        "ro": "Deconectează contul tău",
    },
    "command.help.about": {
        "en": "Show the commands",
        "fr": "Afficher les commandes",
        "bg": "Показване на командите",
        "it": "Mostra i comandi",
        "ro": "Arată comenzile",
    },
    "command.status.latest": {
        "en": "Your latest task in this thread: {status}.",
        "fr": "Votre dernière tâche dans ce fil : {status}.",
        "bg": "Последната ви задача в тази нишка: {status}.",
        "it": "La tua ultima attività in questo thread: {status}.",
        "ro": "Ultima ta sarcină din acest fir: {status}.",
    },
    "run.status.running": {
        "en": "running",
        "fr": "en cours",
        "bg": "изпълнява се",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "in corso",
        "ro": "în curs",
    },
    "run.status.completed": {
        "en": "completed",
        "fr": "terminée",
        "bg": "завършена",
        "it": "completata",
        "ro": "finalizată",
    },
    "run.status.failed": {
        "en": "failed",
        "fr": "en échec",
        "bg": "неуспешна",
        "it": "non riuscita",
        "ro": "eșuată",
    },
    "run.status.cancelled": {
        "en": "cancelled",
        "fr": "annulée",
        "bg": "отменена",
        "it": "annullata",
        "ro": "anulată",
    },
    "run.status.awaiting_approval": {
        "en": "waiting for approval",
        "fr": "en attente d'approbation",
        "bg": "чака одобрение",
        "it": "in attesa di approvazione",
        "ro": "în așteptarea aprobării",
    },
    "run.status.awaiting_answer": {
        "en": "waiting for an answer",
        "fr": "en attente d'une réponse",
        "bg": "чака отговор",
        "it": "in attesa di una risposta",
        "ro": "în așteptarea unui răspuns",
    },
    "run.status.budget_exceeded": {
        "en": "stopped (budget exceeded)",
        "fr": "arrêtée (budget dépassé)",
        "bg": "спряна (надхвърлен budget)",
        "it": "interrotta (budget superato)",
        "ro": "oprită (budget depășit)",
    },
    "run.status.guardrail_blocked": {
        "en": "blocked by a guardrail",
        "fr": "bloquée par un garde-fou",
        "bg": "блокирана от защитно правило",
        "it": "bloccata da un guardrail",
        "ro": "blocată de o regulă de siguranță",
    },
    "run.status.loop_stopped": {
        "en": "stopped (it was looping)",
        "fr": "arrêtée (elle tournait en boucle)",
        "bg": "спряна (въртеше се в кръг)",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "interrotta (in loop)",
        "ro": "oprită (se repeta în buclă)",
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
        "bg": "Заявено е спиране. Ще спра преди следващата заявка към модела. Действие, което вече се изпълнява, все пак може да приключи.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Interruzione richiesta. Mi fermerò prima della prossima richiesta al modello; un'azione già in corso potrebbe comunque terminare.",
        "ro": "Oprire solicitată. Mă voi opri înainte de următoarea cerere către model; o acțiune deja în curs se poate totuși încheia.",
    },
    "command.stop.not_running": {
        "en": "That task is {status}; it is not actively running.",
        "fr": "Cette tâche est {status} ; elle n'est pas en cours d'exécution.",
        "bg": "Задачата не се изпълнява в момента. Състояние: {status}.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Questa attività è {status}; non è attualmente in corso.",
        "ro": "Această sarcină este {status}; nu rulează activ.",  # codespell:ignore activ
    },
    "command.no_task": {
        "en": "You have no task in this thread.",
        "fr": "Vous n'avez aucune tâche dans ce fil.",
        "bg": "Нямате задача в тази нишка.",
        "it": "Non hai alcuna attività in questo thread.",
        "ro": "Nu ai nicio sarcină în acest fir.",
    },
    "command.agents.none": {
        "en": "No agent answers on this bot yet - ask an administrator to add one.",
        "fr": "Aucun agent ne répond encore sur ce bot - demandez à un administrateur d'en ajouter un.",
        "bg": "Все още никой agent не отговаря в този бот. Помолете администратор да добави agent.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Nessun agent risponde ancora su questo bot - chiedi a un amministratore di aggiungerne uno.",
        "ro": "Niciun agent nu răspunde încă pe acest bot - roagă un administrator să adauge unul.",
    },
    "command.agents.described": {
        "en": "I am {agent}: {description}\nAsk me anything, or send /new to start over.",
        "fr": (
            "Je suis {agent} : {description}\n"
            "Posez-moi votre question, ou envoyez /new pour recommencer."
        ),
        "bg": "Аз съм {agent}: {description}\nПитайте ме каквото искате или изпратете /new, за да започнем отначало.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Sono {agent}: {description}\nChiedimi quello che vuoi, oppure invia /new per ricominciare.",
        "ro": "Sunt {agent}: {description}\nÎntreabă-mă orice sau trimite /new pentru a o lua de la capăt.",
    },
    "command.agents.named": {
        "en": "I am {agent}.\nAsk me anything, or send /new to start over.",
        "fr": "Je suis {agent}.\nPosez-moi votre question, ou envoyez /new pour recommencer.",
        "bg": "Аз съм {agent}.\nПитайте ме каквото искате или изпратете /new, за да започнем отначало.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Sono {agent}.\nChiedimi quello che vuoi, oppure invia /new per ricominciare.",
        "ro": "Sunt {agent}.\nÎntreabă-mă orice sau trimite /new pentru a o lua de la capăt.",
    },
    "command.new": {
        "en": "New conversation started! How can I help you?",
        "fr": "Nouvelle conversation ! Comment puis-je vous aider ?",
        "bg": "Започнахме нов разговор! С какво мога да помогна?",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Nuova conversazione avviata! Come posso aiutarti?",
        "ro": "Conversație nouă începută! Cu ce te pot ajuta?",  # codespell:ignore te
    },
    "command.failed": {
        "en": "A system error occurred. Please try again later.",
        "fr": "Une erreur système s'est produite. Réessayez plus tard.",
        "bg": "Възникна системна грешка. Опитайте отново по-късно.",
        "it": "Si è verificato un errore di sistema. Riprova più tardi.",
        "ro": "A apărut o eroare de sistem. Încearcă din nou mai târziu.",  # codespell:ignore sistem
    },
    "command.unlinked": {
        "en": "Your account has been unlinked.",
        "fr": "Votre compte a été délié.",
        "bg": "Връзката с акаунта ви е прекъсната.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Il tuo account è stato scollegato.",
        "ro": "Contul tău a fost deconectat.",
    },
    "link.invitation": {
        "en": "Connect your account to start: {url}\n\nThe link is yours alone and expires shortly.",
        "fr": (
            "Reliez votre compte pour commencer : {url}\n\n"
            "Ce lien n'est valable que pour vous et expire bientôt."  # codespell:ignore lien
        ),
        "bg": "Свържете акаунта си, за да започнете: {url}\n\nВръзката е само за вас и скоро изтича.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Collega il tuo account per iniziare: {url}\n\nIl link è personale e scade tra poco.",
        "ro": "Conectează-ți contul pentru a începe: {url}\n\nLinkul este doar al tău și expiră în curând.",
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
        "bg": "За да свържете акаунта си, отворете директно съобщение с този бот и изпратете `link` (без наклонена черта). Отворете личната връзка за свързване, докато сте влезли в AgenticOS, след което се върнете тук и попитайте отново. Не публикувайте връзката за свързване в канал.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Per collegare il tuo account, apri un messaggio diretto con questo bot e invia `link` (senza barra). Apri il link di connessione privato dopo aver effettuato l'accesso ad AgenticOS, poi torna qui e rifai la domanda. Non pubblicare il link di connessione in un canale.",
        "ro": "Pentru a-ți conecta contul, deschide un mesaj direct cu acest bot și trimite `link` (fără bară oblică). Deschide linkul privat de conectare în timp ce ești autentificat în AgenticOS, apoi revino aici și întreabă din nou. Nu publica linkul de conectare într-un canal.",
    },
    "answer.needs_approval": {
        "en": "That needs approval before it can run - decide it here: {url}",
        "fr": "Cette action doit être approuvée avant de s'exécuter - décidez ici : {url}",
        "bg": "За изпълнението на това е нужно одобрение. Вземете решение тук: {url}",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Serve un'approvazione prima di procedere - decidi qui: {url}",
        "ro": "Această acțiune necesită aprobare înainte de a rula - decide aici: {url}",
    },
    "answer.needs_approval_of_run": {
        "en": "That needs approval before it can run: {url}",
        "fr": "Cette action doit être approuvée avant de s'exécuter : {url}",
        "bg": "За изпълнението на това е нужно одобрение: {url}",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Serve un'approvazione prima di procedere: {url}",
        "ro": "Această acțiune necesită aprobare înainte de a rula: {url}",
    },
    "answer.question": {
        "en": "I have a question for you before I go on.",
        "fr": "J'ai une question à vous poser avant de continuer.",
        "bg": "Преди да продължа, имам въпрос към вас.",
        "it": "Ho una domanda per te prima di continuare.",  # codespell:ignore te
        "ro": "Am o întrebare pentru tine înainte să continui.",
    },
    "answer.budget": {
        "en": "This assistant has reached its usage limit.",
        "fr": "Cet assistant a atteint sa limite d'utilisation.",  # codespell:ignore limite
        "bg": "Този асистент достигна лимита си за използване.",
        "it": "Questo assistente ha raggiunto il proprio limite di utilizzo.",  # codespell:ignore limite
        "ro": "Acest asistent și-a atins limita de utilizare.",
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
        "bg": "Повтарях едни и същи стъпки без напредък, затова спрях. Опитайте да попитате по друг начин.",
        "it": "Continuavo a ripetere gli stessi passaggi senza fare progressi, quindi mi sono fermato. Prova a formulare la richiesta in un altro modo.",
        "ro": "Repetam aceiași pași fără să avansez, așa că m-am oprit. Încearcă să formulezi cererea altfel.",
    },
    "answer.empty": {
        "en": "Sorry, I could not produce an answer to that. Please try again.",
        "fr": "Désolé, je n'ai pas pu produire de réponse. Réessayez.",
        "bg": "За съжаление не успях да съставя отговор. Опитайте отново.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Non sono riuscito a produrre una risposta. Riprova.",
        "ro": "Ne pare rău, nu am putut genera un răspuns. Încearcă din nou.",
    },
    "feedback.question": {
        "en": "Was this answer helpful? A linked AgenticOS account is required to rate.",
        "fr": "Cette réponse vous a-t-elle aidé ? Un compte AgenticOS relié est nécessaire pour noter.",
        "bg": "Беше ли полезен този отговор? За оценяване е нужен свързан акаунт в AgenticOS.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Questa risposta è stata utile? Per valutarla serve un account AgenticOS collegato.",
        "ro": "A fost util acest răspuns? Este necesar un cont AgenticOS conectat pentru a evalua.",
    },
    "feedback.helpful": {
        "en": "Helpful",
        "fr": "Utile",
        "bg": "Полезен",
        "it": "Utile",
        "ro": "Util",
    },
    "feedback.not_helpful": {
        "en": "Not helpful",
        "fr": "Pas utile",
        "bg": "Не е полезен",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Non utile",
        "ro": "Inutil",
    },
    "feedback.helpful.label": {
        "en": "This answer was helpful",
        "fr": "Cette réponse était utile",
        "bg": "Този отговор беше полезен",
        "it": "Questa risposta è stata utile",
        "ro": "Acest răspuns a fost util",
    },
    "feedback.not_helpful.label": {
        "en": "This answer was not helpful",
        "fr": "Cette réponse n'était pas utile",
        "bg": "Този отговор не беше полезен",
        "it": "Questa risposta non è stata utile",
        "ro": "Acest răspuns nu a fost util",
    },
    "feedback.thanks": {
        "en": "Thanks for rating this answer.",
        "fr": "Merci d'avoir noté cette réponse.",
        "bg": "Благодарим ви за оценката на отговора.",
        "it": "Grazie per aver valutato questa risposta.",
        "ro": "Mulțumim pentru evaluarea acestui răspuns.",
    },
    "feedback.what_was_wrong": {
        "en": "What was wrong?",
        "fr": "Quel était le problème ?",
        "bg": "Какво не беше наред?",
        "it": "Cosa non andava?",
        "ro": "Ce nu a mers bine?",
    },
    "feedback.tell_builders": {
        "en": "Tell the agent's builders",
        "fr": "Dites-le à l'équipe qui construit l'agent",
        "bg": "Пишете на авторите на agent-а",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Segnala ai builder",
        "ro": "Transmite echipei",
    },
    "feedback.comment_required": {
        "en": "Say what was wrong, or leave the card as it is.",
        "fr": "Dites ce qui n'allait pas, ou laissez la carte telle quelle.",
        "bg": "Напишете какво не беше наред или оставете картата както е.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Scrivi cosa non andava, oppure lascia la scheda così com'è.",
        "ro": "Spune ce nu a mers bine sau lasă cardul așa cum este.",
    },
    "feedback.send": {
        "en": "Send",
        "fr": "Envoyer",
        "bg": "Изпращане",
        "it": "Invia",
        "ro": "Trimite",
    },
    "feedback.skip": {
        "en": "Skip",
        "fr": "Passer",
        "bg": "Пропускане",
        "it": "Salta",
        "ro": "Omite",
    },
    "feedback.comment_kept": {
        "en": "Thanks - that goes to the agent's builders.",
        "fr": "Merci - c'est transmis à l'équipe qui construit l'agent.",
        "bg": "Благодарим. Коментарът ще стигне до авторите на agent-а.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Grazie - il messaggio va a chi sviluppa l'agent.",
        "ro": "Mulțumim - mesajul ajunge la cei care construiesc agentul.",
    },
    "feedback.comment_not_saved": {
        "en": "Your comment was not saved. A current thumbs-down is required.",
        "fr": "Votre commentaire n'a pas été enregistré. Il faut un pouce vers le bas actif.",
        "bg": "Коментарът ви не е запазен. Нужна е актуална отрицателна оценка.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Il tuo commento non è stato salvato. Serve un voto negativo attivo.",
        "ro": "Comentariul tău nu a fost salvat. Este necesară o evaluare negativă activă.",
    },
    "feedback.rating_saved": {
        "en": "Your rating was saved.",
        "fr": "Votre note a été enregistrée.",
        "bg": "Оценката ви е запазена.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "La tua valutazione è stata salvata.",
        "ro": "Evaluarea ta a fost salvată.",
    },
    "feedback.rating_not_saved": {
        "en": "Your rating was not saved. This answer is no longer available to rate.",
        "fr": "Votre note n'a pas été enregistrée. Cette réponse ne peut plus être notée.",
        "bg": "Оценката ви не е запазена. Този отговор вече не може да бъде оценяван.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "La tua valutazione non è stata salvata. Questa risposta non è più valutabile.",
        "ro": "Evaluarea ta nu a fost salvată. Acest răspuns nu mai poate fi evaluat.",
    },
    "feedback.no_comment": {
        "en": "There was no comment to keep.",
        "fr": "Il n'y avait aucun commentaire à enregistrer.",
        "bg": "Нямаше коментар за запазване.",
        "it": "Non c'era alcun commento da salvare.",
        "ro": "Nu a existat niciun comentariu de păstrat.",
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
        "bg": "Коментарът не можа да бъде запазен. Ако акаунтът ви в Discord още не е свързан, изпълнете /link и опитайте отново.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Impossibile salvare il commento. Se il tuo account Discord non è ancora collegato, esegui /link e riprova.",  # codespell:ignore impossibile
        "ro": "Comentariul nu a putut fi salvat. Dacă nu ți-ai conectat încă contul Discord, rulează /link și încearcă din nou.",
    },
    # What the message being written says while the agent works and there is
    # nothing to read yet (`live_reply`). A tool's line is `status.tool.<tool id>`,
    # named after what it does rather than the tool: "create_chart" is our
    # vocabulary, not the person's. A tool without one says `status.working`.
    "status.thinking": {
        "en": "is thinking…",
        "fr": "réfléchit…",
        "bg": "мисли…",
        "it": "sta pensando…",
        "ro": "se gândește…",
    },
    "status.on_it": {
        "en": "On it.",
        "fr": "Je m'en charge.",
        "bg": "Заемам се.",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Ci penso io.",
        "ro": "Mă ocup.",
    },
    "status.working": {
        "en": "Working on it…",
        "fr": "Je m'en occupe…",
        "bg": "Работя по въпроса…",
        "it": "Ci sto lavorando…",
        "ro": "Lucrez la asta…",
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
        "bg": "Обобщаване на по-ранните съобщения… Разговорът наближава лимита на контекста на модела.",
        "it": "Sto riassumendo i messaggi precedenti… La conversazione si sta avvicinando al limite di contesto del modello.",  # codespell:ignore limite
        "ro": "Rezum mesajele anterioare… Conversația se apropie de limita de context a modelului.",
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
        "bg": "По-ранните съобщения са обобщени",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Messaggi precedenti riassunti",
        "ro": "Mesajele anterioare au fost rezumate",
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
        "bg": "По-ранните съобщения не можаха да бъдат обобщени",
        "it": "Impossibile riassumere i messaggi precedenti",  # codespell:ignore impossibile
        "ro": "Mesajele anterioare nu au putut fi rezumate",
    },
    "status.preparing_answer": {
        "en": "Preparing the answer…",
        "fr": "Je prépare la réponse…",
        "bg": "Подготвяне на отговора…",
        "it": "Sto preparando la risposta…",
        "ro": "Pregătesc răspunsul…",
    },
    "status.elapsed": {
        "en": "{minutes}m {seconds}s · {steps} steps finished",
        "fr": "{minutes} min {seconds} s · {steps} étapes terminées",
        "bg": "{minutes} мин {seconds} сек · завършени стъпки: {steps}",
        "it": "{minutes} min {seconds} s · {steps} passaggi completati",
        "ro": "{minutes} min {seconds} s · {steps} pași finalizați",
    },
    "status.live_view": {
        "en": "Watch or take over",
        "fr": "Suivre ou prendre la main",
        "bg": "Наблюдение или поемане на управлението",
        "it": "Segui o prendi il controllo",
        "ro": "Urmărește sau preia controlul",
    },
    "status.needs_you": {
        "en": "Needs you: {detail}",
        "fr": "Action requise : {detail}",
        "bg": "Нужна е вашата намеса: {detail}",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Serve il tuo intervento: {detail}",
        "ro": "Are nevoie de tine: {detail}",
    },
    "status.browser_held": {
        "en": "{who} has the browser",
        "fr": "{who} a la main sur le navigateur",
        "bg": "{who} управлява браузъра",
        "it": "{who} ha il controllo del browser",
        "ro": "{who} controlează browserul",
    },
    "status.someone": {
        "en": "Someone",
        "fr": "Quelqu'un",
        "bg": "Някой",
        "it": "Qualcuno",
        "ro": "Cineva",
    },
    "status.tool.search_knowledge": {
        "en": "Looking through the knowledge base…",
        "fr": "Je consulte la base de connaissances…",
        "bg": "Търсене в базата знания…",
        "it": "Consulto la base di conoscenza…",
        "ro": "Caut în baza de cunoștințe…",
    },
    "status.tool.web_search": {
        "en": "Searching the web…",
        "fr": "Je cherche sur le web…",
        "bg": "Търсене в интернет…",
        "it": "Cerco sul web…",
        "ro": "Caut pe web…",
    },
    "status.tool.create_chart": {
        "en": "Drawing a chart…",
        "fr": "Je trace un graphique…",
        "bg": "Чертане на диаграма…",
        "it": "Disegno un grafico…",
        "ro": "Desenez un grafic…",  # codespell:ignore grafic
    },
    "status.tool.run_python": {
        "en": "Running some code…",
        "fr": "J'exécute du code…",
        "bg": "Изпълняване на код…",
        "it": "Eseguo del codice…",
        "ro": "Rulez cod…",
    },
    "status.tool.run_shell": {
        "en": "Running a command…",
        "fr": "J'exécute une commande…",
        "bg": "Изпълняване на команда…",
        "it": "Eseguo un comando…",  # codespell:ignore comando
        "ro": "Rulez o comandă…",
    },
    "status.tool.search_documents": {
        "en": "Looking through the documents…",
        "fr": "Je consulte les documents…",
        "bg": "Търсене в документите…",
        "it": "Cerco nei documenti…",
        "ro": "Caut în documente…",
    },
    "status.tool.read_document": {
        "en": "Reading a document…",
        "fr": "Je lis un document…",
        "bg": "Четене на документ…",
        "it": "Leggo un documento…",
        "ro": "Citesc un document…",
    },
    "status.tool.web_fetch": {
        "en": "Reading a web page…",
        "fr": "Je lis une page web…",
        "bg": "Четене на уеб страница…",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Leggo una pagina web…",
        "ro": "Citesc o pagină web…",
    },
    "status.tool.browse_web": {
        "en": "Browsing the web…",
        "fr": "Je navigue sur le web…",
        "bg": "Разглеждане на уеб сайтове…",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Navigo sul web…",
        "ro": "Navighez pe web…",
    },
    "status.tool.generate_image": {
        "en": "Drawing an image…",
        "fr": "Je crée une image…",
        "bg": "Създаване на изображение…",
        "it": "Creo un'immagine…",
        "ro": "Generez o imagine…",
    },
    "status.tool.generate_speech": {
        "en": "Recording the audio…",
        "fr": "J'enregistre l'audio…",
        "bg": "Записване на аудиото…",
        "it": "Registro l'audio…",
        "ro": "Înregistrez audio…",
    },
    "status.tool.generate_video": {
        "en": "Making the video…",
        "fr": "Je réalise la vidéo…",
        "bg": "Създаване на видеото…",
        "it": "Creo il video…",
        "ro": "Generez videoclipul…",
    },
    "status.tool.publish_artifact": {
        "en": "Building a page…",
        "fr": "Je construis une page…",
        "bg": "Изграждане на страница…",
        "it": "Costruisco una pagina…",
        "ro": "Construiesc o pagină…",
    },
    "status.tool.search_conversations": {
        "en": "Looking through earlier conversations…",
        "fr": "Je consulte les conversations précédentes…",
        "bg": "Търсене в по-ранните разговори…",
        "it": "Cerco nelle conversazioni precedenti…",
        "ro": "Caut în conversațiile anterioare…",
    },
    "status.tool.read_context": {
        "en": "Reading the background notes…",
        "fr": "Je lis les notes de contexte…",
        "bg": "Четене на бележките с контекст…",  # noqa: RUF001 - Bulgarian Cyrillic
        "it": "Leggo le note di contesto…",
        "ro": "Citesc notele de context…",
    },
    "status.tool.execute": {
        "en": "Running a command…",
        "fr": "J'exécute une commande…",
        "bg": "Изпълняване на команда…",
        "it": "Eseguo un comando…",  # codespell:ignore comando
        "ro": "Rulez o comandă…",
    },
    "status.tool.read_file": {
        "en": "Reading a file…",
        "fr": "Je lis un fichier…",
        "bg": "Четене на файл…",
        "it": "Leggo un file…",
        "ro": "Citesc un fișier…",
    },
    "status.tool.write_file": {
        "en": "Writing a file…",
        "fr": "J'écris un fichier…",
        "bg": "Записване на файл…",
        "it": "Scrivo un file…",
        "ro": "Scriu un fișier…",
    },
    "status.tool.edit_file": {
        "en": "Editing a file…",
        "fr": "Je modifie un fichier…",
        "bg": "Редактиране на файл…",
        "it": "Modifico un file…",
        "ro": "Editez un fișier…",
    },
    "status.tool.task": {
        "en": "Asking a specialist…",
        "fr": "Je consulte un spécialiste…",
        "bg": "Допитване до специалист…",
        "it": "Chiedo a uno specialista…",
        "ro": "Întreb un specialist…",
    },
    "status.tool.ask_user_question": {
        "en": "Preparing a question…",
        "fr": "Je prépare une question…",
        "bg": "Подготвяне на въпрос…",
        "it": "Preparo una domanda…",
        "ro": "Pregătesc o întrebare…",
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
