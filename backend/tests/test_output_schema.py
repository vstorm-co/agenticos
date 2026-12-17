"""Answer schemas the validator can take, and what a stored one it cannot still does.

An answer is validated by `StructuredDict(validate=True)`. Publishing refuses a
schema it cannot take; a version stored before that refusal keeps running with
exactly the unsupported keyword relaxed, and says so. Runs here go through
`FunctionModel` with answers shaped as providers send them: a forced tool call
whose arguments arrive as a JSON string, and native JSON schema output as text.
"""

import json
import logging
import time
import uuid
from importlib import import_module
from typing import Any

import pytest
from jsonschema import Draft202012Validator, validators
from pydantic import TypeAdapter
from pydantic_ai import StructuredDict
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.profiles import ModelProfile

from app.agents.factory import build_agent
from app.agents.failures import SCHEMA_MISMATCH, run_failure_summary
from app.agents.manifest import as_payload
from app.agents.model_resolver import ModelRequestSpec, ResolvedCredential
from app.agents.output_schema import (
    RelaxedKeyword,
    output_schema_problems,
    runnable_output_schema,
)
from app.agents.spec import AgentSpec
from app.core.secret_kinds import ApiKeySecret
from app.schemas.run_manifest import RunManifestRead
from app.services.agent_registry import _output_schema_problems

_LOOKAHEAD = {
    "type": "object",
    "properties": {
        "code": {"type": "string", "pattern": "^(?=[A-Z])[A-Z0-9]{3}$"},
        "score": {"type": "integer"},
    },
    "required": ["code", "score"],
}

_NARROWED = {
    "one-of-two-name-patterns": (
        {"type": "object", "patternProperties": {"^x": {}, "^(?=y)": {}}},
        [RelaxedKeyword("/patternProperties/^(?=y)", "patternProperties")],
    ),
    "lookahead": (_LOOKAHEAD, [RelaxedKeyword("/properties/code", "pattern")]),
    "backreference": (
        {"type": "object", "properties": {"pair": {"type": "string", "pattern": "^(a)\\1$"}}},
        [RelaxedKeyword("/properties/pair", "pattern")],
    ),
    "nested-schema": (
        {
            "type": "object",
            "properties": {
                "note": {"$schema": "http://json-schema.org/draft-07/schema#", "type": "string"}
            },
        },
        [RelaxedKeyword("/properties/note", "$schema")],
    ),
    "nested-schema-under-not-beside-a-pattern": (
        {
            "type": "object",
            "properties": {
                "pair": {"type": "string", "pattern": "^(a)\\1$"},
                "note": {
                    "not": {"$schema": "http://json-schema.org/draft-07/schema#", "type": "integer"}
                },
            },
        },
        [
            RelaxedKeyword("/properties/pair", "pattern"),
            RelaxedKeyword("/properties/note/not", "$schema"),
        ],
    ),
    "unevaluated-beside-pattern-properties": (
        {
            "type": "object",
            "patternProperties": {"^x_": {"type": "string"}},
            "unevaluatedProperties": False,
        },
        [RelaxedKeyword("", "unevaluatedProperties")],
    ),
    "dropped-pattern-beside-unevaluated": (
        {
            "type": "object",
            "properties": {"id": {"type": "string"}},
            "patternProperties": {"^(?=x)": {"type": "string"}},
            "unevaluatedProperties": False,
        },
        [
            RelaxedKeyword("/patternProperties/^(?=x)", "patternProperties"),
            RelaxedKeyword("", "unevaluatedProperties"),
        ],
    ),
    "pattern-property-name": (
        {
            "type": "object",
            "patternProperties": {"^(?!id)x": {"type": "string"}},
            "additionalProperties": False,
        },
        [
            RelaxedKeyword("/patternProperties/^(?!id)x", "patternProperties"),
            RelaxedKeyword("", "additionalProperties"),
        ],
    ),
}


def _model_spec() -> ModelRequestSpec:
    return ModelRequestSpec(
        profile_id=uuid.uuid4(),
        label="GPT-4.1 (prod)",
        provider="openai",
        model="gpt-4.1",
        params={},
        credential=ResolvedCredential(
            provider="openai", secret=ApiKeySecret(api_key="sk-test-key")
        ),
        fallbacks=[],
    )


