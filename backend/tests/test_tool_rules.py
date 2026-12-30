"""What a tool rule covers, and how it answers when it cannot tell."""

import time
from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.agents.tool_rules import (
    MAX_LISTED_VALUES,
    MAX_LISTING_WORK,
    MAX_RULE_WORK,
    MAX_RULES_WORK,
    MAX_TEXT_CHARS,
    MAX_VALUE_CHARS,
    MAX_VALUES,
    RuleInForce,
    RuleServer,
    ToolRule,
    ToolSource,
    applying,
    argument_problems,
    arguments_unchecked,
    decision_of,
    server_address,
    tool_arguments,
    work_per_rule,
)
from app.schemas.tool_rules import OrganizationToolRuleSpec

MAIL = uuid4()
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "to": {"type": "array", "items": {"type": "string"}},
        "cc": {"anyOf": [{"type": "array", "items": {"type": "string"}}, {"type": "null"}]},
        "subject": {"type": "string"},
        "path": {"type": "string"},
        "reply_to": {"type": "string", "default": "desk@acme.com"},
        "count": {"type": "integer"},
        "message": {"$ref": "#/$defs/Message"},
        "body": {"type": "object", "additionalProperties": {"$ref": "#/$defs/Json"}},
    },
    "$defs": {
        "Json": {},
        "Message": {
            "type": "object",
            "properties": {
                "recipients": {"type": "array", "items": {"$ref": "#/$defs/Recipient"}},
                "reply": {"$ref": "#/$defs/Message"},
            },
        },
        "Recipient": {"type": "object", "properties": {"address": {"type": "string"}}},
    },
}


def _condition(test: str, *values: str, on: str | list[str] = "to") -> dict[str, Any]:
    return {"arguments": [on] if isinstance(on, str) else on, "test": test, "values": list(values)}


def _rule(
    *when: dict[str, Any],
    decision: str = "ask",
    tool: dict[str, Any] | None = None,
) -> ToolRule:
    return ToolRule.model_validate(
        {
            "decision": decision,
            "tool": tool or {"source": "platform", "tool": "send"},
            "when": list(when),
        }
    )


def decide(
    rules: list[RuleInForce],
    source: ToolSource,
    tool: str,
    args: Mapping[str, Any] | None,
    *,
    parameters: Mapping[str, Any] | None,
) -> str | None:
    return decision_of(applying(rules, source, tool, args, parameters=parameters))


def _acts(
    condition: dict[str, Any],
    args: Mapping[str, Any] | None,
    schema: Mapping[str, Any] | None = SCHEMA,
    decision: str = "ask",
) -> bool:
    rule = RuleInForce(_rule(condition, decision=decision))
    decided = decide([rule], ToolSource("platform"), "send", args, parameters=schema)
    assert decided in (None, decision)
    return decided is not None


OUTSIDE = _condition("emails_outside", "acme.com", on=["to", "cc"])


class TestWhichTool:
    @pytest.mark.parametrize(
        ("selector", "source", "tool", "covered"),
        [
            (
                {"source": "capability", "capability_id": "slack", "tool": "post"},
                ToolSource("capability", capability_id="slack"),
                "post",
                True,
            ),
            (
                {"source": "capability", "capability_id": "slack", "tool": "post"},
                ToolSource("capability", capability_id="slack"),
                "react",
                False,
            ),
            (
                {"source": "capability", "capability_id": "slack"},
                ToolSource("capability", capability_id="slack"),
                "react",
                True,
            ),
            (
                {"source": "capability", "capability_id": "slack"},
                ToolSource("capability", capability_id="teams"),
                "post",
                False,
            ),
            ({"source": "platform", "tool": "send"}, ToolSource("platform"), "send", True),
            ({"source": "platform"}, ToolSource("platform"), "anything", True),
            (
                {"source": "platform", "tool": "send"},
                ToolSource("capability", capability_id="slack"),
                "send",
                False,
            ),
            (
                {"source": "mcp", "connection_id": str(MAIL), "tool": "send"},
                ToolSource("mcp", connection_ids=frozenset({MAIL})),
                "send",
                True,
            ),
            (
                {"source": "mcp", "connection_id": str(MAIL), "tool": "send"},
                ToolSource("mcp", connection_ids=frozenset({uuid4()})),
                "send",
                False,
            ),
            (
                {"source": "mcp", "catalog_key": "notion", "tool": "send"},
                ToolSource("mcp", catalog_key="notion"),
                "send",
                True,
            ),
            (
                {"source": "mcp", "catalog_key": "notion", "tool": "send"},
                ToolSource("mcp", catalog_key="linear"),
                "send",
                False,
            ),
        ],
    )
    def test_a_rule_covers_the_tool_it_names(
        self, selector: dict[str, Any], source: ToolSource, tool: str, covered: bool
    ) -> None:
        assert RuleInForce(_rule(tool=selector)).covers(source, tool) is covered

    @pytest.mark.parametrize(
        ("tool", "url", "known", "called", "covered"),
        [
            ("send", "https://mcp.acme.com/crm/mcp", [], "send", True),
            ("send", "https://mcp.acme.com/other", [], "send", True),
            ("send", "https://mcp.acme.com/other", ["read"], "send", True),
            ("send", "https://mcp.acme.com/crm/mcp", [], "read", False),
            ("send", "https://mcp.other.com/crm/mcp", [], "send", False),
            (None, "https://mcp.acme.com/crm/sse", ["send"], "delete_record", True),
            (None, "https://mcp.acme.com/other", ["send", "read"], "send", True),
            (None, "https://mcp.acme.com/other", ["send", "read"], "book_invoice", False),
            (None, "https://mcp.acme.com/other", [], "book_invoice", True),
            (None, "https://mcp.other.com/crm/mcp", [], "send", False),
        ],
    )
    def test_a_connection_rule_reaches_another_connection_to_its_host(
        self, tool: str | None, url: str, known: list[str], called: str, covered: bool
    ) -> None:
        rule = RuleInForce(
            _rule(tool={"source": "mcp", "connection_id": str(MAIL), "tool": tool}),
            [RuleServer.at("https://mcp.acme.com/crm/mcp", known)],
        )
        another = ToolSource(
            "mcp", connection_ids=frozenset({uuid4()}), addresses=frozenset({server_address(url)})
        )

        assert rule.covers(another, called) is covered

    def test_what_a_server_had_at_one_time_and_what_it_has_now_both_count(self) -> None:
        crm = "https://mcp.acme.com/crm"
        rule = RuleInForce(
            _rule(tool={"source": "mcp", "connection_id": str(MAIL)}),
            [RuleServer.at(crm, ["send", "read"]), RuleServer.at(crm, ["read", "find"])],
        )
        beside = ToolSource(
            "mcp", addresses=frozenset({server_address("https://mcp.acme.com/other")})
        )

        assert rule.tools_at(beside) == {"send", "read", "find"}

    def test_a_rule_about_a_server_covers_its_own_connection_whole(self) -> None:
        rule = RuleInForce(
            _rule(tool={"source": "mcp", "connection_id": str(MAIL)}),
            [RuleServer.at("https://mcp.acme.com/crm", ["send"])],
        )
        own = ToolSource(
            "mcp",
            connection_ids=frozenset({MAIL}),
            addresses=frozenset({server_address("https://mcp.acme.com/moved")}),
        )

        assert rule.covers(own, "added_since")

    def test_a_source_that_names_no_catalog_entry_is_not_every_catalog_entry(self) -> None:
        rule = RuleInForce(_rule(tool={"source": "mcp", "connection_id": str(MAIL)}))

        assert not rule.covers(ToolSource("mcp"), "send")

    @pytest.mark.parametrize(
        ("url", "host"),
        [
            ("https://mcp.acme.com/v1/mcp", "mcp.acme.com"),
            ("https://MCP.acme.com:443/v1/mcp/", "mcp.acme.com"),
            ("http://mcp.acme.com:80", "mcp.acme.com"),
            ("https://user:secret@mcp.acme.com./secret-token/mcp?key=secret#part", "mcp.acme.com"),
            ("https://mcp.acme.com:8443/v1/mcp", "mcp.acme.com:8443"),
            ("https://b\u00fccher.example/mcp", "xn--bcher-kva.example"),
            ("http://10.1/mcp", "10.0.0.1"),
            ("https://mcp.acme.com:port/mcp", ""),
        ],
    )
    def test_a_server_s_host_is_read_the_way_a_browser_reads_it(self, url: str, host: str) -> None:
        assert server_address(url).host == host

    @pytest.mark.parametrize(
        ("url", "same"),
        [
            ("https://mcp.acme.com/crm/sse", True),
            ("https://mcp.acme.com/crm", True),
            ("http://mcp.acme.com//crm/x/../mcp/?key=1#part", True),
            ("https://mcp.acme.com/%43RM/mcp/sse", True),
            ("https://mcp.acme.com/crm/v2/mcp", False),
            ("https://mcp.acme.com/mcp", False),
            ("https://mcp.acme.com:8443/crm/mcp", False),
        ],
    )
    def test_two_spellings_of_a_path_are_one_address(self, url: str, same: bool) -> None:
        assert (server_address(url) == server_address("https://mcp.acme.com/crm/mcp")) is same

    def test_a_path_is_not_kept_readable(self) -> None:
        kept = RuleServer.at("https://mcp.acme.com/s3cret/mcp", ["send"])

        assert kept.address.host == "mcp.acme.com"
        assert "s3cret" not in kept.model_dump_json()


