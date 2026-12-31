"""The morning briefing: what waited for a person overnight (#2301, #3959).

A finding nobody asked to hear at once waits for the person's morning - the
organization's days and hour, or an hour before their working hours, as the
nightly look keeps them. Each finding goes out in one briefing only.

With Daily briefing & suggestions on, the same message also tells them, once a
day and since the last one: how their routines, watches and schedules ended,
what waits for them - approvals, questions, runs that left a gated step for
them to finish - and how many things their agents newly remembered about them,
with where to undo any of it. Of these only counts leave the console: what was
remembered is personal, and a chat app is a third party.

The setting is on in a new organization before anyone chose the model its
suggestions run on. Until somebody does, whoever may choose it is told so once
a day - in the console, linking to the setting, and in the chat-app message -
even on a day with nothing else to say.

One notification says it in the console and one direct message from each
chat-app bot that knows them carries the text.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.memory_keys import person_owner_key
from app.core.permissions import Perm, role_has
from app.db.models.organization import OrganizationMember
from app.db.models.user import User
from app.repositories import (
    agent_run_repo,
    member_repo,
    organization_repo,
    suggestion_repo,
    user_repo,
)
from app.repositories import memory_claim as memory_claim_repo
from app.repositories.agent_run import Overnight
from app.repositories.member import BRIEFING_EVERY
from app.services.notifications import NotificationService
from app.services.proactive._welcome import direct_message

LISTED = 5
"""How many a direct message names before it says how many more."""

HEADING = {
    "en": "{count} new from your watches:",
    "pl": "Znaleziska z twoich obserwacji ({count}):",
    "de": "Neu aus Ihren Beobachtungen ({count}):",
    "tr": "Watch'larınızdan {count} yeni bulgu:",
    "fr": "{count} nouveautés de vos veilles :",
    "nl": "Nieuwe bevindingen van je bewakingen ({count}):",
    "pt": "{count} novas descobertas dos seus monitoramentos:",
    "uk": "Нові результати ваших спостережень ({count}):",
    "vi": "{count} phát hiện mới từ các mục theo dõi của bạn:",
    "zh-hans": "你的监视有 {count} 条新发现：",  # noqa: RUF001 - Chinese full-width punctuation
    "zh-hant": "你的監視有 {count} 條新發現：",  # noqa: RUF001 - Chinese full-width punctuation
    "bg": "Нови находки от вашите наблюдения ({count}):",
    "it": "Novità dai tuoi monitoraggi ({count}):",
    "ro": "Noutăți din monitorizările tale ({count}):",
}
MORE = {
    "en": "…and {count} more.",
    "pl": "…i jeszcze {count}.",
    "de": "…und {count} weitere.",
    "tr": "…ve {count} bulgu daha.",
    "fr": "…et {count} de plus.",
    "nl": "…en nog {count}.",
    "pt": "…e mais {count}.",
    "uk": "…і ще {count}.",  # noqa: RUF001 - Ukrainian Cyrillic
    "vi": "…và {count} mục nữa.",
    "zh-hans": "…还有 {count} 条。",
    "zh-hant": "…還有 {count} 條。",
    "bg": "…и още {count}.",
    "it": "…e altre {count}.",
    "ro": "…și încă {count}.",
}
OPEN = {
    "en": "All of it in your inbox: {url}",
    "pl": "Wszystko w twoim inboksie: {url}",
    "de": "Alles in Ihrem Posteingang: {url}",
    "tr": "Tümünü Inbox'ınızda görün: {url}",
    "fr": "Tout est dans votre boîte de réception : {url}",
    "nl": "Alles staat in je inbox: {url}",
    "pt": "Tudo na sua inbox: {url}",
    "uk": "Усі результати у вхідних: {url}",  # noqa: RUF001 - Ukrainian Cyrillic
    "vi": "Xem tất cả trong hộp thư của bạn: {url}",
    "zh-hans": "在收件箱中查看全部：{url}",  # noqa: RUF001 - Chinese full-width punctuation
    "zh-hant": "在收件匣中檢視全部：{url}",  # noqa: RUF001 - Chinese full-width punctuation
    "bg": "Всичко е във Входящи: {url}",  # noqa: RUF001 - Bulgarian Cyrillic
    "it": "Trovi tutto nella sezione In arrivo: {url}",
    "ro": "Toate sunt în Inbox-ul tău: {url}",
}


NEEDS_MODEL = {
    "en": "Suggestions are on but no model is chosen yet. Choose one: {url}",
    "pl": "Sugestie są włączone, ale nie wybrano jeszcze modelu. Wybierz go: {url}",
    "de": "Vorschläge sind an, aber noch ist kein Modell gewählt. Wählen Sie eines: {url}",  # codespell:ignore modell
    "tr": "Öneriler açık ama henüz model seçilmedi. Bir model seçin: {url}",
    "fr": "Les suggestions sont activées, mais aucun modèle n'est choisi. Choisissez-en un : {url}",
    "nl": "Suggesties staan aan, maar er is nog geen model gekozen. Kies er een: {url}",
    "pt": "As sugestões estão ativas, mas nenhum modelo foi escolhido. Escolha um: {url}",
    "uk": "Пропозиції увімкнено, але модель ще не вибрано. Виберіть її: {url}",
    "vi": "Gợi ý đã bật nhưng chưa chọn mô hình. Chọn một mô hình: {url}",
    "zh-hans": "建议功能已开启，但尚未选择模型。请选择一个：{url}",  # noqa: RUF001 - Chinese full-width punctuation
    "zh-hant": "建議功能已開啟，但尚未選擇模型。請選擇一個：{url}",  # noqa: RUF001 - Chinese full-width punctuation
    "bg": "Предложенията са включени, но още не е избран модел. Изберете модел: {url}",  # noqa: RUF001 - Bulgarian Cyrillic
    "it": "I suggerimenti sono attivi, ma non è ancora stato scelto un modello. Scegline uno: {url}",
    "ro": "Sugestiile sunt activate, dar nu a fost ales încă niciun model. Alege unul: {url}",  # codespell:ignore alege
}
"""Said to whoever may choose the suggestions' model, while there is none."""