def _tool_answers(*answers: dict[str, object]) -> FunctionModel:
    """A model calling the answer tool with arguments as a JSON string, as OpenAI sends them."""
    queue = iter(answers)

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(
            parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=json.dumps(next(queue)))]
        )

    return FunctionModel(respond)


def _native_answers(*answers: dict[str, object]) -> FunctionModel:
    """A thinking model answering in native JSON schema output, as Anthropic and Bedrock do."""
    queue = iter(answers)

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        assert info.model_request_parameters.output_mode == "native"
        return ModelResponse(parts=[TextPart(json.dumps(next(queue)))])

    profile = ModelProfile(
        supports_thinking=True,
        thinking_always_enabled=True,
        supports_json_schema_output=True,
        forced_tool_choice_disables_thinking=True,
    )
    return FunctionModel(respond, profile=profile)


_SCORE = {
    "type": "object",
    "properties": {"score": {"type": "integer"}, "tier": {"enum": ["hot", "cold"]}},
    "required": ["score"],
    "additionalProperties": False,
}


class TestAPublishedSchema:
    @pytest.mark.anyio
    @pytest.mark.parametrize("answers", [_tool_answers, _native_answers], ids=["tool", "native"])
    async def test_a_misshapen_answer_is_sent_back_with_what_is_wrong(self, answers):
        built = build_agent(
            AgentSpec(name="Scorer", output_schema=_SCORE),
            _model_spec(),
            organization_id=uuid.uuid4(),
        )
        model = answers({"score": "high", "tier": "warm"}, {"score": 91, "tier": "hot"})
        with built.agent.override(model=model):
            result = await built.agent.run("Score this lead", deps=built.deps)

        assert result.output == {"score": 91, "tier": "hot"}
        feedback = json.dumps(
            [
                part.content
                for message in result.all_messages()
                for part in message.parts
                if getattr(part, "part_kind", "")
                in {"retry-feedback", "user-prompt", "tool-return"}
            ],
            default=str,
        )
        assert "score" in feedback and "tier" in feedback

    @pytest.mark.anyio
    @pytest.mark.parametrize("answers", [_tool_answers, _native_answers], ids=["tool", "native"])
    async def test_spent_retries_store_the_schema_refusal_and_never_the_answer(self, answers):
        built = build_agent(
            AgentSpec(name="Scorer", output_schema=_SCORE),
            _model_spec(),
            organization_id=uuid.uuid4(),
        )
        model = answers(*[{"score": "PRIVATE_VALUE"}] * 3)
        with built.agent.override(model=model), pytest.raises(UnexpectedModelBehavior) as failed:
            await built.agent.run("Score this lead", deps=built.deps)

        summary = run_failure_summary(failed.value)

        assert summary.startswith(SCHEMA_MISMATCH)
        assert "PRIVATE_VALUE" not in summary

    @pytest.mark.anyio
    async def test_a_number_that_is_not_finite_is_sent_back(self):
        schema = {"type": "object", "properties": {"ratio": {"type": "number"}}}
        built = build_agent(
            AgentSpec(name="Ratio", output_schema=schema),
            _model_spec(),
            organization_id=uuid.uuid4(),
        )

        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            args = '{"ratio": NaN}' if len(messages) == 1 else '{"ratio": 0.5}'
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

        with built.agent.override(model=FunctionModel(respond)):
            result = await built.agent.run("Ratio", deps=built.deps)

        assert result.output == {"ratio": 0.5}
        assert result.usage.requests == 2

    def test_a_schema_the_validator_takes_has_no_problems(self):
        schema = {
            "type": "object",
            "$defs": {"tier": {"enum": ["hot", "cold"]}},
            "properties": {
                "name": {"type": "string", "pattern": "^[A-Za-z]+$"},
                "tier": {"$ref": "#/$defs/tier"},
                "copy": {"$ref": "#/properties/name"},
                "any": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                "free": True,
            },
        }

        assert output_schema_problems(schema) == []
        assert runnable_output_schema(schema) == (schema, ())

    @pytest.mark.parametrize(
        ("schema", "words"),
        [
            (
                {"type": "object", "properties": {"x": {"$ref": "https://example.test/x.json"}}},
                "must point inside the schema",
            ),
            ({"type": "object", "properties": {"x": {"$ref": "#/$defs/gone"}}}, "#/$defs/gone"),
            (
                {
                    "$schema": "http://json-schema.org/draft-04/schema#",
                    "type": "object",
                    "properties": {"x": {"$ref": 5}},
                },
                "must point inside the schema",
            ),
            (
                {
                    "type": "object",
                    "$defs": {"a": {"$anchor": "a", "type": "string"}},
                    "properties": {"x": {"$ref": "#a"}},
                },
                "must point inside the schema",
            ),
            (
                {
                    "type": "object",
                    "$defs": {"n": {"type": "object", "properties": {"c": {"$ref": "#/$defs/n"}}}},
                    "properties": {"x": {"$ref": "#/$defs/n"}},
                },
                "recursive",
            ),
        ],
        ids=["remote", "missing", "not-a-string", "anchor", "recursive"],
    )
    def test_a_reference_the_validator_cannot_follow_is_refused(self, schema, words):
        problems = output_schema_problems(schema)

        assert len(problems) == 1
        assert words in problems[0]

    def test_a_reference_into_an_array_must_name_an_item_that_exists(self):
        schema = {
            "type": "object",
            "allOf": [{"properties": {"a": {"type": "string"}}}],
            "properties": {"x": {"$ref": "#/allOf/0/properties/a"}, "y": {"$ref": "#/allOf/1"}},
        }

        assert [problem.split(" at ")[1] for problem in output_schema_problems(schema)] == [
            "/properties/y must point inside the schema, as `#/...`"
        ]

    def test_a_reference_to_the_root_resolves(self):
        assert output_schema_problems({"type": "object", "properties": {"x": {"$ref": "#"}}}) == []

    def test_every_system_agent_answer_type_is_validated_as_published(self):
        """The judge, the generators and the readers answer in Pydantic-made schemas."""
        types = [
            ("app.services.follow_ups", "_Steps"),
            ("app.services.knowledge_gaps", "KnowledgeGapDraft"),
            ("app.services.knowledge_gaps", "KnowledgeGapClassification"),
            ("app.services.improvement_search", "InstructionVariants"),
            ("app.services.scoring", "JudgeVerdict"),
            ("app.services.case_key_draft", "ExtractedKeys"),
            ("app.services.key_coverage", "JudgedCoverage"),
            ("app.services.memory_inbox", "MemoryInboxShadowResult"),
            ("app.services.memory.extraction", "_Extraction"),
            ("app.services.memory.corrections", "_Lesson"),
            ("app.services.case_generation.generation", "DraftedCases"),
            ("app.services.proactive._context_pipeline", "ContextDigest"),
            ("app.services.proactive._context_pipeline", "PersonalReading"),
            ("app.services.proactive._context_pipeline", "VerifiedReading"),
            ("app.services.proactive._nightly", "NightlyReading"),
            ("app.services.channels.observation", "NativeChannelJoinDecision"),
            ("app.services.channels.observation", "ChannelJoinDecision"),
        ]
        for module, name in types:
            schema = TypeAdapter(getattr(import_module(module), name)).json_schema()
            assert output_schema_problems(schema) == [], name
            assert runnable_output_schema(schema)[1] == (), name