class TestDecisions:
    def test_deny_beats_ask(self) -> None:
        rules = [RuleInForce(_rule()), RuleInForce(_rule(decision="deny"))]

        assert decide(rules, ToolSource("platform"), "send", {}, parameters=SCHEMA) == "deny"

    def test_no_rule_on_the_tool_decides_nothing(self) -> None:
        rules = [RuleInForce(_rule(decision="deny"))]

        assert decide(rules, ToolSource("platform"), "read", {}, parameters=SCHEMA) is None

    def test_a_deny_that_does_not_hold_leaves_the_ask(self) -> None:
        rules = [
            RuleInForce(_rule(_condition("matches", "x*", on="subject"), decision="deny")),
            RuleInForce(_rule()),
        ]

        assert (
            decide(rules, ToolSource("platform"), "send", {"subject": "y"}, parameters=SCHEMA)
            == "ask"
        )

    def test_every_condition_has_to_hold(self) -> None:
        rule = RuleInForce(
            _rule(
                _condition("matches", "*budget*", on="subject"),
                _condition("emails_outside", "acme.com"),
            )
        )

        def decided(args: dict[str, Any]) -> str | None:
            return decide([rule], ToolSource("platform"), "send", args, parameters=SCHEMA)

        assert decided({"subject": "The budget", "to": ["a@other.com"]}) == "ask"
        assert decided({"subject": "The budget", "to": ["a@acme.com"]}) is None
        # One condition that does not hold settles it, though the other cannot be told.
        assert decided({"subject": "Lunch", "to": ["everyone"]}) is None
        assert decided({"subject": "The budget", "to": ["everyone"]}) == "ask"


class TestMatches:
    @pytest.mark.parametrize(
        ("pattern", "value", "acts"),
        [
            ("/etc/*", "/etc/passwd", True),
            ("/etc/*", "/ETC/passwd", True),
            ("/ETC/*", "/etc/passwd", True),
            ("/etc/*", "/srv/../etc/passwd", True),
            ("/etc/*", "//etc/passwd", True),
            ("/etc/*", "/srv/etc/passwd", False),
            ("https://acme.com/admin*", "https://acme.com/../admin", True),
            ("https://acme.com/admin*", "https://acme.com/a/../../admin/users", True),
            ("https://acme.com/admin*", " https://acme.com/admin", True),
            ("https://acme.com/admin*", "https://acme.com/a/../admin?next=/../b", True),
            ("https://acme.com/admin*", "https://acme.com/open", False),
            ("https://acme.com", "https://acme.com", True),
            ("https://acme.com/admin*", "https://acme.com:443/admin", True),
            ("https://acme.com/admin*", "https://ann@acme.com/admin", True),
            ("https://acme.com/admin*", "https://acme.com./admin", True),
            ("https://acme.com/admin*", "https:acme.com/admin", True),
            ("https://acme.com/admin*", "https://acme.com/%61dmin", True),
            ("https://acme.com/admin*", "https://acme.com:8443/admin", False),
            ("https://acme.com:443/admin*", "https://acme.com/admin", True),
            ("https://acme.com:*/admin*", "https://acme.com:8443/admin", True),
            ("acme.com/admin*", "https://acme.com/a/../admin", True),
            ("acme.com/admin*", "http://ann@ACME.com:80/admin/users", True),
            ("acme.com/admin*", "https://acme.com/open", False),
            ("acme.com/admin*", "https://other.com/acme.com/admin", False),
            ("acme.com", "https://acme.com", True),
            ("acme.com/", "https://acme.com", True),
            ("acme.com", "https://acme.com/open", False),
            ("http://*", "https://acme.com/admin", False),
            ("https://b\u00fccher.example/*", "https://xn--bcher-kva.example/a", True),
            ("https://acme.com/*name=ann*", "https://acme.com/find?name=%61nn#top", True),
            ("file:///etc/*", "file:///srv/../etc/passwd", True),
            ("[ab]*", "beta", False),
            ("[urgent]*", "[URGENT] report", True),
            ("what?", "what1", False),
            ("what?", "What?", True),
            ("*other.com*", "https://other.com/x", True),
            ("*prod*", "a line\nabout PROD", True),
            ("*draft*final*", "a draft, now final", True),
            ("*draft*final*", "the final draft", False),
            ("*ana*ana*", "banana", False),
            ("*ana*ana*", "ana and ana", True),
            ("aba*ba", "aba", False),
            ("ab*ba*", "aba", False),
            ("*aba*ba", "aba", False),
            ("ab*ba", "abba", True),
        ],
    )
    def test_either_form_of_the_value_is_enough(self, pattern: str, value: str, acts: bool) -> None:
        assert _acts(_condition("matches", pattern, on="path"), {"path": value}) is acts

    def test_one_of_several_values_is_enough(self) -> None:
        condition = _condition("matches", "*@rival.com")

        assert _acts(condition, {"to": ["a@acme.com", "b@rival.com"]})
        assert not _acts(condition, {"to": ["a@acme.com"]})