class _Labels(NamedTuple):
    night: str
    finished: str
    failed: str
    budget: str
    waiting: str
    approvals: str
    questions: str
    held_back: str
    learned: str


LABELS = {
    "en": _Labels(
        "Overnight",
        "finished",
        "failed",
        "stopped by a budget",
        "Waiting for you",
        "approvals",
        "questions",
        "skipped a step that needed you",
        "New in your memory: {count}. Review or undo: {url}",
    ),
    "pl": _Labels(
        "W nocy",
        "zakończone",
        "nieudane",
        "zatrzymane przez budżet",
        "Czeka na ciebie",
        "zgody",
        "pytania",
        "pominęły krok wymagający ciebie",
        "Nowe w twojej pamięci: {count}. Przejrzyj lub cofnij: {url}",  # codespell:ignore nowe
    ),
    "de": _Labels(
        "Über Nacht",
        "abgeschlossen",
        "fehlgeschlagen",
        "vom Budget gestoppt",
        "Wartet auf Sie",
        "Freigaben",
        "Fragen",
        "einen Schritt ausgelassen, der Sie brauchte",
        "Neu in Ihrem Gedächtnis: {count}. Prüfen oder rückgängig machen: {url}",  # codespell:ignore oder
    ),
    "tr": _Labels(
        "Gece boyunca",
        "tamamlandı",
        "başarısız",
        "bütçe nedeniyle durdu",
        "Sizi bekleyenler",
        "onaylar",
        "sorular",
        "size gereken bir adımı atladı",
        "Hafızanızda yeni: {count}. İnceleyin veya geri alın: {url}",
    ),
    "fr": _Labels(
        "Cette nuit",
        "terminées",
        "échouées",
        "arrêtées par un budget",
        "En attente de vous",
        "approbations",
        "questions",
        "ont sauté une étape qui vous attendait",
        "Nouveau dans votre mémoire : {count}. Vérifier ou annuler : {url}",
    ),
    "nl": _Labels(
        "Vannacht",
        "voltooid",
        "mislukt",
        "gestopt door een budget",
        "Wacht op jou",
        "goedkeuringen",
        "vragen",
        "sloegen een stap over die jou nodig had",  # codespell:ignore stap
        "Nieuw in je geheugen: {count}. Bekijk of maak ongedaan: {url}",
    ),
    "pt": _Labels(
        "Durante a noite",
        "concluídas",
        "falharam",
        "paradas por um orçamento",
        "À sua espera",
        "aprovações",
        "perguntas",
        "pularam uma etapa que precisava de você",
        "Novo na sua memória: {count}. Revise ou desfaça: {url}",
    ),
    "uk": _Labels(
        "За ніч",  # noqa: RUF001 - Ukrainian Cyrillic
        "завершено",
        "невдало",
        "зупинено бюджетом",
        "Чекає на вас",
        "погодження",
        "запитання",
        "пропустили крок, що потребував вас",
        "Нове у вашій пам'яті: {count}. Переглянути або скасувати: {url}",  # noqa: RUF001
    ),
    "vi": _Labels(
        "Qua đêm",
        "hoàn tất",
        "thất bại",
        "dừng do ngân sách",
        "Đang chờ bạn",
        "phê duyệt",
        "câu hỏi",
        "đã bỏ qua một bước cần bạn",
        "Mới trong bộ nhớ của bạn: {count}. Xem lại hoặc hoàn tác: {url}",
    ),
    "zh-hans": _Labels(
        "夜间",
        "已完成",
        "失败",
        "因预算上限而停止",
        "等你处理",
        "审批",
        "问题",
        "跳过了需要你处理的一步",
        "记忆中的新内容：{count}。查看或撤销：{url}",  # noqa: RUF001 - Chinese full-width punctuation
    ),
    "zh-hant": _Labels(
        "夜間",
        "已完成",
        "失敗",
        "因預算上限而停止",
        "等你處理",
        "核准",
        "問題",
        "跳過了需要你處理的一步",
        "記憶中的新內容：{count}。檢視或撤銷：{url}",  # noqa: RUF001 - Chinese full-width punctuation
    ),
    "bg": _Labels(
        "През нощта",
        "завършени",
        "неуспешни",
        "спрени заради budget",
        "Чакат вас",
        "одобрения",
        "въпроси",
        "пропуснали стъпка, за която сте нужни вие",
        "Ново в паметта ви: {count}. Прегледайте или отменете: {url}",
    ),
    "it": _Labels(
        "Stanotte",
        "completati",
        "non riusciti",
        "fermati da un budget",
        "In tua attesa",
        "approvazioni",
        "domande",
        "hanno saltato un passaggio che richiedeva te",  # codespell:ignore te
        "Novità nella tua memoria: {count}. Controlla o annulla: {url}",
    ),
    "ro": _Labels(
        "Peste noapte",
        "finalizate",
        "eșuate",
        "oprite de o limită de budget",
        "Te așteaptă",  # codespell:ignore te
        "aprobări",
        "întrebări",
        "au sărit peste un pas care avea nevoie de tine",
        "Nou în memoria ta: {count}. Verifică sau anulează: {url}",
    ),
}
"""The day's sections, as `label: count` pairs so no language needs plurals."""


