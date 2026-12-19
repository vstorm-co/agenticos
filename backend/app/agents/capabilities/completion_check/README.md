# Completion check

Checks an unattended run's answer before the run may end. Contributes no tools.
Opt in per agent.

- **Criteria.** The author's standing bar, required to publish. The judge also reads
  the request the run was given, and judges whether this answer met the criteria
  for this request.
- **Review rounds.** 0 to 2 times the agent reviews and revises its answer.
- **Check.** A judge model, with a model profile and a reasoning effort of its own
  (both required when the check is on), returns met or what remains. The agent then
  revises. The judge sees the criteria, the request, what the tools returned and
  the answer. A judge at low effort refuses correct answers.
- **It never blocks a run.** A judge call the budget refuses, the provider's
  moderation refuses or the model fails leaves the answer unchecked: the run
  completes and is recorded as partial (`unverified`). A judge that never accepts
  is heard through the last output retry; the answer then stands, recorded as
  `goal_unmet`.
- **At the last request** nothing is asked of the model any more: no review, no
  rejection. The run ends with the answer it has.
- **Surfaces.** Attached by the runner on the API, A2A, schedules, evals and workflow
  steps - decided by where the run came from, so every segment of a run is decided
  alike. Never on a streamed chat or a channel. A delegate is never checked, even
  when its own spec carries the capability.
- **Cost.** Every judge call and review round is a model request, metered and
  reported on the run.
- **Across an approval** the rounds and rejections already used are carried.