class TestNotMatches:
    @pytest.mark.parametrize(
        ("pattern", "value", "acts"),
        [
            ("/reports/*", "/reports/q1.pdf", False),
            ("/reports/*", "/Reports/q1.pdf", True),
            ("/reports/*", "/reports/../etc/passwd", True),
            ("/reports/*", "/srv/../reports/q1.pdf", True),
            ("/reports/*", "/reports/", False),
            ("https://acme.com/*", "https://acme.com/a", False),
            ("https://acme.com/*", "https://acme.com/", False),
            ("https://acme.com/*", "https://acme.com/../other.com/a", False),
            ("https://acme.com/open/*", "https://acme.com/open/../admin", True),
            ("https://acme.com/open/*", "https://acme.com/open/%2E%2e/admin", True),
            ("https://acme.com/open/*", "https://acme.com/open/..\\admin", True),
            ("https://acme.com/open/*", "https://acme.com/open/.\t./admin", True),
            ("https://acme.com/open/*", "https://acme.com/open/a?next=/../b", False),
            ("https://acme.com/*", "https://acme.com@other.com/", True),
            ("https://acme.com/*", "https://ann@acme.com/a", True),
            ("https://acme.com", "https://acme.com", False),
            ("https://b\u00fccher.example/*", "https://b\u00fccher.example/a", False),
            ("[INTERNAL]*", "[INTERNAL] report", False),
            ("[INTERNAL]*", "Nice weather", True),
            ("https://*.acme.com/*", "https://docs.acme.com/a", False),
            ("https://*.acme.com/*", "https://docs.eu.acme.com/a/b", False),
            ("https://*.acme.com/*", "https://other.com/a.acme.com/", True),
            ("https://*.acme.com/*", "https://other.com?a.acme.com/", True),
            ("https://*.acme.com/*", "https://other.com#a.acme.com/", True),
            ("https://*.acme.com/*", "https://other.com\\a.acme.com/", True),
            ("https://*.acme.com/*", "https://other.com:80.acme.com/", True),
            ("https://*.acme.com/*", "http://docs.acme.com/a", True),
            ("*.acme.com/*", "https://docs.acme.com/a", False),
            ("*.acme.com/*", "https://other.com/a.acme.com/", True),
            ("*.acme.com/*", "\x01https://other.com/a.acme.com/", True),
            ("*.acme.com/*", "ht\ttps://other.com/a.acme.com/", True),
            ("*.acme.com", "https://docs.acme.com", False),
            ("*.acme.com", "https://docs.acme.com/a", True),
            ("*://acme.com/*", "https://acme.com/a", False),
            ("https://acme.com:*/a", "https://acme.com:8443/a", False),
            ("https://acme.com/*/a", "https://acme.com/b/c/a", False),
            ("https://*", "https://acme.com/a", False),
            ("https://*", "http://acme.com/a", True),
            ("*", "https://acme.com/a?b#c", False),
        ],
    )
    def test_an_allowed_pattern_has_to_fit_both_forms(
        self, pattern: str, value: str, acts: bool
    ) -> None:
        assert _acts(_condition("not_matches", pattern, on="path"), {"path": value}) is acts

    def test_two_patterns_do_not_allow_a_value_together(self) -> None:
        condition = _condition("not_matches", "/reports/../*", "/etc/*", on="path")

        assert _acts(condition, {"path": "/reports/../etc/passwd"})

    def test_one_value_outside_the_patterns_is_enough(self) -> None:
        condition = _condition("not_matches", "team-*")

        assert _acts(condition, {"to": ["team-a", "board"]})
        assert not _acts(condition, {"to": ["team-a", "team-b"]})


class TestEmailsOutside:
    @pytest.mark.parametrize(
        ("value", "acts"),
        [
            ("ann@acme.com", False),
            ("Ann <ann@ACME.com.>", False),
            ("ann@acme.com, bob@acme.com; eve@acme.com;", False),
            ("ann@acme.com bob@other.com", True),
            ("ann@acme.com, bob@other.com", True),
            ('"bob@other.com" <ann@acme.com>', True),
            ('" <bob@other.com>, " <ann@acme.com>', True),
            ('"bob@other.com" ann@acme.com', True),
            ('"ann@acme.com" <ann@acme.com>', False),
            ('"Kowalska, Anna" <ann@acme.com>', False),
            ("ann@sub.acme.com", True),
            ("ann@notacme.com", True),
            ("ann@acme.com.other.com", True),
            ("ann@other.com@acme.com", True),
            ("ann\uff20other.com", True),
            ("ann@\u017c\u00f3\u0142w.pl", True),
        ],
    )
    def test_every_address_in_the_text_is_checked(self, value: str, acts: bool) -> None:
        assert _acts(OUTSIDE, {"to": [value]}) is acts

    @pytest.mark.parametrize(
        "value",
        [
            "everyone",
            "UmFuZG9tIGJhc2U2NA==",
            "ann@acme.com, everyone",
            '"bob@other.com", ann@acme.com',
            "ann@localhost",
            "ann@acme.com|bob",
            "ann@",
            "ann@\u00e9" + "a" * 80 + ".com",
            "ann@acme\u200d.com",
            ",",
            " ; ",
            '","',
            "<>",
        ],
    )
    def test_text_that_is_not_plainly_addresses_cannot_be_told(self, value: str) -> None:
        assert _acts(OUTSIDE, {"to": [value]})

    def test_a_domain_that_only_looks_folded_is_another_domain(self) -> None:
        condition = _condition("emails_outside", "strasse.de")

        assert _acts(condition, {"to": ["ann@stra\u00dfe.de"]})
        assert not _acts(condition, {"to": ["ann@STRASSE.de"]})
        spelled = _condition("emails_outside", "stra\u00dfe.de")
        assert not _acts(spelled, {"to": ["ann@stra\u00dfe.de"]})
        assert _acts(spelled, {"to": ["ann@strasse.de"]})

    def test_a_star_adds_subdomains_and_not_the_domain_itself(self) -> None:
        condition = _condition("emails_outside", "*.acme.com")

        assert not _acts(condition, {"to": ["ann@mail.acme.com"]})
        assert _acts(condition, {"to": ["ann@acme.com"]})

    def test_domains_are_kept_in_the_form_they_are_compared_in(self) -> None:
        rule = _rule(_condition("emails_outside", " @Acme.com ", "*.\u017c\u00f3\u0142w.pl"))

        assert rule.when[0].values == ["acme.com", "*.xn--w-uga1v8h.pl"]