@dataclass(frozen=True)
class Day:
    """What a briefing says beyond the findings, since the last one (#3959)."""

    night: Overnight
    approvals: int
    questions: int
    learned: int
    needs_model: bool = False
    """No model is chosen for suggestions, and this person may choose one."""

    @property
    def waiting(self) -> int:
        return self.approvals + self.questions

    @property
    def problems(self) -> int:
        return self.night.failed + self.night.budget_stopped + self.night.held_back

    @property
    def counted(self) -> bool:
        """Whether there is any count to report."""
        return bool(self.night.finished or self.problems or self.waiting or self.learned)

    @property
    def empty(self) -> bool:
        return not (self.counted or self.needs_model)


def _counts(heading: str, pairs: list[tuple[str, int]]) -> list[str]:
    shown = [f"{label}: {count}" for label, count in pairs if count]
    return [f"{heading} - {', '.join(shown)}"] if shown else []


def _message(
    locale: str | None,
    titles: list[str],
    url: str,
    day: Day | None = None,
    memory_url: str = "",
    model_url: str = "",
) -> str:
    language = locale if locale in HEADING else "en"
    lines: list[str] = []
    if titles:
        lines.append(HEADING[language].replace("{count}", str(len(titles))))
        lines += [f"• {title}" for title in titles[:LISTED]]
        if len(titles) > LISTED:
            lines.append(MORE[language].replace("{count}", str(len(titles) - LISTED)))
    if day is not None:
        label = LABELS[language]
        night = day.night
        lines += _counts(
            label.night,
            [
                (label.finished, night.finished),
                (label.failed, night.failed),
                (label.budget, night.budget_stopped),
                # Nothing waits to be approved: the run went on without the step (#3959 review).
                (label.held_back, night.held_back),
            ],
        )
        lines += _counts(
            label.waiting,
            [
                (label.approvals, day.approvals),
                (label.questions, day.questions),
            ],
        )
        if day.learned:
            lines.append(
                label.learned.replace("{count}", str(day.learned)).replace("{url}", memory_url)
            )
        if day.needs_model:
            lines.append(NEEDS_MODEL[language].replace("{url}", model_url))
    lines.append(OPEN[language].replace("{url}", url))
    return "\n".join(lines)


