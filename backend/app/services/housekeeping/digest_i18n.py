"""The weekly digest email in the language of whoever reads it.

**Which language.** The reader's console language (`users.locale`), read when the
digest is written; else English. The inbox needs none of this: the console words
the notification itself.

**Where the words come from.** A reason and a type are worded exactly as the
console words them - `housekeeping.reasons` and the dashboard card's
`dashboard.widgets.housekeeping.typeNames` - copied here because the email is
rendered by the backend, and `tests/test_housekeeping_digest_i18n.py` holds the
copies equal to the console's catalogs. The email's own sentences are in
`PHRASES`. Every string is an ICU message as the console writes them, so a
translation reads the same in both places; `format_message` renders the subset
they use: `{name}` and `{name, plural, …}` with `#`.

**One catalog, English required.** A phrase a locale lacks falls back to English,
as a console string missing from a locale's catalog does.
"""

from collections.abc import Mapping
from typing import get_args

from pydantic import JsonValue

from app.schemas.user import ConsoleLocale

DEFAULT_LOCALE: ConsoleLocale = "en"

LOCALES: frozenset[str] = frozenset(get_args(ConsoleLocale))


def locale_of(value: str | None) -> ConsoleLocale:
    """The console language a stored preference names, or English."""
    for locale in get_args(ConsoleLocale):
        if value == locale:
            return locale
    return DEFAULT_LOCALE


def plural_category(locale: str, count: int) -> str:
    """The CLDR plural category of a whole number, as `Intl.PluralRules` gives it."""
    n = abs(count)
    if locale in ("vi", "zh-hans", "zh-hant"):
        return "other"
    if locale in ("fr", "pt"):
        return "one" if n in (0, 1) else "other"
    if locale in ("pl", "uk"):
        if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
            return "few"
        if locale == "pl" and n == 1:
            return "one"
        if locale == "uk" and n % 10 == 1 and n % 100 != 11:
            return "one"
        return "many"
    return "one" if n == 1 else "other"


def _closing(pattern: str, start: int) -> int:
    depth = 0
    for index in range(start, len(pattern)):
        if pattern[index] == "{":
            depth += 1
        elif pattern[index] == "}":
            depth -= 1
            if depth == 0:
                return index
    raise ValueError(f"Unbalanced braces in {pattern!r}")


def _branches(options: str) -> dict[str, str]:
    branches: dict[str, str] = {}
    index = 0
    while index < len(options):
        if options[index].isspace():
            index += 1
            continue
        opening = options.index("{", index)
        end = _closing(options, opening)
        branches[options[index:opening].strip()] = options[opening + 1 : end]
        index = end + 1
    return branches


def _argument(body: str, locale: str, values: Mapping[str, int | str]) -> str:
    name, _, rest = body.partition(",")
    value = values.get(name.strip(), "")
    if not rest:
        return str(value)
    kind, _, options = rest.partition(",")
    if kind.strip() != "plural":
        raise ValueError(f"Unsupported argument type {kind.strip()!r}")
    count = value if isinstance(value, int) else 0
    branches = _branches(options)
    branch = branches.get(f"={count}")
    if branch is None:
        branch = branches.get(plural_category(locale, count), branches["other"])
    return format_message(branch, locale, values, number=count)


def format_message(
    pattern: str, locale: str, values: Mapping[str, int | str], *, number: int | None = None
) -> str:
    """Render an ICU message; `number` is what `#` stands for inside a plural branch."""
    out: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "{":
            end = _closing(pattern, index)
            out.append(_argument(pattern[index + 1 : end], locale, values))
            index = end + 1
        elif char == "#" and number is not None:
            out.append(str(number))
            index += 1
        elif pattern.startswith("''", index):
            out.append("'")
            index += 2
        else:
            out.append(char)
            index += 1
    return "".join(out)


def _number(params: Mapping[str, JsonValue], key: str) -> int:
    value = params.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def reason(locale: str, reason_key: str, params: Mapping[str, JsonValue]) -> str:
    """Why a resource is suggested, as the console words it in the reader's language."""
    phrases = REASONS.get(reason_key, REASONS["other"])
    values = {key: _number(params, key) for key in ("days", "runs", "changed", "count")}
    return format_message(phrases.get(locale) or phrases["en"], locale, values)


def type_line(locale: str, resource_type: str, count: int) -> str:
    """A type, named as the dashboard card names it, and how many of it; a new type by its key."""
    phrases = TYPES.get(resource_type)
    name = (
        resource_type.replace("_", " ").capitalize()
        if phrases is None
        else phrases.get(locale) or phrases["en"]
    )
    return f"{name} {count}"


def phrase(locale: str, key: str, **values: int | str) -> str:
    """One of the email's own sentences, in the reader's language."""
    phrases = PHRASES[key]
    return format_message(phrases.get(locale) or phrases["en"], locale, values)


def item_saving_line(locale: str, amount: str) -> str:
    """What one item would save, or nothing when its amount is hidden or unknown."""
    return phrase(locale, "item_saving", amount=amount) if amount else ""


def email_phrases(
    locale: str,
    *,
    org: str,
    count: int,
    saving: str,
    org_count: int,
    org_saving: str,
    keeps_expiring: int,
    app: str,
    as_of: str = "",
) -> dict[str, str]:
    """The email's sentences, under the `t_*` names its template reads.

    `saving` and `org_saving` are amounts already formatted in the reporting
    currency, empty when the reader may not see spending or there is none.
    `as_of` is the day the counts were taken, said after the first count the
    email shows; a digest stored before it was recorded has none.
    """

    def said(key: str, **values: int | str) -> str:
        return phrase(locale, key, org=org, **values)

    def counted(key: str, number: int, amount: str) -> str:
        if not amount:
            return said(key, count=number)
        return said(f"{key}_saving", count=number, amount=amount)

    dated = f" {said('as_of', date=as_of)}" if as_of else ""
    return {
        "t_subject": said("subject"),
        "t_heading": said("heading"),
        "t_intro": counted("intro", count, saving) + (dated if count else ""),
        "t_first": said("first"),
        "t_by_type": said("by_type"),
        "t_across": said("across"),
        "t_org_line": counted("org_count", org_count, org_saving) + ("" if count else dated),
        "t_keeps": said("keeps", count=keeps_expiring),
        "t_open": said("open"),
        "t_paste": said("paste"),
        "t_footer": said("footer", app=app),
    }


