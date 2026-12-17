"""Redact a raw recording into a test fixture, then scan the result.

Run:  uv run python <this file> <raw.json> <fixture.json>

Replaced, consistently across every exchange so an echo still equals what arrived:
  - reasoning `signature` and encrypted reasoning `data` -> SIG_1, ENC_1, ...
  - OpenRouter generation ids (gen-...)                  -> gen-recorded-1, ...
  - upstream request, message and tool call ids          -> req_recorded_1, ...
  - the account an error names (`user_id`: org_..., user_...) -> org_recorded_1, ...
Response bodies (JSON, or SSE `data:` lines) are parsed and redacted field by
field, then written back compact; SSE comment lines are kept as they came.
Kept: prompts (synthetic), text, usage and cost, provider name, error messages.
The scan prints only which checks failed, never a matched value.
"""

import json
import os
import re
import sys
from pathlib import Path

IDS = {
    "gen-recorded-": re.compile(r"gen-[A-Za-z0-9-]{12,}"),
    "req_recorded_": re.compile(r"req_[A-Za-z0-9]{12,}"),
    "msg_recorded_": re.compile(r"msg_[A-Za-z0-9]{12,}"),
    "toolu_recorded_": re.compile(r"toolu_[A-Za-z0-9]{12,}"),
    # OpenRouter names the account in an error's `user_id`: an organization or a user.
    "org_recorded_": re.compile(r"org_[A-Za-z0-9]{12,}"),
    "user_recorded_": re.compile(r"user_[A-Za-z0-9]{12,}"),
}
OPAQUE = {"signature": "SIG_", "data": "ENC_"}
FORBIDDEN = {
    "openrouter key shape": re.compile(r"sk-or-[A-Za-z0-9-]{10,}"),
    "bearer token": re.compile(r"(?i)bearer\s+\S+"),
    "authorization field": re.compile(r"(?i)\"authorization\""),
    "email address": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "ip address": re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b"),
    "cloudflare ray": re.compile(r"(?i)cf-ray"),
    "account id": re.compile(r"\b(org|user)_(?!recorded_)[A-Za-z0-9]{8,}"),
}


class Redactor:
    def __init__(self) -> None:
        self.seen: dict[str, str] = {}

    def _stable(self, value: str, prefix: str) -> str:
        if value not in self.seen:
            count = sum(v.startswith(prefix) for v in self.seen.values())
            self.seen[value] = f"{prefix}{count + 1}"
        return self.seen[value]

    def string(self, text: str) -> str:
        for prefix, pattern in IDS.items():
            text = pattern.sub(lambda m, p=prefix: self._stable(m.group(0), p), text)
        # An error's `metadata.raw` is JSON inside a string: redact inside it too.
        if text.startswith("{"):
            try:
                return json.dumps(self.value(json.loads(text)), separators=(",", ":"))
            except json.JSONDecodeError:
                pass
        return text

    def value(self, node: object) -> object:
        if isinstance(node, dict):
            out: dict[str, object] = {}
            for key, item in node.items():
                if key in OPAQUE and isinstance(item, str) and item:
                    out[key] = self._stable(item, OPAQUE[key])
                else:
                    out[key] = self.value(item)
            return out
        if isinstance(node, list):
            return [self.value(item) for item in node]
        if isinstance(node, str):
            return self.string(node)
        return node

    def body(self, body: str, content_type: str) -> str:
        if "text/event-stream" not in content_type:
            try:
                return json.dumps(self.value(json.loads(body)), separators=(",", ":"))
            except json.JSONDecodeError:
                return self.string(body)
        lines = []
        for line in body.split("\n"):
            payload = line.removeprefix("data: ")
            if line.startswith("data: ") and payload != "[DONE]":
                compact = json.dumps(self.value(json.loads(payload)), separators=(",", ":"))
                line = f"data: {compact}"
            lines.append(line)
        return "\n".join(lines)


def scan(text: str) -> list[str]:
    failed = [name for name, pattern in FORBIDDEN.items() if pattern.search(text)]
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if key and key in text:
        failed.append("the OPENROUTER_API_KEY value itself")
    return failed


def main(raw_path: Path, fixture_path: Path) -> None:
    raw = json.loads(raw_path.read_text())
    redactor = Redactor()
    for exchange in raw["exchanges"]:
        exchange["request"]["body"] = redactor.value(exchange["request"]["body"])
        response = exchange["response"]
        response["body"] = redactor.body(response["body"], response["content_type"])
    text = json.dumps(raw, indent=1)
    failed = scan(text)
    if failed:
        sys.exit(f"not written; found: {', '.join(failed)}")
    fixture_path.write_text(text + "\n")
    sys.stdout.write(f"written; scan clean; {len(redactor.seen)} values replaced\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