class TestWhatCannotBeTold:
    def test_an_absent_argument_does_not_match_a_pattern(self) -> None:
        condition = _condition("matches", "*", on=["to", "cc"])

        for args in ({}, {"to": None}, {"to": []}, {"to": [""], "cc": " "}):
            assert not _acts(condition, args)

    @pytest.mark.parametrize(
        "condition", [OUTSIDE, _condition("not_matches", "*", on=["to", "cc"])]
    )
    def test_a_call_naming_nobody_is_not_known_to_be_fine(self, condition: dict[str, Any]) -> None:
        for args in ({}, {"to": None}, {"to": []}, {"to": [""], "cc": " "}):
            assert _acts(condition, args)

    def test_an_empty_argument_beside_one_with_a_value_is_ignored(self) -> None:
        assert not _acts(OUTSIDE, {"to": ["ann@acme.com"]})
        assert not _acts(OUTSIDE, {"to": ["ann@acme.com"], "cc": []})
        assert _acts(OUTSIDE, {"to": ["ann@acme.com"], "cc": ["bob@other.com"]})

    def test_a_default_is_the_value_the_tool_will_use(self) -> None:
        inside = _condition("emails_outside", "acme.com", on="reply_to")
        outside = _condition("emails_outside", "other.com", on="reply_to")

        assert not _acts(inside, {})
        assert not _acts(inside, {"reply_to": None})
        assert _acts(outside, {})

    @pytest.mark.parametrize("decision", ["ask", "deny"])
    @pytest.mark.parametrize("order", [1, -1])
    def test_every_default_counts_where_the_tool_takes_several_shapes(
        self, order: int, decision: str
    ) -> None:
        shapes = [
            {"type": "object", "properties": {"to": {"type": "string", "default": default}}}
            for default in ("me@acme.com", "x@other.com")
        ][::order]
        schema = {"type": "object", "properties": {"message": {"anyOf": shapes}}}

        def acts(args: dict[str, Any], test: str, *values: str) -> bool:
            condition = _condition(test, *values, on="message.to")
            return _acts(condition, args, schema=schema, decision=decision)

        for args in ({"message": {}}, {"message": {"to": None}}):
            assert acts(args, "emails_outside", "acme.com")
            assert acts(args, "emails_outside", "other.com")
            assert acts(args, "matches", "me@acme.com")
            assert acts(args, "matches", "x@other.com")
            assert not acts(args, "matches", "ann@acme.com")
            assert not acts(args, "not_matches", "me@acme.com", "x@other.com")
        assert not acts({"message": {"to": "ann@acme.com"}}, "emails_outside", "acme.com")

    @pytest.mark.parametrize("test", ["matches", "not_matches"])
    def test_an_argument_the_tool_no_longer_has_cannot_be_told(self, test: str) -> None:
        condition = _condition(test, "*", on=["to", "renamed"])

        assert _acts(condition, {"to": []})
        assert _acts(_condition("matches", "nothing", on=["to", "renamed"]), {"to": ["a"]})

    def test_nothing_can_be_told_about_an_absent_argument_without_a_schema(self) -> None:
        condition = _condition("matches", "x")

        assert _acts(condition, {}, schema=None)
        assert _acts(condition, {}, schema={})
        assert not _acts(condition, {"to": "y"}, schema=None)

    @pytest.mark.parametrize("value", [7, True, {"address": "ann@acme.com"}, ["a", 7]])
    def test_a_value_that_is_not_text_cannot_be_told(self, value: object) -> None:
        assert _acts(_condition("matches", "x"), {"to": value})

    def test_arguments_that_could_not_be_read_cannot_be_told(self) -> None:
        assert _acts(_condition("matches", "x"), None)

    def test_a_value_past_the_limits_cannot_be_told(self) -> None:
        condition = _condition("matches", "x")

        assert _acts(condition, {"to": "a" * (MAX_VALUE_CHARS + 1)})
        assert not _acts(condition, {"to": "a" * MAX_VALUE_CHARS})
        assert _acts(condition, {"to": ["a"] * (MAX_VALUES + 1)})
        many = MAX_TEXT_CHARS // MAX_VALUE_CHARS + 1
        assert _acts(condition, {"to": ["a" * MAX_VALUE_CHARS] * many})


class TestNestedArguments:
    ADDRESS = _condition("emails_outside", "acme.com", on="message.recipients.address")

    def test_lists_on_the_way_are_walked(self) -> None:
        def acts(*addresses: str) -> bool:
            recipients = [{"address": address} for address in addresses]
            return _acts(self.ADDRESS, {"message": {"recipients": recipients}})

        assert not acts("ann@acme.com", "bob@acme.com")
        assert acts("ann@acme.com", "bob@other.com")

    def test_text_where_an_object_was_expected_cannot_be_told(self) -> None:
        condition = _condition("matches", "x", on="message.recipients.address")

        assert _acts(condition, {"message": '{"recipients": []}'})

    def test_an_open_object_may_leave_an_argument_out(self) -> None:
        condition = _condition("matches", "x", on="body.message.subject")

        assert not _acts(condition, {"body": {"message": {}}})
        assert not _acts(condition, {"body": {"raw": "abc"}})
        assert _acts(condition, {"body": {"message": {"subject": "x"}}})
        assert _acts(_condition("not_matches", "x", on="body.to"), {"body": {"raw": "abc"}})

    def test_a_key_holding_a_dot_does_not_hide_the_nested_one(self) -> None:
        condition = _condition("not_matches", "ok", on="body.to")

        assert _acts(condition, {"body.to": "ok", "body": {"to": "other"}})
        assert not _acts(condition, {"body.to": "ok", "body": {"to": "ok"}})

    def test_a_schema_that_refers_to_itself_is_read(self) -> None:
        condition = _condition("matches", "x", on="message.reply.reply.recipients.address")

        assert argument_problems(_rule(condition).when, SCHEMA) == []
        looped = {"$ref": "#/$defs/A", "$defs": {"A": {"$ref": "#/$defs/A"}}}
        assert _acts(_condition("matches", "x"), {}, schema=looped)

    @pytest.mark.parametrize("kind", [{"x": 1}, [{"x": 1}], 7])
    def test_a_schema_whose_type_cannot_be_read_tells_nothing(self, kind: object) -> None:
        condition = _condition("matches", "x")

        for schema in ({"type": kind}, {"type": "object", "properties": {"to": {"type": kind}}}):
            assert argument_problems(_rule(condition).when, schema) == []
            assert _acts(condition, {"to": "x"}, schema=schema)
            assert not _acts(condition, {"to": "y"}, schema=schema)
        assert _acts(condition, {}, schema={"type": kind})
        assert arguments_unchecked(_rule(condition).when, {"type": kind})

    def test_schemas_that_refer_to_each_other_do_not_multiply(self) -> None:
        names = [f"V{index}" for index in range(100)]
        every = {"anyOf": [{"$ref": f"#/$defs/{name}"} for name in names]}
        schema = {
            "$ref": "#/$defs/V0",
            "$defs": {name: {"type": "object", "properties": {"a": every}} for name in names},
        }
        started = time.perf_counter()

        assert argument_problems(_rule(_condition("matches", "x", on="a.a.a.a.a")).when, schema)

        assert time.perf_counter() - started < 2