def _assistant_path(organization_id: UUID) -> str:
    """Where the suggestions' model is chosen: the organization's AI & services tab."""
    return f"/orgs/{organization_id}/members?tab=assistant"


async def _day(
    db: AsyncSession, member: OrganizationMember, user: User, *, now: datetime
) -> Day | None:
    """The day's sections, or `None` when this person is not due one."""
    organization = await organization_repo.get_by_id(db, member.organization_id)
    if organization is None or not organization.proactive_enabled or user.proactive_opt_out:
        return None
    if member.briefed_at is not None and now - member.briefed_at < BRIEFING_EVERY:
        return None
    since = member.briefed_at or now - BRIEFING_EVERY
    scope = {"organization_id": member.organization_id, "user_id": user.id}
    return Day(
        night=await agent_run_repo.overnight(db, **scope, since=since),
        approvals=await agent_run_repo.count_pending_approval_runs(db, **scope),
        questions=await agent_run_repo.count_unanswered_runs(db, **scope),
        learned=await memory_claim_repo.count_learned(
            db,
            organization_id=member.organization_id,
            scope_key=person_owner_key(user.id),
            since=since,
        ),
        needs_model=organization.proactive_model_profile_id is None
        and role_has(member.role, Perm.BUDGETS_MANAGE),
    )


async def brief(db: AsyncSession, organization_id: UUID, user_id: UUID, *, now: datetime) -> int:
    """Send one person their briefing, if anything waits. Returns how many things it reported."""
    user = await user_repo.get_by_id(db, user_id)
    if user is None or not user.is_active:
        return 0
    member = await member_repo.get_active(db, organization_id=organization_id, user_id=user_id)
    if member is None:
        return 0
    findings = await suggestion_repo.unbriefed_findings(
        db, organization_id=organization_id, user_id=user_id
    )
    day = await _day(db, member, user, now=now)
    if day is not None:
        # Looked at, whatever it found: the sweep passes this hour more than once.
        await member_repo.mark_briefed(db, member, at=now)
        if day.empty:
            day = None
    if not findings and day is None:
        return 0
    notifications = NotificationService(db)
    if findings or (day is not None and day.counted):
        await notifications.briefing(
            organization_id=organization_id,
            user_id=user_id,
            count=len(findings),
            now=now,
            finished=0 if day is None else day.night.finished,
            waiting=0 if day is None else day.waiting,
            problems=0 if day is None else day.problems,
            learned=0 if day is None else day.learned,
        )
    if day is not None and day.needs_model:
        await notifications.briefing_needs_model(
            organization_id=organization_id, user_id=user_id, now=now
        )
    text = _message(
        user.locale,
        [finding.title for finding in findings],
        f"{settings.FRONTEND_URL}/inbox",
        day,
        f"{settings.FRONTEND_URL}/settings/memory",
        f"{settings.FRONTEND_URL}{_assistant_path(organization_id)}",
    )
    await direct_message(db, organization_id, user.email, lambda _bot: text)
    if findings:
        await suggestion_repo.mark_briefed(
            db, suggestion_ids=[finding.id for finding in findings], at=now
        )
    reported = len(findings)
    if day is not None:
        reported += day.night.finished + day.problems + day.waiting + day.learned
    return reported
