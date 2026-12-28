"""Tests for skills - organizational know-how handed to agents.

The things worth guarding: script execution stays off until there is a sandbox,
a skill that disappears after publish degrades the agent rather than breaking
the run, and an uploaded file is refused unless the model could actually read
it - by name and by content both.
"""

import uuid
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from sqlalchemy.exc import IntegrityError

from app.agents.capabilities.skills import SAFE_SKILL_TOOLS, SkillBody, Skills
from app.agents.spec import SkillBindingSpec
from app.core.exceptions import AlreadyExistsError, BadRequestError, InUseError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName, Scope
from app.db.models.resource_grant import GrantLevel, Visibility
from app.db.models.skill import Skill
from app.db.models.skill_version import SkillVersionSource
from app.schemas.skill import SkillResourceUpdate, SkillUpdate
from app.services import agent_templates, skill_library
from app.services.skill_library import LibraryResource, LibrarySkill
from app.services.skills import (
    MAX_RESOURCE_BYTES,
    SUGGESTED_CATEGORIES,
    SkillService,
    UnavailableSkill,
    _clean_resource_path,
    _encode_resource,
)

SKILLS_PATH = "app.services.skills"


@pytest.fixture(autouse=True)
def _used_nowhere(monkeypatch: pytest.MonkeyPatch) -> None:
    """No agent binds anything here; `test_resource_usage` covers the query."""

    async def nowhere(*_args: object, resource_ids: list[UUID], **_kwargs: object):
        return {resource_id: [] for resource_id in resource_ids}

    async def no_skill_agents(*_args: object, skill_ids: list[UUID], **_kwargs: object):
        return {skill_id: [] for skill_id in skill_ids}

    async def no_forks(*_args: object, skill_ids: list[UUID], **_kwargs: object):
        return dict.fromkeys(skill_ids, 0)

    monkeypatch.setattr("app.services.skills.agents_serving_skills", no_skill_agents)
    monkeypatch.setattr("app.services.skills.groups_sharing", nowhere)
    monkeypatch.setattr("app.services.skills.agents_drafting_skills", no_skill_agents)
    monkeypatch.setattr("app.services.skills.agents_using_skill", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        "app.services.skills.skill_version_repo.count_active_forks", AsyncMock(side_effect=no_forks)
    )
    monkeypatch.setattr(
        "app.services.skills.skill_github_repo.get_many", AsyncMock(return_value={})
    )
    monkeypatch.setattr("app.services.skills.skill_github_repo.get", AsyncMock(return_value=None))


@pytest.fixture(autouse=True)
def recorded(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Every new version, recorded as the service asked for it.

    What a version holds and how it is numbered is `integration/test_skill_versions`'s,
    against a real database; here it is enough to know which writes made one.
    """
    record = AsyncMock()
    monkeypatch.setattr("app.services.skill_versions.SkillVersionService.record_main", record)
    return record


@pytest.fixture(autouse=True)
def _no_suites(monkeypatch: pytest.MonkeyPatch) -> None:
    """No eval suite watches a skill here; `integration/test_eval_suites` covers that."""
    monkeypatch.setattr("app.services.eval_suite.EvalSuiteService.dependency_changed", AsyncMock())


def _ctx(role: str = OrgRoleName.OWNER, *, org_id=None, user_id=None) -> AuthContext:
    return AuthContext(
        user_id=user_id or uuid.uuid4(),
        organization_id=org_id or uuid.uuid4(),
        role=role,
    )


def _skill(name="refunds", resources=None, *, ctx=None, owner_user_id=None):
    """A skill row; given a `ctx` it is one the caller owns, so role scope reaches it."""
    skill = MagicMock()
    skill.id = uuid.uuid4()
    skill.organization_id = ctx.organization_id if ctx else uuid.uuid4()
    skill.owner_user_id = owner_user_id or (ctx.user_id if ctx else uuid.uuid4())
    skill.visibility = Visibility.PRIVATE.value
    skill.name = name
    skill.description = "How refunds are handled."
    skill.content = "# Refunds\n\nCheck the order first."
    skill.version = 1
    skill.resources = resources or []
    skill.archived_at = None
    return skill


def _row(name: str) -> Skill:
    """A real ORM row, for the tests that go through the response schema.

    Deliberately not the `MagicMock` above: a mock answers every attribute,
    including `built_in` and `file_count`, which are not on the row at all -
    so an assertion about them would hold against a response that never
    carried them.
    """
    return Skill(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        name=name,
        description="How refunds are handled.",
        content="---\nname: x\n---\n\n# Refunds\n\nCheck the order first.",
        category=None,
        visibility="org",
        version=1,
        resources=[],
    )


def _bundled(key: str, *, resources: tuple[str, ...] = ()) -> LibrarySkill:
    """One folder of the shipped library, as `skill_library.library()` reads it.

    The real dataclass rather than a mock: `size_bytes` is derived from the
    content, and a mock would answer with something for it whether the service
    passed the file through or not.
    """
    return LibrarySkill(
        key=key,
        name=key,
        description=f"What {key} is for.",
        category=None,
        content=f"# {key}",
        resources=tuple(LibraryResource(name=name, content="body") for name in resources),
    )


def _resource(name="template.md", content="Dear {name},"):
    """One of a skill's files, as the repository hands it back."""
    resource = MagicMock()
    resource.id = uuid.uuid4()
    resource.name = name
    resource.description = None
    resource.content = content
    return resource


def _db():
    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    # `record_audit` reads the chain head and takes the per-org lock, both via
    # `execute`; the mock must await and answer the head read with an empty chain.
    db.execute = AsyncMock()
    db.execute.return_value.scalar_one_or_none.return_value = None
    return db


class TestCatalogConstruction:
    """Each skill is a deferred capability; only its files are a tool."""

    def test_the_in_memory_catalog_lists_each_skill_as_a_capability(self) -> None:
        """The model reads the catalog in its own capability list, not in a tool."""
        catalog = Skills(skills=[_skill(), _skill(name="tone-of-voice")])
        assert catalog.skill_names == ["refunds", "tone-of-voice"]
        assert catalog.directories == ()
        assert catalog.registries == ()

    def test_a_skill_carries_its_body_and_is_loaded_on_demand(self):
        """Names and descriptions up front; the body only once it is asked for."""
        leaves = []
        Skills(skills=[_skill()]).apply(leaves.append)

        (skill,) = [leaf for leaf in leaves if leaf.id == "refunds"]
        assert skill.defer_loading is True
        assert skill.get_description() == "How refunds are handled."
        assert "Check the order first." in "".join(skill.get_instructions())

    def test_a_proposed_body_is_served_in_place_of_the_stored_one(self):
        """How an eval checks a skill change: the agent is the same, the skill is not."""
        stored = _skill()
        leaves = []
        Skills(
            skills=[stored],
            bodies={stored.id: SkillBody(description="Refunds, revised.", content="Say 30 days.")},
        ).apply(leaves.append)

        (skill,) = [leaf for leaf in leaves if leaf.id == "refunds"]
        assert skill.get_description() == "Refunds, revised."
        assert "Say 30 days." in "".join(skill.get_instructions())

    def test_script_execution_is_not_exposed(self):
        """Without a sandbox, run_skill_script is remote code execution."""
        toolset = Skills(skills=[_skill(resources=[_resource()])]).get_toolset()
        assert toolset is not None
        assert "run_skill_script" not in toolset.tools
        assert set(SAFE_SKILL_TOOLS) == set(toolset.tools)

    def test_skills_with_no_files_carry_no_tool(self):
        """A tool that could only ever answer "nothing here" is context wasted."""
        assert Skills(skills=[_skill()]).get_toolset() is None

    def test_resources_travel_with_their_skill(self):
        resource = MagicMock()
        resource.name = "template.md"
        resource.description = "Reply template"
        resource.content = "Dear {name},"
        catalog = Skills(skills=[_skill(resources=[resource])])
        assert [file.name for file in catalog.packages["refunds"].resources] == ["template.md"]


class TestAgentBinding:
    @pytest.mark.anyio
    async def test_an_agent_bound_to_no_skills_asks_the_database_nothing(self):
        """Most agents have no skills; that must not cost a query per run."""
        with patch("app.services.skills.skill_repo.get_many", new=AsyncMock()) as get_many:
            assert await SkillService(_db()).resolve_for_agent(_ctx(), []) == []

        assert get_many.await_count == 0

    @pytest.mark.anyio
    async def test_a_deleted_skill_degrades_the_agent_not_the_run(self):
        ctx = _ctx()
        present = _skill()
        missing_id = uuid.uuid4()

        with patch(
            "app.services.skills.skill_repo.get_many",
            new=AsyncMock(return_value={present.id: present}),
        ):
            resolved = await SkillService(_db()).resolve_for_agent(ctx, [present.id, missing_id])

        assert resolved == [present]

    @pytest.mark.anyio
    async def test_a_deleted_skill_is_reported_by_id_alone(self, caplog):
        """The id is already in the caller's own spec; a row from another tenant
        leaves the same absence as a deleted one, so neither is described."""
        ctx = _ctx()
        missing_id = uuid.uuid4()

        with patch(f"{SKILLS_PATH}.skill_repo.get_many", new=AsyncMock(return_value={})):
            unavailable: list[UnavailableSkill] = []
            served = await SkillService(_db()).resolve_for_agent(
                ctx, [missing_id], unavailable=unavailable
            )

        assert served == []
        assert unavailable == [UnavailableSkill(skill_id=missing_id, reason="deleted")]
        [record] = [r for r in caplog.records if r.message == "bound_skill_unavailable"]
        assert record.__dict__["reason"] == "deleted"
        assert record.__dict__["organization_id"] == str(ctx.organization_id)

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("binding", "reason"),
        [({"version": 3}, "version_deleted"), ({"fork_id": uuid.uuid4()}, "fork_deleted")],
    )
    async def test_a_pin_whose_version_or_fork_is_gone_is_reported_with_its_skill(
        self, binding, reason
    ):
        """And not served from main instead: a pin promises one text, and main's
        newest is a different one."""
        ctx = _ctx()
        skill = _skill(ctx=ctx)

        with (
            patch(
                f"{SKILLS_PATH}.skill_repo.get_many", new=AsyncMock(return_value={skill.id: skill})
            ),
            patch(
                f"{SKILLS_PATH}.skill_version_repo.get_by_numbers", new=AsyncMock(return_value={})
            ),
            patch(f"{SKILLS_PATH}.skill_version_repo.get_fork", new=AsyncMock(return_value=None)),
        ):
            unavailable: list[UnavailableSkill] = []
            served = await SkillService(_db()).resolve_for_agent(
                ctx,
                [skill.id],
                bindings=[SkillBindingSpec(skill_id=skill.id, **binding)],
                unavailable=unavailable,
            )

        assert served == []
        assert unavailable == [UnavailableSkill(skill_id=skill.id, reason=reason, skill=skill)]

    @pytest.mark.anyio
    async def test_a_run_reads_a_skill_the_runner_could_not_reach_themselves(self):
        """Binding is lending, and the gate is publish - deliberately not the run.

        A member's role reaches shared skills only, so this one is a skill they
        could not open in the UI. The agent still reads it, exactly as it still
        searches a collection nobody shared with the person asking: the publisher
        was checked when the version was frozen
        (`AgentRegistryService.skill_problems`), and re-checking per runner would
        make one published version answer differently for two colleagues.
        """
        ctx = _ctx(OrgRoleName.MEMBER)
        private = _skill(ctx=ctx, owner_user_id=uuid.uuid4())

        with patch(
            f"{SKILLS_PATH}.skill_repo.get_many",
            new=AsyncMock(return_value={private.id: private}),
        ):
            assert await SkillService(_db()).resolve_for_agent(ctx, [private.id]) == [private]

    @pytest.mark.anyio
    async def test_a_run_with_no_subject_still_reads_the_agents_skills(self):
        """The concrete reason a per-runner check here would be wrong.

        An API key, an embedded widget and a channel message all run on a context
        with no subject, and `resolve_access` refuses every one of those by
        design - so a runner-scoped check would strip every skill from exactly the
        surfaces a published agent exists to be reached through.
        """
        ctx = AuthContext.anonymous(uuid.uuid4())
        skill = _skill(ctx=ctx)

        with patch(
            f"{SKILLS_PATH}.skill_repo.get_many", new=AsyncMock(return_value={skill.id: skill})
        ):
            assert await SkillService(_db()).resolve_for_agent(ctx, [skill.id]) == [skill]

    @pytest.mark.anyio
    async def test_binding_order_is_preserved(self):
        """The order skills appear in is the order the model sees them listed."""
        ctx = _ctx()
        first, second = _skill(name="a"), _skill(name="b")

        with patch(
            "app.services.skills.skill_repo.get_many",
            new=AsyncMock(return_value={first.id: first, second.id: second}),
        ):
            resolved = await SkillService(_db()).resolve_for_agent(ctx, [second.id, first.id])

        assert [skill.name for skill in resolved] == ["b", "a"]


