#!/usr/bin/env python3
"""Validate the M0 authorization inventory in `docs/plans/authz/m0/`.

The inventory is filled by several agents and checked by others, so the
mechanical part - schemas, enums, IDs, cross-references, anchors against the
code, coverage of every search hit - is checked here, and a verifier only has to
judge whether each judgment is right. `docs/plans/authz/m0/README.md` is the
contract this script enforces.

Usage (from `backend/`, for the pinned interpreter and its pydantic and yaml)::

    uv run python3 ../scripts/authz_inventory_check.py                  # errors; coverage as progress
    uv run python3 ../scripts/authz_inventory_check.py --area routines  # coverage for one area
    uv run python3 ../scripts/authz_inventory_check.py --complete       # missing hits, unpinned rules and findings are errors
    uv run python3 ../scripts/authz_inventory_check.py --final          # and everything verified

Exits 1 when it finds an error, 0 otherwise. It is not wired into `make lint`:
the inventory is working material for one milestone, not a standing gate.
"""

import argparse
import ast
import fnmatch
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

REPO_ROOT = Path(__file__).resolve().parent.parent
INVENTORY = REPO_ROOT / "docs" / "plans" / "authz" / "m0"
AUTH_CONTEXT_SOURCE = REPO_ROOT / "backend" / "app" / "services" / "authz" / "types.py"

