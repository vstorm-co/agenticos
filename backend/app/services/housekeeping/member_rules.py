"""The rule for members who stopped acting in the organization."""

from datetime import timedelta

from app.repositories import member_repo
from app.services.housekeeping.member_estate import estate_of
from app.services.housekeeping.rules import Candidate, RuleInput, age_params


class MemberInactive:
    """A member who has not acted here themselves past the threshold → suggest a review.

    The review covers what they own and who else still uses it. The finding is about a
    person, so it goes to whoever manages members and never to the member: colleagues
    do not see each other's activity. Somebody who joined more recently than the
    threshold is not judged yet.
    """

    key = "member_inactive"
    money_params: tuple[str, ...] = ()

    async def candidates(self, rule_input: RuleInput) -> list[Candidate]:
        threshold = rule_input.settings.member_inactive
        if not threshold.enabled:
            return []
        cutoff = rule_input.now - timedelta(days=threshold.days)
        members = await member_repo.inactive_since(
            rule_input.db, organization_id=rule_input.organization_id, cutoff=cutoff
        )
        found: list[Candidate] = []
        for member in members:
            estate = await estate_of(
                rule_input.db,
                organization_id=rule_input.organization_id,
                user_id=member.user_id,
                since=cutoff,
                now=rule_input.now,
            )
            found.append(
                Candidate(
                    resource_type="member",
                    resource_id=member.id,
                    reason_key="member_inactive",
                    params={
                        **age_params(rule_input.now, member.last_active_at or member.joined_at),
                        "owned": len(estate.entries),
                        "others_use": estate.others_use,
                        "personal": estate.personal,
                    },
                )
            )
        return found