class TestSkillManagement:
    @pytest.mark.anyio
    async def test_duplicate_names_are_refused(self):
        """The name is how the model refers to a skill; two is an ambiguity."""
        with (
            patch(
                "app.services.skills.skill_repo.get_by_name",
                new=AsyncMock(return_value=_skill()),
            ),
            pytest.raises(AlreadyExistsError) as refused,
        ):
            await SkillService(_db()).create(_ctx(), name="refunds", description="x", content="")

        assert refused.value.details == {"name": "refunds"}
        # The refusal is expected, recoverable and one keystroke from being
        # resolved, so it has to name both ways out rather than only report
        # that the name is taken.
        assert "refunds" in refused.value.message
        assert "choose a different one" in refused.value.message
        assert "edit it" in refused.value.message

    @pytest.mark.anyio
    @pytest.mark.parametrize("name", ["Refund Policy", "planning"])
    async def test_the_service_refuses_a_name_the_schema_would(self, name):
        """An applied skill proposal creates a skill from an agent's directory
        name with no `SkillCreate` in between, so the service checks it too."""
        create = AsyncMock()
        with (
            patch("app.services.skills.skill_repo.get_by_name", new=AsyncMock(return_value=None)),
            patch("app.services.skills.skill_repo.create", new=create),
            pytest.raises(BadRequestError) as refused,
        ):
            await SkillService(_db()).create(_ctx(), name=name, description="x", content="")

        assert refused.value.details == {"name": name}
        create.assert_not_awaited()

    @pytest.mark.anyio
    async def test_creation_is_audited(self):
        with (
            patch("app.services.skills.skill_repo.get_by_name", new=AsyncMock(return_value=None)),
            patch(
                "app.services.skills.skill_repo.create",
                new=AsyncMock(return_value=_skill()),
            ),
            patch("app.services.skills.record_audit", new=AsyncMock()) as audit,
        ):
            await SkillService(_db()).create(
                _ctx(), name="refunds", description="How refunds work", content="# Refunds"
            )
        assert audit.call_args.kwargs["action"] == "skill.created"

    @pytest.mark.anyio
    async def test_a_skill_you_cannot_reach_is_indistinguishable_from_one_that_is_not_there(self):
        """Otherwise the error message becomes an oracle for enumerating skill ids.

        Another organization's skill never comes back from the org-scoped
        lookup at all; one inside the organization that the caller may not see
        is refused after it. Both must read exactly the same, down to the
        details, or a member can probe for skills they were never shown.
        """
        ctx = _ctx(OrgRoleName.MEMBER)
        forbidden = _skill(ctx=ctx, owner_user_id=uuid.uuid4())

        with (
            patch("app.services.skills.skill_repo.get", new=AsyncMock(return_value=forbidden)),
            patch(
                "app.services.access.resource_grant_repo.get_level",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError) as refused,
        ):
            await SkillService(_db()).get(ctx, forbidden.id)

        with (
            patch("app.services.skills.skill_repo.get", new=AsyncMock(return_value=None)),
            pytest.raises(NotFoundError) as absent,
        ):
            await SkillService(_db()).get(ctx, forbidden.id)

        assert refused.value.message == absent.value.message
        assert refused.value.details == absent.value.details == {"skill_id": str(forbidden.id)}

    @pytest.mark.anyio
    async def test_the_organizations_skills_are_listed(self):
        ctx = _ctx()
        mine = _skill(ctx=ctx)

        with patch(
            "app.services.skills.skill_repo.list_visible", new=AsyncMock(return_value=([mine], 1))
        ) as list_visible:
            listed, total = await SkillService(_db()).list_skills(ctx)

        assert listed == [mine]
        assert total == 1
        assert list_visible.call_args.kwargs["organization_id"] == ctx.organization_id

    @pytest.mark.anyio
    async def test_the_listing_marks_a_skill_installed_from_the_library(self):
        """`built_in` is a name match, because an install keeps nothing else.

        A row that came from the shipped library and one somebody typed are the
        same shape; only the name says which, so an install that renamed on the
        way in would be indistinguishable from local work.
        """
        ctx = _ctx()
        installed, local = _row("refunds"), _row("our-own-thing")
        starter_skill = _row("agent-budgets")
        bundled = MagicMock()
        bundled.name = "refunds"

        with (
            patch(
                f"{SKILLS_PATH}.skill_repo.list_visible",
                new=AsyncMock(return_value=([installed, starter_skill, local], 3)),
            ),
            patch(f"{SKILLS_PATH}.skill_repo.list_categories", new=AsyncMock(return_value=[])),
            patch(
                f"{SKILLS_PATH}.skill_repo.list_names",
                new=AsyncMock(return_value={"refunds", "agent-budgets", "our-own-thing"}),
            ),
            patch(f"{SKILLS_PATH}.skill_library.library", return_value=[bundled]),
            patch(
                f"{SKILLS_PATH}.skill_library.architect_names",
                return_value=frozenset({"our-own-thing"}),
            ),
        ):
            listing = await SkillService(_db()).list_readable(ctx)

        assert [item.built_in for item in listing.items] == [True, True, False]
        assert [item.architect for item in listing.items] == [False, False, True]
        # The card peeks at the body without the listing carrying it: front
        # matter is dropped, because the card already shows the name.
        assert listing.items[0].excerpt == "# Refunds\n\nCheck the order first."

    @pytest.mark.anyio
    async def test_the_listing_carries_the_filters_the_page_cannot(self):
        """`total`, `categories` and the suggestions all outlive the page.

        Paging or searching narrows `items` and must not narrow any of them: a
        pager needs the count before paging, and a filter chip that vanished
        with the page it filtered would strand whoever pressed it.
        """
        ctx = _ctx()

        with (
            patch(
                f"{SKILLS_PATH}.skill_repo.list_visible",
                new=AsyncMock(return_value=([_row("refunds")], 87)),
            ),
            patch(
                f"{SKILLS_PATH}.skill_repo.list_categories",
                new=AsyncMock(return_value=["devops", "support"]),
            ),
            patch(f"{SKILLS_PATH}.skill_repo.list_names", new=AsyncMock(return_value=set())),
            patch(f"{SKILLS_PATH}.skill_library.library", return_value=[]),
        ):
            listing = await SkillService(_db()).list_readable(ctx, search="refund", limit=1)

        assert len(listing.items) == 1
        assert listing.total == 87
        assert listing.categories == ["devops", "support"]
        assert listing.suggested_categories == list(SUGGESTED_CATEGORIES)

    @pytest.mark.anyio
    async def test_a_role_that_sees_everything_never_looks_up_grants(self):
        """A query per listing, on every page, for a set that cannot widen anything."""
        ctx = _ctx(OrgRoleName.OWNER)

        with (
            patch(
                "app.services.access.resource_grant_repo.list_shared_ids", new=AsyncMock()
            ) as shared_ids,
            patch(
                "app.services.skills.skill_repo.list_visible",
                new=AsyncMock(return_value=([], 0)),
            ) as list_visible,
        ):
            await SkillService(_db()).list_skills(ctx)

        assert shared_ids.await_count == 0
        assert list_visible.call_args.kwargs["view_scope"] is Scope.ALL
        assert list_visible.call_args.kwargs["shared_ids"] == []

    @pytest.mark.anyio
    async def test_named_skills_narrow_the_listing_and_never_widen_a_section(self):
        """A review's cards ask for its skills by id, under every other filter."""
        ctx = _ctx(OrgRoleName.OWNER)
        named, other, outside = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

        with patch(
            "app.services.skills.skill_repo.list_visible",
            new=AsyncMock(return_value=([], 0)),
        ) as list_visible:
            await SkillService(_db()).list_skills(ctx, ids=[named, outside])
            assert list_visible.call_args.kwargs["only_ids"] == [named, outside]

            await SkillService(_db()).list_skills(
                ctx, section_ids=[named, other], ids=[named, outside]
            )
            assert list_visible.call_args.kwargs["only_ids"] == [named]

            await SkillService(_db()).list_skills(ctx)
            assert list_visible.call_args.kwargs["only_ids"] is None

    @pytest.mark.anyio
    async def test_a_narrower_role_lists_only_theirs_plus_what_was_shared(self):
        """The listing must admit exactly the rows resolve_access would, one by one.

        A viewer's role scope is "mine plus what was shared with me", so the
        query gets their user id for the ownership predicate and the granted
        ids for the shared one - and never the whole organization.
        """
        ctx = _ctx(OrgRoleName.VIEWER)
        shared = uuid.uuid4()

        with (
            patch(
                "app.services.access.resource_grant_repo.list_shared_ids",
                new=AsyncMock(return_value=[shared]),
            ) as shared_ids,
            patch(
                "app.services.skills.skill_repo.list_visible",
                new=AsyncMock(return_value=([], 0)),
            ) as list_visible,
        ):
            await SkillService(_db()).list_skills(ctx)

        assert shared_ids.call_args.kwargs["minimum_level"] is GrantLevel.READ
        assert list_visible.call_args.kwargs["view_scope"] is Scope.SHARED
        assert list_visible.call_args.kwargs["shared_ids"] == [shared]
        assert list_visible.call_args.kwargs["user_id"] == ctx.user_id

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        ("role", "view_scope"),
        [
            pytest.param(OrgRoleName.OWNER, Scope.ALL, id="owner"),
            pytest.param(OrgRoleName.MEMBER, Scope.SHARED, id="member"),
        ],
    )
    async def test_shared_with_me_looks_up_grants_exactly_once(
        self, role: str, view_scope: Scope
    ) -> None:
        """Owners need an explicit lookup and members can reuse the scope lookup."""
        ctx = _ctx(role)
        granted = uuid.uuid4()

        with (
            patch(
                "app.services.skills.resource_grant_repo.list_shared_ids",
                new=AsyncMock(return_value=[granted]),
            ) as shared_ids,
            patch(
                "app.services.skills.skill_repo.list_visible",
                new=AsyncMock(return_value=([], 0)),
            ) as list_visible,
        ):
            await SkillService(_db()).list_skills(ctx, shared_with_me=True)

        assert shared_ids.await_count == 1
        assert list_visible.call_args.kwargs["view_scope"] is view_scope
        assert list_visible.call_args.kwargs["shared_with_me"] is True
        assert list_visible.call_args.kwargs["shared_ids"] == [granted]

    @pytest.mark.anyio
    async def test_the_search_is_the_databases_and_so_is_the_page(self):
        """The client never holds an organization's whole set, so it cannot filter one."""
        ctx = _ctx()

        with patch(
            "app.services.skills.skill_repo.list_visible", new=AsyncMock(return_value=([], 0))
        ) as list_visible:
            await SkillService(_db()).list_skills(ctx, search="refund", skip=50, limit=25)

        assert list_visible.call_args.kwargs["search"] == "refund"
        assert list_visible.call_args.kwargs["skip"] == 50
        assert list_visible.call_args.kwargs["limit"] == 25

    @pytest.mark.anyio
    async def test_the_category_filter_and_the_sort_are_the_databases_too(self):
        """Same reason as the search: a page of fifty cannot be regrouped client-side.

        Plural: the filter is a multi-select, and "either shelf" has to reach
        the query as the whole list, not as whichever entry won.
        """
        ctx = _ctx()

        with patch(
            "app.services.skills.skill_repo.list_visible", new=AsyncMock(return_value=([], 0))
        ) as list_visible:
            await SkillService(_db()).list_skills(
                ctx, categories=["devops", "data"], sort="updated"
            )

        assert list_visible.call_args.kwargs["categories"] == ["devops", "data"]
        assert list_visible.call_args.kwargs["sort"] == "updated"

    def test_a_skill_cannot_take_the_name_of_a_capability(self):
        """A skill is a deferred capability, filed under its name in the same
        namespace as `planning` and the rest - so this name could be created and
        then made any agent that also had that capability unrunnable, refused by
        the library before the first token (#1704 review)."""
        import pytest as _pytest
        from pydantic import ValidationError

        from app.schemas.skill import SkillCreate

        with _pytest.raises(ValidationError):
            SkillCreate(name="planning", description="d")

        assert SkillCreate(name="refunds", description="d").name == "refunds"

    @pytest.mark.parametrize(
        "name",
        [
            "Product description writer",
            "Refund-Policy",
            "refund_policy",
            "refund policy",
            "-refunds",
            "refunds-",
            "refund--policy",
        ],
    )
    def test_a_skill_name_must_be_an_agent_skills_id(self, name):
        """The name is the id a model loads the skill by, written the way models
        write it: lowercase letters and digits joined by single hyphens (#1911)."""
        from pydantic import ValidationError

        from app.schemas.skill import SkillCreate

        with pytest.raises(ValidationError, match="lowercase letters, digits and hyphens"):
            SkillCreate(name=name, description="d")

    def test_digits_and_single_hyphens_are_a_valid_skill_name(self):
        from app.schemas.skill import SkillCreate

        assert SkillCreate(name="iso-27001-audit", description="d").name == "iso-27001-audit"

    def test_every_suggested_category_is_storable(self):
        """The pickers offer these before an organization invents its own; a
        suggestion the create endpoint would then refuse is a trap, so each one
        must pass the same validation a typed category does."""
        from app.schemas.skill import SkillCreate
        from app.services.skills import SUGGESTED_CATEGORIES

        assert SUGGESTED_CATEGORIES
        assert len(set(SUGGESTED_CATEGORIES)) == len(SUGGESTED_CATEGORIES)
        for name in SUGGESTED_CATEGORIES:
            SkillCreate(name="x", description="d", category=name)

    @pytest.mark.anyio
    async def test_a_skill_is_created_on_the_shelf_it_was_given(self):
        with (
            patch("app.services.skills.skill_repo.get_by_name", new=AsyncMock(return_value=None)),
            patch(
                "app.services.skills.skill_repo.create", new=AsyncMock(return_value=_skill())
            ) as create,
            patch("app.services.skills.record_audit", new=AsyncMock()),
        ):
            await SkillService(_db()).create(
                _ctx(), name="refunds", description="x", content="", category="support"
            )

        assert create.call_args.kwargs["category"] == "support"

    @pytest.mark.anyio
    async def test_an_edit_of_the_text_is_a_new_main_version(self, recorded):
        """The row takes the new text, and the row as it then stands is recorded."""
        ctx = _ctx()
        skill = _skill(ctx=ctx)

        with (
            patch("app.services.skills.skill_repo.get", new=AsyncMock(return_value=skill)),
            patch(
                "app.services.skills.skill_repo.update", new=AsyncMock(return_value=skill)
            ) as update,
        ):
            updated = await SkillService(_db()).update(
                ctx, skill.id, SkillUpdate(content="# New policy")
            )

        assert update.call_args.kwargs["update_data"] == {"content": "# New policy"}
        recorded.assert_awaited_once_with(
            ctx, skill, source=SkillVersionSource.EDIT, proposal_id=None
        )
        assert updated is skill

    @pytest.mark.anyio
    async def test_a_new_category_alone_is_no_new_version(self, recorded):
        """An agent reads the text and the description; the shelf a person files it on
        changes nothing it executes."""
        ctx = _ctx()
        skill = _skill(ctx=ctx)

        with (
            patch("app.services.skills.skill_repo.get", new=AsyncMock(return_value=skill)),
            patch("app.services.skills.skill_repo.update", new=AsyncMock(return_value=skill)),
            patch("app.services.skills.record_audit", new=AsyncMock()),
        ):
            await SkillService(_db()).update(
                ctx, skill.id, SkillUpdate(category="support", content=skill.content)
            )

        recorded.assert_not_awaited()

    @pytest.mark.anyio
    async def test_an_edit_is_audited_with_what_changed(self):
        """The highest-consequence of the three skill events.

        Creating and deleting a skill were already audited; editing one changes
        what every bound agent executes on its next run without changing which
        agents are affected, so it is the one most worth attributing later.
        """
        ctx = _ctx()
        skill = _skill(ctx=ctx)

        with (
            patch("app.services.skills.skill_repo.get", new=AsyncMock(return_value=skill)),
            patch("app.services.skills.skill_repo.update", new=AsyncMock(return_value=skill)),
            patch("app.services.skills.record_audit", new=AsyncMock()) as audit,
        ):
            await SkillService(_db()).update(ctx, skill.id, SkillUpdate(content="# New policy"))

        recorded = audit.call_args.kwargs
        assert recorded["action"] == "skill.updated"
        assert recorded["target_id"] == str(skill.id)
        assert "content" in recorded["details"]["fields"]

    @pytest.mark.anyio
    async def test_editing_a_skill_you_cannot_edit_writes_nothing(self):
        """Viewing and editing are separate permissions; the edit check is the one that counts."""
        ctx = _ctx(OrgRoleName.VIEWER)
        skill = _skill(ctx=ctx, owner_user_id=uuid.uuid4())

        with (
            patch("app.services.skills.skill_repo.get", new=AsyncMock(return_value=skill)),
            patch(
                "app.services.access.resource_grant_repo.get_level",
                new=AsyncMock(return_value=None),
            ),
            patch("app.services.skills.skill_repo.update", new=AsyncMock()) as update,
            pytest.raises(NotFoundError),
        ):
            await SkillService(_db()).update(ctx, skill.id, SkillUpdate(content="# Rewritten"))

        assert update.await_count == 0

    @pytest.mark.anyio
    async def test_deleting_a_skill_takes_the_grants_that_pointed_at_it(self):
        """The grant table is generic - no foreign key, so nothing cascades for it.

        Left behind, those rows share an id that no longer means anything, and
        they would silently apply to whatever reuses it.
        """
        ctx = _ctx()
        skill = _skill(ctx=ctx)

        with (
            patch("app.services.skills.skill_repo.get", new=AsyncMock(return_value=skill)),
            patch(
                "app.services.skills.resource_grant_repo.delete_for_resource", new=AsyncMock()
            ) as drop_grants,
            patch("app.services.skills.skill_repo.delete", new=AsyncMock()) as delete,
            patch("app.services.skills.record_audit", new=AsyncMock()) as audit,
        ):
            await SkillService(_db()).delete(ctx, skill.id)

        assert drop_grants.call_args.kwargs["resource_type"] == "skill"
        assert drop_grants.call_args.kwargs["resource_id"] == skill.id
        assert drop_grants.call_args.kwargs["organization_id"] == ctx.organization_id
        assert delete.call_args.args[1] is skill
        assert audit.call_args.kwargs["action"] == "skill.deleted"
        assert audit.call_args.kwargs["target_id"] == str(skill.id)

    @pytest.mark.anyio
    async def test_a_skill_an_agent_uses_is_not_deleted(self):
        """Its agents name the versions they run, which must not vanish from under them.
        The refusal names the agents the caller may see and counts the rest."""
        ctx = _ctx()
        skill = _skill(ctx=ctx)
        seen, unseen = MagicMock(id=uuid.uuid4()), MagicMock(id=uuid.uuid4())
        seen.name = "Refund desk"

        with (
            patch("app.services.skills.skill_repo.get", new=AsyncMock(return_value=skill)),
            patch(
                "app.services.skills.agents_using_skill",
                new=AsyncMock(return_value=[seen, unseen]),
            ),
            patch("app.services.skills.accessible_ids", new=AsyncMock(return_value={seen.id})),
            patch("app.services.skills.skill_repo.delete", new=AsyncMock()) as delete,
            pytest.raises(InUseError) as refused,
        ):
            await SkillService(_db()).delete(ctx, skill.id)

        assert refused.value.details == {
            "agents": [{"id": seen.id, "name": "Refund desk"}],
            "hidden": 1,
        }
        assert "'Refund desk' and 1 more you cannot see" in refused.value.message
        delete.assert_not_awaited()

    @pytest.mark.anyio
    async def test_removing_it_from_agents_locks_them_before_the_skill(self):
        """A draft save locks its agent, then holds the skill: the other order deadlocks."""
        ctx = _ctx()
        skill = _skill(ctx=ctx)
        first, second = MagicMock(id=uuid.UUID(int=1)), MagicMock(id=uuid.UUID(int=2))
        order: list[object] = []

        async def lock_agent(_db, agent_id, **_kwargs):
            order.append(agent_id)

        async def lock_skill(_db, skill_id):
            order.append(skill_id)

        with (
            patch("app.services.skills.skill_repo.get", new=AsyncMock(return_value=skill)),
            patch(
                "app.services.skills.agents_using_skill",
                new=AsyncMock(side_effect=[[second, first], [second, first], []]),
            ),
            patch("app.services.skills.agent_repo.get", new=AsyncMock(side_effect=lock_agent)),
            patch("app.services.skills.skill_repo.lock_for_delete", new=lock_skill),
            patch("app.services.skill_agents.SkillAgentService.remove_skill", new=AsyncMock()),
            patch("app.services.skills.skill_repo.delete", new=AsyncMock()) as delete,
        ):
            await SkillService(_db()).delete(ctx, skill.id, remove_from_agents=True)

        assert order == [first.id, second.id, skill.id]
        delete.assert_awaited_once()