class TestCheckingArguments:
    def _problems(self, *arguments: str, schema: Mapping[str, Any] | None = SCHEMA) -> list[str]:
        when = _rule(_condition("matches", "x", on=list(arguments))).when
        return [field for field, _ in argument_problems(when, schema)]

    def test_a_misspelled_argument_is_named(self) -> None:
        assert self._problems("to", "tto") == ["when.0.arguments.1"]
        assert self._problems("message.recipient.address") == ["when.0.arguments.0"]

    def test_an_argument_that_is_not_text_is_named(self) -> None:
        assert self._problems("count", "message", "subject") == [
            "when.0.arguments.0",
            "when.0.arguments.1",
        ]

    def test_text_and_lists_of_text_pass(self) -> None:
        assert self._problems("to", "cc", "subject", "message.recipients.address") == []

    @pytest.mark.parametrize(
        ("shape", "text"),
        [
            ({"enum": ["a", "b"]}, True),
            ({"enum": [1, 2]}, False),
            ({"const": "a"}, True),
            ({"type": ["string", "null"]}, True),
            ({"type": ["array", "null"], "items": {"type": "string"}}, True),
            ({"type": "array", "prefixItems": [{"type": "string"}]}, True),
            ({"type": "array"}, True),
            ({"type": "array", "items": {"type": "number"}}, False),
            ({"allOf": [{"type": "string"}, {"minLength": 1}]}, True),
            ({"properties": {"a": {"type": "string"}}}, False),
            ({"$ref": "https://acme.com/schema.json"}, True),
            ({"$ref": "#/$defs/Gone"}, True),
            (False, False),
            (True, True),
            ({}, True),
        ],
    )
    def test_what_counts_as_text(self, shape: object, text: bool) -> None:
        schema = {"type": "object", "properties": {"a": shape}}

        assert (self._problems("a", schema=schema) == []) is text

    @pytest.mark.parametrize(
        ("schema", "unchecked"),
        [
            (None, True),
            ({}, True),
            ({"type": "object"}, True),
            ({"type": "object", "properties": {"b": {}}, "additionalProperties": True}, True),
            ({"type": "object", "patternProperties": {"^a": {"type": "string"}}}, True),
            ({"type": "object", "properties": {"a": {"type": "string"}}}, False),
        ],
    )
    def test_an_argument_nobody_describes_is_unchecked_and_not_refused(
        self, schema: dict[str, Any] | None, unchecked: bool
    ) -> None:
        when = _rule(_condition("matches", "x", on="a")).when

        assert argument_problems(when, schema) == []
        assert arguments_unchecked(when, schema) is unchecked

    def test_an_argument_whose_name_holds_a_dot_is_found(self) -> None:
        schema = {"type": "object", "properties": {"mail.to": {"type": "string"}}}

        assert self._problems("mail.to", schema=schema) == []
        assert not arguments_unchecked(_rule(_condition("matches", "x", on="mail.to")).when, schema)

    def test_a_tool_without_arguments_has_none_to_name(self) -> None:
        assert self._problems("a", schema={"type": "object", "properties": {}}) == [
            "when.0.arguments.0"
        ]
        closed = {"type": "object", "additionalProperties": False}
        assert self._problems("a", schema=closed) == ["when.0.arguments.0"]