FindingId = Annotated[str, Field(pattern=r"^F-\d{3}$")]
RepoRef = Annotated[str, Field(pattern=r"^[^:\s]+:\d+$")]
ID_REF = re.compile(r"^(CS-\d{3}|R-\d{3}|B-\d{3}|F-\d{3}|M-[A-Z]+-\d{3})$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NotPinned(Strict):
    """A rule or finding that a matrix leaves unpinned, and why."""

    id: Annotated[str, Field(pattern=r"^(R-\d{3}|F-\d{3})$")]
    reason: str = Field(min_length=1)


class Meta(Strict):
    kind: Literal[
        "searches",
        "construction_sites",
        "rule_hits",
        "rules",
        "bugs",
        "findings",
        "principals",
        "matrix",
    ]
    schema_version: Literal[1]
    commit: str = Field(min_length=7)
    scope: str = Field(min_length=1)
    completeness_search: str | None = None
    prefix: Annotated[str, Field(pattern=r"^[A-Z]+$")] | None = None
    not_pinned: list[NotPinned] = []

    @model_validator(mode="after")
    def _not_pinned_only_in_matrix(self) -> Meta:
        if self.not_pinned and self.kind != "matrix":
            raise ValueError("not_pinned is allowed only in a matrix")
        return self


class Evidence(Strict):
    ref: RepoRef
    shows: str = Field(min_length=1)


class Disagreement(Strict):
    by: str = Field(min_length=1)
    field: str = Field(min_length=1)
    note: str = Field(min_length=1)
    resolved: bool = False


class Location(Strict):
    file: str
    line: int = Field(ge=1)
    symbol: str = Field(min_length=1)
    anchor: str = Field(min_length=1)


class Reviewed(Strict):
    """Fields every filled entry has: who wrote it, who checked it, and why."""

    filled_by: str = Field(min_length=1)
    status: Literal["draft", "verified"] = "draft"
    verified_by: str | None = None
    disagreements: list[Disagreement] = []
    evidence: list[Evidence] = []

    def review_errors(self) -> list[str]:
        if self.status != "verified":
            return []
        errors = []
        if not self.verified_by:
            errors.append("status is verified but verified_by is empty")
        elif self.verified_by == self.filled_by:
            errors.append("verified_by must be different from filled_by")
        if any(not item.resolved for item in self.disagreements):
            errors.append("status is verified but a disagreement is still open")
        return errors

    def undecided(self) -> list[str]:
        """Judgment fields still `unknown` or `unclear`; they block `verified`."""
        return []


class Search(Strict):
    id: Annotated[str, Field(pattern=r"^S-\d{2}$")]
    description: str
    pattern: str
    paths: list[str] = Field(min_length=1)
    purpose: Literal["completeness", "metric"]
    inventory: Literal["construction_sites", "rule_hits"] | None
    count_at_commit: int = Field(ge=0)

    @model_validator(mode="after")
    def _inventory_matches_purpose(self) -> Search:
        if (self.purpose == "completeness") != (self.inventory is not None):
            raise ValueError("a completeness search needs an inventory; a metric has none")
        re.compile(self.pattern)
        return self


class HistorySearch(Strict):
    id: Annotated[str, Field(pattern=r"^H-\d{2}$")]
    description: str
    command: str


class Area(Strict):
    name: str
    globs: list[str] = Field(min_length=1)


class SearchesFile(Strict):
    meta: Meta
    searches: list[Search]
    history: list[HistorySearch]
    areas: list[Area]


class ConstructionSite(Reviewed):
    id: Annotated[str, Field(pattern=r"^CS-\d{3}$")]
    location: Location
    area: str
    kind: Literal["construction", "mention"]
    origin: (
        Literal[
            "request",
            "agent_tool",
            "trigger_fire",
            "workflow_dispatch",
            "public_surface",
            "continuation",
            "system",
            "other",
        ]
        | None
    ) = None
    subject: (
        Literal[
            "caller",
            "run_person",
            "creator",
            "publisher",
            "starter",
            "decider",
            "owner_literal",
            "none",
            "other",
        ]
        | None
    ) = None
    fields_set: list[str] = []
    role_source: (
        Literal["fresh_member_lookup", "carried_from_ctx", "stored_value", "literal", "unknown"]
        | None
    ) = None
    membership_rechecked: Literal["yes", "no", "n/a", "unknown"] | None = None
    used_for: list[Literal["decision", "attribution", "audit", "data_routing", "tenant_only"]] = []
    equivalent_constructor: str | None = None
    verdict: (
        Literal["matches_constructor", "intentional_difference", "suspicious", "unclear"] | None
    ) = None
    rationale: str = Field(min_length=1)
    finding_ids: list[FindingId] = []
    existing_tests: list[str] = []

    @model_validator(mode="after")
    def _shape(self) -> ConstructionSite:
        judgments = {
            "origin": self.origin,
            "subject": self.subject,
            "role_source": self.role_source,
            "membership_rechecked": self.membership_rechecked,
            "verdict": self.verdict,
        }
        if self.kind == "mention":
            filled = [name for name, value in judgments.items() if value is not None]
            if filled or self.fields_set or self.used_for:
                raise ValueError(
                    "a mention carries only rationale; leave the judgment fields empty"
                )
            return self
        missing = [name for name, value in judgments.items() if value is None]
        if missing:
            raise ValueError(f"a construction needs {', '.join(missing)}")
        if not self.fields_set:
            raise ValueError("a construction needs fields_set")
        if not self.used_for:
            raise ValueError("a construction needs used_for")
        if not self.evidence:
            raise ValueError("a construction needs evidence for its judgments")
        if self.verdict == "suspicious" and not self.finding_ids:
            raise ValueError("a suspicious verdict needs finding_ids")
        if self.verdict == "matches_constructor" and not self.equivalent_constructor:
            raise ValueError("matches_constructor needs equivalent_constructor")
        return self

    def undecided(self) -> list[str]:
        values = {
            "role_source": self.role_source,
            "membership_rechecked": self.membership_rechecked,
            "verdict": self.verdict,
        }
        return [name for name, value in values.items() if value in ("unknown", "unclear")]


class RuleHit(Reviewed):
    search: Annotated[str, Field(pattern=r"^S-\d{2}$")]
    file: str
    line: int = Field(ge=1)
    disposition: Literal["rule", "duplicates_require", "not_a_check", "core"]
    rule_id: Annotated[str, Field(pattern=r"^R-\d{3}$")] | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> RuleHit:
        if (self.disposition == "rule") != (self.rule_id is not None):
            raise ValueError("rule_id is required for disposition rule and allowed for no other")
        if self.disposition != "rule" and not self.note:
            raise ValueError(f"disposition {self.disposition} needs a note")
        return self


class Rule(Reviewed):
    id: Annotated[str, Field(pattern=r"^R-\d{3}$")]
    name: str = Field(min_length=1)
    location: Location
    area: str
    kind: Literal[
        "resolve_access_branch",
        "perm_check",
        "scope_check",
        "app_admin_check",
        "ownership_compare",
        "auth_fact_check",
        "composite",
    ]
    resource: str = Field(min_length=1)
    action: str = Field(min_length=1)
    inputs: list[
        Literal[
            "role_perm",
            "scope",
            "grant",
            "ownership",
            "other_relation",
            "credential_type",
            "impersonation",
            "resource_state",
            "app_admin",
        ]
    ] = Field(min_length=1)
    monotonic: bool
    forbid_condition: str | None = None
    on_refusal: Literal[
        "authorization_error",
        "not_found",
        "tool_error",
        "filtered_out",
        "returns_false",
        "conflict",
        "invalid_input",
    ]
    target_milestone: Literal["M2", "M3", "M4", "M5", "M6", "none"]
    description: str = Field(min_length=1)
    finding_ids: list[FindingId] = []
    existing_tests: list[str] = []

    @model_validator(mode="after")
    def _shape(self) -> Rule:
        if not self.monotonic and not self.forbid_condition:
            raise ValueError("a non-monotonic rule needs forbid_condition")
        if not self.evidence:
            raise ValueError("a rule needs evidence")
        return self


class Bug(Reviewed):
    id: Annotated[str, Field(pattern=r"^B-\d{3}$")]
    ref: Annotated[str, Field(pattern=r"^(#\d+|commit:[0-9a-f]{7,40})$")]
    date: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    title: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    root_cause: Literal[
        "scattered_rule",
        "wrong_principal",
        "missing_tenant_filter",
        "ui_backend_mismatch",
        "other",
    ]
    preventable_by: Literal["M1", "M2", "M3", "M4", "M5", "none", "unknown"]
    regression_test: str | None = None
    finding_ids: list[FindingId] = []

    def undecided(self) -> list[str]:
        return ["preventable_by"] if self.preventable_by == "unknown" else []


class Finding(Reviewed):
    id: FindingId
    summary: str = Field(min_length=1)
    source_ids: list[str] = Field(min_length=1)
    severity: Literal["security", "correctness", "consistency"]
    issue: int | Literal["pending"] = "pending"
    fix_policy: Literal["separate_pr"] = "separate_pr"


class Principal(Strict):
    id: Annotated[str, Field(pattern=r"^P-[A-Z0-9-]+$")]
    description: str = Field(min_length=1)
    setup: str = Field(min_length=1)
    fixture: str | None = None


class Case(Reviewed):
    id: Annotated[str, Field(pattern=r"^M-[A-Z]+-\d{3}$")]
    principal: str
    resource: str = Field(min_length=1)
    action: str = Field(min_length=1)
    entry_point: str = Field(min_length=1)
    expected: Literal[
        "allowed",
        "authorization_error",
        "not_found",
        "principal_revoked",
        "tool_error",
        "filtered_out",
        "invalid_input",
        "conflict",
    ]
    source: list[str] = Field(min_length=1)
    pinned_as: Literal["current", "suspicious"]
    finding_ids: list[FindingId] = []
    test: str | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _shape(self) -> Case:
        if self.pinned_as == "suspicious" and not self.finding_ids:
            raise ValueError("a suspicious case needs finding_ids")
        if "resolve_access" in self.entry_point:
            raise ValueError("entry_point must be a public service method, not resolve_access")
        return self


@dataclass
class Loaded[E: Strict]:
    """A file's header and the entries that passed their schema."""

    meta: Meta
    entries: list[E]


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    progress: list[str] = field(default_factory=list)

    def error(self, where: str, message: str) -> None:
        self.errors.append(f"{where}: {message}")


class SourceCache:
    """Reads each repository file once, as lines."""

    def __init__(self) -> None:
        self._lines: dict[str, list[str] | None] = {}

    def lines(self, relative: str) -> list[str] | None:
        if relative not in self._lines:
            path = REPO_ROOT / relative
            self._lines[relative] = (
                path.read_text(encoding="utf-8").splitlines() if path.is_file() else None
            )
        return self._lines[relative]

    def line(self, relative: str, number: int) -> str | None:
        lines = self.lines(relative)
        if lines is None or not 1 <= number <= len(lines):
            return None
        return lines[number - 1]


def auth_context_fields() -> set[str]:
    """The dataclass's field names, read from source so the list cannot drift."""
    tree = ast.parse(AUTH_CONTEXT_SOURCE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Principal":
            return {
                item.target.id
                for item in node.body
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
            }
    raise SystemExit(f"class Principal not found in {AUTH_CONTEXT_SOURCE}")


def area_of(relative: str, areas: list[Area]) -> str:
    for area in areas:
        if any(fnmatch.fnmatch(relative, glob) for glob in area.globs):
            return area.name
    return "other"


def search_hits(search: Search) -> set[tuple[str, int]]:
    pattern = re.compile(search.pattern)
    hits: set[tuple[str, int]] = set()
    for glob in search.paths:
        for path in REPO_ROOT.glob(glob):
            if not path.is_file():
                continue
            relative = path.relative_to(REPO_ROOT).as_posix()
            for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(text):
                    hits.add((relative, number))
    return hits


def report_validation(where: str, exc: ValidationError, report: Report) -> None:
    for problem in exc.errors():
        location = ".".join(str(part) for part in problem["loc"])
        report.error(where, f"{location}: {problem['msg']}" if location else problem["msg"])


def read_yaml(path: Path, report: Report) -> object | None:
    where = path.relative_to(REPO_ROOT).as_posix()
    if not path.is_file():
        report.error(where, "file is missing")
        return None
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        report.error(where, f"not valid YAML: {exc}")
        return None


def load_searches(path: Path, report: Report) -> SearchesFile | None:
    raw = read_yaml(path, report)
    if raw is None:
        return None
    try:
        return SearchesFile.model_validate(raw)
    except ValidationError as exc:
        report_validation(path.relative_to(REPO_ROOT).as_posix(), exc, report)
        return None


def load_entries[E: Strict](
    path: Path, model: type[E], kind: str, report: Report
) -> Loaded[E] | None:
    """Validate each entry on its own, so one bad entry hides no other error."""
    where = path.relative_to(REPO_ROOT).as_posix()
    raw = read_yaml(path, report)
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != {"meta", "entries"}:
        report.error(where, "the file must have exactly two keys: meta and entries")
        return None
    try:
        meta = Meta.model_validate(raw["meta"])
    except ValidationError as exc:
        report_validation(f"{where} meta", exc, report)
        return None
    if meta.kind != kind:
        report.error(where, f"meta.kind is {meta.kind}, expected {kind}")
    if not isinstance(raw["entries"], list):
        report.error(where, "entries must be a list")
        return None
    entries: list[E] = []
    for index, item in enumerate(raw["entries"]):
        label = item.get("id") if isinstance(item, dict) else None
        try:
            entries.append(model.model_validate(item))
        except ValidationError as exc:
            report_validation(
                f"{where} entries[{index}]{f' {label}' if label else ''}", exc, report
            )
    return Loaded(meta=meta, entries=entries)


def check_location(
    where: str,
    location: Location,
    pattern: re.Pattern[str] | None,
    source: SourceCache,
    report: Report,
) -> None:
    text = source.line(location.file, location.line)
    if text is None:
        report.error(where, f"location {location.file}:{location.line} does not exist")
        return
    if text.strip() != location.anchor.strip():
        report.error(
            where,
            f"anchor does not match {location.file}:{location.line}, which reads "
            f"{text.strip()!r}; re-pin the entry",
        )
    if pattern is not None and not pattern.search(text):
        report.error(where, f"{location.file}:{location.line} does not match its search")


def check_evidence(where: str, entry: Reviewed, source: SourceCache, report: Report) -> None:
    for item in entry.evidence:
        file, _, number = item.ref.rpartition(":")
        if source.line(file, int(number)) is None:
            report.error(where, f"evidence {item.ref} does not exist")


def check_review(where: str, entry: Reviewed, final: bool, report: Report) -> None:
    for message in entry.review_errors():
        report.error(where, message)
    undecided = entry.undecided()
    if undecided and (entry.status == "verified" or final):
        report.error(where, f"still undecided: {', '.join(undecided)}")
    if final and entry.status != "verified":
        report.error(where, "not verified")


def coverage(
    label: str,
    hits: set[tuple[str, int]],
    entries: set[tuple[str, int]],
    areas: list[Area],
    only_area: str | None,
    complete: bool,
    report: Report,
) -> None:
    for file, line in sorted(entries - hits):
        report.error(label, f"entry for {file}:{line} matches no search hit")
    in_scope = {hit for hit in hits if only_area is None or area_of(hit[0], areas) == only_area}
    missing = sorted(in_scope - entries)
    report.progress.append(
        f"{label}: {len(in_scope) - len(missing)}/{len(in_scope)} hits covered"
        + (f" in area {only_area}" if only_area else "")
    )
    if complete:
        for file, line in missing:
            report.error(label, f"no entry for {file}:{line} (area {area_of(file, areas)})")


def matrix_coverage(
    rules: Loaded[Rule] | None,
    findings: Loaded[Finding] | None,
    matrices: dict[str, Loaded[Case] | None],
    only_area: str | None,
    complete: bool,
    report: Report,
) -> None:
    """Measure how many M4/M5 rules and findings a matrix case, a test or a waiver covers."""
    cited: dict[str, str] = {}
    for matrix in matrices.values():
        for case in matrix.entries if matrix else []:
            for ref in (*case.source, *case.finding_ids):
                cited.setdefault(ref, case.id)
    waived: set[str] = set()
    for stem, matrix in matrices.items():
        for item in matrix.meta.not_pinned if matrix else []:
            waived.add(item.id)
            if item.id in cited:
                report.error(
                    f"matrices/{stem}",
                    f"{item.id} is listed as not_pinned in matrices/{stem} but {cited[item.id]} cites it",
                )

    parts: list[str] = []
    in_universe = [
        rule
        for rule in (rules.entries if rules else [])
        if rule.target_milestone in ("M4", "M5") and (only_area is None or rule.area == only_area)
    ]
    for milestone in ("M4", "M5"):
        of_milestone = [rule for rule in in_universe if rule.target_milestone == milestone]
        uncovered = [
            rule
            for rule in of_milestone
            if rule.id not in cited and rule.id not in waived and not rule.existing_tests
        ]
        parts.append(f"rules {milestone} {len(of_milestone) - len(uncovered)}/{len(of_milestone)}")
        if complete:
            for rule in uncovered:
                report.error(
                    "matrix coverage",
                    f"rules {rule.id} ({milestone}, area {rule.area}): "
                    "no matrix case, existing test or not_pinned entry",
                )
    if only_area is None:
        all_findings = findings.entries if findings else []
        uncovered_findings = [
            item for item in all_findings if item.id not in cited and item.id not in waived
        ]
        parts.append(f"findings {len(all_findings) - len(uncovered_findings)}/{len(all_findings)}")
        if complete:
            for item in uncovered_findings:
                report.error(
                    "matrix coverage", f"findings {item.id}: no matrix case or not_pinned entry"
                )
    scope = f" in area {only_area}" if only_area else ""
    report.progress.append(f"matrix coverage{scope}: {', '.join(parts)}")


def tally(label: str, entries: Iterable[Reviewed]) -> str:
    items = list(entries)
    verified = sum(1 for item in items if item.status == "verified")
    return f"{label}: {len(items)} entries, {verified} verified"


def check_classification_boundary(report: Report) -> None:
    """A migrated slice must not quietly acquire another inline principal or admin bypass."""
    direct = {
        "backend/app/api/routes/v1/knowledge_gaps.py": {"classify_collection_answers"},
        "backend/app/services/knowledge_gaps.py": {
            "classify",
            "classify_direct_batch",
            "_classification_access",
        },
        "backend/app/worker/tasks/knowledge_gap_tasks.py": {"_classify"},
    }
    for relative, names in direct.items():
        tree = ast.parse((REPO_ROOT / relative).read_text())
        methods = {
            n.name: n
            for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        for missing in sorted(names - methods.keys()):
            report.error(relative, f"classification boundary {missing} moved; re-pin the guard")
        for name in sorted(names & methods.keys()):
            for node in ast.walk(methods[name]):
                if isinstance(node, ast.Call):
                    target = node.func
                    callee = (
                        target.attr
                        if isinstance(target, ast.Attribute)
                        else getattr(target, "id", None)
                    )
                    if callee in {"AuthContext", "Principal", "acting_as"}:
                        report.error(
                            f"{relative}:{node.lineno}",
                            f"{name} must not assemble a principal using {callee}",
                        )
                elif isinstance(node, (ast.Attribute, ast.keyword)):
                    field_name = node.attr if isinstance(node, ast.Attribute) else node.arg
                    if field_name in {"account_is_app_admin", "is_app_admin"}:
                        report.error(
                            f"{relative}:{node.lineno}",
                            f"{name} must not decide the app-admin bypass",
                        )


def run(only_area: str | None, complete: bool, final: bool) -> Report:
    report = Report()
    check_classification_boundary(report)
    source = SourceCache()
    searches_file = load_searches(INVENTORY / "searches.yaml", report)
    if searches_file is None:
        return report
    if searches_file.meta.kind != "searches":
        report.error("searches.yaml", f"meta.kind is {searches_file.meta.kind}, expected searches")
    searches = {search.id: search for search in searches_file.searches}
    areas = searches_file.areas
    area_names = {area.name for area in areas} | {"other"}
    if only_area is not None and only_area not in area_names:
        report.error("--area", f"unknown area {only_area}; known: {', '.join(sorted(area_names))}")
        return report

    sites = load_entries(
        INVENTORY / "construction_sites.yaml", ConstructionSite, "construction_sites", report
    )
    hits_file = load_entries(INVENTORY / "rule_hits.yaml", RuleHit, "rule_hits", report)
    rules = load_entries(INVENTORY / "rules.yaml", Rule, "rules", report)
    bugs = load_entries(INVENTORY / "bugs.yaml", Bug, "bugs", report)
    findings = load_entries(INVENTORY / "findings.yaml", Finding, "findings", report)
    principals = load_entries(INVENTORY / "principals.yaml", Principal, "principals", report)
    matrices = {
        path.stem: load_entries(path, Case, "matrix", report)
        for path in sorted((INVENTORY / "matrices").glob("*.yaml"))
    }

    ids: dict[str, str] = {}

    def register(where: str, identifier: str) -> None:
        if identifier in ids:
            report.error(where, f"id {identifier} is also used in {ids[identifier]}")
        ids[identifier] = where

    for name, parsed in [
        ("construction_sites", sites),
        ("rules", rules),
        ("bugs", bugs),
        ("findings", findings),
        ("principals", principals),
        *((f"matrices/{stem}", matrix) for stem, matrix in matrices.items()),
    ]:
        for entry in parsed.entries if parsed else []:
            register(name, entry.id)

    def check_refs(where: str, refs: Iterable[str], prefix: str | None = None) -> None:
        for ref in refs:
            if (prefix is None or ref.startswith(prefix)) and ID_REF.match(ref) and ref not in ids:
                report.error(where, f"reference {ref} does not exist")

    valid_fields = auth_context_fields()
    if sites:
        s01 = searches.get(sites.meta.completeness_search or "")
        if s01 is None:
            report.error("construction_sites", "meta.completeness_search names no search")
        pattern = re.compile(s01.pattern) if s01 else None
        for site in sites.entries:
            where = f"construction_sites {site.id}"
            check_location(where, site.location, pattern, source, report)
            check_evidence(where, site, source, report)
            check_review(where, site, final, report)
            check_refs(where, site.finding_ids)
            expected_area = area_of(site.location.file, areas)
            if site.area != expected_area:
                report.error(where, f"area is {site.area}, expected {expected_area}")
            unknown = sorted(set(site.fields_set) - valid_fields)
            if unknown:
                report.error(where, f"fields_set has no such Principal field: {unknown}")
        if s01:
            entries = {(site.location.file, site.location.line) for site in sites.entries}
            coverage(
                "construction_sites (S-01)",
                search_hits(s01),
                entries,
                areas,
                only_area,
                complete,
                report,
            )
        report.progress.append(tally("construction_sites", sites.entries))

    if hits_file:
        seen: set[tuple[str, str, int]] = set()
        for index, hit in enumerate(hits_file.entries):
            where = f"rule_hits[{index}] {hit.file}:{hit.line}"
            search = searches.get(hit.search)
            if search is None or search.inventory != "rule_hits":
                report.error(where, f"{hit.search} is not a rule_hits search")
                continue
            key = (hit.search, hit.file, hit.line)
            if key in seen:
                report.error(where, f"duplicate entry for {hit.search}")
            seen.add(key)
            text = source.line(hit.file, hit.line)
            if text is None or not re.search(search.pattern, text):
                report.error(where, f"line does not match {hit.search}")
            check_review(where, hit, final, report)
            if hit.rule_id:
                check_refs(where, [hit.rule_id])
        for search in searches.values():
            if search.inventory != "rule_hits":
                continue
            entries = {(file, line) for sid, file, line in seen if sid == search.id}
            coverage(
                f"rule_hits ({search.id})",
                search_hits(search),
                entries,
                areas,
                only_area,
                complete,
                report,
            )
        report.progress.append(tally("rule_hits", hits_file.entries))

    if rules:
        named = {hit.rule_id for hit in hits_file.entries} if hits_file else set()
        for rule in rules.entries:
            where = f"rules {rule.id}"
            check_location(where, rule.location, None, source, report)
            check_evidence(where, rule, source, report)
            check_review(where, rule, final, report)
            check_refs(where, rule.finding_ids)
            expected_area = area_of(rule.location.file, areas)
            if rule.area != expected_area:
                report.error(where, f"area is {rule.area}, expected {expected_area}")
            if rule.kind != "resolve_access_branch" and rule.id not in named:
                report.progress.append(f"rules {rule.id}: no rule_hits entry points to it")
        report.progress.append(tally("rules", rules.entries))

    if bugs:
        refs: set[str] = set()
        for bug in bugs.entries:
            where = f"bugs {bug.id}"
            if bug.ref in refs:
                report.error(where, f"{bug.ref} is recorded twice")
            refs.add(bug.ref)
            check_evidence(where, bug, source, report)
            check_review(where, bug, final, report)
            check_refs(where, bug.finding_ids)
        report.progress.append(tally("bugs", bugs.entries))

    if findings:
        for finding in findings.entries:
            where = f"findings {finding.id}"
            check_refs(where, finding.source_ids)
            for ref in finding.source_ids:
                if not ID_REF.match(ref):
                    report.error(where, f"source_ids must be IDs, got {ref!r}")
            check_review(where, finding, final, report)
            if final and finding.issue == "pending":
                report.error(where, "issue is still pending")
        report.progress.append(tally("findings", findings.entries))

    principal_ids = {principal.id for principal in principals.entries} if principals else set()
    for stem, matrix in matrices.items():
        if matrix is None:
            continue
        label = f"matrices/{stem}"
        if not matrix.meta.prefix:
            report.error(label, "meta.prefix is required for a matrix")
        for case in matrix.entries:
            where = f"{label} {case.id}"
            if matrix.meta.prefix and not case.id.startswith(f"M-{matrix.meta.prefix}-"):
                report.error(where, f"id must start with M-{matrix.meta.prefix}-")
            if case.principal not in principal_ids:
                report.error(where, f"principal {case.principal} is not in principals.yaml")
            check_refs(where, [*case.source, *case.finding_ids])
            check_evidence(where, case, source, report)
            check_review(where, case, final, report)
            if case.test:
                lines = source.lines(case.test.split("::", 1)[0])
                if lines is None:
                    report.error(where, f"test file for {case.test} does not exist")
                elif not any(case.id in text for text in lines):
                    report.error(where, f"test file for {case.test} does not mention {case.id}")
            elif final:
                report.error(where, "no test")
        report.progress.append(tally(label, matrix.entries))
        check_refs(label, [item.id for item in matrix.meta.not_pinned])

    matrix_coverage(rules, findings, matrices, only_area, complete, report)

    for search in searches.values():
        if search.purpose == "metric":
            now = len(search_hits(search))
            report.progress.append(
                f"metric {search.id} {search.pattern}: {now} (was {search.count_at_commit})"
            )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--area", help="report coverage for one area only")
    parser.add_argument("--complete", action="store_true", help="a hit with no entry is an error")
    parser.add_argument(
        "--final", action="store_true", help="--complete, and everything verified and tested"
    )
    args = parser.parse_args()
    report = run(args.area, args.complete or args.final, args.final)
    for line in report.progress:
        print(line)
    if report.errors:
        print(f"\n{len(report.errors)} error(s):")
        for line in report.errors:
            print(f"  {line}")
        return 1
    print("\nNo errors.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