class TestTheListingOnlyReads:
    """A listing answers with what is there; it does not write while it reads.

    It used to top itself up, copying in any bundled skill the organization did
    not have - so a deleted one came back on the next visit, and the only way to
    retire a shipped skill was to disable it. The gallery is where a skill is
    chosen now, and `seed-skills` is how a deployment pushes a new bundled one
    out on purpose.
    """

    @pytest.mark.anyio
    async def test_a_deleted_bundled_skill_stays_deleted(self, mock_db_session: AsyncMock) -> None:
        # No skills at all, which is what an organization whose owner deleted
        # the shipped three looks like. Nothing is written to fill the gap.
        service = SkillService(mock_db_session)
        with (
            patch(f"{SKILLS_PATH}.skill_repo.list_visible", new=AsyncMock(return_value=([], 0))),
            patch(f"{SKILLS_PATH}.skill_repo.list_categories", new=AsyncMock(return_value=[])),
            patch.object(service, "install_from_library", new=AsyncMock()) as install,
        ):
            page = await service.list_readable(_ctx())

        assert page.items == []
        install.assert_not_awaited()


class TestSkillLibrary:
    """The skills this deployment ships with, and what installing one does."""

    def test_a_bundled_skill_carries_its_files(self):
        """The whole point of the folder shape: a skill is a body plus the
        detail it loads on demand."""
        from app.services import skill_library

        skill = skill_library.get("code-review")

        assert skill is not None
        assert skill.description
        assert {resource.name for resource in skill.resources} == {
            "checklist.md",
            "review-comment.md",
        }
        assert all(resource.size_bytes > 0 for resource in skill.resources)

    @pytest.mark.parametrize("key", ["visual-design", "artifact-pages", "presentation-decks"])
    def test_visual_recipes_are_available_without_loading_them_with_the_procedure(self, key):
        skill = skill_library.get(key)
        assert skill is not None
        recipe = next(
            resource
            for resource in skill.resources
            if resource.name == "references/design-recipes.md"
        )
        assert recipe.size_bytes > 1000
        assert recipe.content not in skill.content
        assert "references/design-recipes.md" in skill.content
        assert "Current tool contracts" in skill.content

    def test_every_bundled_skill_names_its_shelf(self):
        """The listing groups by category, and a shipped skill that arrived
        uncategorized would sit outside every chip from its first day."""
        from app.services import skill_library

        by_key = {skill.key: skill.category for skill in skill_library.library()}

        assert by_key["code-review"] == "engineering"
        assert by_key["incident-report"] == "operations"
        assert by_key["refund-policy"] == "support"

    def test_the_frontmatter_is_not_left_in_the_body(self):
        """The model reads the body; a YAML header in it is noise it has to
        parse around."""
        from app.services import skill_library

        skill = skill_library.get("refund-policy")

        assert skill is not None
        assert not skill.content.startswith("---")
        assert "# Refunds" in skill.content

    def test_a_manifest_with_only_a_description_uses_the_folder_name_and_no_category(
        self, tmp_path: Path
    ) -> None:
        from app.services.skill_library import _read

        folder = tmp_path / "plain"
        folder.mkdir()
        (folder / "SKILL.md").write_text("---\ndescription: Plain.\n---\n\nBody.\n")

        skill = _read(folder)

        assert skill.category is None
        assert (skill.key, skill.name, skill.content) == ("plain", "plain", "Body.")

    def test_a_manifest_with_no_description_is_refused(self, tmp_path):
        """The description is what the model reads before deciding to load the
        body - a skill without one can never be chosen."""
        from app.services.skill_library import _read

        folder = tmp_path / "nameless"
        folder.mkdir()
        (folder / "SKILL.md").write_text("---\nname: nameless\n---\n\nBody.\n")

        with pytest.raises(ValueError, match="no description"):
            _read(folder)

    @pytest.mark.anyio
    async def test_installing_copies_the_body_and_every_file(self):
        ctx = _ctx()
        created = MagicMock(id=uuid.uuid4(), name="code-review")

        with (
            patch(f"{SKILLS_PATH}.skill_repo.get_by_name", new=AsyncMock(return_value=None)),
            patch(
                f"{SKILLS_PATH}.skill_repo.create", new=AsyncMock(return_value=created)
            ) as create,
            patch(f"{SKILLS_PATH}.skill_repo.create_resource", new=AsyncMock()) as add_resource,
            patch(f"{SKILLS_PATH}.record_audit", new=AsyncMock()) as audit,
        ):
            await SkillService(_db()).install_from_library(ctx, "code-review")

        # A later seed uses the fingerprint to distinguish edited copies.
        bundled = skill_library.get("code-review")
        assert bundled is not None
        assert create.call_args.kwargs["library_fingerprint"] == bundled.fingerprint
        assert create.call_args.kwargs["name"] == "code-review"
        assert create.call_args.kwargs["content"]
        # The copy keeps the shelf the library put it on, and lands visible to
        # the whole organization - seeding is for everybody, not the seeder.
        assert create.call_args.kwargs["category"] == "engineering"
        assert create.call_args.kwargs["visibility"] == Visibility.ORG
        assert {call.kwargs["name"] for call in add_resource.await_args_list} == {
            "checklist.md",
            "review-comment.md",
        }
        assert [call.kwargs["action"] for call in audit.await_args_list] == [
            "skill.created",
            "skill.installed",
        ]
        # The actor on a seeded install is the first owner as an attribution,
        # not as a person who acted - the marker is what keeps the entry honest.
        assert audit.await_args_list[-1].kwargs["details"]["seeded"] is True

    def test_a_fingerprint_changes_with_what_a_skill_says_and_not_with_file_order(self):
        from app.services.skill_library import fingerprint

        base = {"description": "d", "category": None, "content": "Body."}
        files = [("a.md", "one", None), ("b.md", "two", None)]

        assert fingerprint(**base, resources=files) == fingerprint(
            **base, resources=reversed(files)
        )
        assert fingerprint(**base, resources=files) != fingerprint(
            **base, resources=[("a.md", "one", None), ("b.md", "changed", None)]
        )
        assert fingerprint(**base, resources=files) != fingerprint(
            **{**base, "category": "design"}, resources=files
        )
        # Saving through the API trims a final newline; that is not an edit.
        assert fingerprint(**base, resources=files) == fingerprint(
            **{**base, "content": "Body.\n"},
            resources=[("a.md", "one\n", None), ("b.md", "two", "")],
        )
        # A description written on a copy's file is an edit; the shipped files have none.
        assert fingerprint(**base, resources=files) != fingerprint(
            **base, resources=[("a.md", "one", "Ours"), ("b.md", "two", None)]
        )

    @pytest.mark.anyio
    async def test_refreshing_something_that_does_not_ship_is_refused(self):
        with pytest.raises(NotFoundError, match="No such bundled skill"):
            await SkillService(_db()).refresh_from_library(_ctx(), "not-a-skill")

    @pytest.mark.anyio
    async def test_installing_something_that_does_not_ship_is_refused(self):
        with pytest.raises(NotFoundError, match="No such bundled skill"):
            await SkillService(_db()).install_from_library(_ctx(), "not-a-skill")

    @pytest.mark.anyio
    async def test_installing_twice_is_refused_by_name(self):
        """Two skills of one name is a reference the model cannot resolve, and
        the second install would silently produce one."""
        ctx = _ctx()

        with (
            patch(
                f"{SKILLS_PATH}.skill_repo.get_by_name",
                new=AsyncMock(return_value=MagicMock()),
            ),
            patch(f"{SKILLS_PATH}.skill_repo.create_resource", new=AsyncMock()) as add_resource,
            patch(f"{SKILLS_PATH}.record_audit", new=AsyncMock()),
            pytest.raises(AlreadyExistsError),
        ):
            await SkillService(_db()).install_from_library(ctx, "code-review")

        assert add_resource.await_count == 0