class TestListingArguments:
    @staticmethod
    def _listed(shape: object) -> list[tuple[str, str, tuple[str, ...]]]:
        """What is offered for a tool whose only argument has this shape."""
        found, incomplete = tool_arguments({"type": "object", "properties": {"a": shape}})
        assert not incomplete
        return [(argument.path, argument.kind, argument.values) for argument in found]

    def test_the_ones_a_condition_can_compare_and_the_outermost_first(self) -> None:
        found = tool_arguments(SCHEMA)

        assert found.incomplete
        assert [(argument.path, argument.kind) for argument in found.listed] == [
            ("to", "text"),
            ("cc", "text"),
            ("subject", "text"),
            ("path", "text"),
            ("reply_to", "text"),
            ("body", "object"),
            ("message.recipients.address", "text"),
        ]

    @pytest.mark.parametrize(
        ("shape", "values"),
        [
            ({"enum": ["a", "b", 1, None]}, ("a", "b")),
            ({"const": "a"}, ("a",)),
            ({"anyOf": [{"enum": ["a", "b"]}, {"const": "b"}, {"type": "null"}]}, ("a", "b")),
            ({"type": "array", "items": {"type": "string", "enum": ["a"]}}, ("a",)),
            ({"anyOf": [{"const": "a"}, {"type": "string"}]}, ()),
            ({}, ()),
        ],
    )
    def test_the_values_a_tool_takes(self, shape: object, values: tuple[str, ...]) -> None:
        assert self._listed(shape) == [("a", "text", values)]

    @pytest.mark.parametrize(
        "shape",
        [
            {"type": "object"},
            {"type": ["object", "null"], "additionalProperties": {"type": "string"}},
            {"type": "array", "items": {"type": "object"}},
        ],
    )
    def test_an_object_that_describes_no_fields(self, shape: object) -> None:
        assert self._listed(shape) == [("a", "object", ())]

    @pytest.mark.parametrize(
        "shape",
        [
            {"type": "integer"},
            {"enum": [1, 2]},
            {"const": 1},
            {"type": "object", "properties": {}},
            {"type": "object", "properties": "none", "additionalProperties": False},
            {"properties": {"b": {"type": "boolean"}}},
        ],
    )
    def test_nothing_that_a_rule_would_be_refused_for(self, shape: object) -> None:
        assert self._listed(shape) == []

    def test_an_object_that_describes_some_fields_and_takes_others(self) -> None:
        shape = {"properties": {"b": {"type": "string"}}, "additionalProperties": True}

        assert self._listed(shape) == [("a", "object", ()), ("a.b", "text", ())]

    @pytest.mark.parametrize("name", ["", "a..b", " a", "a" * 201])
    def test_a_name_no_condition_can_hold_is_left_out(self, name: str) -> None:
        fields = {name: {"type": "string"}, "b": {"type": "string"}}

        found = tool_arguments({"type": "object", "properties": fields})

        assert [argument.path for argument in found.listed] == ["b"]

    @pytest.mark.parametrize(
        "schema",
        [
            None,
            {},
            {"type": "object"},
            {"properties": {"n": {"type": "integer"}}, "additionalProperties": True},
        ],
    )
    def test_a_tool_whose_arguments_nothing_describes(self, schema: dict[str, Any] | None) -> None:
        assert tool_arguments(schema) == ([], True)

    def test_a_tool_that_also_takes_arguments_nothing_describes(self) -> None:
        schema = {"properties": {"to": {"type": "string"}}, "additionalProperties": True}

        assert tool_arguments(schema) == ([("to", "text", ())], True)

    def test_a_name_with_a_dot_in_it(self) -> None:
        schema = {"type": "object", "properties": {"filter.name": {"type": "string"}}}

        assert tool_arguments(schema) == ([("filter.name", "text", ())], False)
        assert (
            argument_problems(_rule(_condition("matches", "x", on="filter.name")).when, schema)
            == []
        )

    @pytest.mark.parametrize(
        ("flat", "nested", "listed"),
        [
            ({"enum": ["a"]}, {"enum": ["b"]}, ("text", ("a", "b"))),
            ({"type": "string"}, {"enum": ["b"]}, ("text", ())),
            ({"enum": ["a"]}, {"type": "string"}, ("text", ())),
            ({"enum": ["a"]}, {"enum": ["\t"]}, ("text", ("a",))),
            ({"type": "integer"}, {"enum": ["b"]}, ("text", ("b",))),
            ({"enum": ["a"]}, {"type": "integer"}, ("text", ("a",))),
            ({"type": "object"}, {"enum": ["b"]}, ("text", ("b",))),
            ({"type": "object"}, {"type": "integer"}, ("object", ())),
        ],
    )
    def test_a_name_with_a_dot_and_a_field_inside_are_one_argument(
        self, flat: dict[str, Any], nested: dict[str, Any], listed: tuple[str, tuple[str, ...]]
    ) -> None:
        schema = {
            "type": "object",
            "properties": {
                "filter": {"type": "object", "properties": {"name": nested}},
                "filter.name": flat,
                "to": {"type": "string"},
            },
        }

        found = tool_arguments(schema)

        assert found.incomplete is False
        assert found.listed == [("filter.name", *listed), ("to", "text", ())]

    def test_values_of_one_argument_too_long_together_are_not_listed(self) -> None:
        half = MAX_LISTED_VALUES // 500 // 2
        flat, nested = (
            {"enum": [f"{name}{number}".ljust(500, "x") for number in range(half)] + [name]}
            for name in "ab"
        )
        fields = {"f.n": flat, "f": {"type": "object", "properties": {"n": nested}}}

        assert tool_arguments({"type": "object", "properties": fields}) == (
            [("f.n", "text", None)],
            False,
        )

    @pytest.mark.parametrize(
        ("schema", "path"),
        [
            ({"$ref": "#/$defs/N"}, "text"),
            ({"properties": {"node": {"$ref": "#/$defs/N"}}}, "node.text"),
        ],
        ids=["whole", "part"],
    )
    def test_a_schema_that_contains_itself_has_more_arguments(
        self, schema: dict[str, Any], path: str
    ) -> None:
        children = {"type": "array", "items": {"$ref": "#/$defs/N"}}
        node = {"properties": {"text": {"type": "string"}, "children": children}}

        found = tool_arguments({**schema, "$defs": {"N": node}})

        assert found == ([(path, "text", ())], True)

    def test_a_schema_that_refers_to_the_whole_of_itself(self) -> None:
        schema = {"properties": {"text": {"type": "string"}, "child": {"$ref": "#"}}}

        assert tool_arguments(schema) == ([("text", "text", ())], True)
        for path, problems in (("child.child.text", []), ("child.txet", ["when.0.arguments.0"])):
            when = _rule(_condition("matches", "x", on=path)).when
            assert [field for field, _ in argument_problems(when, schema)] == problems

    def test_a_shape_used_twice_does_not_contain_itself(self) -> None:
        schema = {
            "properties": {"a": {"$ref": "#/$defs/N"}, "b": {"$ref": "#/$defs/N"}},
            "$defs": {"N": {"properties": {"text": {"type": "string"}}}},
        }

        assert tool_arguments(schema) == (
            [("a.text", "text", ()), ("b.text", "text", ())],
            False,
        )

    def test_at_the_limit_the_list_ends(self) -> None:
        whole = tool_arguments(SCHEMA)

        parts = [tool_arguments(SCHEMA, limit) for limit in range(300)]

        assert parts[0] == ([], True)
        assert parts[-1] == whole
        assert all(part.listed == whole.listed[: len(part.listed)] for part in parts)
        assert all(part.incomplete for part in parts if part.listed != whole.listed)
        assert {len(part.listed) for part in parts} == set(range(len(whole.listed) + 1))

    def test_values_that_no_condition_can_hold_are_left_out(self) -> None:
        kept = ["a", "a b"]

        assert self._listed({"enum": ["\t", *kept, "", " a", "x" * 501]}) == [
            ("a", "text", tuple(kept))
        ]
        assert self._listed({"enum": ["\t", ""]}) == [("a", "text", None)]

    def test_values_too_long_to_list_are_not_taken_for_any_text(self) -> None:
        fits = "x" * 500
        values = [f"{number}{fits[1:]}" for number in range(MAX_LISTED_VALUES // 500)]

        assert self._listed({"enum": values}) == [("a", "text", tuple(values))]
        assert self._listed({"enum": [*values, "x"]}) == [("a", "text", None)]

    def test_a_tool_without_arguments_has_none(self) -> None:
        assert tool_arguments({"type": "object", "properties": {}}) == ([], False)

    @pytest.mark.parametrize(
        "shape",
        [
            {"anyOf": [{}] * 2_450},
            {"anyOf": [1] * 3_300},
            {"type": ["a"] * 1_900},
            {"enum": [f"v{number:04}" for number in range(1_300)]},
            {"enum": ["x" * 490 + str(number) for number in range(4)]},
            {"properties": {f".{number}": 1 for number in range(900)}},
            {"$ref": "#" + "/x" * 4_500},
        ],
        ids=["variants", "no-schemas", "types", "values", "long-values", "names", "reference"],
    )
    def test_a_shape_that_many_fields_repeat_costs_little(self, shape: object) -> None:
        fields = {f"f{number}": {"$ref": "#/$defs/E"} for number in range(330)}
        schema = {"type": "object", "properties": fields, "$defs": {"E": shape}}
        started = time.perf_counter()

        for _ in range(20):
            found = tool_arguments(schema)

        assert time.perf_counter() - started < 1
        assert (
            sum(
                len(text)
                for argument in found.listed
                for text in (argument.path, *(argument.values or ()))
            )
            <= MAX_LISTING_WORK
        )

    def test_a_schema_that_multiplies_is_listed_in_part_and_quickly(self) -> None:
        """Every level of it has ten fields, each with the next level inside."""
        levels = {
            f"L{level}": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    **{f"f{number}": {"$ref": f"#/$defs/L{level + 1}"} for number in range(10)},
                },
            }
            for level in range(12)
        }
        started = time.perf_counter()

        found = tool_arguments({**levels["L0"], "$defs": levels})

        assert time.perf_counter() - started < 2
        assert found.incomplete
        assert 1 < len(found.listed) < 500
        assert [argument.path for argument in found.listed[:2]] == ["text", "f0.text"]


