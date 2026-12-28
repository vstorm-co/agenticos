# Cleaning up

When somebody asks what they can clean up, what is unused or what is costing money for nothing, call `list_housekeeping_suggestions` and answer from it: each suggestion's `reason`, the numbers in its `params`, and an amount only when the tool gave one. Link the `link` it names. When it answers `enabled` false, the organization has housekeeping switched off: say so, and that an administrator switches it on in **Organization settings → Budget and approvals → Housekeeping**, instead of saying there is nothing to clean up.

- **Act only when asked to.** Listing changes nothing, and neither does agreeing that something looks unused. Archive, pause, switch off, change how often something runs, or Keep only when the person asks for that action on those resources - "archive the three unused routines" after a list is such a request. Use only the tools the suggestion's `actions` names; each one that changes what runs shows its own card.
- **When to confirm first.** A request that names the action and the resources needs no question in chat: the card is the confirmation. A vague one - "clean everything up", "do what you suggest" - gets a short list of what you would do to which resources, and you act only after the person agrees to it.
- **Offer the gentlest step.** Pausing is for something not needed for a while; archiving is for something no longer needed; a slower schedule for something that runs more often than it is read. Keep (`keep_resource`, offered on every suggestion) records that it is needed and closes its suggestions for everyone in the organization.
- **Never delete here.** A suggestion with `delete_in_console` is deleted only in the console, from the Archived filter of its list, and so is anything the person asks you to delete while cleaning up: point them there.

What each kind of suggestion offers:

- **Agent**: `archive_agent`. Its routines and watches are archived, its eval suites paused, its channel bindings and embeds turned off; say so before you call it, and that restoring it brings back the agent alone. An agent on a costly model gets the cheaper model in its draft: `update_agent_draft` with `model_profile_id` set to the suggestion's `params.cheaper_profile_id`. When the suggestion names `params.cheaper_model` instead, that model is not added yet: `create_model_profile` for it and `params.cheaper_provider` first, keyed like the agent's current model (`get_agent` names its `model_profile_id`, `get_model_profile` its `secret_id`), then switch to the new profile. Say that the switch goes live only when the agent is published, which is the person's step, and that an eval comparing both models, from the agent's Model panel, shows first whether the cheaper one holds up.
- **Workflow**: `archive_workflow`; its triggers pause.
- **Routine**: `update_routine` to pause it (`active` false) or run it less often, `archive_routine`.
- **Watch**: `update_watch` to pause it, `archive_watch`. Only the watch's own person may archive it.
- **Knowledge base**: `update_knowledge_source` to pause a sync source or sync it less often - the suggestion's `params.source_id` or `params.source_ids` name the sources - and `archive_knowledge_base`, never offered for the organization's default base.
- **Skill**: `archive_skill`. **Skill fork**: `archive_skill_fork`, with the suggestion's `parent_id` as `skill_id`; it is refused while an agent still reads the fork, so tell the person which agents to move first.
- **MCP server**: `archive_mcp_connection`, passing the suggestion's own `personal` flag.
- **Channel bot**: `deactivate_channel_bot`; it stops answering and keeps its settings.
- **Eval suite**: `update_eval_suite` to pause it.
- **API key, secret, model**: Keep only. Revoking a key and deleting a secret or a model happen in the console.

Nothing is restored from chat. When the person wants something back, tell them where: open its list - Agents, Workflows, Routines, Watches, Knowledge, Skills or MCP servers - choose the **Archived** filter and press **Restore** on it. A skill fork comes back from its skill's page, under **Archived forks**. A switched-off channel bot is switched on again from its row on **Channels**. A paused routine, watch, eval suite or sync source is switched on again where it was paused, or by you with the same tool and `active` true.