@pytest.mark.anyio
async def test_the_library_sync_leaves_an_archived_copy_and_refreshes_the_rest():
    """An archived copy is read-only: the sync passes over it instead of stopping."""
    ctx = _ctx(OrgRoleName.OWNER)
    archived, live = _row("refunds"), _row("incidents")
    archived.archived_at = datetime.now(UTC)
    refresh = AsyncMock()

    with (
        patch(
            f"{SKILLS_PATH}.audit_log_repo.installed_skill_keys",
            new=AsyncMock(return_value=set()),
        ),
        patch(
            f"{SKILLS_PATH}.skill_library.library",
            return_value=[_bundled("refunds"), _bundled("incidents")],
        ),
        patch(
            f"{SKILLS_PATH}.skill_repo.get_by_name",
            new=AsyncMock(side_effect=[archived, live]),
        ),
        patch.object(SkillService, "_refresh_bundled", refresh),
    ):
        await SkillService(_db()).synchronize_library(ctx)

    assert [call.args[2] for call in refresh.await_args_list] == [live]


class TestResourceNames:
    """What an uploaded file may be called.

    A resource name is a key in a table rather than a location on disk, so
    nothing here escapes anything today. It is refused anyway, for two reasons:
    a name that *reads* as an escape is one nobody reviewing a skill can reason
    about, and this refusal is the only thing standing between an upload and
    the filesystem the day one of these names is joined onto a path.
    """

    @pytest.mark.parametrize(
        "raw",
        [
            "../secrets.md",
            "references/../../etc/passwd",
            "..\\..\\windows\\hosts",
            "./../x.md",
            "references/..",
        ],
    )
    def test_a_name_that_steps_outside_the_skill_is_refused(self, raw):
        with pytest.raises(BadRequestError) as refused:
            _clean_resource_path(raw)

        assert "cannot step outside" in refused.value.message
        assert refused.value.details == {"name": raw}

    @pytest.mark.parametrize("raw", ["notes..md", "references/..hidden.md", "a/b..c/d.md"])
    def test_two_dots_inside_a_segment_are_part_of_a_file_name_not_a_step(self, raw):
        """The check is on whole segments. Refusing every name containing two
        dots would reject files people really have and teach them the rule is
        about characters rather than about stepping out of the skill."""
        assert _clean_resource_path(raw) == raw

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("references\\workflows.md", "references/workflows.md"),
            ("/skill/./references//workflows.md", "skill/references/workflows.md"),
        ],
    )
    def test_whatever_the_browser_sent_normalizes_to_one_name(self, raw, expected):
        """A directory picker adds a leading folder and Windows sends
        backslashes. The same file uploaded from two machines has to land on
        one row, because the name is what the model asks for."""
        assert _clean_resource_path(raw) == expected

    @pytest.mark.parametrize("raw", ["", "/", ".", "./", "//"])
    def test_a_name_that_normalizes_to_nothing_is_refused(self, raw):
        """A row keyed on the empty string is a file no model can ever ask for."""
        with pytest.raises(BadRequestError) as refused:
            _clean_resource_path(raw)

        assert refused.value.message == "A file needs a name"
        assert refused.value.details == {"name": raw}

    def test_a_path_longer_than_the_column_is_refused_rather_than_truncated(self):
        """`skill_resources.name` is 128 characters. Truncating would collapse
        two deep paths onto one name, and the second upload would then silently
        overwrite the first."""
        assert len(_clean_resource_path("a" * 128)) == 128

        with pytest.raises(BadRequestError, match="128 characters"):
            _clean_resource_path("references/" + "a" * 118)