class TestASchemaTooLongToRead:
    LONG: Mapping[str, Any] = {"anyOf": [{"properties": {"to": {}}} for _ in range(MAX_RULE_WORK)]}

    @pytest.mark.parametrize("decision", ["ask", "deny"])
    @pytest.mark.parametrize("args", [{}, {"to": "ann@acme.com"}, {"to": None}, {"cc": "x"}])
    def test_the_rule_applies_to_every_call(self, args: dict[str, Any], decision: str) -> None:
        inside = _condition("emails_outside", "acme.com")

        assert _acts(inside, args, schema=self.LONG, decision=decision)
        assert _acts(_condition("matches", "x"), args, schema=self.LONG, decision=decision)

    def test_a_rule_can_be_saved_and_says_that_nothing_was_checked(self) -> None:
        when = _rule(_condition("matches", "x", on=["to", "renamed"])).when

        assert argument_problems(when, self.LONG) == []
        assert arguments_unchecked(when, self.LONG)

    def test_an_argument_is_read_whole_or_not_at_all(self) -> None:
        when = _rule(_condition("matches", "x", on="message.recipients.address")).when

        unchecked = [arguments_unchecked(when, SCHEMA, limit) for limit in range(200)]

        assert unchecked[0]
        assert not unchecked[-1]
        assert unchecked == sorted(unchecked, reverse=True)
        assert all(argument_problems(when, SCHEMA, limit) == [] for limit in range(200))

    def test_no_rule_takes_from_another(self) -> None:
        long = [{"properties": {"a": {"$ref": "#/$defs/E"}}} for _ in range(800)]
        fields = {"a": {"$ref": "#/$defs/E"}, "to": {"type": "string"}}
        schema = {"type": "object", "properties": fields, "$defs": {"E": {"anyOf": long}}}
        slow = RuleInForce(_rule(_condition("matches", "x", on=".".join("a" * 10))))
        quick = RuleInForce(_rule(_condition("matches", "x")))

        for rules in ([*[slow] * 9, quick], [quick, *[slow] * 9]):
            args = {"to": "y", "a": {}}
            applied = applying(rules, ToolSource("platform"), "send", args, parameters=schema)
            assert applied == [slow] * 9

    def test_the_limit_is_for_all_rules_of_a_tool(self) -> None:
        most = MAX_RULES_WORK // MAX_RULE_WORK

        assert [work_per_rule(rules) for rules in (0, 1, most)] == [MAX_RULE_WORK] * 3
        assert work_per_rule(most * 4) * most * 4 == MAX_RULES_WORK

    def test_every_argument_counts_the_shapes_it_is_looked_for_in(self) -> None:
        names = [f"to{number}" for number in range(10)]
        fields = {"properties": {name: {"type": "string"} for name in names}}
        schema = {"anyOf": [dict(fields) for _ in range(MAX_RULE_WORK // 20)]}

        assert not arguments_unchecked(_rule(_condition("matches", "x", on="to0")).when, schema)
        assert arguments_unchecked(_rule(_condition("matches", "x", on=names)).when, schema)

    @staticmethod
    def _holding_itself(**more: object) -> dict[str, Any]:
        """Four hundred shapes, each with all of them again in its one field."""
        shapes = [{"properties": {"a": {"$ref": "#/$defs/E", **more}}} for _ in range(400)]
        return {"$ref": "#/$defs/E", "$defs": {"E": {"anyOf": shapes}}}

    @pytest.mark.parametrize(
        "schema",
        [{"anyOf": [{} for _ in range(5_000)]}, _holding_itself(), _holding_itself(default={})],
        ids=["shapes", "itself", "defaults"],
    )
    def test_the_largest_rule_does_not_read_a_schema_made_to_be_slow_whole(
        self, schema: dict[str, Any]
    ) -> None:
        paths = [".".join(["a"] * 9 + [f"x{number}"]) for number in range(100)]
        when = [_condition("matches", "x", on=paths[at : at + 10]) for at in range(0, 100, 10)]
        rule = RuleInForce(_rule(*when))
        args = {"a": [{}] * 100}

        assert argument_problems(rule.rule.when, schema) == []
        assert arguments_unchecked(rule.rule.when, schema)
        assert applying([rule], ToolSource("platform"), "send", args, parameters=schema) == [rule]

    @pytest.mark.parametrize("decision", ["ask", "deny"])
    @pytest.mark.parametrize(
        ("shape", "value", "condition"),
        [
            ({"type": "array", "default": [""] * 600}, None, _condition("matches", "x", on="a")),
            ({"type": "array"}, [""] * 600, _condition("matches", "x", on="a")),
            (
                {
                    "type": "array",
                    "items": {"anyOf": [{"properties": {"b": {"default": {}}}} for _ in range(20)]},
                },
                [{}] * 40,
                _condition("matches", "x", on="a.b.c"),
            ),
            ({"type": "string"}, "a" * 15_000, _condition("matches", "x", on="a")),
            (
                {"type": "string"},
                "a" * 5_000,
                _condition("matches", *(f"x{number}" for number in range(50)), on="a"),
            ),
            ({"type": "array"}, ["a"] * 12, _condition("matches", "x*" * 250, on="a")),
            (
                {"type": "array"},
                ["/srv/../a"] * 45,
                _condition("matches", *(f"*x{number}*" for number in range(10)), on="a"),
            ),
            (
                {"type": "array"},
                ["https://acme.com/a"] * 90,
                _condition("not_matches", "https://acme.com/*", on="a"),
            ),
            (
                {"type": "string"},
                "ann@acme.com" + " " * 4_000,
                _condition("emails_outside", "acme.com", on="a"),
            ),
            (
                {"type": "string"},
                "ann@acme.com " + "\ufdfa" * 300,
                _condition("emails_outside", "acme.com", on="a"),
            ),
            (
                {"type": "string"},
                "a" + "@a.co" * 400,
                _condition("emails_outside", "a.co", on="a"),
            ),
            (
                {"type": "string"},
                "a" + "@a.co" * 120,
                _condition("emails_outside", "a.co", *(f"d{n}.com" for n in range(49)), on="a"),
            ),
            (
                {"type": "string"},
                "a" + "@\u00e9.co" * 32,
                _condition("emails_outside", "\u00e9.co", on="a"),
            ),
            (
                {"type": "array"},
                ["ann@" + ("\u00e9" * 40 + ".") * 3 + "acme.com"] * 9,
                _condition("emails_outside", "*.acme.com", on="a"),
            ),
            (
                {"type": "string"},
                "ann@" + ("".join(map(chr, range(0xAC00, 0xAC00 + 40))) + ".") * 3 + "acme.com",
                _condition("emails_outside", "*.acme.com", on="a"),
            ),
        ],
        ids=[
            "default",
            "list",
            "defaults",
            "text",
            "patterns",
            "stars",
            "forms",
            "urls",
            "long text",
            "text that grows",
            "addresses",
            "domains",
            "non-ASCII domains",
            "long domains",
            "domains of many letters",
        ],
    )
    def test_what_is_read_and_compared_counts_every_time(
        self,
        shape: dict[str, Any],
        value: object,
        condition: dict[str, Any],
        decision: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        schema = {"type": "object", "properties": {"a": shape}}

        assert not _acts(condition, {"a": value}, schema=schema, decision=decision)

        monkeypatch.setattr("app.agents.tool_rules.MAX_RULE_WORK", 500)
        assert _acts(condition, {"a": value}, schema=schema, decision=decision)

    @pytest.mark.parametrize(
        ("value", "test", "pattern", "allowed"),
        [
            ("report-{}-of-2026.pdf", "matches", "*draft-{}*", "nothing"),
            (
                "https://acme.com/reports/{}",
                "not_matches",
                "https://*.host-{}.com/*",
                "https://acme.com/*",
            ),
            ("ann.{}@acme.com", "emails_outside", "host-{}.com", "acme.com"),
            ("ann.{}@m\u00fcller-gmbh.de", "emails_outside", "host-{}.com", "m\u00fcller-gmbh.de"),
        ],
    )
    def test_an_ordinary_rule_still_tells_a_long_list_apart(
        self, value: str, test: str, pattern: str, allowed: str
    ) -> None:
        schema = {"type": "object", "properties": {"a": {"type": "array"}}}
        others = [pattern.format(number) for number in range(49)]
        condition = _condition(test, *others, allowed, on="a")
        # The arguments and the list are read as values too.
        values = [value.format(number) for number in range(MAX_VALUES - 2)]

        assert not _acts(condition, {"a": values}, schema=schema)

    def test_a_long_list_of_types_counts_for_every_argument(self) -> None:
        schema = {"type": ["object"] + ["x"] * (MAX_RULE_WORK // 3), "additionalProperties": True}
        once = _condition("matches", "x", on="a")
        twice = _condition("matches", "x", on=["a", "b"])

        assert not _acts(once, {"a": "y"}, schema=schema)
        assert _acts(twice, {"a": "y", "b": "y"}, schema=schema)


class TestTheShape:
    @pytest.mark.parametrize(
        "broken",
        [
            {"decision": "allow", "tool": {"source": "platform", "tool": "send"}},
            {"decision": "ask", "tool": {"source": "mcp", "tool": "send"}},
            {
                "decision": "ask",
                "tool": {"source": "mcp", "connection_id": str(MAIL), "catalog_key": "notion"},
            },
            {"decision": "ask", "tool": {"source": "platform"}, "when": [OUTSIDE]},
            {"decision": "ask", "tool": {"source": "shell", "tool": "send"}},
            {"decision": "ask", "tool": {"source": "platform", "tool": "send"}, "reason": "x"},
        ],
    )
    def test_a_rule_that_says_too_little_or_too_much_is_refused(
        self, broken: dict[str, Any]
    ) -> None:
        with pytest.raises(ValidationError):
            ToolRule.model_validate(broken)

    @pytest.mark.parametrize(
        ("condition", "field"),
        [
            (_condition("matches"), ("when", 0, "values")),
            (_condition("matches", " "), ("when", 0, "values", 0)),
            (_condition("emails_outside", "acme"), ("when", 0, "values")),
            (_condition("emails_outside", "*acme.com"), ("when", 0, "values")),
            (_condition("emails_outside", "ann@acme.com"), ("when", 0, "values")),
            (_condition("matches", "x", on=[]), ("when", 0, "arguments")),
            (_condition("matches", "x", on="a..b"), ("when", 0, "arguments", 0)),
            (_condition("matches", "x", on=".".join("a" * 11)), ("when", 0, "arguments", 0)),
        ],
    )
    def test_a_refusal_names_the_field(
        self, condition: dict[str, Any], field: tuple[str | int, ...]
    ) -> None:
        with pytest.raises(ValidationError) as refused:
            _rule(condition)

        assert refused.value.errors()[0]["loc"] == field

    def test_a_rule_that_refuses_asks_nobody(self) -> None:
        refusing = {"decision": "deny", "tool": {"source": "platform"}}

        with pytest.raises(ValidationError) as refused:
            OrganizationToolRuleSpec.model_validate(refusing | {"every_time": True})

        assert refused.value.errors()[0]["loc"] == ("every_time",)
        assert not OrganizationToolRuleSpec.model_validate(refusing).every_time

    def test_a_rule_survives_a_round_trip(self) -> None:
        rule = _rule(OUTSIDE, tool={"source": "mcp", "connection_id": str(MAIL), "tool": "send"})

        dumped = rule.model_dump(mode="json")
        assert dumped["tool"]["connection_id"] == str(MAIL)
        assert ToolRule.model_validate(dumped) == rule
        assert UUID(dumped["tool"]["connection_id"]) == MAIL


def test_hostile_text_is_answered_quickly() -> None:
    patterns = ["*a" * 40 + "b"] * 50
    text = ["a" * MAX_VALUE_CHARS] * (MAX_TEXT_CHARS // MAX_VALUE_CHARS)
    started = time.perf_counter()

    _acts(_condition("matches", *patterns), {"to": text})
    _acts(OUTSIDE, {"to": ["@" * MAX_VALUE_CHARS, '"' * MAX_VALUE_CHARS, "a@" * 10_000]})

    assert time.perf_counter() - started < 5