def with_email_phrases(context: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """A stored digest's email context, with its sentences.

    A digest written before the sentences were stored with it has none, and its
    template would print the placeholders, so it gets them in English, rebuilt
    from the counts and formatted amounts it does hold.
    """
    if "t_subject" in context:
        return dict(context)
    personal = context.get("wording") != "housekeeping_digest_org"
    items = context.get("items")
    org = context.get("org_name")
    app = context.get("app_name")
    return {
        **context,
        "lang": DEFAULT_LOCALE,
        "items": [
            {
                **item,
                "item_saving_line": item_saving_line(DEFAULT_LOCALE, _text(item, "item_saving")),
            }
            for item in (items if isinstance(items, list) else [])
            if isinstance(item, dict)
        ],
        **email_phrases(
            DEFAULT_LOCALE,
            org=org if isinstance(org, str) else "",
            count=_number(context, "count") if personal else 0,
            saving=_text(context, "reported_saving") if personal else "",
            org_count=_number(context, "org_count"),
            org_saving=_text(context, "org_saving"),
            keeps_expiring=_number(context, "keeps_expiring"),
            app=app if isinstance(app, str) else "",
        ),
    }


def _text(values: Mapping[str, JsonValue], key: str) -> str:
    value = values.get(key)
    return value if isinstance(value, str) else ""


REASONS: dict[str, dict[ConsoleLocale, str]] = {
    "member_inactive": {
        "en": "Inactive for {days, plural, one {# day} other {# days}}",
        "pl": "Nieaktywny od {days, plural, one {# dnia} few {# dni} many {# dni} other {# dnia}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} inaktiv",
        "tr": "{days, plural, one {# gündür} other {# gündür}} etkin değil",
        "fr": "Inactif depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Al {days, plural, one {# dag} other {# dagen}} inactief",
        "pt": "Inativo há {days, plural, one {# dia} other {# dias}}",
        "uk": "Неактивний {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",
        "vi": "Không hoạt động {days, plural, other {# ngày}}",
        "zh-hans": "{days, plural, other {# 天}}不活跃",
        "zh-hant": "{days, plural, other {# 天}}不活躍",
    },
    "output_unread": {
        "en": "Nobody reads the output",
        "pl": "Nikt nie czyta wyników",
        "de": "Niemand liest die Ergebnisse",
        "tr": "Sonuçları kimse okumuyor",
        "fr": "Personne ne lit les résultats",
        "nl": "Niemand leest de resultaten",
        "pt": "Ninguém lê os resultados",
        "uk": "Ніхто не читає результатів",
        "vi": "Không ai đọc kết quả",
        "zh-hans": "无人阅读输出",
        "zh-hant": "無人閱讀輸出",
    },
    "paused_long": {
        "en": "Paused {days, plural, one {# day} other {# days}}",
        "pl": "Wstrzymana od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} pausiert",
        "tr": "{days, plural, other {# gündür}} duraklatılmış",
        "fr": "En pause depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Al {days, plural, one {# dag} other {# dagen}} gepauzeerd",
        "pt": "Pausada há {days, plural, one {# dia} other {# dias}}",
        "uk": "На паузі {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Đã tạm dừng {days, plural, other {# ngày}}",
        "zh-hans": "已暂停 {days, plural, other {# 天}}",
        "zh-hant": "已暫停 {days, plural, other {# 天}}",
    },
    "fires_more_than_read": {
        "en": "Runs more often than it is read",
        "pl": "Działa częściej, niż ktoś czyta wyniki",
        "de": "Läuft öfter, als es gelesen wird",
        "tr": "Okunduğundan daha sık çalışıyor",
        "fr": "S’exécute plus souvent qu’on ne la lit",  # noqa: RUF001 - Ukrainian Cyrillic
        "nl": "Draait vaker dan het gelezen wordt",
        "pt": "Roda mais vezes do que é lida",
        "uk": "Запускається частіше, ніж його читають",
        "vi": "Chạy nhiều hơn số lần được đọc",
        "zh-hans": "运行频率高于阅读频率",
        "zh-hant": "執行頻率高於閱讀頻率",
    },
    "same_answer": {
        "en": "Same answer {runs} times",
        "pl": "Ta sama odpowiedź {runs} razy",
        "de": "{runs}-mal dieselbe Antwort",
        "tr": "{runs} kez aynı yanıt",
        "fr": "Même réponse {runs} fois",
        "nl": "{runs} keer hetzelfde antwoord",
        "pt": "Mesma resposta {runs} vezes",
        "uk": "Та сама відповідь {runs} разів",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Cùng một câu trả lời {runs} lần",
        "zh-hans": "{runs} 次给出相同答案",
        "zh-hant": "{runs} 次給出相同答案",
    },
    "archived_long": {
        "en": "Archived {days, plural, one {# day} other {# days}}",
        "pl": "W archiwum od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} archiviert",
        "tr": "{days, plural, other {# gündür}} arşivde",
        "fr": "Archivée depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Al {days, plural, one {# dag} other {# dagen}} gearchiveerd",
        "pt": "Arquivada há {days, plural, one {# dia} other {# dias}}",
        "uk": "В архіві {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Đã lưu trữ {days, plural, other {# ngày}}",
        "zh-hans": "已归档 {days, plural, other {# 天}}",
        "zh-hant": "已封存 {days, plural, other {# 天}}",
    },
    "never_published": {
        "en": "Never published",
        "pl": "Nigdy nieopublikowany",
        "de": "Nie veröffentlicht",
        "tr": "Hiç yayımlanmadı",
        "fr": "Jamais publié",
        "nl": "Nooit gepubliceerd",
        "pt": "Nunca publicado",
        "uk": "Ніколи не опубліковано",
        "vi": "Chưa từng xuất bản",
        "zh-hans": "从未发布",
        "zh-hant": "從未發布",
    },
    "other": {
        "en": "To review",
        "pl": "Do przejrzenia",
        "de": "Zu prüfen",
        "tr": "İncelenecek",
        "fr": "À examiner",
        "nl": "Te bekijken",
        "pt": "Para revisar",
        "uk": "На перегляд",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Cần xem lại",
        "zh-hans": "待查看",
        "zh-hant": "待檢視",
    },
    "not_searched": {
        "en": "Not searched in {days, plural, one {# day} other {# days}}",
        "pl": "Nieprzeszukiwana od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} nicht durchsucht",
        "tr": "{days, plural, other {# gündür}} aranmadı",
        "fr": "Non consultée depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Al {days, plural, one {# dag} other {# dagen}} niet doorzocht",
        "pt": "Sem pesquisas há {days, plural, one {# dia} other {# dias}}",
        "uk": "Без пошуку {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",
        "vi": "Không được tìm kiếm {days, plural, other {# ngày}}",
        "zh-hans": "{days, plural, other {# 天}}未被搜索",
        "zh-hant": "{days, plural, other {# 天}}未被搜尋",
    },
    "synced_more_than_searched": {
        "en": "Synced more often than searched",
        "pl": "Synchronizowana częściej, niż ktoś ją przeszukuje",
        "de": "Öfter synchronisiert als durchsucht",
        "tr": "Arandığından sık eşitleniyor",
        "fr": "Synchronisée plus souvent que consultée",
        "nl": "Vaker gesynchroniseerd dan doorzocht",
        "pt": "Sincronizada mais do que pesquisada",
        "uk": "Синхронізується частіше, ніж у ній шукають",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Đồng bộ nhiều hơn được tìm kiếm",
        "zh-hans": "同步频率高于搜索频率",
        "zh-hant": "同步頻率高於搜尋頻率",
    },
    "syncs_change_nothing": {
        "en": "Syncs change nothing",
        "pl": "Synchronizacje nic nie zmieniają",
        "de": "Syncs ändern nichts",
        "tr": "Eşitlemeler hiçbir şey değiştirmiyor",
        "fr": "Les synchronisations ne changent rien",
        "nl": "Synchronisaties veranderen niets",
        "pt": "As sincronizações não mudam nada",
        "uk": "Синхронізації нічого не змінюють",
        "vi": "Các lần đồng bộ không thay đổi gì",
        "zh-hans": "同步没有带来任何更改",
        "zh-hant": "同步沒有帶來任何更改",
    },
    "no_real_run": {
        "en": "No real run in {days, plural, one {# day} other {# days}}",
        "pl": "Bez prawdziwego runu od {days, plural, one {# dnia} other {# dni}}",
        "de": "Kein echter Run seit {days, plural, one {# Tag} other {# Tagen}}",
        "tr": "{days, plural, other {# gündür}} gerçek run yok",
        "fr": "Aucun vrai run depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Geen echte run in {days, plural, one {# dag} other {# dagen}}",
        "pt": "Sem execução real há {days, plural, one {# dia} other {# dias}}",
        "uk": "Без справжнього запуску {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",
        "vi": "Không có run thật trong {days, plural, other {# ngày}}",
        "zh-hans": "{days, plural, other {# 天}}没有实际 run",
        "zh-hant": "{days, plural, other {# 天}}沒有實際 run",
    },
    "not_loaded": {
        "en": "Not loaded in {days, plural, one {# day} other {# days}}",
        "pl": "Nieładowany od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} nicht geladen",
        "tr": "{days, plural, other {# gündür}} yüklenmedi",
        "fr": "Non chargé depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Niet geladen in {days, plural, one {# dag} other {# dagen}}",
        "pt": "Não carregado há {days, plural, one {# dia} other {# dias}}",
        "uk": "Не завантажувалась {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Không được tải trong {days, plural, other {# ngày}}",
        "zh-hans": "{days, plural, other {# 天}}未被加载",
        "zh-hant": "{days, plural, other {# 天}}未被載入",
    },
    "fork_unused": {
        "en": "Fork unused for {days, plural, one {# day} other {# days}}",
        "pl": "Fork nieużywany od {days, plural, one {# dnia} other {# dni}}",
        "de": "Fork seit {days, plural, one {# Tag} other {# Tagen}} ungenutzt",
        "tr": "Fork {days, plural, other {# gündür}} kullanılmıyor",
        "fr": "Fork inutilisé depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Fork ongebruikt in {days, plural, one {# dag} other {# dagen}}",
        "pt": "Fork sem uso há {days, plural, one {# dia} other {# dias}}",
        "uk": "Відгалуження не використовується {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",
        "vi": "Fork không dùng trong {days, plural, other {# ngày}}",
        "zh-hans": "分支已有 {days, plural, other {# 天}}未使用",
        "zh-hant": "分支已有 {days, plural, other {# 天}}未使用",
    },
    "not_called": {
        "en": "Not called in {days, plural, one {# day} other {# days}}",
        "pl": "Bez wywołania od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} nicht aufgerufen",
        "tr": "{days, plural, other {# gündür}} çağrılmadı",
        "fr": "Non appelé depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Niet aangeroepen in {days, plural, one {# dag} other {# dagen}}",
        "pt": "Não chamado há {days, plural, one {# dia} other {# dias}}",
        "uk": "Не викликався {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Không được gọi trong {days, plural, other {# ngày}}",
        "zh-hans": "{days, plural, other {# 天}}未被调用",
        "zh-hant": "{days, plural, other {# 天}}未被呼叫",
    },
    "personal_not_called": {
        "en": "Not called by you in {days, plural, one {# day} other {# days}}",
        "pl": "Bez Twojego wywołania od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} nicht von dir aufgerufen",
        "tr": "{days, plural, other {# gündür}} sizin tarafınızdan çağrılmadı",
        "fr": "Non appelé par vous depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Niet door jou aangeroepen in {days, plural, one {# dag} other {# dagen}}",
        "pt": "Não chamado por você há {days, plural, one {# dia} other {# dias}}",
        "uk": "Ви не викликали {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",
        "vi": "Bạn chưa gọi trong {days, plural, other {# ngày}}",
        "zh-hans": "你已有 {days, plural, other {# 天}}未调用",
        "zh-hant": "你已有 {days, plural, other {# 天}}未呼叫",
    },
    "no_message": {
        "en": "No message in {days, plural, one {# day} other {# days}}",
        "pl": "Bez wiadomości od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} keine Nachricht",
        "tr": "{days, plural, other {# gündür}} mesaj yok",
        "fr": "Aucun message depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Geen bericht in {days, plural, one {# dag} other {# dagen}}",
        "pt": "Sem mensagens há {days, plural, one {# dia} other {# dias}}",
        "uk": "Без повідомлень {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",
        "vi": "Không có tin nhắn trong {days, plural, other {# ngày}}",
        "zh-hans": "{days, plural, other {# 天}}没有消息",
        "zh-hant": "{days, plural, other {# 天}}沒有訊息",
    },
    "deactivated_long": {
        "en": "Paused {days, plural, one {# day} other {# days}}",
        "pl": "Wstrzymany od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} pausiert",
        "tr": "{days, plural, other {# gündür}} duraklatıldı",
        "fr": "En pause depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Gepauzeerd sinds {days, plural, one {# dag} other {# dagen}}",
        "pt": "Pausado há {days, plural, one {# dia} other {# dias}}",
        "uk": "На паузі {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Đã tạm dừng {days, plural, other {# ngày}}",
        "zh-hans": "已暂停 {days, plural, other {# 天}}",
        "zh-hant": "已暫停 {days, plural, other {# 天}}",
    },
    "unused": {
        "en": "Unused for {days, plural, one {# day} other {# days}}",
        "pl": "Nieużywany od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} ungenutzt",
        "tr": "{days, plural, other {# gündür}} kullanılmıyor",
        "fr": "Inutilisée depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "{days, plural, one {# dag} other {# dagen}} ongebruikt",
        "pt": "Sem uso há {days, plural, one {# dia} other {# dias}}",
        "uk": "Не використовується {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Không dùng trong {days, plural, other {# ngày}}",
        "zh-hans": "{days, plural, other {# 天}}未使用",
        "zh-hant": "{days, plural, other {# 天}}未使用",
    },
    "never_used": {
        "en": "Never used in {days, plural, one {# day} other {# days}}",
        "pl": "Nigdy nieużyty od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} nie verwendet",
        "tr": "{days, plural, other {# gündür}} hiç kullanılmadı",
        "fr": "Jamais utilisée en {days, plural, one {# jour} other {# jours}}",
        "nl": "In {days, plural, one {# dag} other {# dagen}} nooit gebruikt",
        "pt": "Nunca usada em {days, plural, one {# dia} other {# dias}}",
        "uk": "Жодного разу не використано за {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",
        "vi": "Chưa từng dùng trong {days, plural, other {# ngày}}",
        "zh-hans": "{days, plural, other {# 天}}从未使用",
        "zh-hant": "{days, plural, other {# 天}}從未使用",
    },
    "unreferenced": {
        "en": "Nothing uses it",
        "pl": "Nic go nie używa",
        "de": "Nichts verwendet ihn",
        "tr": "Hiçbir şey kullanmıyor",
        "fr": "Rien ne l’utilise",  # noqa: RUF001 - Ukrainian Cyrillic
        "nl": "Niets gebruikt hem",
        "pt": "Nada a usa",
        "uk": "Ніщо його не використовує",
        "vi": "Không có gì dùng nó",
        "zh-hans": "没有任何内容使用它",
        "zh-hant": "沒有任何內容使用它",
    },
    "schedule_unchanged": {
        "en": "{runs, plural, one {Ran # time} other {Ran # times}}, {changed} after a change",
        "pl": "{runs, plural, one {# run} few {# runy} many {# runów} other {# runu}}, {changed} po zmianie",
        "de": "{runs, plural, one {# Run} other {# Runs}}, {changed} nach einer Änderung",
        "tr": "{runs, plural, other {# run}}, {changed} tanesi bir değişiklikten sonra",
        "fr": "{runs, plural, one {# run} other {# runs}}, {changed} après un changement",
        "nl": "{runs, plural, one {# run} other {# runs}}, {changed} na een wijziging",
        "pt": "{runs, plural, one {# execução} other {# execuções}}, {changed} após uma mudança",
        "uk": "{runs, plural, one {# запуск} few {# запуски} many {# запусків} other {# запуску}}, {changed} після змін",
        "vi": "{runs, plural, other {# run}}, {changed} sau một thay đổi",
        "zh-hans": "{runs, plural, other {运行了 # 次}}，其中 {changed} 次在更改之后",  # noqa: RUF001 - Chinese punctuation
        "zh-hant": "{runs, plural, other {執行了 # 次}}，其中 {changed} 次在更改之後",  # noqa: RUF001 - Chinese punctuation
    },
    "no_run": {
        "en": "No run in {days, plural, one {# day} other {# days}}",
        "pl": "Bez runu od {days, plural, one {# dnia} other {# dni}}",
        "de": "Seit {days, plural, one {# Tag} other {# Tagen}} kein Run",
        "tr": "{days, plural, other {# gündür}} run yok",
        "fr": "Aucun run depuis {days, plural, one {# jour} other {# jours}}",
        "nl": "Geen run in {days, plural, one {# dag} other {# dagen}}",
        "pt": "Sem execução há {days, plural, one {# dia} other {# dias}}",
        "uk": "Без запуску {days, plural, one {# день} few {# дні} many {# днів} other {# дня}}",
        "vi": "Không có run nào trong {days, plural, other {# ngày}}",
        "zh-hans": "{days, plural, other {# 天}}没有 run",
        "zh-hant": "{days, plural, other {# 天}}沒有 run",
    },
    "model_never_used": {
        "en": "Never used",
        "pl": "Nigdy nieużywany",
        "de": "Nie genutzt",
        "tr": "Hiç kullanılmadı",
        "fr": "Jamais utilisé",
        "nl": "Nooit gebruikt",
        "pt": "Nunca usado",
        "uk": "Ніколи не використовувалася",
        "vi": "Chưa từng dùng",
        "zh-hans": "从未使用",
        "zh-hant": "從未使用",
    },
    "expensive_model": {
        "en": "Costly model, {runs, plural, one {# run} other {# runs}} in 30 days",
        "pl": "Drogi model, {runs, plural, one {# run} few {# runy} many {# runów} other {# runu}} w 30 dni",
        "de": "Teures Modell, {runs, plural, one {# Run} other {# Runs}} in 30 Tagen",
        "tr": "Pahalı model, 30 günde {runs, plural, one {# run} other {# run}}",
        "fr": "Modèle coûteux, {runs, plural, one {# run} other {# runs}} en 30 jours",
        "nl": "Duur model, {runs, plural, one {# run} other {# runs}} in 30 dagen",
        "pt": "Modelo caro, {runs, plural, one {# run} other {# runs}} em 30 dias",
        "uk": "Дорога модель, {runs, plural, one {# запуск} few {# запуски} many {# запусків} other {# запуску}} за 30 днів",
        "vi": "Mô hình đắt, {runs, plural, other {# run}} trong 30 ngày",
        "zh-hans": "高成本模型，30 天内 {runs, plural, other {# 次 run}}",  # noqa: RUF001 - Chinese punctuation
        "zh-hant": "高成本模型，30 天內 {runs, plural, other {# 次 run}}",  # noqa: RUF001 - Chinese punctuation
    },
    "archived_bindings": {
        "en": "{count, plural, one {# archived item still linked} other {# archived items still linked}}",
        "pl": "{count, plural, one {# zarchiwizowany element nadal podpięty} few {# zarchiwizowane elementy nadal podpięte} many {# zarchiwizowanych elementów nadal podpiętych} other {# zarchiwizowanego elementu nadal podpiętego}}",
        "de": "{count, plural, one {# archiviertes Element noch verknüpft} other {# archivierte Elemente noch verknüpft}}",
        "tr": "{count, plural, one {# arşivlenmiş öğe hâlâ bağlı} other {# arşivlenmiş öğe hâlâ bağlı}}",
        "fr": "{count, plural, one {# élément archivé encore lié} other {# éléments archivés encore liés}}",
        "nl": "{count, plural, one {# gearchiveerd item nog gekoppeld} other {# gearchiveerde items nog gekoppeld}}",
        "pt": "{count, plural, one {# item arquivado ainda vinculado} other {# itens arquivados ainda vinculados}}",
        "uk": "{count, plural, one {# заархівований елемент досі під’єднано} few {# заархівовані елементи досі під’єднано} many {# заархівованих елементів досі під’єднано} other {# заархівованого елемента досі під’єднано}}",  # noqa: RUF001 - Ukrainian apostrophe
        "vi": "{count, plural, other {# mục đã lưu trữ vẫn được liên kết}}",
        "zh-hans": "{count, plural, other {仍关联 # 个已归档项目}}",
        "zh-hant": "{count, plural, other {仍關聯 # 個已封存項目}}",
    },
}
"""Why a resource is suggested, as the console's `housekeeping.reasons` words it."""

TYPES: dict[str, dict[ConsoleLocale, str]] = {
    "agent": {
        "en": "Agents",
        "pl": "Agenci",
        "de": "Agents",
        "tr": "Agent'lar",
        "fr": "Agents",
        "nl": "Agents",
        "pt": "Agents",
        "uk": "Агенти",
        "vi": "Agent",
        "zh-hans": "Agent",
        "zh-hant": "Agent",
    },
    "workflow": {
        "en": "Workflows",
        "pl": "Workflowy",
        "de": "Workflows",
        "tr": "Workflow'lar",
        "fr": "Workflows",
        "nl": "Workflows",
        "pt": "Workflows",
        "uk": "Робочі процеси",
        "vi": "Workflow",
        "zh-hans": "工作流",
        "zh-hant": "工作流",
    },
    "routine": {
        "en": "Routines",
        "pl": "Rutyny",
        "de": "Routinen",
        "tr": "Rutinler",
        "fr": "Routines",
        "nl": "Routines",
        "pt": "Rotinas",
        "uk": "Регулярні завдання",
        "vi": "Tác vụ định kỳ",
        "zh-hans": "例行任务",
        "zh-hant": "例行任務",
    },
    "watch": {
        "en": "Watches",
        "pl": "Obserwacje",
        "de": "Beobachtungen",
        "tr": "İzlemeler",
        "fr": "Surveillances",
        "nl": "Bewakingen",
        "pt": "Monitoramentos",
        "uk": "Спостереження",
        "vi": "Theo dõi",
        "zh-hans": "监视",
        "zh-hant": "監視",
    },
    "knowledge_base": {
        "en": "Knowledge bases",
        "pl": "Bazy wiedzy",
        "de": "Wissensdatenbanken",
        "tr": "Bilgi tabanları",
        "fr": "Bases de connaissances",
        "nl": "Kennisbanken",
        "pt": "Bases de conhecimento",
        "uk": "Бази знань",
        "vi": "Kho tri thức",
        "zh-hans": "知识库",
        "zh-hant": "知識庫",
    },
    "skill": {
        "en": "Skills",
        "pl": "Skille",
        "de": "Skills",
        "tr": "Skill'ler",
        "fr": "Skills",
        "nl": "Skills",
        "pt": "Skills",
        "uk": "Навички",
        "vi": "Skill",
        "zh-hans": "Skill",
        "zh-hant": "Skill",
    },
    "skill_fork": {
        "en": "Skill forks",
        "pl": "Forki skilli",
        "de": "Skill-Forks",
        "tr": "Skill fork'ları",
        "fr": "Forks de skills",
        "nl": "Skill-forks",
        "pt": "Forks de skills",
        "uk": "Відгалуження навичок",
        "vi": "Fork của skill",
        "zh-hans": "Skill 分支",
        "zh-hant": "Skill 分支",
    },
    "mcp_connection": {
        "en": "MCP servers",
        "pl": "Serwery MCP",
        "de": "MCP-Server",
        "tr": "MCP sunucuları",
        "fr": "Serveurs MCP",
        "nl": "MCP-servers",
        "pt": "Servidores MCP",
        "uk": "MCP-сервери",
        "vi": "Server MCP",
        "zh-hans": "MCP 服务器",
        "zh-hant": "MCP 伺服器",
    },
    "channel_bot": {
        "en": "Channel bots",
        "pl": "Boty kanałów",
        "de": "Kanal-Bots",
        "tr": "Kanal botları",
        "fr": "Bots de canal",
        "nl": "Kanaalbots",
        "pt": "Bots de canal",
        "uk": "Боти каналів",
        "vi": "Bot kênh",
        "zh-hans": "渠道机器人",
        "zh-hant": "頻道機器人",
    },
    "api_key": {
        "en": "API keys",
        "pl": "Klucze API",
        "de": "API-Schlüssel",
        "tr": "API anahtarları",
        "fr": "Clés API",
        "nl": "API-sleutels",
        "pt": "Chaves de API",
        "uk": "Ключі API",
        "vi": "Khóa API",
        "zh-hans": "API 密钥",
        "zh-hant": "API 金鑰",
    },
    "secret": {
        "en": "Vault keys",
        "pl": "Klucze w vaulcie",
        "de": "Vault-Schlüssel",
        "tr": "Vault anahtarları",
        "fr": "Clés du vault",
        "nl": "Vault-sleutels",
        "pt": "Chaves do cofre",
        "uk": "Ключі у сховищі секретів",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Khóa trong vault",
        "zh-hans": "Vault 密钥",
        "zh-hant": "Vault 金鑰",
    },
    "eval_suite": {
        "en": "Eval suites",
        "pl": "Suity ewaluacji",
        "de": "Eval-Suites",
        "tr": "Test paketleri",
        "fr": "Suites d'évaluation",
        "nl": "Eval-suites",
        "pt": "Suítes de avaliação",
        "uk": "Набори перевірок",
        "vi": "Bộ kiểm thử",
        "zh-hans": "评估套件",
        "zh-hant": "評估套件",
    },
    "model_profile": {
        "en": "Models",
        "pl": "Modele",
        "de": "Modelle",
        "tr": "Modeller",
        "fr": "Modèles",
        "nl": "Modellen",
        "pt": "Modelos",
        "uk": "Моделі",
        "vi": "Mô hình",
        "zh-hans": "模型",
        "zh-hant": "模型",
    },
    "member": {
        "en": "People",
        "pl": "Ludzie",
        "de": "Personen",
        "tr": "Kişiler",
        "fr": "Personnes",
        "nl": "Mensen",
        "pt": "Pessoas",
        "uk": "Люди",
        "vi": "Mọi người",
        "zh-hans": "人员",
        "zh-hant": "人員",
    },
}
"""What the dashboard's Housekeeping card calls each type; the digest adds how many."""

PHRASES: dict[str, dict[ConsoleLocale, str]] = {
    "subject": {
        "en": "{org} - what you could clean up this week",
        "pl": "{org} - co możesz uporządkować w tym tygodniu",
        "de": "{org} - was Sie diese Woche aufräumen könnten",
        "tr": "{org} - bu hafta neleri temizleyebilirsiniz",
        "fr": "{org} - ce que vous pourriez ranger cette semaine",
        "nl": "{org} - wat je deze week kunt opruimen",
        "pt": "{org} - o que pode arrumar esta semana",
        "uk": "{org} - що можна прибрати цього тижня",
        "vi": "{org} - những gì bạn có thể dọn dẹp tuần này",
        "zh-hans": "{org} - 本周可以清理的内容",
        "zh-hant": "{org} - 本週可以清理的內容",
    },
    "heading": {
        "en": "What you could clean up",
        "pl": "Co możesz uporządkować",
        "de": "Was Sie aufräumen könnten",
        "tr": "Neleri temizleyebilirsiniz",
        "fr": "Ce que vous pourriez ranger",
        "nl": "Wat je kunt opruimen",
        "pt": "O que pode arrumar",
        "uk": "Що можна прибрати",
        "vi": "Những gì bạn có thể dọn dẹp",
        "zh-hans": "可以清理的内容",
        "zh-hant": "可以清理的內容",
    },
    "intro": {
        "en": "You have {count, plural, one {# thing} other {# things}} to review in {org}.",
        "pl": "Masz {count, plural, one {# rzecz} few {# rzeczy} many {# rzeczy} other {# rzeczy}} do przejrzenia w {org}.",
        "de": "In {org} gibt es für Sie {count, plural, one {# Punkt} other {# Punkte}} zu prüfen.",
        "tr": "{org} içinde incelemeniz gereken {count, plural, other {# öğe}} var.",
        "fr": "Vous avez {count, plural, one {# élément} other {# éléments}} à examiner dans {org}.",
        "nl": "Je hebt {count, plural, one {# item} other {# items}} om te bekijken in {org}.",
        "pt": "Tem {count, plural, one {# item} other {# itens}} para rever em {org}.",
        "uk": "У вас {count, plural, one {# елемент} few {# елементи} many {# елементів} other {# елемента}} для перегляду в {org}.",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Bạn có {count, plural, other {# mục}} cần xem lại trong {org}.",
        "zh-hans": "你在 {org} 中有 {count, plural, other {# 项}}待查看。",
        "zh-hant": "你在 {org} 中有 {count, plural, other {# 項}}待檢視。",
    },
    "intro_saving": {
        "en": "You have {count, plural, one {# thing} other {# things}} to review in {org}, worth about {amount} a month.",
        "pl": "Masz {count, plural, one {# rzecz} few {# rzeczy} many {# rzeczy} other {# rzeczy}} do przejrzenia w {org}, o wartości około {amount} miesięcznie.",
        "de": "In {org} gibt es für Sie {count, plural, one {# Punkt} other {# Punkte}} zu prüfen, im Wert von etwa {amount} pro Monat.",
        "tr": "{org} içinde incelemeniz gereken {count, plural, other {# öğe}} var; aylık yaklaşık {amount} değerinde.",
        "fr": "Vous avez {count, plural, one {# élément} other {# éléments}} à examiner dans {org}, pour environ {amount} par mois.",
        "nl": "Je hebt {count, plural, one {# item} other {# items}} om te bekijken in {org}, goed voor ongeveer {amount} per maand.",
        "pt": "Tem {count, plural, one {# item} other {# itens}} para rever em {org}, no valor de cerca de {amount} por mês.",
        "uk": "У вас {count, plural, one {# елемент} few {# елементи} many {# елементів} other {# елемента}} для перегляду в {org}, приблизно на {amount} на місяць.",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Bạn có {count, plural, other {# mục}} cần xem lại trong {org}, trị giá khoảng {amount} mỗi tháng.",
        "zh-hans": "你在 {org} 中有 {count, plural, other {# 项}}待查看，每月约 {amount}。",  # noqa: RUF001 - Chinese punctuation
        "zh-hant": "你在 {org} 中有 {count, plural, other {# 項}}待檢視，每月約 {amount}。",  # noqa: RUF001 - Chinese punctuation
    },
    "as_of": {
        "en": "Counted on {date}; the console shows what has changed since.",
        "pl": "Stan na {date}; konsola pokazuje, co zmieniło się od tego czasu.",
        "de": "Stand {date}; die Konsole zeigt, was sich seitdem geändert hat.",
        "tr": "{date} itibarıyla sayıldı; konsol o tarihten beri değişenleri gösterir.",
        "fr": "Décompte du {date} ; la console montre ce qui a changé depuis.",
        "nl": "Geteld op {date}; de console toont wat er sindsdien is veranderd.",
        "pt": "Contagem de {date}; a consola mostra o que mudou desde então.",
        "uk": "Станом на {date}; консоль показує, що змінилося відтоді.",
        "vi": "Số liệu ngày {date}; bảng điều khiển cho thấy những gì đã thay đổi từ đó.",
        "zh-hans": "统计于 {date}；控制台会显示此后的更改。",  # noqa: RUF001 - Chinese punctuation
        "zh-hant": "統計於 {date}；主控台會顯示此後的更改。",  # noqa: RUF001 - Chinese punctuation
    },
    "first": {
        "en": "Worth a look first",
        "pl": "Warto zacząć od",
        "de": "Zuerst einen Blick wert",
        "tr": "Önce bunlara bakın",
        "fr": "À regarder en premier",
        "nl": "Eerst het bekijken waard",
        "pt": "Vale a pena ver primeiro",
        "uk": "Варто переглянути спершу",
        "vi": "Nên xem trước",
        "zh-hans": "建议先看",
        "zh-hant": "建議先看",
    },
    "item_saving": {
        "en": "about {amount} a month",
        "pl": "około {amount} miesięcznie",
        "de": "etwa {amount} pro Monat",
        "tr": "aylık yaklaşık {amount}",
        "fr": "environ {amount} par mois",
        "nl": "ongeveer {amount} per maand",
        "pt": "cerca de {amount} por mês",
        "uk": "приблизно {amount} на місяць",
        "vi": "khoảng {amount} mỗi tháng",
        "zh-hans": "每月约 {amount}",
        "zh-hant": "每月約 {amount}",
    },
    "by_type": {
        "en": "By type",
        "pl": "Według rodzaju",
        "de": "Nach Art",
        "tr": "Türe göre",
        "fr": "Par type",
        "nl": "Per type",
        "pt": "Por tipo",
        "uk": "За типом",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Theo loại",
        "zh-hans": "按类型",
        "zh-hant": "按型別",
    },
    "across": {
        "en": "Across {org}",
        "pl": "W całej organizacji {org}",
        "de": "In ganz {org}",
        "tr": "{org} genelinde",
        "fr": "Dans tout {org}",
        "nl": "In heel {org}",
        "pt": "Na organização {org}",
        "uk": "В усій організації {org}",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Trong toàn bộ {org}",
        "zh-hans": "整个 {org}",
        "zh-hant": "整個 {org}",
    },
    "org_count": {
        "en": "{count, plural, one {# thing} other {# things}} to review across the organization.",
        "pl": "{count, plural, one {# rzecz} few {# rzeczy} many {# rzeczy} other {# rzeczy}} do przejrzenia w całej organizacji.",
        "de": "{count, plural, one {# Punkt} other {# Punkte}} in der ganzen Organisation zu prüfen.",
        "tr": "Kuruluş genelinde incelenecek {count, plural, other {# öğe}}.",
        "fr": "{count, plural, one {# élément} other {# éléments}} à examiner dans toute l'organisation.",
        "nl": "{count, plural, one {# item} other {# items}} om te bekijken in de hele organisatie.",
        "pt": "{count, plural, one {# item} other {# itens}} para rever em toda a organização.",
        "uk": "{count, plural, one {# елемент} few {# елементи} many {# елементів} other {# елемента}} для перегляду в усій організації.",
        "vi": "{count, plural, other {# mục}} cần xem lại trong toàn tổ chức.",
        "zh-hans": "整个组织中有 {count, plural, other {# 项}}待查看。",
        "zh-hant": "整個組織中有 {count, plural, other {# 項}}待檢視。",
    },
    "org_count_saving": {
        "en": "{count, plural, one {# thing} other {# things}} to review across the organization, worth about {amount} a month.",
        "pl": "{count, plural, one {# rzecz} few {# rzeczy} many {# rzeczy} other {# rzeczy}} do przejrzenia w całej organizacji, o wartości około {amount} miesięcznie.",
        "de": "{count, plural, one {# Punkt} other {# Punkte}} in der ganzen Organisation zu prüfen, im Wert von etwa {amount} pro Monat.",
        "tr": "Kuruluş genelinde incelenecek {count, plural, other {# öğe}}; aylık yaklaşık {amount} değerinde.",
        "fr": "{count, plural, one {# élément} other {# éléments}} à examiner dans toute l'organisation, pour environ {amount} par mois.",
        "nl": "{count, plural, one {# item} other {# items}} om te bekijken in de hele organisatie, goed voor ongeveer {amount} per maand.",
        "pt": "{count, plural, one {# item} other {# itens}} para rever em toda a organização, no valor de cerca de {amount} por mês.",
        "uk": "{count, plural, one {# елемент} few {# елементи} many {# елементів} other {# елемента}} для перегляду в усій організації, приблизно на {amount} на місяць.",
        "vi": "{count, plural, other {# mục}} cần xem lại trong toàn tổ chức, trị giá khoảng {amount} mỗi tháng.",
        "zh-hans": "整个组织中有 {count, plural, other {# 项}}待查看，每月约 {amount}。",  # noqa: RUF001 - Chinese punctuation
        "zh-hant": "整個組織中有 {count, plural, other {# 項}}待檢視，每月約 {amount}。",  # noqa: RUF001 - Chinese punctuation
    },
    "keeps": {
        "en": "Keeps ending in the next 7 days: {count}. Once a Keep ends, its resource can be suggested again.",
        "pl": "Zachowania kończące się w ciągu 7 dni: {count}. Gdy zachowanie wygaśnie, jego zasób może znów pojawić się w podpowiedziach.",
        "de": "In den nächsten 7 Tagen endende Behalten: {count}. Endet ein Behalten, kann seine Ressource wieder vorgeschlagen werden.",
        "tr": "Önümüzdeki 7 gün içinde sona eren saklamalar: {count}. Bir saklama sona erdiğinde kaynağı yeniden önerilebilir.",
        "fr": "Conservations qui prennent fin dans les 7 prochains jours : {count}. Quand une conservation prend fin, sa ressource peut de nouveau être suggérée.",
        "nl": "Behoudingen die in de komende 7 dagen aflopen: {count}. Zodra een behouding afloopt, kan de resource opnieuw worden voorgesteld.",
        "pt": "Manutenções que terminam nos próximos 7 dias: {count}. Quando uma manutenção termina, o recurso pode voltar a ser sugerido.",
        "uk": "Залишення, що завершуються протягом 7 днів: {count}. Коли залишення завершується, ресурс можуть знову запропонувати.",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Số mục Giữ lại hết hạn trong 7 ngày tới: {count}. Khi một mục Giữ lại hết hạn, tài nguyên đó có thể được gợi ý lại.",
        "zh-hans": "未来 7 天内结束的保留：{count}。保留结束后，其资源可能会再次被建议。",  # noqa: RUF001 - Chinese punctuation
        "zh-hant": "未來 7 天內結束的保留：{count}。保留結束後，其資源可能會再次被建議。",  # noqa: RUF001 - Chinese punctuation
    },
    "open": {
        "en": "Open console",
        "pl": "Otwórz konsolę",
        "de": "Konsole öffnen",
        "tr": "Konsolu aç",
        "fr": "Ouvrir la console",
        "nl": "Console openen",
        "pt": "Abrir a consola",
        "uk": "Відкрити консоль",
        "vi": "Mở bảng điều khiển",
        "zh-hans": "打开控制台",
        "zh-hant": "開啟主控台",
    },
    "paste": {
        "en": "If the button does not work, paste this link into your browser:",
        "pl": "Jeśli przycisk nie działa, wklej ten link do przeglądarki:",
        "de": "Wenn die Schaltfläche nicht funktioniert, fügen Sie diesen Link in Ihren Browser ein:",
        "tr": "Düğme çalışmazsa bu bağlantıyı tarayıcınıza yapıştırın:",
        "fr": "Si le bouton ne fonctionne pas, collez ce lien dans votre navigateur :",
        "nl": "Werkt de knop niet? Plak deze link in je browser:",
        "pt": "Se o botão não funcionar, cole esta ligação no seu navegador:",
        "uk": "Якщо кнопка не працює, вставте це посилання у браузер:",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Nếu nút không hoạt động, hãy dán liên kết này vào trình duyệt:",
        "zh-hans": "如果按钮无法使用，请将此链接粘贴到浏览器中：",  # noqa: RUF001 - Chinese punctuation
        "zh-hant": "如果按鈕無法使用，請將此連結貼到瀏覽器中：",  # noqa: RUF001 - Chinese punctuation
    },
    "footer": {
        "en": "You received this because you get the weekly housekeeping digest for {org}. It can be turned off in your {app} notification settings.",
        "pl": "Otrzymujesz tę wiadomość, bo dostajesz cotygodniowe podsumowanie porządków dla {org}. Możesz je wyłączyć w ustawieniach powiadomień {app}.",
        "de": "Sie erhalten dies, weil Sie die wöchentliche Aufräum-Übersicht für {org} bekommen. Sie können sie in den Benachrichtigungseinstellungen von {app} ausschalten.",
        "tr": "Bunu, {org} için haftalık temizlik özetini aldığınız için aldınız. {app} bildirim ayarlarınızdan kapatabilirsiniz.",
        "fr": "Vous recevez ce message car vous recevez le récapitulatif hebdomadaire du rangement pour {org}. Vous pouvez le désactiver dans les paramètres de notification de {app}.",
        "nl": "Je ontvangt dit omdat je het wekelijkse opruimoverzicht voor {org} krijgt. Je kunt het uitzetten in je meldingsinstellingen van {app}.",
        "pt": "Recebeu isto porque recebe o resumo semanal de arrumação de {org}. Pode desativá-lo nas definições de notificações de {app}.",
        "uk": "Ви отримали цей лист, бо отримуєте щотижневий підсумок прибирання для {org}. Його можна вимкнути в налаштуваннях сповіщень {app}.",  # noqa: RUF001 - Ukrainian Cyrillic
        "vi": "Bạn nhận được email này vì bạn nhận bản tóm tắt dọn dẹp hằng tuần của {org}. Bạn có thể tắt nó trong cài đặt thông báo của {app}.",
        "zh-hans": "你收到此邮件是因为你订阅了 {org} 的每周清理摘要。可以在 {app} 的通知设置中关闭。",
        "zh-hant": "你收到此郵件是因為你訂閱了 {org} 的每週清理摘要。可以在 {app} 的通知設定中關閉。",
    },
    "unnamed": {
        "en": "Unnamed",
        "pl": "Bez nazwy",
        "de": "Ohne Namen",
        "tr": "Adsız",
        "fr": "Sans nom",
        "nl": "Naamloos",
        "pt": "Sem nome",
        "uk": "Без назви",
        "vi": "Chưa đặt tên",
        "zh-hans": "未命名",
        "zh-hant": "未命名",
    },
}
"""The email's own sentences, which no console string words."""
