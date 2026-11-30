"""The one credential detector the platform scrubs text with, before a model or a reader sees it.

The harness recognises vendor key shapes. A credential pasted into a chat just as
often travels inside an address, a query string, a form body or a header, or
carries a prefix of a provider the harness does not list, so these patterns are
added to its own and every caller uses this detector rather than the harness's.
"""

from typing import Any, cast

from pydantic_ai_harness.guardrails.detectors import secret_data

PLATFORM_SECRET_PATTERNS: dict[str, str] = {
    "url_credentials": r"(?<=://)[^\s:/?#@\[\]]*:[^\s/?#@\[\]]+(?=@)",
    "query_secret": (
        r"(?i)(?<![A-Za-z0-9_-])(?:api[_-]?key|apikey|access[_-]?token|refresh[_-]?token"
        r"|id[_-]?token|auth[_-]?token|token|client[_-]?secret|secret|password|passwd|pwd)"
        r"=(?!\[redacted:)[^&\s#\"'<>]+"
    ),
    "basic_authorization": (
        r"(?i)\bauthorization[\"']?\s*[:=]\s*[\"']?basic\s+[A-Za-z0-9+/]+={0,2}"
    ),
    "bearer_authorization": (
        r"(?i)\bauthorization[\"']?\s*[:=]\s*[\"']?bearer\s+[A-Za-z0-9._~+/-]+=*"
    ),
    "bearer_token": (
        r"(?i)\bbearer\s+(?=[A-Za-z0-9._~+/-]*\d)(?=[A-Za-z0-9._~+/-]*[A-Za-z])"
        r"[A-Za-z0-9._~+/-]{16,}=*"
    ),
    "huggingface_token": r"\bhf_[A-Za-z0-9]{30,}",
    "groq_key": r"\bgsk_[A-Za-z0-9]{40,}",
    "xai_key": r"\bxai-[A-Za-z0-9]{40,}",
    "gitlab_token": r"\bglpat-[A-Za-z0-9_-]{20,}",
    "sendgrid_key": r"\bSG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}",
    "npm_token": r"\bnpm_[A-Za-z0-9]{36}\b",
    "telegram_bot_token": r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b",
}

redact_secrets = secret_data(extra=PLATFORM_SECRET_PATTERNS)


def scrubbed(text: str) -> str:
    """`text` with every credential this detector finds replaced by its placeholder."""
    verdict = redact_secrets(text)
    return str(verdict.replacement) if verdict.action == "replace" else text


def without_secrets(prompt: str | list[Any]) -> str | list[Any]:
    """A prompt with every credential in its words replaced, its pictures and files as they came."""
    if isinstance(prompt, str):
        return scrubbed(prompt)
    return [scrubbed(part) if isinstance(part, str) else part for part in prompt]


def scrubbed_json[T](value: T) -> T:
    """`value` with every string in it scrubbed, its keys and its shape as they were."""
    if isinstance(value, str):
        return cast(T, scrubbed(value))
    if isinstance(value, list):
        return cast(T, [scrubbed_json(item) for item in value])
    if isinstance(value, dict):
        return cast(T, {key: scrubbed_json(item) for key, item in value.items()})
    return value


def holds_credential(value: object) -> bool:
    """Whether a string, or any string inside a JSON value - a key as much as a value - holds
    a credential this detector finds."""
    if isinstance(value, str):
        return bool(value) and redact_secrets(value).action == "replace"
    if isinstance(value, list):
        return any(holds_credential(item) for item in value)
    if isinstance(value, dict):
        return any(holds_credential(key) or holds_credential(item) for key, item in value.items())
    return False