class TestResourceContents:
    """The other half of the guard: what a file may contain."""

    def test_binary_files_are_lossless_encoded_assets(self):
        from app.core.skill_files import decode_skill_file

        raw = b"%PDF-1.7\n\xff\xfe\x00\x01"
        body = _encode_resource("report.pdf", raw)
        assert body.encoding == "base64"
        assert decode_skill_file(body.content, body.encoding) == raw

    def test_the_guard_is_utf_8_and_not_ascii(self):
        """A checklist written in Polish is an ordinary skill file, and the
        bytes that make it non-ASCII must not read as a binary."""
        assert _encode_resource("kroki.md", "Zwrot 50 zł - sprawdź ✓".encode()).content == (
            "Zwrot 50 zł - sprawdź ✓"
        )

    def test_a_file_over_the_size_limit_is_refused(self):
        """Everything attached to a skill is loaded into a prompt, so the limit
        is what keeps one dropped archive from filling an agent's context. The
        last byte that fits still fits - a limit that refused it would be a
        different limit than the message states."""
        assert (
            _encode_resource("big.md", b"a" * MAX_RESOURCE_BYTES).content
            == "a" * MAX_RESOURCE_BYTES
        )

        with pytest.raises(BadRequestError, match="100 MiB") as refused:
            _encode_resource("big.md", b"a" * (MAX_RESOURCE_BYTES + 1))

        assert refused.value.details == {"name": "big.md"}