_STARTS_WITH_A = {
    "properties": {"code": {"type": "string", "pattern": "^(?=a)"}},
    "required": ["code"],
}
_FLIPPED = {
    "not": (
        {"type": "object", "not": _STARTS_WITH_A},
        [RelaxedKeyword("/not/properties/code", "pattern"), RelaxedKeyword("", "not")],
        {"code": "b"},
    ),
    "one-of": (
        {"type": "object", "oneOf": [_STARTS_WITH_A, {"properties": {"code": {"const": "b"}}}]},
        [RelaxedKeyword("/oneOf/0/properties/code", "pattern"), RelaxedKeyword("", "oneOf")],
        {"code": "b"},
    ),
    "one-of-beside-any-of": (
        {
            "type": "object",
            "anyOf": [{"type": "object"}],
            "oneOf": [_STARTS_WITH_A, {"properties": {"code": {"const": "b"}}}],
        },
        [RelaxedKeyword("/oneOf/0/properties/code", "pattern"), RelaxedKeyword("", "oneOf")],
        {"code": "b"},
    ),
    "if-then-else": (
        {
            "type": "object",
            "if": _STARTS_WITH_A,
            "then": {"required": ["extra"]},
            "else": {"required": ["code"]},
        },
        [RelaxedKeyword("/if/properties/code", "pattern"), RelaxedKeyword("", "if")],
        {"code": "b"},
    ),
    "if-beside-unevaluated-properties": (
        {
            "type": "object",
            "properties": {"kind": {"type": "string"}},
            "if": {"properties": {"code": {"type": "string", "pattern": "^(?=a)"}}},
            "then": {},
            "unevaluatedProperties": False,
        },
        [
            RelaxedKeyword("/if/properties/code", "pattern"),
            RelaxedKeyword("", "unevaluatedProperties"),
            RelaxedKeyword("", "if"),
        ],
        {"kind": "k", "code": "abc"},
    ),
    "unevaluated-items-under-not": (
        {
            "type": "object",
            "properties": {
                "code": {"type": "string", "pattern": "^(?=a)"},
                "tags": {"not": {"prefixItems": [{}], "unevaluatedItems": False}},
            },
        },
        [
            RelaxedKeyword("/properties/code", "pattern"),
            RelaxedKeyword("/properties/tags/not", "unevaluatedItems"),
            RelaxedKeyword("/properties/tags", "not"),
        ],
        {"code": "ab", "tags": [1, 2]},
    ),
    "contains-with-max": (
        {
            "type": "object",
            "properties": {
                "tags": {"type": "array", "contains": {"pattern": "^(?=a)"}, "maxContains": 1}
            },
        },
        [
            RelaxedKeyword("/properties/tags/contains", "pattern"),
            RelaxedKeyword("/properties/tags", "maxContains"),
        ],
        {"tags": ["a", "b"]},
    ),
    "reference-under-not": (
        {
            "type": "object",
            "$defs": {"a": {"type": "string", "pattern": "^(?=a)"}},
            "properties": {"code": {"not": {"$ref": "#/$defs/a"}}, "name": {"$ref": "#/$defs/a"}},
        },
        [RelaxedKeyword("/$defs/a", "pattern"), RelaxedKeyword("/properties/code", "not")],
        {"code": "b", "name": "ab"},
    ),
    "negated-definition-used-under-not": (
        {
            "type": "object",
            "$defs": {"d": {"not": {"type": "string", "pattern": "^(?=a)"}}},
            "properties": {"x": {"not": {"$ref": "#/$defs/d"}}},
        },
        [
            RelaxedKeyword("/$defs/d/not", "pattern"),
            RelaxedKeyword("/$defs/d", "not"),
            RelaxedKeyword("/properties/x", "not"),
        ],
        {"x": "ab"},
    ),
    "anchor-under-not": (
        {
            "type": "object",
            "$defs": {"d": {"$anchor": "dee", "type": "string", "pattern": "^(?=a)"}},
            "properties": {"x": {"not": {"$ref": "#dee"}}},
        },
        [RelaxedKeyword("/$defs/d", "pattern"), RelaxedKeyword("/properties/x", "not")],
        {"x": "b"},
    ),
    "dynamic-reference-under-not": (
        {
            "type": "object",
            "$defs": {"d": {"$dynamicAnchor": "dee", "type": "string", "pattern": "^(?=a)"}},
            "properties": {"x": {"not": {"$dynamicRef": "#dee"}}},
        },
        [RelaxedKeyword("/$defs/d", "pattern"), RelaxedKeyword("/properties/x", "not")],
        {"x": "b"},
    ),
    "pointer-below-a-nested-id-under-not": (
        {
            "type": "object",
            "$defs": {
                "d": {
                    "$id": "inner",
                    "$defs": {"p": {"type": "string", "pattern": "^(?=a)"}},
                    "not": {"$ref": "#/$defs/p"},
                }
            },
            "properties": {"x": {"$ref": "#/$defs/d"}},
        },
        [RelaxedKeyword("/$defs/d/$defs/p", "pattern"), RelaxedKeyword("/$defs/d", "not")],
        {"x": "b"},
    ),
    "double-negation": (
        {"type": "object", "not": {"not": _STARTS_WITH_A}},
        [
            RelaxedKeyword("/not/not/properties/code", "pattern"),
            RelaxedKeyword("", "not"),
            RelaxedKeyword("/not", "not"),
        ],
        {"code": "ab"},
    ),
}