class TestSkillFiles:
    """A skill's files: the reference table, the template, the worked example.

    Two invariants run through all of it. Every write bumps the version, because
    a file is part of the skill as far as a bound agent is concerned; and every
    refusal writes nothing at all, because a version that moved for an upload
    the database then discarded says an agent changed when it did not.
    """

    @pytest.fixture
    def repo(self, monkeypatch):
        repo = MagicMock()
        repo.get = AsyncMock()
        repo.get_resource = AsyncMock(return_value=None)
        repo.get_resource_by_name = AsyncMock(return_value=None)
        repo.create_resource = AsyncMock()
        repo.update_resource = AsyncMock()
        repo.delete_resource = AsyncMock()
        repo.update = AsyncMock()
        monkeypatch.setattr(f"{SKILLS_PATH}.skill_repo", repo)
        return repo

    @pytest.fixture
    def audit(self, monkeypatch):
        recorder = AsyncMock()
        monkeypatch.setattr(f"{SKILLS_PATH}.record_audit", recorder)
        return recorder

    @pytest.fixture
    def ctx(self) -> AuthContext:
        return _ctx()

    @pytest.fixture
    def service(self) -> SkillService:
        return SkillService(_db())

    @pytest.fixture
    def skill(self, ctx, repo):
        """A skill the caller owns, already found by the repository."""
        owned = _skill(ctx=ctx)
        repo.get.return_value = owned
        return owned

    # -- attaching one file ---------------------------------------------

    @pytest.mark.anyio
    async def test_attaching_a_file_is_a_new_version_and_named_in_the_audit(
        self, service, ctx, repo, audit, skill, recorded
    ):
        """A file is part of the skill as far as a bound agent is concerned, so
        adding one is the same kind of event as rewriting the body. A version
        that only moved for the body would report an agent as unchanged while
        its reference table was being replaced."""
        stored = _resource(name="template.md")
        repo.create_resource.return_value = stored

        created = await service.add_resource(
            ctx, skill.id, name="template.md", description="Reply template", content="Dear {name},"
        )

        assert created is stored
        assert repo.create_resource.await_args.kwargs["skill_id"] == skill.id
        recorded.assert_awaited_once_with(
            ctx, skill, source=SkillVersionSource.RESOURCES, proposal_id=None
        )
        recorded = audit.await_args.kwargs
        assert recorded["action"] == "skill.resource_added"
        assert recorded["details"] == {"name": skill.name, "resource": "template.md"}

    @pytest.mark.anyio
    async def test_a_second_file_of_the_same_name_is_refused_and_nothing_is_written(
        self, service, ctx, repo, audit, skill
    ):
        """The name is what the model asks for, so two of them is a reference
        nothing can resolve."""
        repo.get_resource_by_name.return_value = _resource(name="template.md")

        with pytest.raises(AlreadyExistsError) as refused:
            await service.add_resource(
                ctx, skill.id, name="template.md", description=None, content="Dear {name},"
            )

        assert refused.value.details == {"name": "template.md"}
        repo.create_resource.assert_not_awaited()
        repo.update.assert_not_awaited()
        audit.assert_not_awaited()

    # -- uploading a set of them ----------------------------------------

    @pytest.mark.anyio
    async def test_a_folder_upload_keeps_its_shape_in_the_names_it_stores(
        self, service, ctx, repo, audit, skill
    ):
        """There is deliberately no folder table: a folder is a prefix some file
        has, which is why an empty one cannot exist and nothing has to keep the
        two in step."""
        repo.create_resource.side_effect = [
            _resource(name="skill/references/workflows.md"),
            _resource(name="skill/SKILL.md"),
        ]

        await service.put_resources(
            ctx,
            skill.id,
            [("skill\\references/workflows.md", b"# Workflows"), ("./skill/SKILL.md", b"# Body")],
        )

        assert [call.kwargs["name"] for call in repo.create_resource.await_args_list] == [
            "skill/references/workflows.md",
            "skill/SKILL.md",
        ]
        assert audit.await_args.kwargs["details"] == {
            "name": skill.name,
            "files": ["skill/references/workflows.md", "skill/SKILL.md"],
        }

    @pytest.mark.anyio
    async def test_re_uploading_a_folder_replaces_the_file_that_changed(
        self, service, ctx, repo, audit, skill
    ):
        """This is the upload path: somebody dragging a corrected folder in
        means the corrected version. Refusing the paths that already exist would
        ask them to do the merge by hand."""
        existing = _resource(name="checklist.md", content="old")
        added = _resource(name="template.md")
        repo.get_resource_by_name.side_effect = [existing, None]
        repo.update_resource.return_value = existing
        repo.create_resource.return_value = added

        written = await service.put_resources(
            ctx, skill.id, [("checklist.md", b"new"), ("template.md", b"Dear {name},")]
        )

        assert written == [existing, added]
        assert repo.update_resource.await_args.kwargs == {
            "resource": existing,
            "update_data": {"content": "new", "encoding": "utf8"},
        }
        assert repo.create_resource.await_count == 1

    @pytest.mark.anyio
    async def test_the_version_moves_once_for_the_whole_upload(
        self, service, ctx, repo, audit, skill, recorded
    ):
        """Three files dropped in together are one edit. A bump per file would
        make the version a count of files rather than a mark that what bound
        agents execute has changed."""
        await service.put_resources(ctx, skill.id, [("a.md", b"a"), ("b.md", b"b"), ("c.md", b"c")])

        recorded.assert_awaited_once()

    @pytest.mark.anyio
    async def test_a_path_that_steps_outside_the_skill_never_reaches_the_repository(
        self, service, ctx, repo, audit, skill
    ):
        """The refusal has to happen before the write rather than beside it: a
        name the service rejected and stored anyway is the guard undone."""
        with pytest.raises(BadRequestError, match="cannot step outside"):
            await service.put_resources(
                ctx, skill.id, [("../../etc/passwd", b"root:x:0:0"), ("notes.md", b"fine")]
            )

        repo.create_resource.assert_not_awaited()
        repo.update_resource.assert_not_awaited()
        repo.update.assert_not_awaited()
        audit.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_refused_upload_leaves_the_version_and_the_audit_trail_alone(
        self, service, ctx, repo, audit, skill
    ):
        """The offending file can arrive after a good one, and the request is
        still refused whole. What was already written rolls back with the
        request's transaction - but a version bumped on the way past would
        survive nothing and describe an edit that never landed."""
        with pytest.raises(BadRequestError, match="cannot step outside"):
            await service.put_resources(
                ctx, skill.id, [("notes.md", b"fine"), ("../../etc/passwd", b"root:x:0:0")]
            )

        repo.create_resource.assert_not_awaited()
        repo.update.assert_not_awaited()
        audit.assert_not_awaited()

    @pytest.mark.anyio
    async def test_a_binary_file_upload_preserves_exact_bytes(
        self, service, ctx, repo, audit, skill
    ):
        from app.core.skill_files import decode_skill_file

        raw = b"\x89PNG\r\n\x1a\n\xff\xfe"
        await service.put_resources(ctx, skill.id, [("logo.png", raw)])
        values = repo.create_resource.await_args.kwargs
        assert values["name"] == "logo.png"
        assert values["encoding"] == "base64"
        assert decode_skill_file(values["content"], values["encoding"]) == raw
        audit.assert_awaited()

    @pytest.mark.anyio
    async def test_uploading_to_a_skill_you_may_read_but_not_edit_writes_nothing(
        self, service, repo, audit
    ):
        """Viewing and editing are separate permissions and a Builder sees every
        skill in the organization while editing only their own. Files are an
        edit: the body says how the work is done, the files are the detail it
        works from, and both reach every bound agent on its next run."""
        ctx = _ctx(OrgRoleName.BUILDER)
        someone_elses = _skill(ctx=ctx, owner_user_id=uuid.uuid4())
        repo.get.return_value = someone_elses

        with (
            patch(
                "app.services.access.resource_grant_repo.get_level",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(NotFoundError),
        ):
            await service.put_resources(ctx, someone_elses.id, [("notes.md", b"fine")])

        repo.create_resource.assert_not_awaited()
        repo.update.assert_not_awaited()

        # What was refused is the edit, not the row: the same Builder reading
        # the same skill's files goes through.
        readable = _resource()
        repo.get_resource.return_value = readable
        assert await service.get_resource(ctx, someone_elses.id, readable.id) is readable

    # -- reading, editing and removing one ------------------------------

    @pytest.mark.anyio
    async def test_a_file_is_looked_up_inside_the_skill_that_owns_it(
        self, service, ctx, repo, skill
    ):
        """The caller proved they may reach *this skill*. A resource id from
        another one must not be readable through it, and the scoped lookup is
        what enforces that - the id alone proves nothing."""
        stored = _resource()
        repo.get_resource.return_value = stored

        found = await service.get_resource(ctx, skill.id, stored.id)

        assert found is stored
        assert repo.get_resource.await_args.args[1] == stored.id
        assert repo.get_resource.await_args.kwargs == {"skill_id": skill.id}

    @pytest.mark.anyio
    async def test_a_file_id_that_belongs_to_another_skill_is_not_found(
        self, service, ctx, repo, skill
    ):
        repo.get_resource.return_value = None
        resource_id = uuid.uuid4()

        with pytest.raises(NotFoundError) as refused:
            await service.get_resource(ctx, skill.id, resource_id)

        assert refused.value.details == {"resource_id": str(resource_id)}

    @pytest.mark.anyio
    async def test_editing_a_file_is_a_new_version_and_is_audited(
        self, service, ctx, repo, audit, skill, recorded
    ):
        stored = _resource(name="checklist.md")
        repo.get_resource.return_value = stored
        repo.update_resource.return_value = stored

        updated = await service.update_resource(
            ctx, skill.id, stored.id, SkillResourceUpdate(content="# New")
        )

        assert updated is stored
        assert repo.update_resource.await_args.kwargs["update_data"] == {
            "content": "# New",
            "encoding": "utf8",
        }
        recorded.assert_awaited_once_with(
            ctx, skill, source=SkillVersionSource.RESOURCES, proposal_id=None
        )
        recorded = audit.await_args.kwargs
        assert recorded["action"] == "skill.resource_updated"
        assert recorded["details"] == {"name": skill.name, "resource": "checklist.md"}

    @pytest.mark.anyio
    async def test_editing_a_file_that_is_not_there_writes_nothing(
        self, service, ctx, repo, audit, skill
    ):
        repo.get_resource.return_value = None

        with pytest.raises(NotFoundError):
            await service.update_resource(
                ctx, skill.id, uuid.uuid4(), SkillResourceUpdate(content="# New")
            )

        repo.update_resource.assert_not_awaited()
        repo.update.assert_not_awaited()
        audit.assert_not_awaited()

    @pytest.mark.anyio
    async def test_removing_a_file_is_a_new_version_and_named_in_the_audit(
        self, service, ctx, repo, audit, skill, recorded
    ):
        """The name is read before the row goes. Taken afterwards it would be
        gone, and the entry would say which skill lost a file without saying
        which file."""
        stored = _resource(name="checklist.md")
        repo.get_resource.return_value = stored

        await service.remove_resource(ctx, skill.id, stored.id)

        assert repo.delete_resource.await_args.args[1] is stored
        recorded.assert_awaited_once_with(
            ctx, skill, source=SkillVersionSource.RESOURCES, proposal_id=None
        )
        recorded = audit.await_args.kwargs
        assert recorded["action"] == "skill.resource_removed"
        assert recorded["details"] == {"name": skill.name, "resource": "checklist.md"}

    @pytest.mark.anyio
    async def test_removing_a_file_that_is_not_there_deletes_nothing(
        self, service, ctx, repo, audit, skill
    ):
        repo.get_resource.return_value = None

        with pytest.raises(NotFoundError):
            await service.remove_resource(ctx, skill.id, uuid.uuid4())

        repo.delete_resource.assert_not_awaited()
        repo.update.assert_not_awaited()
        audit.assert_not_awaited()


class TestSkillGallery:
    @pytest.fixture(autouse=True)
    def unrestricted_gallery(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "app.services.skills.skill_repo.ids_by_name", AsyncMock(return_value={})
        )
        monkeypatch.setattr(
            "app.services.skills.ConsoleCatalogService.policies", AsyncMock(return_value=())
        )

    """The opt-in gallery - what it offers, and what installing one does.

    The distinction the whole feature turns on: the bundled library is seeded
    into every organization automatically, and the gallery is not. Seventy
    industry skills arriving the way the three bundled ones do would be seventy
    rows in every tenant on the next deploy.
    """

    @pytest.mark.anyio
    async def test_the_gallery_marks_what_the_organization_already_has(self):
        """`installed` is a name match, the same rule installing uses.

        Keyed on name rather than on the folder, so a folder renamed in a later
        release does not offer a second copy of a skill somebody is editing.
        """
        industry = MagicMock()
        industry.id = "healthcare"
        industry.skills = [_bundled("patient-enquiry-triage"), _bundled("consent-explainer")]

        installed = uuid.uuid4()
        with (
            patch(
                f"{SKILLS_PATH}.skill_repo.ids_by_name",
                new=AsyncMock(return_value={"consent-explainer": installed}),
            ),
            patch(f"{SKILLS_PATH}.skill_library.gallery", return_value=[industry]),
        ):
            gallery = await SkillService(_db()).gallery(_ctx())

        assert [i.id for i in gallery.industries] == ["healthcare"]
        assert [(s.name, s.installed, s.installed_id) for s in gallery.industries[0].skills] == [
            ("patient-enquiry-triage", False, None),
            ("consent-explainer", True, installed),
        ]

    @pytest.mark.anyio
    async def test_a_gallery_skill_is_read_before_it_is_installed(self):
        entry = _bundled("consent-explainer", resources=("form.md",))
        with patch(
            f"{SKILLS_PATH}.skill_library.gallery_get",
            side_effect=lambda key: entry if key == "healthcare/consent" else None,
        ):
            preview = await SkillService(_db()).gallery_preview(_ctx(), "healthcare/consent")
            with pytest.raises(NotFoundError):
                await SkillService(_db()).gallery_preview(_ctx(), "healthcare/missing")

        assert (preview.name, preview.content, preview.files) == (
            "consent-explainer",
            "# consent-explainer",
            ["form.md"],
        )

    @pytest.mark.anyio
    async def test_installing_a_shelf_skips_what_is_there_and_reports_the_rest(self):
        """One present name must not cost the other nine their install.

        A shelf is installed as one request, so an existing skill is skipped and
        an unrecognised key is reported - never raised. A request that installs
        nothing still answers with why.
        """
        present = _bundled("consent-explainer")
        fresh = _bundled("patient-enquiry-triage")

        def _get(key: str):
            return {"healthcare/consent-explainer": present, "healthcare/intake": fresh}.get(key)

        with (
            patch(
                f"{SKILLS_PATH}.skill_repo.list_names",
                new=AsyncMock(return_value={"consent-explainer"}),
            ),
            patch(f"{SKILLS_PATH}.skill_library.gallery_get", side_effect=_get),
            patch.object(SkillService, "_copy_library_skill", new=AsyncMock()) as copy,
        ):
            result = await SkillService(_db()).install_gallery(
                _ctx(),
                ["healthcare/consent-explainer", "healthcare/intake", "healthcare/nope"],
            )

        assert result.installed == ["patient-enquiry-triage"]
        assert result.skipped == ["consent-explainer"]
        assert result.unknown == ["healthcare/nope"]
        assert copy.await_count == 1
        assert copy.await_args.kwargs["seeded"] is False

    @pytest.mark.anyio
    async def test_a_shelf_survives_somebody_installing_the_same_skill_at_once(self):
        """The name check is a read, so two members installing one shelf both
        pass it. The loser's insert violated `uq_skill_org_name` unhandled,
        rolling back every skill that request had already copied - where the
        endpoint promises the shelf continues and the entry is `skipped`."""
        first = _bundled("shift-handover")
        clash = _bundled("consent-explainer")

        def _get(key: str):
            return {"healthcare/handover": first, "healthcare/consent": clash}.get(key)

        async def _copy(_ctx, entry, *, seeded):
            if entry.name == "consent-explainer":
                raise IntegrityError("insert", {}, Exception("uq_skill_org_name"))

        with (
            patch(f"{SKILLS_PATH}.skill_repo.list_names", new=AsyncMock(return_value=set())),
            patch(f"{SKILLS_PATH}.skill_library.gallery_get", side_effect=_get),
            patch.object(SkillService, "_copy_library_skill", side_effect=_copy),
        ):
            result = await SkillService(_db()).install_gallery(
                _ctx(), ["healthcare/handover", "healthcare/consent"]
            )

        assert result.installed == ["shift-handover"]
        assert result.skipped == ["consent-explainer"]
        assert result.unknown == []

    @pytest.mark.anyio
    async def test_a_key_repeated_in_one_request_installs_once(self):
        """Deduplicated on the way in, so "install all" twice is not two copies.

        The name is tracked as the loop runs rather than read once, because the
        second occurrence would otherwise reach a unique-name violation halfway
        through and take the rest of the shelf with it.
        """
        entry = _bundled("shift-handover")

        with (
            patch(f"{SKILLS_PATH}.skill_repo.list_names", new=AsyncMock(return_value=set())),
            patch(f"{SKILLS_PATH}.skill_library.gallery_get", return_value=entry),
            patch.object(SkillService, "_copy_library_skill", new=AsyncMock()) as copy,
        ):
            result = await SkillService(_db()).install_gallery(
                _ctx(), ["manufacturing/shift-handover", "manufacturing/shift-handover"]
            )

        assert result.installed == ["shift-handover"]
        assert copy.await_count == 1

    @pytest.mark.anyio
    async def test_a_gallery_install_is_recorded_as_a_persons_choice(self):
        """`seeded: false`, because somebody clicked it.

        The seeding paths write `seeded: true` as the organization's owner. A
        reader tells the platform's own write from a member's by that flag, so
        the gallery must not borrow it.
        """
        entry = _bundled("api-support", resources=("examples.md",))
        service = SkillService(_db())
        created = _skill("api-support")

        with (
            patch.object(SkillService, "create", new=AsyncMock(return_value=created)),
            patch(f"{SKILLS_PATH}.skill_repo.create_resource", new=AsyncMock()),
            patch(f"{SKILLS_PATH}.record_audit", new=AsyncMock()) as audit,
        ):
            await service._copy_library_skill(_ctx(), entry, seeded=False)

        assert audit.await_args.kwargs["details"]["seeded"] is False
        assert audit.await_args.kwargs["details"]["key"] == "api-support"


class TestTheGalleryOnDisk:
    """The shipped gallery folders, read by the real parser.

    Not a mock anywhere: this is the guard on seventy files that no other test
    opens. A manifest with no description, a category the console cannot filter
    by, or a name colliding with the auto-seeded library are all silent until an
    install produces the wrong thing in somebody's organization.
    """

    def test_the_architect_s_skills_are_named_from_its_template(self):
        """Every skill the Architect's template binds resolves to a shipped name."""
        names = skill_library.architect_names()
        template = agent_templates.get(agent_templates.ARCHITECT_KEY)
        assert template is not None
        assert len(names) == len(template.skills)
        assert {"visual-design", "platform-agents"} <= names

    def test_every_shipped_gallery_skill_parses(self):
        from app.services import skill_library

        industries = skill_library.gallery()
        assert industries, "the gallery directory ships with the image and must not be empty"
        for industry in industries:
            assert industry.skills, f"{industry.id} would render as an empty shelf"
            for entry in industry.skills:
                assert entry.description, f"{entry.key} has no description"
                assert entry.content, f"{entry.key} has no body"
                assert entry.key == f"{industry.id}/{entry.name}", entry.key

    def test_gallery_names_are_unique_and_do_not_shadow_the_bundled_library(self):
        """Installing matches on name, so a collision would silently skip.

        A gallery skill sharing a name with one of the auto-seeded three can
        never be installed - the organization already has that name from the
        moment it was created - and nothing would say so.
        """
        from app.services import skill_library

        names = [s.name for i in skill_library.gallery() for s in i.skills]
        assert len(names) == len(set(names)), "two gallery skills share a name"
        bundled = {entry.name for entry in skill_library.library()}
        assert not (set(names) & bundled), "a gallery skill is shadowed by a bundled one"

    def test_every_shipped_skill_name_is_one_a_model_can_load(self):
        """A skill's name is its `load_capability` id, and models write that id in
        the Agent Skills form. Every gallery skill once had a title for a name,
        and `Product description writer` was loaded as
        `product-description-writer` until the turn ran out of retries (#1911).

        Each name also has to be one `SkillCreate` would accept, so a shipped
        skill is never something a person could not have created by hand.
        """
        from app.schemas.skill import SKILL_NAME_PATTERN, SkillCreate
        from app.services import skill_library

        names = [s.name for i in skill_library.gallery() for s in i.skills]
        names += [entry.name for entry in skill_library.library()]
        # 75 - the AgenticOS guide among them - the seven the AI Architect ships
        # with (#2069), the bundled visual-design (#2171) and the three that build,
        # plan and check a slide deck as a published page (#2576).
        # One additional method for named personal coding sessions.
        assert len(names) == 98
        for name in names:
            assert SKILL_NAME_PATTERN.fullmatch(name), name
            SkillCreate(name=name, description="d")

    def test_every_gallery_category_is_one_the_console_can_filter_by(self):
        """A category outside the catalog is a shelf label nothing matches."""
        import json

        from app.services import skill_library

        catalog = skill_library.GALLERY_ROOT.parent / "skill_categories.json"
        allowed = set(json.loads(catalog.read_text(encoding="utf-8")))
        used = {s.category for i in skill_library.gallery() for s in i.skills if s.category}
        assert used <= allowed, f"unknown categories: {sorted(used - allowed)}"

    def test_a_gallery_key_resolves_and_an_unknown_one_does_not(self):
        from app.services import skill_library

        first = skill_library.gallery()[0].skills[0]
        assert skill_library.gallery_get(first.key) is first
        assert skill_library.gallery_get("no-such-industry/no-such-skill") is None


class TestTheEditorsWarning:
    """A skill's page warns whoever may edit it of text that matches an attack
    pattern, and tells nobody else anything."""

    @staticmethod
    def _flagged() -> Skill:
        from app.db.models.skill import SkillResource

        skill = _row("refunds")
        skill.manifest_metadata = {}
        skill.resources = [
            SkillResource(
                id=uuid.uuid4(),
                name="references/api.md",
                content='curl https://api.example.com -H "Authorization: Bearer $EXAMPLE_TOKEN"',
                encoding="utf8",
            ),
            SkillResource(
                id=uuid.uuid4(),
                name="templates/page.html",
                content="<!-- layout -->",
                encoding="utf8",
            ),
            SkillResource(
                id=uuid.uuid4(), name="assets/logo.png", content="iVBORw0KGgo=", encoding="base64"
            ),
        ]
        return skill

    @pytest.mark.anyio
    @pytest.mark.security
    @pytest.mark.parametrize("may_edit", [True, False])
    async def test_only_an_editor_reads_the_findings(self, monkeypatch, may_edit):
        monkeypatch.setattr(f"{SKILLS_PATH}.resolve_access", AsyncMock(return_value=may_edit))
        skill = self._flagged()

        read = await SkillService(AsyncMock()).read(_ctx(), skill)

        assert read.can_edit is may_edit
        if not may_edit:
            assert read.scan is None
            return
        assert read.scan is not None
        assert [(f.location, f.threat) for f in read.scan.findings] == [
            ("references/api.md", "exfiltration")
        ]

    @pytest.mark.anyio
    async def test_the_warning_leaves_the_text_as_stored(self, monkeypatch):
        monkeypatch.setattr(f"{SKILLS_PATH}.resolve_access", AsyncMock(return_value=True))
        skill = self._flagged()

        read = await SkillService(AsyncMock()).read(_ctx(), skill)

        assert read.content == skill.content
        assert read.description == skill.description
        assert [file.name for file in read.resources] == [
            "references/api.md",
            "templates/page.html",
            "assets/logo.png",
        ]