_SAMPLE_ANSWERS = [
    {},
    {"code": "a"},
    {"code": "ab"},
    {"code": "b"},
    {"code": "ABC", "score": 1},
    {"code": "AB1", "score": 2},
    {"code": "abc", "kind": "k"},
    {"code": "b", "extra": 1},
    {"code": "ab", "tags": [1, 2]},
    {"code": "ab", "tags": [1]},
    {"tags": ["a", "b"]},
    {"tags": ["a", "a"]},
    {"x": "ab"},
    {"x": "b"},
    {"x": 1},
    {"code": "b", "name": "ab"},
    {"code": "a", "name": "b"},
    {"pair": "aa"},
    {"pair": "ab"},
    {"note": "n"},
    {"x_a": "s"},
    {"x_a": 1},
    {"id": "a", "xray": "b"},
    {"id": "a", "other": "b"},
    {"xa": "s", "y": 1},
    {"ya": 1},
]


class TestAStoredSchemaTheValidatorCannotTake:
    @pytest.mark.parametrize(("schema", "relaxed"), _NARROWED.values(), ids=_NARROWED.keys())
    def test_only_the_unsupported_keyword_is_dropped_from_a_copy(self, schema, relaxed):
        stored = json.dumps(schema)

        runnable, dropped = runnable_output_schema(schema)

        assert list(dropped) == relaxed
        assert json.dumps(schema) == stored
        StructuredDict(runnable, validate=True)

    def test_dropping_a_pattern_never_refuses_a_name_it_allowed(self):
        schema = _NARROWED["dropped-pattern-beside-unevaluated"][0]
        runnable, _ = runnable_output_schema(schema)

        answer = TypeAdapter(StructuredDict(runnable, validate=True))

        assert answer.validate_python({"id": "a", "xray": "b"}) == {"id": "a", "xray": "b"}

    @pytest.mark.parametrize(
        ("schema", "relaxed", "accepted"), _FLIPPED.values(), ids=_FLIPPED.keys()
    )
    def test_a_keyword_under_a_negation_takes_the_negation_out_instead(
        self, schema, relaxed, accepted
    ):
        """Dropping a keyword under `not`, `if`, `oneOf` or `maxContains` would refuse more."""
        assert Draft202012Validator(schema).is_valid(accepted)

        runnable, dropped = runnable_output_schema(schema)

        assert list(dropped) == relaxed
        assert TypeAdapter(StructuredDict(runnable, validate=True)).validate_python(accepted)
        problems = output_schema_problems(schema)
        assert [problem for problem in problems if "linear time" in problem]
        assert all("linear time" in problem or "`$ref`" in problem for problem in problems)

    def test_a_definition_reached_many_ways_is_relaxed_in_linear_time(self):
        """Each definition is reachable twice from the one above it: 2**30 ways to the last."""
        depth = 30
        defs: dict[str, Any] = {
            f"d{level}": {"anyOf": [{"$ref": f"#/$defs/d{level + 1}"}] * 2}
            for level in range(depth)
        }
        defs[f"d{depth}"] = {"type": "string", "pattern": "(a)\\1"}
        schema = {"type": "object", "$defs": defs, "properties": {"x": {"$ref": "#/$defs/d0"}}}
        started = time.monotonic()

        _, dropped = runnable_output_schema(schema)

        assert list(dropped) == [RelaxedKeyword(f"/$defs/d{depth}", "pattern")]
        assert time.monotonic() - started < 5

    def test_a_recursive_negation_is_taken_out_once(self):
        schema = {
            "type": "object",
            "$defs": {"d": {"pattern": "^(?=a)", "not": {"$ref": "#/$defs/d"}}},
            "properties": {"x": {"$ref": "#/$defs/d"}},
        }

        runnable, dropped = runnable_output_schema(schema)

        assert list(dropped) == [
            RelaxedKeyword("/$defs/d", "pattern"),
            RelaxedKeyword("/$defs/d", "not"),
        ]
        assert runnable["$defs"]["d"] == {}

    @pytest.mark.parametrize(
        "schema",
        [schema for schema, _ in _NARROWED.values()]
        + [schema for schema, _, _ in _FLIPPED.values()],
    )
    def test_every_answer_the_stored_schema_allowed_is_still_allowed(self, schema):
        """The old validator's verdict on each sample answer, against the relaxed copy's."""
        stored = validators.validator_for(schema)(schema)
        relaxed = TypeAdapter(StructuredDict(runnable_output_schema(schema)[0], validate=True))
        answers = _SAMPLE_ANSWERS + [answer for _, _, answer in _FLIPPED.values()]

        allowed = [answer for answer in answers if stored.is_valid(answer)]

        assert allowed
        for answer in allowed:
            assert relaxed.validate_python(answer) == answer

    @pytest.mark.parametrize(("schema", "relaxed"), _NARROWED.values(), ids=_NARROWED.keys())
    def test_publishing_refuses_it_on_the_answer_format_field(self, schema, relaxed):
        problems = _output_schema_problems(AgentSpec(name="Old", output_schema=schema))

        refused = [keyword for keyword in relaxed if keyword.keyword != "additionalProperties"]
        assert len(problems.messages) == len(refused)
        assert [field["field"] for field in problems.fields] == ["output_schema"] * len(refused)
        assert all(
            keyword.path in message
            for keyword, message in zip(refused, problems.messages, strict=True)
        )

    def test_a_spec_without_an_answer_format_has_nothing_to_refuse(self):
        assert _output_schema_problems(AgentSpec(name="Prose")).messages == []

    def test_a_verbatim_old_document_still_loads(self):
        old = (
            "spec_version: 16\n"
            "name: Coder\n"
            "instructions: Give a code.\n"
            "output_schema:\n"
            "  type: object\n"
            "  properties:\n"
            "    code: {type: string, pattern: '^(?=[A-Z])[A-Z0-9]{3}$'}\n"
            "    score: {type: integer}\n"
            "  required: [code, score]\n"
        )

        assert AgentSpec.from_yaml(old).output_schema == _LOOKAHEAD
        assert AgentSpec.model_validate({"name": "Coder", "output_schema": _LOOKAHEAD})

    @pytest.mark.anyio
    async def test_it_runs_with_the_rest_still_enforced_and_says_what_went_unchecked(self, caplog):
        agent_id, version_id, run_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        built = build_agent(
            AgentSpec.from_yaml(AgentSpec(name="Coder", output_schema=_LOOKAHEAD).to_yaml()),
            _model_spec(),
            organization_id=uuid.uuid4(),
            agent_id=agent_id,
            agent_version_id=version_id,
            run_id=run_id,
        )
        model = _tool_answers({"code": "PRIVATE"}, {"code": "lower case", "score": 3})
        with caplog.at_level(logging.WARNING), built.agent.override(model=model):
            result = await built.agent.run("Code it", deps=built.deps)

        assert result.output == {"code": "lower case", "score": 3}
        assert result.usage.requests == 2
        assert built.recorder.relaxed_output_schema == [
            {
                "path": "/properties/code",
                "keyword": "pattern",
                "note": RelaxedKeyword("/properties/code", "pattern").note,
            }
        ]
        assert "Republish" in built.recorder.relaxed_output_schema[0]["note"]
        (record,) = [r for r in caplog.records if r.message == "output_schema_relaxed"]
        assert record.agent_id == str(agent_id)
        assert record.agent_version_id == str(version_id)
        assert record.run_id == str(run_id)
        assert record.schema_paths == ["/properties/code pattern"]
        assert "PRIVATE" not in str(record.__dict__)

    def test_a_relaxed_root_keyword_is_logged_at_the_root(self, caplog):
        schema = _NARROWED["unevaluated-beside-pattern-properties"][0]
        with caplog.at_level(logging.WARNING):
            built = build_agent(
                AgentSpec(name="Map", output_schema=schema),
                _model_spec(),
                organization_id=uuid.uuid4(),
            )

        (record,) = [r for r in caplog.records if r.message == "output_schema_relaxed"]
        assert record.schema_paths == ["/ unevaluatedProperties"]
        assert record.agent_id is None and record.agent_version_id is None and record.run_id is None
        assert "the root" in built.recorder.relaxed_output_schema[0]["note"]

    def test_the_run_manifest_carries_the_note(self):
        built = build_agent(
            AgentSpec(name="Coder", output_schema=_LOOKAHEAD),
            _model_spec(),
            organization_id=uuid.uuid4(),
        )

        manifest = RunManifestRead(
            run_id=uuid.uuid4(), recorded_at="2026-12-15T10:00:00Z", **as_payload(built.recorder)
        )

        assert [(entry.path, entry.keyword) for entry in manifest.relaxed_output_schema] == [
            ("/properties/code", "pattern")
        ]

    def test_a_manifest_recorded_before_the_note_existed_still_reads(self):
        manifest = RunManifestRead(run_id=uuid.uuid4(), recorded_at="2026-12-15T10:00:00Z")

        assert manifest.relaxed_output_schema == []
