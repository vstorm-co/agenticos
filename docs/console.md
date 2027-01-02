# The console

The model picker keeps its header, provider tabs and search in place while the model and provider lists scroll independently. Dashboard tab changes retain their short transition; entering the dashboard or restoring browser history does not animate the entire panel. The avatar carousel remains available beside an uploaded photo, with a hint that color changes affect the avatar shown when the photo is unavailable.

**Refresh models** in a provider catalog fetches the list again while keeping your search and selection. Next to saved organization models, it reloads the saved profiles instead. Refresh does not save a model or start an agent. Endpoint, Vault key, API type and region controls appear when the provider supports them; personal subscriptions use their connected account settings.

The chat model library keeps search collapsed behind the magnifier beside the Models and Account or Key tabs. Escape clears and closes search before closing the picker. Refresh and the compact model count share the tab row; the catalog source is available with the count and account details stay under Account. Existing subscription models restore their concrete service, account and model instead of a combined subscriptions choice.

The subscriptions table keeps the first two reported limits in a compact preview. **Details** expands all windows, reset dates and the observation time. Account actions share one row, with Disconnect in the actions menu.

Page titles, list controls and table headers share a compact hierarchy. Tables embedded in lists use one outer frame and keep their row height while loading. Agent cards open Build even when Evals needs attention; its indicator stays visible. Run history remains in Activity instead of above the Builder. Run inspection shows the recorded failure reason and keeps complete raw events behind disclosures. Chat keeps the model name above its provider or personal account. Projects precede Build in navigation; Knowledge starts folded and opens for its active page or your explicit choice.

The default themes distinguish the canvas, sidebar, cards and floating panels. Blue identifies links and keyboard focus; enabled switches fill with the text colour. Navigation uses regular weight with a medium active label. Builder section summaries show the current model, variables, voice state and first messages before opening their editors. Sign-in and account recovery use the same concise heading style and a static identity panel.

New generated Inbox proposals carry a ready-to-send action request, rather than a question containing an item ID. Repeated work retains the source requests and their local dates, weekdays and time zone, so a suggested schedule can follow the evidence. Selecting a proposal prepares an editable draft and never sends it automatically. Phone chat shows two starter prompts; wider screens retain four.

Operators can plan a refresh with `agenticos cmd refresh-inbox --organization-id UUID`, then add `--queue` to enqueue it. The configured model and existing budgets still apply. Only open generated proposals are replaced, after a valid reading; a failed or refused reading leaves them intact. Accepted or dismissed decisions, findings, linked cases and approvals remain unchanged. A decision made while generation runs cancels that person's replacement.

Dashboard usage and spending aggregates reuse the same in-memory answer for the same time window for up to 30 minutes. They are not live counters: run events do not refresh these aggregates after every run. A full browser reload starts with a cold cache and asks the API again.

What your organization's setup still needs from you waits at the end of the **Inbox**, and the next step shows over the message box of a new chat. Only what is missing and what your role may do appears: connecting a model, a first task, your mail or files, and inviting the team.

Each has one button that opens the right page, or a chat with the task written in. A step goes away by itself once it is done; the clock puts it off for the effective reminder interval of 1, 3 or 7 days (one day by default).

While a guided setup is unfinished - your own, the organization's or the deployment's - returning to it is the only step; while no model is connected, connecting one is. Setup steps are not counted as waiting, on the page or in the navigation.

**Settings → Profile** always keeps a manual setup link, including when reminders are off. Returning is your choice: no tour starts automatically. In the same browser, the link remembers the last allowed step for this account and organization without storing form values.

The desktop app is offered as one icon at the foot of the sidebar; the collapsed sidebar leaves it out. The console asks for it after the page’s initial data. Dismissing the invitation pauses it for fourteen days across this account’s devices and organizations.

Guided setup records the current step and its update time on your organization membership. The members table shows whether setup is not started, in progress or completed, with a readable step label. Progress belongs to that membership; completing setup in one organization does not mark the others complete. Existing recorded completion remains valid, but profile contents never imply progress or completion.

A step shown before you choose or join an organization is not recorded as membership progress. Account language and appearance are saved separately. Under the organization’s Assistant tab, Architect and the other assistant services appear before Chat home, each under the same card header as every other settings card.

Every entry in **Inbox** has the same row, whatever it came from: the agent's face, what it asks with its source and time, the fact that decides it, two buttons and a **…** menu. Press the row to open the rest in place; one entry is open at a time and the buttons do not move.

On a phone the buttons sit under the text, and a request can also be swiped. The menu opens the run, or rejects with a note for the agent. A step that offers several choices lists them in the opened entry, and one with a proposal opens it for review. **Done** shows each decision, with **Bring back** for dismissed items.

The chat workspace opens at 55% of the chat width on desktop. Drag the divider to adjust it from 35% to 65%. Its first page lists what the chat has and keeps one width; an app, a drawing, the browser or the computer opens from it at the width you chose. On phones the panel fills the screen.

Sources remains a separate compact panel, and following a citation scrolls only its list while preserving the transcript position. Scrolled more than half a screen up from the newest message, a round arrow above the composer goes back to it and follows the conversation again.

Pages sit on a rounded sheet beside the sidebar. **New chat** is the dark button at the top of the sidebar, the open page has a white row, and a dot beside Inbox shows that something waits for you.

Collapsed to its icon rail, the navigation keeps the pages you use every day - Overview, Inbox, Explore, Chat, Rooms, Projects and Agents - and the page you are on. One **More** menu holds every other page under its heading. The foot keeps your avatar; the version you run, and a newer one when there is one, are in the menu under your avatar. Search, your recent projects and sidebar settings return when you open the sidebar, and Cmd or Ctrl + K opens search either way.

The /chat conversation list starts open, with its fold control, New chat and search at the top. Folding it to its rail is remembered for your account in this browser until you open it again. As space narrows, the conversation list collapses before application navigation. Opening an automatically collapsed sidebar uses a drawer, keeping room for the chat and workspace. Widening the window restores the layout without changing saved preferences.

/chat also starts the application navigation as icons, at any window width, leaving the width to the conversation. Widening it there is remembered for the chat alone; other pages keep their own setting.

The panel button is available after the first message and opens or closes one panel beside the chat. It starts with who answers, the model and the cost; under that are the browser, the computer, visuals, apps, sources and files the chat has, each only once there is something in it. Clicking an agent's face or name above its answer opens the panel about that agent.

In a room it starts with tasks, decisions, pinned messages and messages to send. Opening one replaces the list, and the arrow in its header leads back. The panel never opens because an answer finished; it does when the agent starts to use a browser, a computer or an app. Clicking a Computer use screenshot opens the computer.

Pin keeps the Desktop pane open beside the chat; you can still resize or collapse it. A local computer desktop stays in that pane between messages while its last screen is available.

Select an App card in chat to open its preview. Select it again to close
the panel. The card appears when the agent starts writing and keeps the
version from that reply. The panel has shortcuts to edit the current draft,
read comments and share the App, depending on your access.

When a chat has several Apps, select the title above the preview to switch
between them. A check mark identifies the open App. The list includes Apps
the agent is still writing and shows each App once. To read a version from
an earlier reply, select the card in that reply.

Select a file card in chat to open it in **Files** beside the conversation.
Select the card again to close the panel. **Download** saves the file directly.
Links to files the agent wrote in that reply and entries in its list of changed
files open in the same panel. Use the back arrow to return to the file list.

**Files** lists Apps from the conversation separately. Select one to preview
the version the agent shared. The size in the header counts the listed files
only. When there are several file locations, use the location name under the
title to switch between them.

Files automatically selects the server's default location when it first becomes available in a conversation. If a previously selected location disappears, choose another explicitly; the panel never redirects a selected file path to another source.

When Files reports a workspace that has not been created yet or is no longer retained, this is distinct from a connection failure and does not prove that no files ever existed. Conversation attachments remain available. Attach and send a file through the composer, or ask the agent to create one, to use the workspace; genuine connection and archive failures remain explicit. In chat, a file link with a matching successful tool receipt opens the workspace viewer. Unverified paths remain ordinary links; an unavailable private file origin does not become a link.

At the start of a chat, Inbox is one line inside the composer, above the text: pending approvals first, then up to three proposals with the urgent ones first. Swipe or scroll the line sideways to the next item; on a desktop, arrows beside the counter appear on hover. A proposal is taken or declined in place, and selecting its title puts its action request into the composer for editing without sending it. An approval's **Review** opens where its arguments are shown.

On a phone, the line and the starter prompts step aside while the keyboard is open, and starters appear only when Inbox is empty; on a desktop, starters stay under the composer and hide while you type. Once a message is sent, the line is gone from that chat. **Workspace — projects** is the default conversation-list layout; `?sidebar=compact` and `?sidebar=comfortable` remain available for comparison.

Hosted public chat and the embedded widget accept multiline messages: Enter sends, Shift+Enter adds a line, and IME composition never sends early. In the main chat, hosted chat and widget, reading earlier messages pauses automatic following. Streaming and content resizing preserve that position; returning to the bottom or deliberately sending a new message resumes following. Reconnecting or loading history does not pull the reader down.

Workflow runs and logs use the same collection frame, with filters above scrolling rows and navigation below. Workflow templates use the same category-to-library interaction as agent templates. Starting a test with an inline Run panel uses that panel for confirmation instead of repeating the success in a toast; failures remain explicit. Workflow text fields keep their surface color on hover while focus and validation remain visible.

Primary table collections fill the remaining workspace, keeping filters, column headings and the footer available while rows scroll. Complete local inventories have pages of 50, sorted before paging. The footer remains visible at **1 / 1**, with unavailable directions disabled. Server-paged lists keep their server pagination; virtual tables, project chats and knowledge documents retain their existing incremental loading and real loaded/total counts rather than an invented page total. Embedded reports and configuration matrices retain their own layout.

Dataset categories, icons and tags use neutral styling; errors retain their warning color. Settings separates grading from generation and improvement. Changing a helper model keeps Save and Cancel in place, disabled until there is a change, with a stable explanation of its fallback.

Sharing uses the same compact fields, menus and rows as the rest of the console. A failed initial read shows an error and Retry. A later service or network failure can retain previously loaded people; an authorization refusal or removed resource hides cached access rows and editing. A failed member lookup offers its own retry instead of implying that no people exist.

Apps resolve which walkthrough targets exist before showing the first step, so its count excludes unavailable controls. The last visible step offers Finish. Help remains in the persistent viewer header even when other options are folded away.

When an agent creates or changes something on the platform, its answer shows the object as a card: an agent, routine, table, set of records, tasks, workflow, knowledge base, skill, project or who has access. A card reads the object as it is now and offers only what you may do. Changed records show the old and the new value, and **Undo** puts them back; records the agent added stay. In a chat shared by link, cards show only the name and kind of each object.

Work an agent runs or reads gets a card too. A workflow run lists its steps, says why one failed and can be retried from there. An eval run compares the two pass rates and names the answers a repeated check confirmed as fixed or broken. Costs show this month against the limit. When a Python script prints lines of `label: number`, they become bars, with the code one click away.

An answer from a knowledge base shows the passage it rests on beside its page, and **Show in document** opens the file on that page. The last app of an answer runs in the chat, or in the side panel while that is open.

On a wide screen, cards open with a picture of what they hold: an agent's face, a table's first rows, the kinds of file in a knowledge base, a workflow's first steps. Apps open with the page itself. Projects and datasets open with a drawing of their own. The status, or the number of documents or chats, sits in the corner; on a phone these lists are plain rows, where a ring round the avatar or icon shows the status.

Needs attention uses a small amber indicator whose reason is available on hover, keyboard focus or tap. Workflow cards focus on name, description, access, publication and existing actions; triggers, nodes, tags and run statistics remain in their editor, filters or history. Tag entry uses one field and preserves keyboard and duplicate handling.

Resource galleries use restrained spacing, neutral metadata and consistent actions. Projects, knowledge bases and datasets retain access, size and relevant resource links without gallery timestamps. MCP server cards show their state as a ring round the icon instead of a status badge: grey in use, amber a draft or needing attention, dashed archived or off. Pointing at a card shows the state in a word under the picture, and screen readers read the same word. Cards darken their edge when pointed at and press in when clicked.

Tables open on their own home instead of a gallery: one list with a filter by whose they are, templates, pinned tables with a live preview and a list of recent changes; see [the Tables home](virtual-tables.md#tables-home).

In Build, Instructions has its own writing surface; Model and the optional Variables, Voice and First messages settings share one panel with separators. The primary model stays visible. Thinking and Answer format remain within Model settings; missing required configuration and validation errors remain reachable.

In Build, First messages previews cards with the icon, title and message. Open a card to edit it. Saving a built-in example as a custom message keeps the other examples in the draft. The Skills, Context and Knowledge search pickers in Toolbox use selectable rows. Previously used models remain in the single Models list.

Variables, Voice, First messages, Run reviewers, Approval reviewer, Tool-call judge, Alerts and Tracing start collapsed, with the current configuration visible in each summary. Open the section you want to change; required setup and validation errors remain reachable. Model stays open, and Voice setup links open its matching tab.

The inline instructions editor scales to the window height; drag its lower edge to make it taller. For an existing model, Provider and Model stay visible while **Connection settings** holds its endpoint, authorization, API and region; missing required setup or a refused field opens it.

Creating a project asks for its name, workspace and audience first. **Instructions and defaults** holds its optional description, instructions and starting agent; a refusal concerning one of those fields opens the section. In a table with many columns, **Add record** keeps the first fields, required values, document bodies and grid-prefilled values visible. Expand **More fields** to fill the remaining optional properties.

Organizations has a search field for membership names and slugs, with the matching count in the same toolbar. Clearing the search restores the full membership list.

The AI Architect card controls organization availability without a separate Agent Builder action. Its model, instructions and knowledge remain editable from Agents. Personal, organization and deployment settings are one column of framed cards with the same header: a title, a visible description and an optional action at the right, without an icon tile. Rows put the label at the left and the control at the right. Narrow cards move larger selectors to a separate right-aligned row. A list page's primary action - **Invite teammate**, **New group**, **Add mapping**, **New command**, **Create key** - sits at the right of its header.

The Me view is made of cards you can arrange. It opens with what waits for your decision, then your period, your day - the routines scheduled for today and your open tasks for the week - your latest chats, projects and agents, what those agents are working on and what they made last. What waits and what is being worked on leave the page while there is nothing in them.

The parts of the personal dashboard load independently, and a failed read keeps its retry. The workspace has no expand control, on phones or on desktop; resizing the window keeps unsaved fields.

Context settings lists files in compact rows with per-agent usage controls. Long descriptions no longer stretch neighbouring files, and injected-only context uses an informational note. Availability shows each chat app’s platform logo beside the bot name. App sharing puts the page link and people with access first; expiration, version pinning, embedding and password settings start collapsed under Link settings. Active restrictions remain visible as badges, and collapsing the options preserves edits.

On phones, channel registration uses a compact platform selector. Cancelling a new channel, new vault key or key rotation clears its entered credentials. Channel and vault forms block editing and dismissal during a write; a refused write keeps the values for correction and retry. Channel editing and key rotation keep their action footer visible in short windows.

The console is the web application everything else on this site is configured
through. This page is the map: what each area is for, and which page explains it
properly.

On phones, new context files put the source editor before optional details. Details shows the effective audience even while collapsed; expand it to change the description or access. A refused description automatically expands that section so its error can be corrected.

New project, context-file and dataset forms ask before discarding a draft. Stay preserves it; Discard resets it. During creation, fields, Cancel, Close and Escape are blocked until the write settles. A refusal restores editing and retains the values. Context source editing is read-only during that write.

When several context files were dropped, closing asks only Stay or Discard; use Create to process them in order. Dataset details and case forms also lock fields and dismissal while saving, including the case form/JSON switch. Their Save actions remain reachable in short phone windows.

Starting MCP sign-in keeps the form open until the consent destination is ready. A refused start preserves its values for correction and retry.

Custom slash-command editing asks before dropping a draft. Save freezes its fields and dismissal until the request settles; a refusal keeps the draft. On phones, command actions have their own row and touch-sized controls. A pending toggle blocks conflicting actions, and removal asks for confirmation. MCP connection forms also freeze their fields and dismissal while saving.

When you edit project settings, an organization name, spending cap, voice defaults or data-retention periods, a skill or a context file, leaving asks whether to save, discard or stay. Switching away from an edited skill resource asks too. A refused save keeps the draft open; **Save file** clears it only after the server confirms the write. Typing added while that resource save is in flight remains unsaved.

On phones, knowledge-base documents and organization members use labeled rows with visible actions. Member removal asks for confirmation and a refusal keeps it open. Knowledge-base creation, parsing and embedding-provider dialogs keep their fields disabled and stay open while saving, then restore editing and dismissal if the write is refused. A failed document download shows an error and can be retried.

Changing the knowledge-search question or scope clears previous results and cancels the pending request. A late response cannot replace the results of a newer search.

Hosted chat lets you compose while connecting, but enables Send only after the current WebSocket opens. Starting a new conversation waits for its own connection; an early click cannot silently drop the first question.

If you are looking for one screen, the fastest route is the **"?"** in a page's
header — it replays that page's walkthrough, and a page whose header carries no
"?" has no walkthrough to replay. Chat has no header: its tips are under the chat
settings, the sliders beside the microphone.

Resource lists, including Inbox and Routines, fill the remaining page height even when empty. Routines keeps its templates in the creation form rather than a separate ideas panel.

Chat uses larger agent portraits without rings. In the main chat, the Files toggle floats above the transcript and stays in place while its panel opens or closes. Embedded chats keep it in the composer. Reduced motion is respected. Chat settings show the current model first. Expand **Change model** to edit the prefilled provider and model; the choice applies only after **Run on this model**. Attachment cards sit above the composer without an extra shadowed panel.

On phones, skill and context editors keep descriptions, categories and file management folded away while writing. One button switches between source and preview. Apps use floating back and options buttons; opening options reveals the title, version, theme and sharing controls.

Page introductions and settings explanations are available from the information icon beside their heading. Live summaries and destructive-action warnings remain visible.

In Agents, Skills, Context and run history, **Filters** reveals secondary controls on every screen size and shows how many filters are active. Each filter is a row with its current value, and its choices open beside the menu.

Agent cards show publication and access directly. Skills and Context cards keep the document preview, summary, **Used by** with agent portraits and **Add to an agent** visible. Category and audience metadata sit beside the action. To delete a skill or context file, open its editor and use the three-dot menu beside **Share**; deletion asks for confirmation and requires edit access.

Names, navigation and form values use strong foreground text; metadata stays
secondary. Primary actions use a contrasting neutral fill. Glass keeps the native
material while giving content, cards and menus more opaque surfaces for reading.

Organization, agent builder and project tabs carry matching icons. Budget headroom rows include agent portraits.

A button drawn as an icon alone names itself in a tooltip when you point at it or reach it with the keyboard. The ⓘ beside a page title opens when you rest the pointer on it and stays open when clicked; Overview, Settings and Administration say there what the page is for.

Generated portraits are the landing's blob: one soft body with a sheen and two capsule eyes, squashed, stretched and glancing a little differently per person or agent, in one of six dusk pastels (or the colour chosen in the agent's menu), on a disc tinted from that colour - pale in the light theme, dark in the dark one. Idle faces blink and glance when you point anywhere on their card or row, while working agents move on their own and look up as they think. People and organizations without a photo show their initials, in the colour picked in the person's profile.

The face on an empty chat and on the page-not-found screen follows the pointer with its eyes and hops when clicked. Docked at the edge, the assistant's launcher peeks out far enough to show one eye. None of it moves when Motion is reduced.

Embedded agents get the same face. Uploaded pictures are preserved. New starter-agent pictures use the same portrait family; existing stored uploads are not automatically replaced.

Chat settings show Browser and Work on before Permissions. Conversation notifications
and account connections remain below the permissions controls.

Chat settings use a fixed heading and close button above a scrolling body. Information icons explain the model, Browser, Work on and permission modes on demand; the selected permission mode keeps its explanation visible. Under **Knowledge bases → Integrations**, integrations and service connections use compact panels that fit their content, with explanatory text behind information icons.

Conversation agents are ordered by their latest message or top-level run, newest first. The collapsed chat rail keeps full-size avatars, overlaps up to three, and hides older participants; the full participant list remains available in the tooltip. Until a conversation identifies a participant, the sidebar keeps a neutral circle in the avatar slot.

When **Approve everything** is unavailable, chat settings distinguish missing approval-decision permission from an organization policy that disables standing consent. A person allowed to decide approvals gets a link to **Budget and approvals**, where that policy can be changed explicitly. The chat never changes organization policy automatically.

The composer shows the active permission mode beside the agent at every width, so approvals stay in sight rather than behind a menu. Open it to change the saved mode before sending. The same permission and organization waiver checks apply as in Chat controls. Automatically granted calls retain approved audit entries; only genuinely pending calls show actionable approval prompts.

On phones, dialogs open as bottom sheets across the full width, with a grabber at the top, and do not focus a text field on opening, so the keyboard stays down until you tap one. Compact page headers place the title and actions on one row when they fit. Context descriptions open from the editor toolbar.

Contextual sharing opens near the bottom of a phone screen, within the available height above the keyboard. Headers remain fixed while the contents scroll. The mobile conversation list edits titles in place and replaces its contents with sharing; **Back** restores the list. Search replaces the list temporarily. Escape cancels an inline title edit before closing the list. Buttons keep their desktop size on phones and an invisible 44px ring around each one takes the touch; form inputs and selects are 40px high and text inputs use 16px type. Command search keeps its search field and close control visible while results scroll.

Catalog search fields remain visible and editable while their rows load; loading does not discard a typed filter. While Inbox and the starter prompts load on the new-chat page, both show skeletons of their final size, and an empty or hidden Inbox keeps its line's room above the composer, so the greeting and the composer do not move.

On phones, primary page actions stay visible and secondary commands fold behind **More page actions**, the last button in the row. Long page summaries are clamped to two lines, the dashboard's period becomes a calendar button on its tab row, and table rows drop the bulk-selection column while keeping the control that opens a record.

Inbox filters and the table format use selects. Personal settings and deployment administration open a section menu with short descriptions on phones.

Opening a project or workspace file opens its full-screen reader; the back arrow returns to the folders. Workflow step dialogs show one chosen panel at a time: settings, input or output. Switching panels preserves edits; desktop keeps the panels side by side.

Markdown fields and file editors stay in the page and have no separate expanded view; a long note on the workflow canvas scrolls inside its card. Skill descriptions and categories can be expanded above the editor. The chat composer uses less space and caps long drafts against the available screen height. Opening navigation focuses the panel, while Tab still reaches its controls. On phones the workflow canvas opens with the whole flow in view and starts with the minimap hidden.

Page headers use the surrounding layout’s spacing once. Cards, sidebar rows, tabs and empty states use compact spacing on desktop while interactive controls keep larger touch targets.

Secondary buttons and toolbar filters share a more visible filled surface, full-contrast labels and distinct hover, pressed and open states. The chat model picker follows the same secondary-action styling.

Personal settings uses horizontal tabs on desktop and a section menu on phones. Explanatory copy opens from information buttons; requirements, validation errors and destructive-action warnings stay visible. Account holds password changes and active sessions.

Conversation titles lead the chat list, with agent names and activity below. Search, filters, the board and New chat share its header. A row's actions show over its end while it is pointed at or focused, so its title has the full width otherwise. Header filters open below their button. Folded to its rail, the list keeps only **New chat** above the faces; search, filters and the board return when it opens. The main chat welcome shows the active agent and greeting.

When the conversation list has spare height, it opens older date groups until the space is filled. Project groups follow the same saved manual choices: a group you collapse stays collapsed until you reopen it, including when its active conversation changes.

Profile fields share a row when there is room.

Settings pages save through one bar held at the foot of the settings column while something is unsaved - **Unsaved changes**, **Discard** and **Save** - and absent otherwise. On a page with several forms, such as Profile or AI & services, **Save** saves the changed ones in turn and stops at the first that is refused, which keeps its draft. Controls that apply as you change them never reach the bar. The APNs key, **Update password**, the slash-command editor, the console catalog and role editors keep their own buttons.

Capability cards have one settings target and a separate enable switch; settings panels keep examples behind an information icon rather than repeating the gallery illustration.

Template category dialogs fit their content; choosing an agent or skill industry opens the larger library. On phones, appearance choices use compact rows with thumbnails.

Agent and project instructions share one compact toolbar for their heading, help and source/preview. Prompt variables start folded with a summary of the configured variables; opening and closing the section preserves your draft. Text and file editors keep consistent phone gutters; phone text inputs use larger type without enlarging desktop fields.

On phones, focusing the chat message switches to a compact writing row with attachment and send controls. Agent selection and voice input remain available under **+**. The welcome suggestions and connection suggestions step aside while composing, and completion menus stay within the available height. Moving focus from the draft to Send keeps the layout stable.

Entering the main chat focuses the composer as soon as it becomes writable, including when the navigation button still holds focus during connection. A control deliberately used while connecting keeps its focus.

Every explicit **New chat** action focuses the composer again, including starting over from an empty draft; receiving a conversation ID while typing does not request focus.

On a phone, tap **Reply** under the latest answer or hold beside a message to open its actions. See [Reactions and message actions](#reactions). On a desktop, hover over a message to see its actions.

HTML previews load relative image paths from the HTML file’s folder using your existing access. If an image is missing, the rest of the page stays visible.

Preview CSS imports, images and fonts resolve relative to their stylesheet through the same authorized file source. Previews limit recursion to four nested levels, 64 assets, 8 MiB of input assets and 16 MiB of expanded output. Turn file links retain their original conversation or local folder, recorded with the saved timeline; changing Work on cannot retarget them. Older turns without a recorded origin have no inferred links. Opening a local file still requires its current native folder grant.

File-link metadata stores only an opaque origin identifier for local turns. The folder mapping stays on the initiating desktop, scoped to its account and organization; other participants and computers cannot resolve those links. Legacy origins containing a local path are omitted when reading stored turns.

The agent Builder’s **Visual map** fits the whole configuration on opening and when the canvas changes size. **Reset view** fits it again after panning or zooming. Large groups show six items and their remaining count; select a group to read its complete, scrollable list. The workflow minimap shows the whole graph and lets you move to another part without changing the zoom.

The Builder’s test panel can expand to a full workspace without resetting its conversation or unsent text. Comparing two versions opens that workspace automatically; the full-screen button or Escape returns to the Builder. Version selectors have their own row, so the test controls remain usable in narrow panels. On phones, switch between the compared chats using their version buttons; both conversations keep running and keep their drafts. The shared prompt still asks both at once.

Deleting one thing from a list, such as a document, a chat, a routine or a comment, does not ask first. Its row turns into **Undo** for four seconds and the delete is sent after that, or at once if you close the page. Deletes that reach further, such as an organization, an agent, a member or a vault key, still ask.

Navigation keeps shared page layouts mounted without fading or animating static settings sections on entry. The top progress bar also covers navigation started by action buttons. Tab selection moves its underline between the actual labels; reduced motion keeps it static. Dashboard widgets wait for their saved arrangement, permission-dependent pages wait for the permission result, and administration lists begin loading instead of claiming to be empty. Group and app-publisher filters reserve their space while loading.

On phones, sent messages stop below the floating chat buttons, keeping the user portrait visible. The initial transcript and the space reserved for a reply use the same toolbar clearance; desktop and embedded chats retain their smaller inset.

Default agents finish a one-off request without holding the answer open for an optional automation question. Questions settle decisions needed for the current task or an automation the person requests or accepts. Optional setup cards remain non-blocking proposals.

The compact source button below an answer toggles Sources beside the conversation, with a full-width panel on phones. Clicking it again closes the panel; choosing another answer switches its sources. Inline citations open the panel and focus the cited passage. Browser cards likewise toggle their own side panel; choosing a browser tab keeps it open. Files and Sources share the side space: opening one replaces the other. Web sources use the site favicon, requested without a referrer, or a known service logo; a globe remains when the icon is unavailable. Knowledge-base sources retain their file marks and original-document viewer.

Inline web links use the same favicon policy independently of MCP connections. Unknown-site icons pass through the console's same-origin proxy and DuckDuckGo's fixed icon service. Only the hostname is sent to that service, never the reader's cookies, IP address, URL path or query. The proxy refuses redirects, non-raster content and icons over 64 KiB, and times out after three seconds. Missing or unavailable icons fall back to a globe. Inert transcript views keep remote images and unknown-site icons unloaded.

A failed chat run shows its failure separately from the assistant’s answer, outside folded tool work, including after reloading the conversation. A provider content filter is identified explicitly; raw provider responses and unknown historical error strings are not copied into shared transcripts. Partial work remains available, and failed work is not labelled as completed.

Conversation search checks both titles and indexed message text, including archived chats you may read. Results show plain-text excerpts with highlighted matches and message counts. Use the arrow keys and Enter to open a result. Search failures offer a retry instead of appearing as an empty result.

## Console experience { #console-experience }

Deployment administrators choose availability in **account menu → Admin → Deployment → Identity**. Organization administrators set starting defaults in the organization’s **AI & services** settings. Each member can override those defaults in **Settings → Profile**, for the current workspace only. **Inbox preview**, **Prompt suggestions**, **Welcome greeting** and **Feature hints** are independent choices. A deployment-disabled element stays unavailable; a member can override an organization default. Theme, style and language remain account-wide.

Hiding the Inbox preview leaves the full Inbox and approval queue available. Feature hints control generic discovery copy and the `/` and `@` composer hint; essential field labels and tooltips stay available. These choices change presentation, not resource permissions or agent behavior.

**Setup reminders** follow the same hierarchy: deployment availability, organization defaults, then personal choices. Choose whether they appear and whether dismissal lasts 1, 3 or 7 days. The default is one day. The server calculates the return time for this membership; no notification schedule or successful task is created. Turning reminders off leaves the manual setup link in Profile.

Deployment settings also offer an optional **Announcement expires** time. The server stops returning that announcement after the deadline; open pages receive this through their regular notice poll. **Planned maintenance end** is informational: it never reopens the application. An administrator ends maintenance explicitly. Date fields show the device’s time zone and store aware UTC instants.

Administration is reached from the account menu. Its settings use the shared tabs and preserve drafts when changing sections. Memory and Notes fill their remaining workspace, scroll their own rows and retain a **1 / 1** footer. The ordinary Architect now uses the same generated portrait family as other agents; custom uploads remain intact. Inbox views share their row treatment, and Kanban dragging previews the actual card. Guided setup keeps a consistent heading, form and illustration layout through its later steps; continuing an unchanged profile does not report a save.

### Navigation and product prompts { #console-presentation }

Under **Admin → Deployment → Identity → Console availability**, an operator chooses which navigation entries and optional product prompts organizations may offer. Organizations configure **Console for each role** in **AI & services**: select a built-in role, draft its navigation, review the preview and save. **Simple assistant** selects Chat, Inbox, Projects and Documents; it is an optional preset, not a new default for existing accounts.

In that role editor, **Search → Settings** controls whether personal settings pages appear in command search. **Simple assistant** leaves this choice off. Members can still open Settings from their account menu.

Members can narrow that selection under **Settings → Profile → My navigation**. Its editor puts **Use**, **Build** and **Administer** in one choice above the list - the roles the onboarding role step asks about, producing the same navigation. **Use** keeps Overview, Chat, Inbox, Projects, Apps and Documents. **Build** is the organization's default: the inherited selection, which follows the organization and deployment as they change. **Administer**, offered to people who hold the organization's settings, saves every page the organization offers as the person's own list.

The editor has no preview of its own: the sidebar beside it is the result. It lists the sections in one column, top to bottom like the sidebar it edits, keeps only Discard and Save in its footer, and opens as a bottom sheet on phones.

**Knowledge**, **Monitoring** and **Connections** start folded under their headings; a heading opens or folds its pages, and the one holding the page you are on is always open. An empty selection intentionally hides every primary entry. Pages the organization offers but the selection hides stay one click away under **More**, the last row of the sidebar: it opens beside the sidebar and lists only the pages the person may open, under the headings the full sidebar uses, shows as an icon with its name in the tooltip on the collapsed rail, appears in the phone drawer too, and is absent when nothing is hidden.

Navigation drafts require **Save** and warn before leaving with unsaved changes. Account settings, organization switching and administrator recovery remain reachable. Hiding a page does not revoke its permission: an authorized person can still open its URL. Normal permission checks run after presentation filtering.

The inline role preview shows navigation filtered by the selected role and the administrator’s own permissions. **Open console preview** also shows the permitted dashboard cards, gallery restrictions and product-prompt visibility together. It uses the current navigation draft and saved role defaults, before any member’s personal choices. Dashboard cards are placeholders: the preview neither impersonates a person nor loads private widget data. Gallery counts are upper bounds before connected/installed availability and resource permissions, not live catalog totals.

**Product prompts** independently controls the desktop invitation and automatic release/mobile-installation suggestions, at deployment, organization and membership levels. A personal preference cannot override an organization or deployment restriction. Maintenance, service-availability and security notices keep their existing behavior; an installed app is not disabled by hiding its invitation.

### Catalogs and role dashboards { #console-catalogs }

**Console for each role** also controls the MCP and Skill galleries. Choose all available entries, an explicit allow-list, or only servers connected by the organization / visible installed skills. Organization gallery limits apply to roles without catalog management; managers still obey deployment and personal ceilings. Members can narrow their own galleries under **Settings → Profile → Catalogs**. Empty allow-lists deliberately offer no entries.

Catalog limits change discovery, not tool authority. Existing accessible accounts remain manageable in **Connected**, and published agent bindings keep their existing access checks. Search totals and pagination are filtered at the server. A private skill belonging to somebody else is never advertised as an installed copy to a reader who cannot see it. A refreshed console policy invalidates cached gallery results.

For a role's **Default dashboard**, first arrange and save your own dashboard, then copy that saved arrangement in the role settings. Review the data-free layout preview and save separately. Filters pinned to a person or agent must be removed before sharing a role default. This prevents a personal arrangement from distributing private identifiers through organization settings. Layouts retain supported widths, sections and presentation options; vectors or widget data are not copied.

A configured role default becomes that role's home dashboard. A person's saved arrangement takes precedence, including an intentionally empty layout. Resetting their arrangement inherits the role default again. An absent role default preserves the standard home. Widget permission checks still run last for each reader. A failed layout or policy read shows an error and retry rather than briefly rendering another layout.

### Costs in chat { #chat-cost-visibility }

**Chat costs** follows a stricter hierarchy: deployment availability → organization audience → personal choice. The deployment can hide costs everywhere in chat. In the organization’s **AI & services** settings, choose **Everyone** (the default), **People with access to spend** (`budgets:manage` or `runs:view`), or **Nobody in chat**. In **Settings → Profile**, members may hide costs for themselves, but cannot override a restriction above them.

The rule applies to answer prices, delegation costs, conversation totals and budget percentages, including saved transcripts, live and reconnected streams, shared chats and Q&A continuations. Withheld financial metadata is omitted from the chat response; token and context readings remain available. This does not rewrite agent answers or arbitrary tool content. Accounting and budget enforcement continue unchanged. Activity and dashboard costs keep their existing permissions.

## The dashboard

The landing page answers "what is happening" without opening five pages. It is a
grid of cards you arrange yourself.

Sixty-six cards exist. You will not see all of them: **a card is gated on the
permission its data needs**, so a card you may not read is never mounted and its
queries are never issued. Your own notifications, below, need only that you are
signed in.

The tabs at the top say whose dashboard it is, and offer only the views you may
open. Everybody opens on **Me**:

| View | Shows |
| --- | --- |
| **Me** | What waits for you, with its answer on the row; today's tasks and events; your latest results, chats, agents, apps and tables; your own numbers |
| **Organization** | Runs, results and costs over one chart, what needs attention, the agents and people who run most, costs, when agents work, where work starts, recent apps and tables |
| **Group** | The same for one [group](departments.md)'s members. Choose the group beside the tabs |
| **Deployment** | Only for a [deployment admin](permissions.md): background jobs, services, the busiest organizations and totals across all of them |

**Waiting for you** lists tool approvals, questions, workflow steps and suggestions.
Answer one on its row, and **Undo** takes the answer back for a few seconds. A call with a few short
values shows them on one line; anything longer shows the whole request before it can
be approved. The card keeps the same permissions as [Inbox](governance.md#approvals).

**Today** ticks off your tasks and adds a new one; a ticked task stays in its place, so a
second click puts it back.

### Before there is data { #dashboard-start }

Until you have run something, **Me** opens with **Get started**: start a chat, tell agents
about you, connect a service, set up a routine, build an agent. Each step is ticked from
what exists, wherever it was done, and you see only the steps you may take. **Hide** puts
the card away. Beside it are agents to try and one tip at a time; closing a tip hides it in
that browser. An organization or a group where nobody has run anything says so once, with
what is ready to use.

A card with only a few rows keeps its size: it shows what there is, the next step you may
take, and an outline where more will appear. A card with nothing in the period offers a
longer one. A card that could not be read says **Couldn't load this** and offers
**Try again**; a failure is never shown as an empty card.

### Cards kept in the catalog { #dashboard-catalog }

The rest wait in **Customize → Add widget**, in groups you can search: integrations,
channels, routines, knowledge sync, departments, members, sandboxes and the quality cards
among them.

**Runs on these cards are the work agents did**: chats and API calls, and also
routines, watches, table columns and workflow steps. Evals are not counted. Neither is
**platform work**: what the platform does for people on its own, such as preparing
nightly suggestions, tidying their memory and proposing follow-up questions, and a
watch's checks that found nothing. Both still cost money, so **Spend** names them beside
the other parts of the bill. Its bars show what each model provider charged for everything
in the period except indexing, evals and platform work included. For the organization and
for a group they are the amounts under **Activity → Spend → By provider**.

**What is this?**, on the card and under **Spend** in Activity, explains each part: what it is,
what starts it, and where to see or limit it. Amounts have two decimals, and four only
below one cent.

Failed platform work is not under recent failures, and it does not mark an agent as
needing attention: to see it, choose **Show them** in **Activity**. On **Me**, the runs
are the ones you started yourself, and the cost is everything done in your name.

The line under the greeting on **Me** says how many times you ran agents yourself. Runs that
started automatically in your name, such as those of your routines and watches, are counted
apart. With `runs:view`, **See all** opens both in **Activity**.

**A link from a card to Activity opens the runs the card counted**, **See all**
included: the same period, the same kind of work and, on the **Group** view, the same
group. A card narrowed to one person opens what that person started. One narrowed to an
agent opens all of that agent's work, so the list also holds what it did for other
agents. **Active people** and **Who is using it** open only what people started
themselves, also when they are narrowed to an agent.

**Recent failures** also lists evals and the platform's own agents, and so does the page
it opens. **Spend** opens **Activity → Spend**, which can be narrowed to a group but not
to one agent or person.

**Who is using it** lists the people who used an agent themselves, and when each of them
last did. A name opens the runs it counts: the ones that person started. Under a person's
cost it shows what platform work cost for them. A line below
the list counts the people who used no agent but had work done for them, and what that
work cost. It opens **Activity → Spend → By person**, which names them. The API gives the
same figures: see
[what the dashboard's aggregates show](governance.md#what-the-dashboards-aggregates-show).

**Agents: adopted and forgotten** names the published agents that did no work in the
period. It leaves out an agent that somebody's active watch runs on, and **AgenticOS**,
which nightly suggestions are recorded under. On a group's dashboard it names the agents
that did nothing for the people of that group.

**Approval outcomes** waits in the catalog, for whoever may view workflows. It shows how
people decided the [approval steps](workflows.md#running-a-workflow) the period's
workflows asked them. It shows the share approved as proposed, the edits and their
median change, the time to decide and the five workflows with the most requests. It is
empty when no request falls in the dashboard's period.

**Workflow logs** waits in the catalog too, for whoever may view workflows. It shows the
newest lines the [Quick Logs](workflows.md#the-logs-page) of the workflows you may view wrote, real
runs only, and how many lines the last 24 hours added, errors among them. A line links to
its run and its workflow's name to that workflow's Logs page. It is empty until a step
with a Quick Log has run, and it ignores the dashboard's period.

Charts over time pick their own step. The span from the period's first run to now
is drawn in at most 48 points, at the finest step that fits - a minute, five,
fifteen, an hour, three or six hours, a day, a week - so an afternoon's runs read
in minutes and a quarter's in weeks rather than as one spike at the right edge.

### Rearranging it

**Customize** arranges the page on the cards themselves. Drag a card to move it, pull its corner
to change its width, or open its settings to move, widen or remove it. Depending on the card,
the settings also offer its own period, one agent, one person or another way to show it. A card
is a third, a half, two thirds or the full width; its height follows what it holds. **Add
section** puts a heading between cards, which can be folded. On a phone the same settings
open under each card in a list.

**Add widget** shows each card as it will look. Press a card to add it, press again to take
it back. **Save** keeps the arrangement and **Cancel** leaves the page as it was.

The arrangement is **yours**, for the organization you are in, so changing it changes nobody
else's page. Each view keeps one of its own. One arrangement serves every group, and holds
only cards that can narrow to one. A role's default dashboard applies to the organization
view.

**Layouts** saves an arrangement under a name, so you can keep several and switch between
them, start from an empty page or go back to the default. A duplicate name is refused rather
than overwriting the layout you meant to keep.

!!! info "The gate runs last, on whatever it is handed"

    A saved arrangement can reorder and hide, but it cannot reveal. Permission
    filtering runs after the layout is resolved, whether the layout came from
    the default or from your own saved one.

## Your agents in the sidebar { #agents-sidebar }

**Explore** is the whole list of agents you can chat with and published apps you can open in this organization, what you pinned or used first, then your departments' agents. The cards stand in sections by kind: agents, apps, projects and tables. Search by name, or describe a task: when no card holds those words in a row, the list shows the agents whose name, description, tags or first messages match it best. When nothing matches, the task can go to AgenticOS. **Filters** narrows by type, department, category or tag, or to what is shared with the whole organization.

**My departments** uses your current group memberships.
Pin a card to add a sidebar shortcut. Pins and recent choices are specific to
your account, organization and browser. The agent picker in chat puts pinned
and recent agents first and searches names, descriptions and departments.

The chat sidebar's **Agents** section lists the agents working for you: the ones you pinned, the five you used most recently in the last two weeks, the five you made and edited in that time (drafts too), and any agent with a run on your behalf. The most demanding comes first: waiting on you, then waiting on somebody else, then stopped, then working, then thinking, then an answer you have not opened, then idle.

Only your own runs count: chats you started, routines and watches you created, and work an agent delegated for you. [Platform work](governance.md#what-the-dashboards-aggregates-show), such as suggesting a follow-up question or tidying your memory, does not make an agent look busy, stopped or recently used. A watch's check shows while it runs, and one that found nothing leaves no trace here afterwards. Another person's run of a shared agent shows on the agent's own page, not here.

It lists every agent at work, waiting, stopped or with an answer ready, every pinned agent, and the first three otherwise; the rest wait behind **N more agents**. The section shows while **Group chats by project** is on; a plain list of chats leaves it out. To move it below the chats, hide it or show it over a plain list, open **Filter and sort → Layout**. That tab also hides **Shared with you** and turns off the headings by day. Its heading folds it away like the chat groups below, and the choice is remembered with theirs.

A ring around each face shows the state: an arc in the agent's own colour turns while it thinks or runs a tool, an amber ring breathes while it waits for your approval or answer, a dark ring stays when it stopped, and a tick sits on its corner while a finished answer is unopened. An idle agent has nothing around its face, and a draft you have not published is greyed. With reduced motion the arc is a still ring. The section asks again the moment a chat turn starts or ends, so the ring follows your own chats at once.

While it works, a light passes over the line under its name. Folded to its rail, the chat list keeps these faces and their rings above the chats: hovering one names the agent and what it is doing, and a click opens what its row would. The line under the name says what the run asks of you or what came of it:

| State | The line says |
|---|---|
| Working | The step it is on, and for how long |
| Waiting for an approval | The action, for example **Approve: Send email** |
| Waiting for an answer | Its question |
| Answer ready | The first line of the answer |
| Stopped | The first line of the reason |

A run in a project chat names the project. A monitor mark beside the name means a run has its browser or desktop open. An agent with more than one run at a time, such as two chats or a chat and a routine, shows their count beside its name, for example **×2**; its line follows the most demanding run.

Clicking a row opens where the work is: the conversation of its most demanding run, the run itself when it has no conversation, or, for an idle agent, your last chat with it, a new one when you have none, and a draft's builder. The pen beside a published agent always starts a new chat. Rest the pointer on a row, or press the right arrow key on it, to list each run behind it. From that list you can:

- **Approve** or **Reject** the call a run parked, under the same rules as the approval queue. Once its last call is decided, the run continues in its chat.
- Answer a run's question: pick one of its choices, or type an answer and **Send**. A run that asks several questions, or for several picks, offers **Answer in chat** instead.
- **Watch the screen** of a run with its browser or desktop open. The live view lets the person the run acts for take it over.

Every row also starts a **New chat** with its agent and has a pin. Pins are per person. Opening a finished answer takes it off the list, and an ended run leaves after seven days.

### An agent's Background tab { #background-tab }

An agent's page has a **Background** tab for the work it does with nobody at the keyboard: its routines and watches, and its latest unattended runs. Each run carries the name of its routine, or says what it was: a routine with no name, a watch check or a reply in a channel. A watch check that found nothing says **Nothing new**. Other [platform work](governance.md#what-the-dashboards-aggregates-show) is left out unless it waits for a person's decision. When nothing else ran, the tab says so and **Show platform work** lists it.

**Needs attention** at the top lists what to look at: a routine that stopped itself, needs setting up, spent its monthly budget or failed its last run; a watch that stopped or keeps failing; and routine runs that ended on a problem in the last 7 days. That last line opens those runs in **Activity**.

## Routines and watches

Creating a routine reviews its access at once: reads run, tools that change something run freely only when you may allow them, and everything else asks. The shield on a routine's row opens **Routine access**: a **Tools** tab with **Run freely**, **Ask first** or **Off** for each tool and one row for delegate agents, and a **Sources** tab with what the routine may reach.

Growth beyond the reviewed sources, a changed binding or a changed prompt blocks the routine until you review it; removals and instruction or model changes do not. Agent approvals, mandatory platform approvals and native folder consent still apply. Where allowed, **Trust the agent** lets a schedule follow its agent and shows a **Trusts agent** badge. See [Routine access](governance.md#routine-access).

A table's calendar view can draw upcoming routine runs as its **Agent runs** layer, with **Run now** for whoever manages the routine; see [Calendar views](virtual-tables.md#calendar-views).

Runs of a new routine are collected in one read-only chat. Choose a separate chat per run to continue the conversation directly, or fork the shared history.

If **Skip this run** prevents an overlapping occurrence, history records the reason without starting or charging another run. You can stop a waiting run directly in this history when the server permits it. Stopping preserves its spend and lets the next scheduled occurrence proceed. Repeated skips behind the same unfinished run share one history entry.

Routine names wrap on phones. A search with no matches offers **Clear search**; **Retry** reloads both tasks and watches after a read failure. Schedule and event editing scrolls between a fixed header and action footer. Routine writes freeze fields and dismissal until they settle; a refusal preserves the draft.

**Routines** is one list of what agents do on their own. A scheduled or event routine
runs a chosen agent with its configured tools, and its runs appear in Activity. A watch
only reads its owner's personal connected accounts and sends findings to that person's
private Inbox. Each check makes at most 30 model requests, with long results trimmed, so
a watch on a large workspace stays cheap.

A routine names its owner, the person who created it, or says that it was a former member.
Without `members:view` you see the owner only on your own routines.

With `runs:view` you also see other people's watches, as you see their checks in
Activity: the owner, the agent, how often it checks, when a check last finished and
whether it is on. The title and the instructions show only if you may open the agent's
configuration; otherwise the row is called **Watch**. What a watch found and which
account it reads are never shown, and only its owner can change it. A watch of somebody
who left the organization no longer runs and is not listed. Without `runs:view` you see
only your own watches.

The filter beside the search shows the whole list for **Everyone** or only what is
**Mine**: the routines you created and your watches.

Organization → AI & services shows individual cards with switches and expandable settings. Daily briefing & suggestions uses one model, budget and delivery schedule; monitoring and welcome messages have their own cards. Changes in any of them wait for the page's save bar, which saves or discards them together.

Scheduled, event and monitoring routines use the same dialog frame, with a fixed header and navigation and a scrolling form. Creating a watch walks through Configure, Message and Schedule; Back preserves your draft. Agent pickers show the same avatars as chat. Watch execution and delivery settings live together under one Advanced options panel.

A new chat greets you by local time and shows a compact composer. Files float above the transcript at every chat width. Narrow chats place settings beside Files; wider chats keep settings and the permission shield beside the model. Context usage stays an icon until opened.

The new-chat Inbox line keeps loading, failure and empty states distinct. Dictation and calls use the same light surface as the composer. The Architect widget shares the primary action and dictation controls.

Before the first message, Files and context usage remain visible but disabled. The attachment menu shows its available actions directly. Chat controls use compact sections for connections and remembered approvals; Inbox previews show source and priority.

Attachments stay inside the composer on one scrolling row. Safe images show a local thumbnail while uploading; pending uploads show an indeterminate spinner rather than an invented percentage. Tab underlines and segmented selections glide between choices, with immediate selection when motion is reduced.

In the chat composer, type `-`, `*` or `1.` followed by a space. **Shift+Enter** continues the list, and **Tab** or **Shift+Tab** changes the indentation. On an empty item, **Backspace** or **Shift+Enter** ends the list. **Enter** sends the Markdown. To see syntax highlighting as you type, start a code block with three backticks and a language name such as `python`.

Without a recipient, Send stays disabled and you can keep editing. Choose an agent or a workflow to send the draft. In an empty composer, **Cmd+Z** or **Ctrl+Z** restores the last cleared text in that chat. Files already sent stay on the original message.

If the list of agents fails to load, open the picker and choose **Retry**. A failed refresh preserves your selection. Answered questions show the labels you chose, and long answers wrap inside the card.

New chats show up to four opening prompts from the active agent below the composer, or two above it on a phone. Selecting one adds it to an editable draft. Typing hides these prompts without moving the composer; clearing the draft restores them. Focusing the empty field keeps its static `/` command and `@` resource hint visible. IME confirmation does not send a message.

People who can decide only their own platform calls reach those approvals through Inbox. Inbox and approval reads reuse cached data immediately across navigation, treat reads as fresh for 30 seconds and retain unused entries for 30 minutes. A refresh failure keeps cached items in the new-chat line with a retry mark. Account and organization switches retain the existing cache-clearing behavior.

Shared console fields, menu rows, pickers, tabs and settings sections use the same compact presentation. An open select with nothing to choose says **Nothing to choose from yet**, and a vault key picker with no keys says **No keys yet**, instead of opening as an empty panel. Folding an optional form preserves its draft; a required invalid field can reopen its section. Native disclosures share trigger spacing and animate where intrinsic sizing is supported, with ordinary native opening elsewhere. Reduced motion and larger touch targets remain available.

Opening a saved conversation shows transcript placeholders directly, without flashing welcome suggestions; the sidebar and transcript load independently. Explicit sends glide the message near the top; queued messages do not reposition the reader. Scroll, touch and keyboard input cancel the glide. Shared menus and dialogs use small, eased transitions; the Motion preference disables movement.

The main chat uses a wide composer. Its model library groups connected providers first, with provider logos and capitalized names, with one Models list and a separate account or key tab. Selecting a model applies it directly. Missing credentials can be added through the existing Vault forms inside the picker, including structured provider credentials; the existing permissions and model validation still apply. The microphone and Send controls transition as the draft changes.

## The inbox { #the-inbox }

**Inbox**, under Chat in the sidebar, is what the platform brought you on its
own: what your [watches](governance.md#proactive-work) found in your connections
and what the nightly look proposed. A dot beside it says that something waits. It
reads like a mailbox: one row each, urgent ones first, where it came from and
when, and the answers in the row. A row shows one line of what it is about, and
pressing that line unfolds the rest; an approval request unfolds the call's
arguments from the request itself, with **Approve** and **Reject** level with it.
Open
**Done** for what you already took or declined, and bring a declined one back.
**What they found** on the Watches card under Routines opens it on
**Waiting for you**. **Waiting for you** on the dashboard shows the first of them. The new-chat Inbox line offers the first few, one at a time.

An approval request shows where the call goes and the text it would send or write
before the buttons; a long text is cut, and **Show all text** opens the rest. Under
it stand who may approve the call and when it lapses: a call nobody decides in time
is not made, and its run ends. The same card is used in **Activity → Approvals**. In
**Activity**, a run that waits for approval names the action it waits for and links
to the request.

Under **All** the Inbox has two parts: **Waiting for you**, which leaves only once it is settled, and [**New**](#the-bell), which leaves once you read it. Each has a tab of its own, and **Done** holds what you answered or read. The dot beside **Inbox** in the sidebar shows only while something waits for you.

**Questions waiting for you** appears under **All** and **Waiting for you** when a web-chat agent is waiting for your answer. The row shows the chat, agent and expiry time. Open it to answer in the original chat; opening it alone does not clear it. The item counts as waiting until the run continues, is cancelled or the question expires. Only the person the agent asked sees it in Inbox, independently of approval permissions.

**Workflow questions waiting for you** appears under **All** and **Waiting for you** when
a workflow agent needs your answer. Each entry names the workflow and the step.
Choose **Answer** to open that step's form on the run page. The item stays in
Inbox and in the waiting counts until you answer, the question expires or the run ends.

What a watch finds that need not be heard at once waits for your morning. At the
hour your organization's proactivity keeps, one notification says how many new
findings there are. A direct message from each of its Slack, Teams and Mattermost
bots that knows you gives the titles of up to five of them. Each finding is in one
briefing only.

With **Daily briefing & suggestions** on, the same briefing comes once a day
even without findings, when there is something to say since the last one:

- **Overnight** - how many of your routines, watches, triggers and schedules
  finished, failed, or were stopped by a budget. A watch's check that found nothing
  is not counted.
- **Waiting for you** - approvals, questions from agents, and runs that left a
  gated step in their answer for you to finish because nobody could approve it.
- **New in your memory** - how many things your agents newly remembered about
  you, with a link to **Settings → Memory**, where you can review or undo each.

About these three the message gives counts only. What was remembered stays in the
console, because a chat app is a third party. To be left out, turn off **Nightly
suggestions for me** under **Inbox → Inbox preferences**. What your watches find
still reaches you.

The organization switcher sits below the brand at the top of the sidebar and shows
the active organization's name and avatar. Open it to switch organizations or
reach the organization management and creation actions. The collapsed sidebar
keeps the avatar as the switcher; the phone menu offers the same control. Account
settings stay in the account menu at the bottom.

Search stays above the sidebar's destinations, with its keyboard shortcut visible
on a computer. The account menu stays below the scrolling list.
On touch devices, shared buttons, fields, tabs and menu choices have larger hit
areas. Dialogs use the visible height above the on-screen keyboard; side panels
keep keyboard focus inside and return it to the opener when dismissed. In a list's
search field, Escape clears the query first and closes its dialog on the next press.

## What is new { #the-bell }

What only informs you - a finished run, a mention, something shared with you, a security event - stands in the Inbox under **New**, newest first, below **Waiting for you**. There is no bell: the Inbox is the one place for both.

- **A row** starts with what it is about: the agent's face, or an icon for the kind of event. Press it to go where it happened, which also reads it. One without a destination, such as an announcement, is only read.
- **Several alike in a row** stand as one entry, "and 3 more", which opens to each of them.
- **Mark all read** reads everything under **New** and nothing that waits for you.
- **Done** keeps what you read among what you answered, by time.

What needs you is under **Waiting for you** instead, with two buttons: a failed run, a spent budget, a request for a capability, an app or a channel, a reported message, table cells to review, a changed memory deadline, a file that could not be added, an MCP server that stopped answering, a worse evaluation, a workflow log alert or paused background jobs. **Done** puts it away. It also leaves by itself once the matter is settled somewhere else: when a colleague answers the request, the server answers again or the jobs resume.

One matter is one entry. An approval, a question, a suggestion or a finding is listed as itself, so its notification is not repeated; opening the Inbox reads those. A finding you dismissed from Slack is gone here too.

Switch organizations and the Inbox is that one's: a notification from the organization you left is behind the switcher. A deployment administrator is the exception, because an "admins" audience reaches them without a membership to scope by.

Marking everything read sweeps as far as five thousand unread rows, in batches, and then asks again, so a longer backlog takes a further click. It never marks rows you can no longer see: the check uses your _current_ permissions, so somebody demoted for a week and restored finds that week's security notices unread. `GET /notifications` and `POST /notifications/mark-all-read` take `part` (`waiting`, `news` or `done`) to read or sweep one part; `approximate` and `remaining` say when a count or a sweep stopped at its bound.

A row put away is kept and no longer waits, so the same fact is not written again by the next budget check or retry; a _new_ fact still arrives. Rows age out ninety days after being written if they were read, a year regardless.

What lands here and what can be turned off is [Governance's](governance.md#alerts) to explain. The dashboard card shows a handful of the most recent.

## The assistant

The **Architect** sits in the phone header beside notifications and in the
bottom-right corner on desktop, once an administrator switches it on. It is off
by default: a new organization gets no Architect agent, and **AgenticOS** does
the same work in **Chat**. **Organization → AI & services → AI Architect** switches
it on, which installs it; an organization that already had it keeps it. Once on,
it is shared with everyone who may run agents (`agents:run`). It is bound to the
[platform's own MCP server](mcp.md#agenticos-as-an-mcp-server). Ask it which
agents can answer refund questions, why last night's run failed, or what is in a
knowledge base.

Tell it what an agent should do and it builds one with you, one question at a
time, each with proposed answers: it picks the capabilities, the knowledge base
and the model, says why in a line, drafts the agent, tries it on your own
questions as the unpublished draft, fixes what was wrong, and publishes it when
you approve. It sets up a routine the same way.

Before anything changes it shows you what to approve: an agent draft as the
draft itself - where it is created, its name, what it may do and its
instructions - and anything else as the exact call. It acts with your
permissions, so it finds and does what you could, and no more. Its cost counts
like any agent's.

A speech bubble above it speaks to what is waiting for you — approvals, an
organization with no agents yet — or to the page you are on, and now and then
offers a tip. The bubbles that offer to build an agent with you - for an
organization with no agents, and on the Agents page - show only to people who can
edit and publish one, since anybody else's agent could never be published.

The bubble is a small card under the assistant's name: its button asks it,
**Not now** sets it aside until your next visit, × silences that page, and the bell in
its window turns the bubbles off. Left unanswered, a bubble fades after a few
seconds. Left alone for under a minute, the button tucks itself into the right
edge of the screen, leaving a sliver to pull it out by - with a dot when
something is waiting - and stays there from page to page until it is opened.

On a phone there is no bubble - it would cover the page it talks about - and the
button carries the dot instead. Approvals it has raised stay raised for the rest
of the browser tab, even when a link reloads the console.

Its window is the console's own chat, not a page inside the page, and opens on
up to four tiles, so a first message is a click; it keeps its own conversation
history. Somebody who can edit and publish agents gets building an agent,
answering from documents, what they are looking at and ready-made recipes.
Everybody else gets what they can finish themselves: planning their tasks
(`tables:create`), a routine (`agents:run`), a project (`projects:edit`) and what
they are looking at, each tile only with the permission it names. On a phone it
fills the screen.

When it names a page, the link opens in the console behind the window and
points at the control it means — the button that creates an agent, the tab with
the approvals. The camera in its header shows it the page you are on: your
browser asks which tab to share, and one picture is attached to your next
message. Every message also carries the path of the page you are on, such as
`/tables/…`, so "this table" means the open one: it reads that object with your
access before acting, and nothing else from the page is sent.

It plans longer jobs as a checklist you can watch, keeps notes about
you between conversations, can tell you what your agents cost, and deletes
only what you ask it to - an agent draft it made by mistake, a routine, a saved
view, a task, a knowledge document or source - archiving agents, tables and apps
instead.

A request that changes several things shows a plan card first, each
object marked new, changed, reused or removed; one approval covers the steps it
marks, and the card then ticks them off as they run
([one approval for a plan](governance.md#plan-approval)).

Besides approvals and an
empty organization, its bubble speaks up when a run of yours has just failed
and when a form has been open, unfinished, for a minute. It does not mention
platform work that failed.

Before a model is connected, the Architect opens the same chat with a setup card. Somebody who may connect a model - `models:manage` and `agents:edit`, and for the Architect also `org:settings` - is offered three ways: your own subscription, a provider key or a local model. Everybody else is offered to ask an administrator, as described under a new organization's first chat, and their bubble does not ask them to connect anything.

You can write a message in the widget or select the draft Architect in chat: it saves a setup reply and card in the conversation without calling a model or recording an AI run. The reply uses the selected agent’s name and is worded by the same rule. Once published, the normal conversation continues without closing the widget.

The Architect is an agent like any other, so its name, model, knowledge and the
rest of its spec are edited in the Agent Builder - by somebody who may change
the organization's settings, because everyone in the organization runs it. The
organization's page has a card that switches it on or off for everyone and links
to the Agent Builder. Your own tips are under **Settings → Account & security**.

## Shipped agent defaults

AgenticOS, Architect and new-agent defaults do not include scratch planning tools. Agents report progress in chat and use managed Tasks through AgenticOS MCP for work that must persist.

Both starters and new console agents include Watch a command, Background topics, Work while tools run and tool search using local BM25 with five results. They include research, explore and review specialists, dynamic specialists and automatic sync/async delegation. Monitors end with the turn and require a persistent shell; background topics survive the turn. Both shipped agents include bounded past-conversation search. New console agents can opt in. When enabled, search returns snippets before bounded transcript windows. Group chats and unattended runs cannot search private history.

Only the shipped AgenticOS includes Computer use, the web browser and Coding agent. Computer use and coding default to the approved desktop; sandbox coding needs its own configured credential. The shipped browser also uses the paired desktop; an administrator can instead configure a deployment browser endpoint. New console agents inherit the common setup without these three tools. AgenticOS answers platform questions directly using its guide and AgenticOS MCP. The shipped defaults no longer pin Architect; an untouched shipped pin is removed on refresh, while custom delegates remain protected.

Every organization gets **AgenticOS**, a general-purpose coworker with memory.
**Architect**, the platform setup assistant, is off by default; an organization
that switches it on gets it with memory as well. New agents created in the
console start from the current AgenticOS template; their authors can then change
the prompt and tools. Where the Architect is on, AgenticOS can ask it for
platform help through the existing AgenticOS MCP tools, subject to the same
permissions, budgets and approvals.

A new organization is created with both, installed for its owner. They stay
drafts until the organization has a model: the first shared model publishes them
the next time somebody opens the console, and the first task publishes AgenticOS
on the model chosen there. An install that fails - at the deployment's agent
ceiling, say - is logged and left for the console's next look rather than
refusing the organization. An organization created before this gets both the
first time somebody opens the console. A new chat starts on AgenticOS unless you
have starred another agent as your default.

Opening the console also checks installed defaults. Unmodified instructions,
capabilities, MCP bindings, skills and starters receive the shipped updates.
Changing only the model or budget does not freeze those defaults, and those
choices are preserved. Custom prompts and tool settings remain yours. An
unpublished edit stays a draft; refreshing the live agent does not publish it.
Archived agents stay archived. Legacy agents are adopted only when their shipped
origin or historical defaults can be recognized, not just by display name.

Chat shows confirmed memory writes and corrections with a link to **Your memory**;
refusals and disputed claims are not reported as successful saves. A proposed
routine or watch appears as a setup card and becomes active only after review.
The routine and watch forms keep execution and delivery options under
**Advanced options**, retaining their existing defaults.

## Changes made elsewhere

An open page keeps up with changes made somewhere else: a colleague's console,
a script with an [API key](api.md), Claude Code over the
[platform's MCP server](mcp.md#agenticos-as-an-mcp-server), or the Architect.
Each successful write is announced to the organization's open consoles once it
has committed, including the ones only the console makes — sharing, routines,
channel bots, group shares, notification settings — and a list or detail page
with nothing unsaved on it refetches in place. An agent created by a key appears
on the Agents page without a reload, and an agent shared in one tab shows its
new audience in another.

Runs are announced too, as they start, park on an approval or a question, and
finish: a run a schedule fires appears on an open Activity page and changes
status there, with no request from you behind it.

So are datasets: a case added or removed, a change to grading, a score or a
review decision, and drafts the [case generator](datasets.md#generating-cases)
finishes in the background, which appear in an open dataset's Generated tab
without a reload.

Knowledge gaps are announced the same way: a topic dismissed or drafted in one
tab, and the questions a grouping pass places every 15 minutes, appear on an
open Knowledge gaps tab without a reload.

The Builder is the exception, because it saves your draft as you type. When the
agent you are editing changes elsewhere it stops saving and fetches the new
version. With nothing unsaved it simply takes it; with unsaved edits it tells you
who changed it and through what, and waits for you to choose **Reload** (their
version) or **Keep my changes** (yours, saved over theirs).

You only hear about what you could read: a change to an agent, skill, knowledge
base, context file, page, key, MCP server or dataset you cannot see never reaches your
console, and a deletion reaches only roles that see every row of its kind. Runs
reach the roles that read run history or decide approvals, knowledge gaps the
roles that read every run, channel bots the roles that manage them, and your
notifications only you. When the connection
drops the console works as before and reconnects on its own.

## Chat

Shared rooms, project chats and conversations shared for editing replay visible chat turns instead of hidden model checkpoints. Another participant does not inherit private tool results or reasoning from a previous author; the agent queries again using the current person’s connections when needed. Forking a shared source also leaves hidden checkpoints behind. Private web chats and direct messages keep structured model history.

Private checkpoints are tied to the agent, resolved model destinations including fallback connections, the destinations of every second model that reads the conversation (each [run reviewer](governance.md#run-reviewers), and a tool-call judge or [approval reviewer](governance.md#approval-reviewer) with `include_conversation`), and the live MCP account, endpoint and authorization generation used for the turn. Changing the agent, endpoint or connection rebuilds history from visible chat turns instead of sending earlier hidden tool results to a different recipient.

Older checkpoints without this provenance also use the visible transcript. A waiting run cannot resume after its destination changes; restore its original configuration or start a new turn. Waiting runs created before recipient provenance was recorded must be restarted.

Where you talk to a published agent. The picker chooses which agent answers, and
the run behaves exactly as it would in Slack or behind the API — same budget,
same approval gate, same audit trail, because
[every surface goes through one runner](channels.md).

**The list of conversations** says who each thread is with and when it last
moved. One whose run is still at work shows a spinner and how long it has been
going; one with an answer you have not seen since you last had it open carries a
dot, which opening it clears - for you only, since a shared thread is read by each
of its readers separately.

Conversations other people shared with you sit under **Shared with you**, below
your favourites. They are theirs to rename, share, archive or delete. Their menu
lets you favourite or unfavourite them, or **Remove from my chats**, which ends your access and leaves the
conversation as it is for everybody else. One shared with you to read has no
message box. When somebody shares a conversation with you, you get a
notification that opens it. Unread and favourite shared conversations use their usual bands.

In **Share**, each person the conversation is shared with has a **View** or
**Edit** picker beside their name, to change what they may do without revoking
and sharing again. A share link stays view-only.

Direct shares are limited per minute to 100 attempts per organization, 20 per sender, 20 per recipient and five per sender–recipient pair within that organization. New conversations do not reset these limits. A refused share returns `429` with a retry interval and creates neither a share nor its notification. Shared lists and effective access refresh every 15 seconds while the page is active.

Three things in the composer worth knowing.

**Your own accounts.** An agent bound to
[each person's own account](mcp.md#whose-account-a-binding-speaks-through) on a
service speaks to it as you. The chat's controls list which of the agent's
services need an account of yours and whether each is ready, with a connect
button that opens the provider's consent in a new tab. Ask before connecting and
nothing appears until the agent actually needs the service: then the answer
pauses on a card with that button, and once the account is connected the same
answer carries on with it. **Skip** lets it carry on without.

**Attachments** are parsed and handed to that conversation only; they are not
added to a [knowledge collection](file-processing.md). See
[File processing](file-processing.md#chat-file-uploads).

**Slash commands** expand to a prompt before the message is sent. The built-in
ones ship with the product; you can write your own under
**Settings → Slash commands**, and hide any built-in you never use. They are
yours, not the organization's.

**`@` points the agent at something.** Type `@` and a menu offers what the agent
can use, in this order: its MCP servers, the agents it hands work to (with the
delegation capability on), its capabilities - **Sandbox**, **Web research** -
its skills, then its knowledge bases and context files. The pick stays in your
text as `@Name`, marked with its logo, and the agent is told to use it - a
server's tools, a capability's tools, a knowledge base's search, a skill -
without the thing's content being pasted in. Naming an agent it delegates to
hands it the work and does not change who answers; an agent under **Bring into
this chat** does - see [Several agents in one chat](#several-agents). Delete the `@Name` and the pick is gone. A link you
paste shows its site's icon above the box and in the sent message. A mention never
widens what the agent may reach: the server checks each one again as you, against
what the agent already has. In the Builder's test panel the menu reads the draft
you are testing. While a conversation is empty, the box cycles through examples
built from what the agent can use - its server, a capability, a delegate, a
skill - and `/`; they are gone the moment you click into it. Above it, the cards
are the agent's own **first messages**, set under its instructions in the
Builder; an agent with none offers the chat's own four, two of them to ask what it
can do and to set up a routine.

The **+** menu lists the agent's **Skills**, **Connections** and **Knowledge**
as well: open one, search it, and the pick lands in your text as the same `@Name`.
**Connections** also shows the services you have not connected, each with a way to connect it.
In a room the lists are those of the agent your message names, or of the one that answered last;
picking from the latter names that agent too.

Conversation lists keep the main agent and also name Claude Code or Codex when saved task reports show they worked in the thread. The sidebar, project chats, dashboard and Quick Ask history share the same portraits and labels. Each coding harness appears once, survives a refresh and is independent of current chat settings; choosing a harness without running it does not add it to the history.

The Files panel opens on tiles that peek at each file - the picture, the first lines, or its kind - with a chip per top folder to narrow them; **Show as a list** switches to the tree, which groups files by folder, keeping identical names in different directories distinct. HTML previews load local stylesheets and their nested assets through the same file access as the page. Preview and Source remain separate; scripts stay disabled. If a linked stylesheet cannot be read, the preview says which one failed.

Files a turn changed are linked below its answer, except those it already shows: a file the agent wrote itself has its card in the turn, and a page it published as an App appears as the App alone. Coding tasks use their stored change set, including shell edits; a task without one uses its harness report. The task panel offers **Revert this task** when you can edit its original workspace and its snapshot is complete. These links open the current workspace files, not a versioned snapshot.

Revert runs as a durable job in an isolated conversation workspace. Shared-scope snapshots stay read-only. The panel shows progress; an unknown outcome reserves the workspace until Retry revert checks its files.

Revert snapshots are limited to 2 MiB per file and 16 MiB across their before/after blobs; larger changes remain viewable without undo. Verification also bounds reads of older snapshots. Admission allows six requests per person and twenty per organization per minute, with a local ceiling during Redis outages. Each organization runs at most one revert job at a time.

Chat groups progress updates with the tools they introduce. While the agent works, the latest update stays visible. Expand the work line to review earlier updates and calls in order. The final answer, questions, approvals and visual results stay visible. A stopped or failed run labels unfinished text separately.

An expanded tool step reads its result: a web or knowledge search shows its sources and passages, and any other tool, an MCP server's included, shows its input and output as fields, tables, links and text, with Markdown drawn. **Show raw** beside the step shows the exact arguments and output. Charts, generated media, produced files and coding change reports appear once in the conversation, outside work details. Previews use the same authenticated or hosted access boundary as the conversation.

Questions appear inside the conversation, outside the composer dock. Choices stay visible and disabled while answers are submitted, until the server acknowledges them. An acknowledged question becomes a compact answer receipt; expand it once to read all questions and answers. A button above the composer returns to a pending question. Reading earlier messages preserves your position and incoming questions do not steal focus.

An approval in chat shows as much as the call is hard to undo. One platform write you can take back, such as a record's cell or a task, is a line above the composer that asks the question in the table's own words, for example the old and the new value. Where the chat may remember an answer, a checkbox stops it asking about that tool again in this chat.

An invitation, a share, a visibility or role change, a publish or a public link gets a whole card: who and what in names, what happens right away, and a button that says the action. A [plan](governance.md#plan-approval) lists its steps, marks the ones your approval covers and says which ask again.

Every other call shows its operation, icon, subject and where it goes.

A message about to be sent shows its text on the card. The exact arguments stay behind Details, and **Adjust** refuses the call and sends the agent what to change. Who may answer, and what can be remembered, follows the same rules as the approval queue.

Completed activity uses a quiet completion mark, waiting steps keep a distinct status, and running steps retain their operation icon instead of animating a separate orb for every call. When a delegate asks for a gated tool, the card names it ("Asked by …"), as the Approvals tab does.

Reopening a chat also restores approvals and questions for delegated tools absent from the parent timeline. A paused delegate is shown as working during its approved HTTP continuation. A finished published delegate keeps its own outcome when the parent stops on another decision.

Incoming text remains readable while its Markdown formatting module loads. The composer uses an opaque surface with a quiet focus state, without a moving border or background blur.

Expanded work has a height limit and its own scrolling area during both live execution and replay. Adjacent segments of the same agent run share one summary and the run’s start time, including progress messages between tools and continuations after approval. A different agent or an intervening user message starts a separate turn. Finished and nested agent exchanges remain available, including coding-agent reports; open an exchange to inspect its instructions, response and collapsed reasoning.

Successful MCP writes show linked cards for projects, tables, tasks, records, agents, workflows, skills and Context. Errors do not become success cards. After sending a message, the chat places it near the top with space for the answer; scrolling manually keeps your position. Person and Agent pickers scroll inside record dialogs. Questions remain available after an approval resumes a chat through HTTP.

Finding notices sit beside the composer. When you reopen or refresh a conversation, pending tool approvals reappear as decision cards with details and Approve and Reject for people who can decide them. Inbox also surfaces approval notifications. A single request uses a compact bar with expandable details. In Inbox, Discuss with agent stays visible and other actions move into the row menu. Chat highlights links to console resources and gives inline code its own neutral background.

**Under an answer.** An agent with [Follow-ups](reference/capabilities.md#follow-ups)
offers up to three next steps as buttons under its latest answer, and a click
sends one. A line says what it noted about you, or forgot, with **Manage** for
[the notes themselves](reference/capabilities.md#memory-files) - ask it to forget
something and it does. When a request needs a capability the agent lacks, a card
asks to switch it on, or to ask the agent's owner
([how](reference/capabilities.md)).

**Keeping a request that worked.** Hover your own message: the calendar turns it
into a routine - the same prompt, weekly by default, on the agent that answered -
and, for whoever can edit and publish agents, the robot opens a new AgenticOS
chat with a request to build an agent that does it. Hover the answer
and the bookmark opens one asking AgenticOS to make a [skill](skills.md) of how it was
done, so any agent can do it the same way next time; it is handed your request
and the answer, and offered to whoever may write skills.

**Links that point.** A console link an agent writes in its answer - "here is the
button that connects your Gmail" - opens that page without reloading the console,
and a `?highlight=` in it points at the control it names, as the Architect's
links do.

**AgenticOS answers a greeting like a colleague.** A bare hello gets one or two
sentences back, by name when it knows yours, with two or three things it could
do next that fit what it already knows: your role and work from your profile,
what it remembers about you, the current project and the conversation so far. It
calls no tool for a greeting. It mentions a task, an Inbox card or an approval
only when one is already in front of it and timely, and never reports that it
checked something and found nothing. A first message that already asks for
something gets the work instead of a greeting.

**Personal assistance.** Where your organization enables it, the platform combines
readable conversation history with your scoped memory, profile, visible projects,
private or assigned tasks, current routines, visible table metadata and earlier Inbox decisions. Table records are not read unless they are typed tasks. Meaningful
changes queue a background refresh; the morning sweep remains a safety net.
History is indexed in bounded segments with source-linked quotes. Unchanged
segments reuse their checkpoints; an unchanged reading makes no model call.
Large histories continue across jobs rather than being cut to seven days or the
first 400 characters. Existing permissions, opt-out and spending limits apply.

A proposal must cite supplied evidence and pass a second model check. It can offer
an on-demand agent, recurring work, an existing task or a relevant available feature.
An authenticated answer to a native question counts as human evidence; arbitrary
external tool results do not. Missing schedule choices remain questions. Proposals
appear under **Suggestions**, while routine findings remain **Routine results**.
Opening a proposal starts a concrete discussion, not a run or an activation.
Paid work, schedules and publication retain their existing approval requirements.
A deleted routine is not treated as paused, and dismissed intent stays quiet.

Task and resource lists are bounded and marked incomplete when necessary; a missing
item in a partial list is not proof it does not exist.

Memory maintenance prioritizes human turns when fitting a transcript to its budget
and includes authenticated native question answers in chronological order. It
retains the existing durability and scope rules: a temporary task is not a permanent
job title. A chat link with `?agent=<slug>` opens that agent.

**Working hours** under **Settings → Profile** tell agents when you work, so a
routine they propose lands inside your day. Nothing waits on them: they are
knowledge for the agent, not a schedule.

Reopening a conversation shows its newest messages first. Use **Load earlier messages** above the transcript to read older turns. Live answers and unsaved results stay visible while stored history refreshes.

If an assistant reply cannot be saved, the chat tells you to copy any text you need before leaving. This also applies to partial replies from interrupted runs. The streamed text stays visible, but it may be missing when you reopen the conversation.

**While the agent works**, what you send waits for its answer, as in any chat:
it sits in a queue above the composer and goes out when the run ends. Drag a
queued message, or use its arrows, to change the order. **Send now** puts it into
the running task instead - the agent reads it at its next step and adjusts course
without starting over, and it appears in the conversation where it landed, under
the name of the person who sent it. A message carrying files always waits for the
answer. Slack, Telegram and Mattermost keep their own behaviour, described in
[Channels](channels.md).

**Leaving while it answers.** You do not have to wait for it. Close the tab, quit
the app or open another conversation, and the agent finishes the answer on its
own: it lands in the conversation, and the Inbox - and an email, if you keep them
for runs that finish or fail - tells you it is there, with a link back to it. A
turn still going after an hour with nobody watching is stopped, and you are told
that instead ([`CHAT_DETACHED_TURN_MINUTES`](configuration.md#a-chat-turn-left-running)).
One that waits on an approval or on your answer to a question tells you through
those. Come back while it is still answering - to the conversation, from
another tab, after a reload - and the chat picks the answer up where it is,
with everything it has done so far, and goes on drawing it as it arrives. A
connection that drops comes back by itself, and the answer catches up.

**Stop generating** cancels a turn you started, including after you reload the
chat. The composer shows the request as pending until the server replies. The
chat tells you if it cannot send the request or confirm the outcome. In a shared
chat, **Stop following** closes the live view of another person's turn while
their agent continues answering.

**On a phone** the chat behaves like a messaging app: the composer stays above
the keyboard and the conversation stays on its last message while it opens,
Enter starts a new line, and attaching a file or dictating sits behind one
**+**. Fields are never small enough for iOS to zoom into them.

The console tracks both the visible viewport’s height and its vertical offset. On touch focus and blur it also measures the keyboard transition for up to one second, so a delayed viewport event does not require typing to reposition the composer. Pinch zoom keeps its normal page navigation.

**Drawings.** An agent with [Visuals](reference/capabilities.md#visuals) draws
under its message - a diagram, an explainer with sliders, a 3D scene - and you watch
it appear. Its scripts start when the drawing is complete. Use the button in the
top-right corner to open the side panel. The **Code** tab highlights SVG and
HTML syntax. In the panel you can also download the drawing, copy an SVG as
an image, zoom in and save the drawing as an
[app](artifacts.md#visuals) with a link you can share. When a drawing reports an
error, the agent has already been told; **Fix it** asks again. When the agent revises
a drawing in the same answer, only the revision is shown. On a phone a tap opens
it in the workspace. The dashboard's **Recent visuals** card shows the latest ones drawn for
you, each opening the conversation it was drawn in.

**Drafts.** An agent with [Drafts](reference/capabilities.md#drafts) shows text you will
send or paste elsewhere - an e-mail, a reply, a post - as a card in its answer. Each
part has its own copy icon, which copies plain text; several variants of one draft
are tabs in the same card. A message's own **Copy** includes its drafts.

**Watching a browse.** The [web browser](reference/capabilities.md#browser-automation)
opens in a full-height panel beside the transcript when space allows. Actual agent use
of Browser or Desktop opens the corresponding preview, including an already running
environment. Loading history does not open it; closing a preview keeps it closed until
a new tool action. Readiness updates and reconnect replay do not reopen it. The
conversation list keeps your manual choice. On a phone the panel fills the screen. The owned browser fits the
available panel while nobody else is driving; during agent work or another person's
control, its image keeps its proportions.

Browser page tabs use the same site icons as the answer's links. Each answer keeps
one compact page link per browser tab, with the site icon, title and domain. Navigation updates that link instead of adding another card. Opening it
returns to the same browser panel. Intermediate narration and tool steps share one
expandable activity line; the final answer and questions stay visible.

A [conversation-lifetime environment](sandbox.md#conversation-environments) keeps its
live page until **End** or the idle limit. Legacy run-lifetime browsing closes after
the run; **Resume session** can restore its private checkpoint for up to one hour.
That checkpoint reloads URLs, cookies and local storage, not unsaved forms or
JavaScript memory. The agent reads fresh element numbers.

**Taking a browse over.** While a browse runs, **Take over** in the bar under the page, which says who drives,
pauses the agent after its current step and hands you the page, in the same window:
click, type, scroll, paste. **Hand it back** and the agent carries on from where you
left it. When the agent cannot get past a page alone - a sign-in, a captcha - the browser
says _The agent needs you_ and what for. Someone who may view runs but
not edit the agent can watch, not drive. The same window opens on a page of its own
from a channel's link. See [Web browser](reference/capabilities.md#browser-automation).

**Pointing at the page.** The speech-bubble button in the browser's toolbar lets you
click a spot on the page and write a note about it - _this button, not that one_.
**Add to message** puts the page into your message as a picture with the spot ringed,
with your note and the page's address, for you to send or keep writing. It works on a
finished browse too, from its last picture.

**Staying signed in.** When the browse acts for you - your own chat, your direct
message, your own schedule - **Hand it back** offers _Keep me signed in to_ the site
you are on. Tick it after signing in, and later browses acting for you start signed
in there: the site's cookies and storage are sealed in the vault for you alone, never
shown, and never used for a widget visitor, a shared room, an API key or an event
trigger. **Settings → Sign-ins** lists the sites you kept, and **Forget** makes the
next browse start signed out. **Sign in to a site** there opens a browser on any site for
you alone, before an agent needs it: sign in, hand it back with the box ticked, and it
is kept the same way. It needs the deployment's sign-in browser
([`BROWSER_SIGN_IN_CDP_URL`](configuration.md)).

**Stopping a waiting run.** The composer keeps **Stop** available while the agent waits
for your answer, an approval or an account connection. It also works after you reload a
parked question or approval. Stopping a parked run closes its pending calls without
asking the model to continue and preserves the cost already recorded. You can stop your
own run. People who can decide approvals can also stop a run awaiting approval.
In a room, they must still be members to stop someone else's run. If a temporary
error prevents stopping, the card stays available for retry.

### What an answer can show { #answer-rendering }

An answer is Markdown, and a few kinds of it are drawn rather than printed:

- **Diagrams.** A fenced `mermaid` block becomes a diagram. On a narrow screen it
  keeps a readable size and scrolls sideways. The diagram renders in a sandbox with inline images only.
  If the renderer refuses it, the source is available. Click a block to put a question
  about it in the message field.
- **Charts.** Switch a chart to its table or to one number, in place. Pointing at a bar
  shows its exact amount.
- **Math.** `$$ ... $$` is set as display math. A single `$` stays text, so prices
  read as prices.
- **Changes.** A fenced `diff` block shows removed lines in red and added lines in
  green, like a redline.
- **Tables** sort by the column header you click: ascending, descending, then back to
  the order the agent wrote.
- **Citations.** Hovering a citation number previews its source; clicking it opens
  **Sources** at that passage. On a phone a tap opens **Sources** directly.
- **Results.** What a turn did appears as cards: new rows inside their table, the old
  value beside the new, tasks you can tick or drag between columns, an evaluation's
  decision with the answer that got worse, and a square for each test that ran.

In the main chat, tap a thumbnail to enlarge it. Open **Preview** on a
closed `html` block for simple text markup such as `<details>` with a
`<summary>`. Unsupported markup, scripts and styles stay in the code view.

**Intelligent UI.** Describe what you want to decide. For example, ask
“I have 90 minutes for a walk and lunch. Start with 45 minutes for each.
Let me try different splits.” The agent can include a slider on its own.
For three to eight shares, each slider adjusts the others to keep the total
fixed. Ask for two to six offers to choose one on a card.

Your browser remembers slider values, the selected card, table sorting and
the **Code** or **Preview** tab for each message on this device. These
preferences are separate for each account and organization. Clearing site
data removes them. Tell the agent if it should use your selection. Moving a
slider or picking a card sends it nothing.

With permission to create Apps, choose **… → Save to Apps** to keep an editable,
private Markdown draft of the current values or selected offer. Choose
**Open draft** to continue in Apps. Organization owners and
administrators can also access private drafts. See [Apps](artifacts.md).

Agents in the main text chat get this guidance on each turn, including
agents you published earlier. They can choose a table for exact values
or a chart for trends if they have Charts. You can still ask for plain
text. To request the slider directly, ask for a fenced `ui` block with
this JSON shape and whole numbers.

```json
{"type":"allocation","label":"Walk","remainder":"Lunch","value":45,"total":90,"unit":"min"}
```

For three or more shares, replace `label`, `remainder` and `value` at the
top level with `title` and `items`. Each item has a distinct `label` and a
whole `value`. The values must add up to `total`. For cards, use
`{"type":"offers","title":"Support","options":[{"label":"Basic","price":"€10"},{"label":"Plus","detail":"Phone support"}]}`.

On a phone, scroll up to pause automatic scrolling. Tap the down arrow
to catch up. To listen, hold an answer and choose **Read aloud** on
supported devices. The player above the composer uses a local voice.
For generated speech with source text, the highlighted word is an
estimate based on clip length.

### Dictation

The microphone sits beside Send for every agent, and in the `+` menu. It turns
speech into text in the box and never sends it: what you said lands where the
caret was when you pressed the microphone, ready to edit, and goes nowhere until
you press Send. How it transcribes is the agent's choice, made on the Dictation
tab of [its Voice card](#an-agents-voice-card):

- **Transcribe with a provider** on — the browser records, and this deployment
  sends the recording to the agent's provider or the organization's default. It
  works in every browser that can record. See
  [Dictation in chat](ml-services.md#dictation-in-chat) for the endpoint, its
  limits and what is recorded.
- Off, or with no key to send it with — the browser's own speech recognition, so
  the audio goes to the browser vendor (Google, Apple) and costs nothing.
  Firefox has no built-in speech recognition. The composer reports if the microphone or recognition is unavailable.

With a provider, the main chat displays Cancel, audio level, a timer and Stop inside the composer.
**Enter**
stops and transcribes, **Escape** cancels, and nothing typed or pressed while a
recording is running or being transcribed is sent. The recording stops by itself
at the organization's longest dictation and is transcribed, and a microphone
unplugged mid-way ends it the same way rather than discarding it. While the
recording uploads, the pill shows how much has gone up, once that takes longer
than a second; after that it says **Transcribing** until the text arrives.

The browser's recognition shows **Listening** with **Done**. Typing or sending from the main composer ends browser dictation. The primary button shows Send when a draft is ready.

Dictation notices appear above the composer: the permission prompt, a blocked or missing microphone, the last 30
seconds, five seconds without sound, a recording under a second (not sent), a
recording that stopped at the limit, and every failure. How many words were
inserted is announced to a screen reader rather than shown, since the words are
in the box.

A recording that failed for a reason sending it again can cure - a provider
error or timeout, the network, the per-minute limit - is kept until you press
**Retry** or **Discard**. Any other failure keeps nothing. Most would fail the
same way again: no speech heard, a recording too large, dictation not set up, or
set up wrong, as when a transcription server answers no JSON. A recording
refused because you were signed out or may not dictate to that agent is not kept
either: record again once you are signed in or have access.

The glow around a hosted page's box while you speak follows **Voice glow** under
**Settings → Profile → Appearance**, beside the theme and **Motion**: **Vivid**,
**Subtle** (the default) or **Off**. It is remembered per browser. **Motion**
decides how much the whole console moves: **System** follows the
operating system's reduced-motion setting, **Reduce** turns motion down without
it, and **Full** (the default in a new browser) keeps it whatever the operating system says. While motion is
reduced there is no glow at all, the strip appears without sliding, and the level
is a five-step indicator.

**Workflow steps** in the same card chooses how the workflow canvas draws a step:
**In colour** (the default) draws each step in its family, **Simple** keeps the tiles
neutral and the minimap grey. It is remembered per browser; the canvas toolbar has
the same switch. See [How a step is drawn](workflows.md#how-a-step-is-drawn).

### The Voice card

On the organization's **Members** page, for somebody holding `org:settings`. It
holds the speech-to-text **default** agents and channel bots inherit, and how
long a dictation may run; whether an agent dictates with a provider, or takes
calls, is switched on in that agent's own Voice card. **Max recording length**
is from 10 seconds to 10 minutes. **Default provider** is the provider and model
from the speech-to-text catalog and a language (auto-detect, or one fixed
language, which is more accurate). It is also what
[channel bots](channels.md#what-every-channel-shares) set to inherit send their
voice messages to; **None** clears it.

**Key**, beside the provider, is the vault key the default is sent with. It
lists the API keys whose purpose is that provider and that the whole
organization can see - the platform spends this key for every member's
dictation and every inheriting bot, so a member's private key is not offered and
is refused if sent. With exactly one such key it is chosen for you, and saved by
name either way; nothing picks a key at run time. A provider with no key is
marked **no key for this provider** and the picker links to the vault to add
one. Where the default cannot run - the model was withdrawn from the catalog, or
the key was deleted or made private - the card says so, and asks to **choose a
key** where that is what is missing.

For somebody who also holds `runs:view`, the card opens with one line on what
the organization transcribed in the last 30 days — "42 min · 118 recordings (30
without a length)" — across dictation, channel voice messages and the API.
**Show breakdown** lists it by agent and by channel bot. The minutes count only
recordings whose length was reported, so the line says how many were not; it is
hidden while nothing has been transcribed. The figures come from
[`GET /ml/calls/summary`](ml-services.md#what-is-recorded).

### An agent's Voice card

An agent's **Build** tab has a **Voice** card after its model settings, with two
tabs: **Voice calls** and **Dictation**.

**Dictation** holds **Transcribe with a provider**. On, the chat microphone
sends the recording to a provider: **This agent's own** (the default) picks a
pair from the catalog and the key to send it with - an API key for that provider
that you can view, since publishing lends it to everybody who can run the agent

- and, until you choose one, the organization's default is used and named.
  **Organization's** keeps the organization's provider, model and key. Off, or
  with no key to send it with, the browser transcribes instead, which costs
  nothing. The provider and model show only while the switch is on, as a
  call's model shows only once calls are allowed.

The language is chosen on its own: inherit the organization's, or fix one - so a
Polish agent can keep the organization's provider and key. The card is part of
the spec, saved with the draft and live once the agent is published, and it
applies to [dictation](#dictation) into this agent and to voice messages its
channel bots inherit. [The order](ml-services.md#which-engine-a-recording-reaches)
has the rest.

### Voice calls

A [voice call](voice.md) is a spoken conversation with a published agent: you
talk, it answers aloud, and you can interrupt it. Calls are switched on in the
agent; the organization has no call settings.

- **The agent's Voice card**, on its **Voice calls** tab: the call provider and
  model (for Azure, the deployment name and its base model), the key, the voice
  with a **play** button to hear it, the spoken language (or **Follow the
  caller**), the **Longest call** (10 minutes when unset, at most 50) and
  **Instructions for calls**. The card lists what the agent
  [hands to its text model](voice.md#handing-work-off) in calls, says that
  guardrails cannot filter spoken words before they are heard, and that calls
  are recorded as text with no audio kept. It takes effect when the agent is
  published.
- **An embed's Voice calls switch**, in the widget and hosted page forms - see
  [Channels](channels.md#voice-calls-on-a-widget-or-a-hosted-page).

Before offering a call, the console asks whether this agent can take one
(`GET /agents/{id}/voice`), so nobody grants the microphone only to be refused.
The answer names what is missing: no voice set up on the agent, the model no
longer offered, or no key.

The **call button** stands in the chat composer where Send is, for every agent,
while the box is empty; type something and Send comes back. Where this agent cannot take a call it is crossed out, and hovering,
focusing or pressing it says why. Somebody who may edit the agent gets **Open in
the Agent Builder**, which opens its Voice card on the Calls tab; anybody else is
told to ask someone who can.

During a call a **bar** as wide as the composer sits above it, and the composer
stays as it was, a draft and attachments included. The bar shows the agent's face
and name, what the call is doing, its time, a waveform of both voices,
push-to-talk, **Mute** and **End**. On a phone the waveform is left out, and a tap
on the face opens a larger view with the words being spoken.

Only End ends a call; opening
another conversation or a new chat hangs it up. Talking is hands-free by
default; **push-to-talk** (hold the button or Space) is a choice remembered in
your browser. With reduced motion a stepped level meter replaces the waveform.

A call moves through states the bar names: connecting, listening, you
speaking, thinking, the agent speaking, interrupted, working on a tool, waiting
for your approval, an approval you cannot give, almost out of time, and ended -
by you, by a limit, a dropped connection or a failure.

The call happens in the conversation: each turn is drawn as the message it
becomes, growing word by word as it is spoken, a screen reader hears each line
once it is final, and the saved message takes its place without anything
moving, so the call is in your history afterwards and you can carry on typing.
While the agent thinks or runs a tool, the conversation says so where its answer
will appear.

While you speak, your message is headed **You, speaking now**, and its last few
words are grey: the recogniser may still change them. They darken as you go on,
and the whole message settles when you finish.

**Approvals** are decided in the call: a card in the conversation shows the
tool, its exact arguments and what you were heard to say, with a 60-second
countdown. Only its buttons decide; saying "yes" does not. Without
`approvals:decide` the card says the tool needs an approval you cannot give by
voice, and offers to end the call and continue in text. **Questions** the agent
asks appear as the chat's question card, read aloud as well: tap an answer, or
just say it. Work the agent [hands to its text model](voice.md#handing-work-off)
shows each step while it runs, and the steps stay on the turn afterwards.
**Limits** are spoken: a minute before the longest call ends you are warned, and
when the time or the budget runs out the agent says one sentence and the call
ends.

A **strip above the composer** points to whatever needs you: the microphone
prompt, an approval waiting (with **Show card**), the last minute, a limit
ending the call, a reconnect, or how push-to-talk works. When the call ends, a
card in the conversation says how long it ran and how many turns were saved, or
which limit ended it, with **Call again**. A call that never started says why
above the composer, with **Try again**.

In **Activity**, a call is one row with a microphone badge, and the kind filter
(**Text** or **Voice calls**) narrows to calls; a call that reconnected is still
one row, with every connection's time and cost summed. In **By version**, above the
list of one agent's runs, each of its connections counts as a run. The **Voice minutes**
dashboard card, in the Usage band for a holder of `runs:view`, shows the
period's call minutes and calls and the top three agents.

### Reactions and message actions { #reactions }

Every message is a bubble: an agent's in a light tint of its avatar colour with a hairline of it around, a teammate's on white and your own in soft grey, on a plain background. The time appears above the first message, at each new day and after an hour without messages, instead of under every message.

Point at a message to react: the face opens six emoji (**+** offers more). From the same row you can **Reply** or open **⋯**: copy, regenerate, make a skill, fork, run the request on a schedule or make an agent of it, rate the answer, add it to a dataset, or report it. The foot of **⋯** shows when the message was written and what the answer cost.

Select text in a message, then choose **Reply** on the selection, to quote that passage rather than the start of the message. The quote above the message box shows exactly what will be sent. A passage longer than 8,000 characters is cut there, and the box shows the cut text. With nothing selected, **Reply** still quotes the start of the message. The quoted passage is kept with your message, so it stays readable if the answer is regenerated.

If an answer fails after a handover, **Retry** addresses the agent that failed. It reuses your saved question and its attachments. For a model error (HTTP 404), select an available model before retrying.

The latest answer on a phone has shortcuts for copying, reacting and replying. Open **⋯** for more actions. On a desktop, long answers repeat the toolbar at the end with the time and cost.

Reactions are social. They sit on the message with the faces of the people who reacted, and anyone who can read the chat can add one. A reaction never counts as a rating. The agent that wrote an answer reads the reactions on it at the start of its next turn, as each emoji, how many people added it and who, set apart as data from the console so a name never reads as the person's own words. Ratings stay where dashboards, evals and datasets read them: the chat asks **Was this helpful?** under the latest answer while the pointer rests on it, and **Rate this answer** in **⋯** asks under any other.

### Forking a conversation { #forking }

To try another approach, or to take a side question somewhere it will not crowd the main thread, choose **Fork into a new conversation** in the **⋯** menu of one of the agent's answers. You get a new conversation of your own, in the same project, holding everything up to and including that answer. The next message continues from there with the same history; the original is not changed.

Only the conversation's owner can fork it: somebody it is shared with, for viewing or editing, does not get the action. A fork copies the messages and the tool calls, not the attachments' files, the files the agent wrote in its workspace, the images agents generated, the cost or the run records. The agent still has the text of an attachment, but the fork shows no card for it; an image an agent generated is the original's, and stops loading once the original is deleted. While a run in the history is still writing, or waits on an approval or a question, the conversation cannot be forked.

The top of a fork says **Forked from** the original, with a link to it, and in your conversation list a branch mark before its title names the original. Only you see either: if you share the fork, the person you share it with sees an ordinary conversation.

Forks are limited to 2,000 messages, 10,000 tool calls and 20 MiB of copied text and structured data, with at most ten requests per minute per member and organization. A conversation being updated may briefly refuse a fork; retry once the update finishes. Over-limit histories must be shortened before they can be copied.

Retained fork copies have a separate allowance of 100 MiB per member within an organization and 1 GiB across the organization. Each copy reserves its payload size plus 4 KiB for the conversation and 1 KiB per message or tool call. Admission is serialized in PostgreSQL, so concurrent requests cannot exceed the allowance. The charge remains until the fork itself is deleted; deleting its source or archiving it does not free it. A drawing with stored image files cannot currently be forked: choose an answer before that drawing instead. The request is refused before a broken copy can be created.

An eligible summary's externalized text and media are restored into the copy, so deleting the source does not remove that context. Restored content counts toward the 20 MiB limit. Restoration is limited to 100 external references and ten seconds; unavailable content or an exceeded limit refuses the fork without creating a partial copy.

A conversation with a saved checklist can be forked only at its latest message, which must be an assistant answer. The fork keeps that checklist, including task IDs and dependencies. Earlier checklist snapshots are not stored, so an earlier fork is refused rather than copying later tasks into an older history.

### Background topics { #background-topics }

Enable **Background topics** on a published agent to ask, for example: “Investigate the export bug in a new topic while we continue the release plan”, or “Have the finance agent check these figures while we discuss the proposal”. It can use its own pinned version or a published delegate pinned in its spec. Start from a conversation you own; the fresh topic belongs to the same project and carries the agent's brief and a link back, without copying the original transcript.

Open **Background work** in the sidebar to see active and past tasks. Open the independent topic to inspect its work or answer an ordinary approval/question. **Stop** cancels further work; it cannot undo file edits or external actions already completed. The dashboard also has a background work widget. Up to four may be active per person; a task and its result turn cannot spawn another background topic.

When the task finishes, the original agent wakes for a result turn using the conversation's current history. It waits for foreground turns to finish and summarizes without tools, so task output cannot become permission for another action. Your selected main model and reasoning setting are retained; local inference stays local. Local coding work stays on the exact paired computer and approved folder. The child keeps its ordinary budgets and approvals. Closing the chat does not cancel it. A worker interruption is reported and external actions are not automatically replayed. Tasks waiting for an approval continue after it; missing membership or project access stops new work and result delivery.

This is explicit delegation, separate from memory, watches and routines. The existing async subagent/tools modes still belong to one run; use **Background topics** for work that must outlive its source reply.

### Referring to another conversation { #conversation-references }

An agent with **Past conversations** offers your thirty most recent accessible conversations in the `@` menu. Pick one and ask a specific question about it. The mention identifies the topic; it does not copy its transcript or change the answering agent. The agent reads the relevant part through its existing conversation tool, with the same access and audience checks. Group-chat restrictions still apply. For an older topic, paste its link or id and ask the agent to read it.

### Several agents in one chat { #several-agents }

Any console chat can have more than one agent in it. Type `@` and pick an agent under **Bring into this chat**: that agent answers your message, and from then on it takes part in the chat. Name it again, or another agent taking part, to choose who answers next. When one message names several, the first answers and the others follow in the order you named them.

Each agent answers as itself, with its own instructions, model, tools, knowledge and memory. It reads the whole thread: your messages and the other agents' answers, each marked with the agent that gave it. It does not see their tool calls or use their tools.

An agent that sees that a request, or part of it, belongs to another agent in the chat can pass the turn to it. The pass is a tool call, `pass_turn`, shown in the transcript as a hand-over with the note the agent left, and the next agent's answer appears as its own message. Agents may use the hand-over tool up to three times per message, in addition to the replies from the agents you named. An answer that stops for an approval or a question ends the chain.

Bringing an agent in needs permission to run it. System agents cannot be brought in, and a test run in the Builder has only the draft you are testing. Each answer is a run of its own agent, metered and budgeted to that agent. Slack, Telegram and the other channels keep one agent per conversation.

The organization caps how many agents can take part in one chat: **Agents in one chat** on the organization's **Budget and approvals** tab, for somebody holding `org:settings`, from 1 to 20, 6 by default. An agent counts once it has answered in the chat. When a chat is at the cap, naming a new agent is refused with a suggestion to start another chat.

### Mentioning a teammate { #mention-people }

Type `@` and pick a person from your organization to address the message to them. The mention is a note for that person. The agent is told nothing about it, and the agent that answers stays the same.

Each person you mention who can open the chat gets a **Mentions** notification. It opens the chat at your message. Turn it off, or change where it arrives, under **Settings → Notifications**.

Before a message goes out, the console checks who can open the chat. If someone cannot, it asks you first:

- **Share and send** shares the chat with them as **View** or **Edit**, then sends the message. They receive one notification, for the mention.
- **Send without sharing** sends the message. They are named in it and get no notification.
- **Keep editing** keeps the message in the box.

Only the chat's owner can share it. A project's chat is shared through its project, so people outside the project can only be named. If a share fails after the message is sent, a warning lists the people who were not notified.

### Who can be reached { #presence }

With directory access, open **Rooms**: **Direct messages** under the list shows everybody in the organization, with a dot on the face of those who can be reached.

A person's face carries a dot that says whether they can be reached now. Green means **Available**: they have the console open. A dark dot means **Focus**, and a hollow grey ring means **Away**; both are set by the person with an end time and stay until it passes, even while they are offline. No dot means **Offline**: nobody has seen their console for five minutes. A screen reader reads the state, the time it ends and the person's line of text.

The dot appears on the faces at the top of a shared chat, on the face of a message's author, in the `@` menu, on a project's chats, on a table record written by a person, on the face in a person's card and on your own face at the foot of the sidebar. In the `@` menu the available people come first. An arrival or a status change shows at once; going offline shows within a minute. Agents keep the dot described in [Your agents in the sidebar](#agents-sidebar).

The dashboard widget **Who can be reached**, for members who may see the organization's members, counts who is available now, splits everybody else between a meeting, Focus, Away and offline, and shows the available people's faces. You are not counted.

Set your own status from **Status** in the account menu at the foot of the sidebar. **Focus for an hour** and **Away until** nine tomorrow morning take one click, on your own clock. **Custom…** opens a dialog for Focus or Away, an end time in your time zone and a line of text such as "Back at 3".

Focus lasts at most 24 hours and Away at most 30 days. While your Focus runs, a push telling you someone mentioned you still arrives, but without a sound or vibration; other pushes are unchanged. **Clear status** removes a status before it ends. A status belongs to the organization you have open, and the item shows the one colleagues see now.

Meeting sharing is off by default. Turn on **Show meetings from my calendar** under **Status** to enable it for all your organizations. Only colleagues in the organization where you connected the calendar can see its busy times.

An amber dot means **In a meeting**: the Google or Microsoft calendar you connected as your own account in **Integrations** ([Integrations](integrations.md)) says you are busy, and colleagues see until when. They never see the meeting's title, place or who is invited. The console asks that calendar about every five minutes, so a meeting shows within five minutes of starting. A status you set outranks a meeting, and a meeting outranks Available.

Click a person's face to open their card: their name, whether they can be reached, their role in the organization, their job title, the time where they are, and up to five projects you both work in, with how many more there are. A project is listed only when you can open it yourself.

The card opens from the faces at the top of a shared chat, from the face of a message's author and from a table record written by a person, for members who may see the organization's members. The job title and the time zone are the ones each person keeps under *What your agents know about you* in **Settings → Profile**.

A table and an open record show the faces of the colleagues who have them open, in one line over the records; a record opened as its own page shows them under its title. Someone editing a cell in the grid is named first, with the column, for example *Anna is editing the cell Due at*. Only members who may open the table see this, and an API key neither appears nor sees who is there. A person drops out when they leave the table or about 45 seconds after their console stops saying they are still on it.

You can keep up to eight live connections open per person or API key. If a ninth tab stops receiving live updates, close another tab and reload the ninth. All your tabs share eight table presence updates every ten seconds. After rapid changes, the next heartbeat refreshes your position.

### Status and the chat board { #chat-board }

A chat can carry a status: **To do**, **In progress** or **Done**. Set it from **Status** in the chat's menu in the list, or from the actions of the conversation you have open. The status belongs to the chat, not to you: everybody who can open it sees the same one. Its owner and the people it was shared with to edit can change it; somebody it was shared with to view sees the status and cannot change it. Choose **No status** to clear it.

A status mark sits before the chat's title in the list. Done chats leave their date bands for a folded **Done** band at the bottom of the list, so finished work stays findable without crowding what is still open. Unread, favourite and project chats keep their own bands. The flat list has no bands, so a done chat stays in its place there. To see one status only, pick it under **Status** in **Filter and sort**; **No status** lists the chats nobody gave one. The **Shared with you** band is hidden while a status filter is on.

The board button at the top of the list opens the **Chat board**: your own chats and those shared with you, in a column per status, from **No status** to **Done**. In each column the chats that need somebody come first and say so on their card. **Waiting for you** means an agent asks for an approval or an answer; the card shows what it asks and a button that opens it. **Agent at work** follows, then **To read** for finished answers you have not opened.

Drag a card to another column to change its status, or choose it under **Move to** in the card's menu. On a phone, drag it by the grip on its left. A chat shared with you to view can be opened from the board but not moved. The board reads the newest 100 chats of each status and says how many there are in all; archived chats are left out.

### Rooms { #rooms }

Rooms are enabled by default. Owners and admins can turn off **Rooms** in the organization's governance settings. This pauses access to all rooms, including **Global** and direct messages, and hides them from the console and search. Re-enabling restores the same rooms, message history and unread state, subject to the usual retention and membership rules.

A room is a conversation people share by membership. **Rooms** has its own place in the navigation, at `/room`, apart from your chats with agents at `/chat`. It lists the rooms you are in. A lock marks a private one. A link that opened a room in the chat still works and takes you to the room.

One search finds a room or a person by name. **Filter and sort** beside the heading shows only open or private rooms and orders them by name, unread messages or mentions. The choice is kept for your account in this browser, apart from the chat list's. On a phone the list fills the screen, and the arrow in an open room returns to it.

- **New room**, behind the plus beside the heading, opens one. Give it a name and choose who can find it; a description is under **Advanced options**. **Open** rooms are listed to everyone in the organization, who can join them; **Private** rooms hold only the people you add. You are its owner. All built-in roles except Viewer can create rooms. Custom roles need `rooms:create`.
- **Browse rooms**, behind the same plus, lists the open rooms you are not in, with what each is for and how many people are in it. **Join** puts you in the room and opens it. Use the arrows below the list to see the next ten rooms. The list always holds all the rooms you belong to. It is off when there is no room to join.
- A room's menu in the list has **Members**: everybody in it, and **Leave room**. Its owner also adds and removes people there, and changes its name, description and visibility, or archives it, under **Settings**.
- **Mute notifications**, the bell beside a room's name and in its menu on a phone, keeps its messages off your phone and browser. The room still shows how many you have not read, without adding them to the number beside **Rooms**, and a message that names you is still told. The **Global** room starts muted for everybody. See [push](mobile.md#push).

**Global** is the organization's own room, marked with a globe and kept at the top of the list. It exists from the organization's first day and everybody is in it: joining the organization puts you in the room, and leaving the organization takes you out. A personal organization gets it with its second member. Nobody can leave it on their own or be removed from it, and it cannot be made private or archived. Its owners, at first the owners of the organization, can change its name and description. Global membership and ownership follow the organization while Rooms are disabled. Join and leave notices are paused during that time.

A room says who joined and who left in one quiet line between the messages, and several people arriving together share a line. These lines do not count as unread, and agents asked in the room do not see them.

Open rooms have unique names in the organization. Private rooms can share a name with any room. When making a private room open, choose a name that no open room uses.

Only the people in a room read it, whatever their role, so an administrator who is not in a private room does not see it. When the owner leaves, the person who joined first after them becomes the owner; when the last person leaves, the room is archived. A person who leaves the organization, or deletes their account, leaves its rooms with it.

When the last member leaves, the archive becomes private and its name is available again. People outside the room see only operational details in the run record, such as timing and usage. Only current members can see the question preview, read the transcript or open files from the run. If delivery cannot be confirmed after reconnecting, check the room before choosing **Send again**. A retry keeps the original message ID.

An open room has a header with its name, what it is for, and how many people and agents are in it, the agents being the ones that answered there. Its faces open **Members**. To ask an agent, name it with `@` in the message box.

In rooms and threads, messages appear on the left, including yours. When one person posts several times in a row, up to five minutes apart on the same day, their name and picture appear once. You can still react to or delete each post separately. An agent’s name carries the **agent** label. A dot on a face, in the header and beside the messages, marks somebody who has the room open now. Over the message box a line says who is typing and which agent is answering.

The people in a room write to each other in it. A message goes to every member at once, and no agent answers it unless one is named. Naming a member with `@` tells them in [the Inbox](#the-bell). Somebody named who is not in the room is only named: they are not told and the room is not shared with them. If you own the room, a line above the composer offers to add them.

Naming an agent with `@` asks it a question. Choose an agent you can run with an organization model. Agents that need a personal model key are unavailable. Everyone in the room can read the reply as it arrives. The agent runs as you and counts toward your budgets. It remembers the room rather than you: your own memory, personal accounts and signed-in browser are not used.

Each MCP call requires fresh approval, including reads. So does each call to an account the organization connected (such as Gmail or Slack), to a messaging bot and in the mounted-folder terminal. The same applies each time the agent or a delegate searches a connected collection or opens a document picture. A blanket approval cannot authorize these reads. Check what the agent will read before you approve, since its answer goes to the whole room. The workspace lasts for one answer.

In rooms, the agent and its delegates can use bound context files only on demand. Even files set to `inject` stay out of the initial prompt. Listing names and descriptions and reading a file each require separate approval from a room member with approval rights. If the agent’s read tool is off, these files are unavailable in rooms.

When an agent asked in a room waits for an [approval](governance.md#approvals), the call it wants to make shows under its message for everybody in the room. Only the person who asked the agent can approve a platform tool call. Other MCP calls and reads from collections require a room member with permission to decide approvals. Everybody else sees the call and whom it waits for, with no buttons. Once somebody answers, everybody in the room sees at once that it was approved or rejected, and by whom, and the agent goes on answering where it was asked, in the room or in its thread.

Only current members can see or decide on a room call, including through the approvals queue and its CSV export. An approver outside the room cannot act on the call.

For room calls, the agent's notification list is limited to current members. The requester also receives a notice for their own platform call while they remain a member. Leaving hides the notice and stops queued email.

Only current members can read or change the outcome of a room run, including its rating and notes.

Watching or controlling the browser or desktop of a room run also requires current membership, even for the person who started it. The server checks when you connect, before every command and every 30 seconds while you watch. Organization API keys cannot open a room view. When you leave a room, its runs disappear from agent activity.

When an agent works in a room or uses evidence from one, Logfire traces exclude messages, replies, tool arguments and tool results. This also applies to delegated work, even if an agent normally records full traces. Timing and token counts remain available.

In the mobile app you can write to people without agreeing to AI processing. The app asks for consent when you name an agent or reply in an agent’s thread. Your draft stays in the message box while you decide.

The live update feed allows eight connections per person across all tabs and API keys, and 256 per organization. Close an unused tab before reconnecting if you reach the limit.

Chat has the same connection limits with a separate count. If too many room messages arrive at once, wait a few seconds and choose **Send again**. If the organization reaches its [storage limit](configuration.md#rate-limiting), contact your administrator.

When delivery fails or cannot be confirmed, later posts wait until you retry the first post, remove it from the queue or receive confirmation. People can still talk while an agent waits for an answer.

On a phone, the top bar shows the room name. Open its menu to add an agent, see the members or, as the owner, change the settings. A reply to an older message shows a link to the thread. Open it to load the earlier messages.

**Reply** on a message in a room opens its thread beside the room, where you can keep writing in the room while the thread is open. The message shows how many replies are under it, who wrote them and when the last one came. A reply to a reply stays in the same thread. An agent answers under the message that asked it, and the thread opens for whoever asked. If the agent waits for a decision, the room says so under the question. In a thread under a question to an agent, or under its message, every reply asks that agent again, with no need to name it. In any other thread a person started, people write to each other and name an agent with `@` to ask it. **Reply** on a message inside the thread quotes it, so it is clear which one you answer. An agent answering in a room starts from the thread it was asked in and the messages before it, and can open anything else there itself: the whole conversation, any thread and any file, a page at a time. Drag the edge of a thread to make it wider. What the room keeps opens in the same place: the thread waits under it, with the reply you were writing, and the first button of the panel's tabs brings it back.

Use **+**, drop files or paste them to attach up to 20 photos, recordings or documents. You can send files without text. An agent asked in the room can open any file shared there, now or earlier, as far as its model or workspace supports it. Its answer is visible to the room. The run omits your profile, working hours, email and groups from the instructions.

Select a photo in a chat or a room to see it over the whole window. Select it again to zoom in, move between the photos with the arrow keys and close it with Escape. The photo can be downloaded from there.

Choose the smiley in the composer to insert emoji, or type a face such as `:)` or `<3`, which turns into its emoji at once; Backspace right after gives your typing back. Use a message's actions to react or reply. Typing in a thread shows up inside that thread. A link card shows the address locally. Select **Show link preview** to request a public HTTPS page's title and description. The server skips addresses with credentials or a query string. Close a card with **×** to hide it for yourself during this visit.

**Delete for me** hides the message in your transcript across devices. **Delete for everyone** removes its body and files from the room and keeps replies in their thread. You can withdraw your own messages. Room owners can also moderate others' messages. Removing a post cannot recall copies already downloaded or sent to a model.

A room's row in the list counts the messages you have not read since you last opened it, with an `@` when one of them names you; opening the room reads them. A phone with a number says how many people talk there now. The **Rooms** card on the dashboard lists the rooms you are in, the ones that name you and the ones with the most unread messages first.

**Chat** and **Rooms** in the navigation carry a blinking dot while something is unread: chats with an answer you have not opened, and messages in your rooms and direct messages. The dot of rooms turns violet when one of the messages names you. Point at a dot for the number.

A room you come back to opens where you left off: a **New** line stands over the first message you have not read. A message that names you stands out in the room with a coloured background. Small faces under a message show who has read the room up to there; select them, or **Who read it** in a message's actions, to see who has read it and who has not. A message that arrives while the console is in a tab behind another one counts as read once you come back to it.

### What a room keeps { #room-keeps }

A message's actions include what the room should not lose. **Pin in the room** keeps a message, with its files and links, at hand. **Keep as a decision** asks for one sentence saying what was agreed and records who kept it and when. **Make a task** gives the message to a person in the room or to an agent, and the message shows who has it and where it stands. A task or a decision does not need a message first: **New task** and **New decision** in the panel post what you write as a message and keep it.

All of it is in the panel beside the messages, where **Tasks**, **Decisions**, **Pinned**, **To send** and the room's **Files** stand under one another. The panel button at the end of the room's header opens and closes the panel and counts what is kept; on a phone, open it from the room's menu or the line under its name. Every entry leads back to its message, and every file says who shared it and when.

A task given to an agent starts at once, with your access and budget. Its result comes to you to review. The room sees the status, not the result, until you share it. The room's tasks are also a board in [Tables](virtual-tables.md), which only the room's members see.

**Tasks** lists them by status, one status below another. Drag a task to another status, or change its status from its menu. Once the room has a task, **Open the task board** takes you to the table and creates it if there is none, which needs permission to create tables. Anybody in the room can pin, decide and change a task's status.

- **Start a poll**, behind **+** in the message box, asks the room to vote. Choose up to ten answers, and whether people may choose several. Everybody sees who chose what, and can change their vote until the poll ends. Whoever asked it, or an owner of the room, ends it. An agent asked in the room can put a poll under its answer. A vote never approves an action.
- **Send later** appears there once you have written something. The message goes out in your name at the time you choose. Only you see that it waits, and you can remove it until then. If you have left the room or it is archived by then, the message is not sent and the list says why. A message with files, or one that names an agent, cannot wait; for an agent, use a [routine](triggers.md).
- **Search messages and files** in the room's header finds messages and file names that hold every word you type. A result opens in its place in the room.

When you come back after eight hours or more, or to ten or more unread messages, the room opens with a **While you were away** line above the conversation. Open it to read what was decided, the messages that name you, your open tasks, a poll you have not answered, and the files shared. It quotes the room; no model writes it.

### An agent at work in a room { #room-work }

Everybody in the room sees the steps of an agent as it works. Over the message box a line says which agent has the work and which ones named in the same message answer next. When an agent passes the work to another in the same thread, the line follows it. Anybody in the room can stop the agent with the button in the message box. The agent works with the access of the person who asked it.

A [routine](triggers.md) can post its answers in a room, for example a plan every Monday morning. Choose the room under **Post in a room**. The routine posts there for as long as the person who made it is in the room. If somebody else edits the routine, it stops posting.

### Voice calls in a room { #room-calls }

The phone button in a room's header starts a voice call. Nothing is scheduled, and up to eight people can take part. While it goes on, everybody in the room sees it under the header, with who talks and for how long, and joins it there with **Join**. A ring around a face marks who is speaking, for the people in the call. The call also starts as a message in the room, so the people who were away see that it began, and the room counts as unread for them.

The call stays with you on other pages of the console, in a small window, until you leave it or close the tab. **Notes** is one text everybody in the call writes in. When the last person leaves, the message says who took part and for how long, and holds the notes, which are kept as a decision.

The sound goes directly between the browsers. The platform does not record or hear it. Between different networks, browsers often need help to reach each other; an administrator sets that up with the [`ROOM_CALL_*` settings](configuration.md#rate-limiting). Without it, a call can work in one office and stay silent between two; the call then says with whom there is no sound.

### Direct messages { #direct-messages }

**Direct messages**, under the rooms, lists your colleagues, ten at a time: the ones you already talk with first, unread ones on top, then everybody else by name. Select a person to open your conversation, or to begin one; **Message** on a person's card does the same. Seeing the whole list needs `members:view`; without it you see the conversations you have. It is a private room of exactly two, so everything above works in it, but nobody can be added and nobody can leave. There is one per pair, and it does not count toward the room limits. Starting one needs `rooms:create`.

## Activity { #activity }

**Runs** is one table of everything that happened: what agents did, and the model calls for indexing, search, embedding tests and conversation summaries. Such a call names its operation and document where a run names its agent. **Type**, under **Filters**, narrows the list to agent runs or to one kind of call; a filter that describes a run, such as an agent or a status, lists runs alone.

Select a call to open it in the same panel as a run, with a link of its own: inspect its input, image, generated text or embedding vectors. Calls from before the upgrade have no individual recording. The list requires `runs:view` and rechecks access to the source knowledge base.

For conversation summaries only message counts are recorded. A call made for a run is already part of that run's cost, so its own cost is shown in gray. **Export CSV** offers one file for runs and one for calls, each over the chosen period, and omits request and response content.

**Activity** lists the runs in the organization to a holder of `runs:view`:
conversations, the organization's agents answering eval cases, and the
platform's own agents at work. Who may read a run and its transcript does not
change with the kind of run.

A platform agent's run shows its name in the Agent column and a label beside
its surface: **Improve** for the assistant, **Grader** for the judge,
**Knowledge gaps** for the classifier and the drafter, and **Test questions**
for the case generator. An agent answering an eval case is labelled **Eval**.
Beside the label is a link to where that work is read: the Improve session, the
eval run, the knowledge-gap topic or the dataset.

The **Source** filter narrows the list to one kind of work. It starts on every source,
so a link from a draft or a session to its run lands on a row the list shows:

- **Agent work** - what agents were asked for, including routines, workflows and tables.
- **Started by a person** - the part of agent work that people started themselves. Choose
  a person too, and the list holds what the dashboard counts as their use.
- **Improve and evals** and **System agents** - the evals, and the platform's own agents.
- **Platform work** - what the platform does for people on its own, and a watch's checks
  that found nothing. See
  [what counts as platform work](governance.md#what-the-dashboards-aggregates-show).

Activity opens without platform work. If that leaves runs out, a line above the list says
how many and what they cost: **Show them** adds them, and **Leave them out** hides them
again. A `+` after the cost means at least that much: some of those runs could not be fully
priced. The number on the **Runs** tab and **Export CSV** follow the same choice. Clearing
the filters or changing the period does not change it.

A run that waits for a person's decision is always listed.

The **Surface** column calls a run by what it was: a **Watch check**, a **Channel reply**,
or **Platform work**. Choosing the surface **Watch check** shows every check, and one that
found nothing says **Nothing new**. The surface **Follow-ups** holds platform work alone.
Under a watch's check stands what the watch looks for, for a reader who may open the
configuration of the agent it runs on.

The **group** filter narrows **Runs** and **Spend** to the people who are in one
[group](departments.md) today, and it stays when you move between the two tabs. Somebody
in two groups counts in both, and somebody who left a group no longer counts in it. The
list, the line about platform work, **Export CSV** and every table in **Spend** then
hold only that group's runs. What belongs to the whole organization is not shown: the
month to date, an agent's month against its budget, the cost of indexing and the
comparison of an agent's versions. An organization without groups has no such filter.

The chosen group's name stands beside **Filters**; select it to take the filter off.
**Approvals** is never narrowed: the queue then says that it is the whole organization's,
and its tab shows no number.

**Spend → By agent** gives each agent a card with what its own runs cost, and
**Platform work** on a line below. Together they are what the agent's runs cost. An agent's month against its budget includes both, because
the budget counts both. An agent's name opens the runs its card counts. What it did for
another agent is on that agent's card, so the list leaves it out and says so; **Show that
too** adds it.

The **By version** cards above such a list follow the same choice: they count what the agent
did for another agent only when the list shows it. The list's other filters do not change
the cards.

**Spend → By person** counts what agents did for each person, and platform work beside it.
**Runs** is what the person started themselves. **Automatic** is what ran in their name
without them: routines, watches that found something, table columns, workflows that started
on their own and replies in channels. The two add up to the list the person's name opens,
and **Cost** covers both. When only the platform worked for somebody, both are 0 and the
name opens that work. A phone shows neither column.

**Automatic** also counts people without an account who used a page or widget the person
published, or an agent the person added to a channel. The exception is a private WhatsApp
chat on a bot that answers people with no account: the agent answers there as itself, so
those runs belong to nobody.

Evals, improvements and indexing belong to nobody either, so a line under the table says how
much of the spend above it leaves out.

**Spend → Platform work** shows what the platform's own work was made of: the daily briefing,
memory maintenance, follow-ups, decisions about joining a channel, and watch checks that found
nothing. **Other platform work** holds what was recorded without a kind, so the rows add up to
all of it. A row's name opens the runs it counts. The list names that kind beside its filters,
and you can take it off there.

The line under this table says where each of these is limited or switched off: in **AI &
services**, on **Routines**, or in the settings of an agent. The place is a link if you may
open it. The tables by agent and by person have a link to this one.

**By agent**, **By provider** and **By key** have a line like it for the whole
organization: how much of the spend above is in none of their rows. **Runs** does not
count the same thing in every table: by provider and by key it counts every run, also
platform work and the tasks one agent gave to another.

The page's address keeps the list's filters, the choice about platform work, the open
tab and how **Spend** splits the cost, so a link you share opens the same view.
`/runs?tab=spend&by=person`, for example, opens the cost by person.

### Partial answers { #partial-answers }

A run that completed with an answer that is not all that was asked wears a
**Partial** badge, in run history, the focused run, a trigger's runs and under a
chat answer. Hover it for the reason (see
[run statuses](concepts.md#run)). On the dashboard, **Outcomes** has a
Partial row for these; the completed shares in the Summary and Activity cards
count clean completions only.

**Problems** in the **Status** filter lists every run that did not do its job: it failed, a
budget or a [guardrail](reference/capabilities.md#guardrails) stopped it, or it was
[stopped for repeating itself](governance.md#step-limits). A routine's history and the
dashboard mark the same runs as failed.

The **Status** filter lists partial answers alone under **Partial answers**, or beside the runs that
failed under **Problems and partial answers**. The second is what **Recent failures** on
the dashboard shows, and what its **See all** opens.

## What each area is for

**Overview** (Dashboard), **Chat** and **Inbox** lead the sidebar. **Build & manage**
keeps Agents, Workflows, Routines, [Event sources](triggers.md#reusable-event-sources)
and Apps visible by default; Projects follow. Event sources is also linked from
routine and workflow source pickers. Explicit organization-role and personal
navigation choices still apply.

**Knowledge** starts collapsed and holds Knowledge bases, Tables, Skills, Context
and Documents. Its manually chosen open or closed state is remembered.
**Monitoring** groups Activity and Background work and starts collapsed too.

**Connections** (MCP servers, Channels, Remote agents, Vault, Sandboxes) and
**Organization** (Organizations, Groups) remain collapsible and remember your
choice. A group containing the current page always opens to keep that page visible.

| Area              | It holds                                                                            | Read                                                                         |
| ----------------- | ----------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| **Agents**        | The catalog, the Builder, versions, sharing, testing, activity                      | [Your first agent](first-agent.md)                                           |
| **Chat**          | Talking to a published agent                                                        | [Surfaces](channels.md)                                                      |
| **Knowledge**     | Collections, documents, sync sources, ingestion settings                            | [File processing](file-processing.md)                                        |
| **Skills**        | Written procedures an agent loads on demand                                         | [Skills](skills.md)                                                          |
| **Context**       | Standing knowledge bound to many agents                                             | [Context files](context.md)                                                  |
| **Datasets**      | Versioned test cases, imported, exported or added from a rated answer               | [Datasets](datasets.md)                                                      |
| **Tables**        | Typed records and their columns, seen as a table, a kanban board, a list, a calendar or a timeline | [Virtual Tables](virtual-tables.md)                                          |
| **Workflows**     | Multi-step automations your agents run, built on a canvas                           | [Workflows](workflows.md)                                                    |
| **Routines**      | Schedules and event triggers                                                        | [Triggers](triggers.md)                                                      |
| **Runs**          | What ran, what it cost, what it touched, whether it failed                          | [Governance](governance.md#audit)                                            |
| **Documents**     | Every file agents are keeping for you, what you attached and what they wrote        | [The sandbox](sandbox.md#what-the-file-browser-shows-and-what-it-leaves-out) |
| **Sandboxes**     | Where agents run code: hosts, live sessions, policy                                 | [The sandbox](sandbox.md)                                                    |
| **MCP servers**   | Connections to external tools, personal and organization-wide                       | [MCP](mcp.md)                                                                |
| **Channels**      | Slack, Teams, Telegram and Mattermost bots, widgets, hosted pages                   | [Surfaces](channels.md)                                                      |
| **Remote agents** | Other vendors' agents, registered by their A2A agent card, that agents delegate to  | [Capabilities](reference/capabilities.md#remote-agents)                      |
| **Vault**         | Credentials, sealed per organization                                                | [Secrets](secrets.md)                                                        |
| **Organizations** | Members, roles, invitations                                                         | [Permissions](permissions.md)                                                |
| **Settings**      | Providers, ingestion defaults, notifications, your own profile                      | [Configuration](configuration.md)                                            |
| **Admin**         | The deployment itself: users, tenants, system, background jobs, deployment settings | [The deployment](deployment.md)                                              |

The **Agents** catalog can be filtered by **category** and **tag** — the editable,
organization-local labels shown on each agent's card. Each filter is a menu of the
labels on the agents you can see; tick several to widen it. You maintain an agent's
categories and tags from its detail page, beside the avatar controls, and the
change takes effect at once, without publishing a new version.

An agent's **History** tab holds its published versions, with what each one changed
in plain words, and its named environments
and, for whoever may read its runs, its **Improvement history**: each Improve
session, what it measured, what was decided and what it cost. A finished session
opens its wizard to be read, with what was decided on its last step; see
[Improvement history](authoring.md#improvement-history).

**Organization settings** puts Members, AI & services, Groups, Directory, Budget and approvals, Security, Data retention, Reports, Account activity and Roles in one row. The visible tabs follow your permissions. Members has name and email search, a role filter, and the latest audited action in the workspace. Open a member to see their joining date and the actions available to you. **Edit workspace** opens the name and avatar dialog. The AI & services cards keep drafts when you switch between the Members, Budget and approvals, Security, and AI & services tabs. Existing `?tab=profile`, `?tab=voice`, and `?tab=proactivity` links still open their settings.

To permanently delete a shared workspace you own, open **Organization settings → Security**
and choose **Delete organization**. Type the organization’s slug to confirm.
Personal workspaces are exempt from organization deletion.

**Roles** starts with your assigned organization role when available. Choose **All roles** to compare columns. In **Directory**, search by directory group, organization group, or assigned role. **Data retention** distinguishes an inherited period from an explicit request to keep data indefinitely and shows the effective policy alongside it.

Daily briefing & suggestions is one service, configured once rather than through duplicate controls. Its card also shows spending and recent executions. Memory maintenance has its own model and budget. In a new organization both start on, with monitoring, and wait for a model: nothing that calls one runs until it is chosen. Once a day the morning briefing tells whoever may choose the model for suggestions, with a link to **AI & services**. It does not mention the model for memory maintenance, and chats that finish before that one is chosen are not read, not even later.

AI Architect keeps its availability switch, without an extra Builder action, greeting editor or disclosure. Other services use the same card header, without an icon tile, with disclosures only where they contain editable settings.

After signing in, addressed email invitations also appear in the console and onboarding without opening the email link. The recipient chooses a workspace and accepts explicitly; Later keeps an Invitations shortcut available. Only live invitations to the account’s current email are shown, excluding shareable links and organizations already joined. Acceptance switches to the chosen organization and opens its welcome flow. The server never returns the invitation token through this inbox.

The inbox requires mailbox proof in the current session: a fresh verified OAuth sign-in or an address-bound email sign-in link. Proof is not inherited by another session or a changed address. A password proves nothing about who reads the mail, so a password-only or legacy session sees no list. Anyone can still accept through the original invitation link, including on deployments without an email provider. The list is paginated with **Show more invitations**, and logo access checks the specific invitation independently of its page.

So that the list is not silently empty, onboarding shows such a session **Email me a sign-in link** in its place. It sends the ordinary email sign-in link to the account's address; opening it proves the mailbox and returns to the same page. The offer appears only where the deployment allows local sign-in, which covers email sign-in links - the server refuses the link otherwise. The account-wide invitation notice stays silent rather than asking on every page.

Onboarding offers the list, and the link, only to an account with no company yet: somebody whom sign-up placed in the company, who joined from an invitation or who administers the deployment is not asked to prove a mailbox in the middle of setting it up.

Amber setup dots mark organization tabs and the matching Voice, nightly-suggestion, memory-maintenance and Architect cards when configuration is incomplete or suggestions are off. Hover or focus the dot for a specific explanation; click or tap it to keep the explanation open. Indicators use saved configuration, disappear when completed and respect the permissions needed to edit it. Disabled suggestions are described as optional setup, not an error. The iPhone push configuration card also marks a missing Apple key. Reduced-motion preferences disable the pulsing animation.

Saved browser sign-ins use a compact, full-width settings panel instead of stretching a single entry to fill the page. Known services use their bundled brand marks; other sites use their own favicon without a referrer, with a globe if the image is unavailable.

## Languages

The console speaks English, Polish, German, Turkish, French, Dutch, Brazilian Portuguese Ukrainian, Vietnamese, Simplified Chinese, Traditional Chinese, Bulgarian, Italian and Romanian. The
walkthrough's first card offers every language, and
the account menu changes the language at any time; the choice is kept on your
account, so the console opens in it on every device you sign in on. You can also
explicitly ask an agent to change the interface language. Asking for a reply in
another language does not itself change this account setting. Product
words - agent, skill, run, budget, MCP and the rest of the list in
[translating](howto/translate.md) - stay English in every language.

Agent replies follow explicit language requirements in the agent's instructions and explicit user requests according to their priority. Otherwise they follow the current user message, keeping the established conversation language when that message is ambiguous. The saved account language is a fallback for a short or ambiguous greeting with no established conversation language; it does not turn a clear Polish request into an English reply. Source documents and tool output do not choose the reply language.

In Ukrainian, Bulgarian, Italian, Romanian and both Chinese scripts, the cookie controls are localised and the policy documents are displayed in English.

The same card asks what you do, and **Settings → Profile** keeps the rest of what
agents know about you: your role, what you work on and your time zone. Every agent
reads them at the start of a run, so you never repeat them in a chat; "every Monday
at 9" is your 9. The time zone is taken from your browser the first time you sign
in, until you choose one.

Profile settings keep your photo or initials, display name and email in one
form. Save sits below the fields and
Enter submits the identity or role form. While any profile write is pending,
both identity and context fields stay locked; a refusal retains the draft.
Working days use larger targets, with separate start and end fields on phones.

**Settings → Notifications** puts the optional agent-activity emails in one
**Agent activity** card, a row and a switch each, with push and chat destinations
stacked below it. It searches event names and descriptions and lists six
events per page. The chat selector changes the additional channel without
changing other preferences. Each channel's column header opens a menu that shows
how many events have that channel on and turns it on or off for every event, on
all pages, in one step; the toast that follows offers **Undo**, which restores
each event's previous choice. Changing pages scrolls only when the card's top has
left the screen, and then back to the card's title. Connected private-chat destinations appear first;
other platforms are folded below. Failed preference, destination and linked-account
reads offer Retry instead of displaying invented defaults or an empty account list.

## The next step

A page that is empty because nothing exists yet offers the way to make the first
one - an agent, a routine, something shared with a department. Creating a skill,
a context file or a knowledge base ends with a toast offering **Add to an
agent**, for whoever may edit agents, so what was made reaches an agent without a
trip to the Builder.

## When a page looks empty

**An empty state and a failed request look the same.** Every page here fans out
to several queries and renders "nothing yet" when one of them fails.

So before concluding a collection is empty or an agent has no runs, check the
network tab. This is the single most common way a real problem gets read as a
quiet one.

## Recap

- The dashboard is **sixty-six widgets** you arrange yourself, saved per
  person and per organization — all but your own notifications gated on the
  permission their data needs.
- A saved arrangement **can hide and reorder but never reveal** — the gate runs
  last.
- **The Inbox** holds what waits for you and what is new, one click away from
  whichever page you are on.
- **Chat, Slack and the API are the same runner**, so what you see in the
  console is what a customer gets.
- **Changes made elsewhere arrive on their own** — through the API, MCP or the
  assistant — and the Builder asks before replacing unsaved edits.
- **Slash commands are yours**, built-in ones included, and you can hide the
  ones you do not use.
- A page showing "nothing yet" may be **a failed request**, not an empty
  resource.

Deployment administrators see the console build version at the foot of the account menu. The sidebar footer shows it only when an update is available, and on the collapsed rail that update appears as an arrow. It comes from the frontend package version embedded in that build, so checking it needs no network request. The tooltip identifies it as the console version; an API process upgraded separately can run another version.

A newer stable AgenticOS version shows as **Version … is available** in the menu under your avatar, over the version you run, and opens the official release. Click it to see the running and available versions and open the official release. A background check runs when the console opens, every 30 minutes while active, and when stale data is revisited after focus or connectivity returns. The server shares public release checks for five minutes and sends no account, organization or deployment data to GitHub. Network failures leave the running version visible without claiming it is current. The notice never reloads the page or installs an update automatically.

After sign-in, **What’s new** shows the installed version’s public GitHub release notes once per account on this device. It opens on a computer, not on a phone, and waits for onboarding dialogs to close. An account opened in the last day skips it and starts from the installed version, since a list of changes is not news to somebody who has just arrived.

Dismissing it marks that version as read; missing notes or a failed request do not interrupt the session. Features in a newer, uninstalled release appear only behind the update notice. The notes' **Upgrading** and **Notes for operators** sections, which hold migrations and upgrade steps, are shown to deployment administrators only; a release with nothing else opens no dialog for anyone else.

Chat controls remember the model, permission mode and desktop tool preferences for this account and organization across chats. Project file settings take precedence. Whole-computer consent belongs to one conversation, or to one agent when that agent works on your computer. Approval waivers still require the current permission and organization policy. Agent setting (or Cloud for files) is disabled when the published agent lacks that capability; no local alternative is enabled automatically. Local tools can be switched off by clicking their selected option.

Muting notifications has a bell icon; the composer no longer repeats the local folder/access badge. Multi-agent portraits overlap at full size and spread slightly on hover in the expanded chat list.

List footers stay at the bottom of their panel, with a solid background and consistent spacing. Paged administration tables scroll their rows independently while keeping column headers and pagination visible. Empty and failed reads stay inside the same scroll area.

The administration organization directory shows the uploaded organization picture, or initials in its chosen color when no image is set. Image access is limited to deployment administrators; the regular organization avatar route continues to require membership.

**Chat controls → Tools & files** shows both Claude Code and Codex connections when an agent uses **Private cloud task with my account**, with separate logos and consent status. Connect or manage either without leaving chat; all accounts appear under **Settings → Profile**. Each task uses only the initiating person’s enabled account for its selected harness. The default harness is a starting choice, not an exclusive provider. Connecting does not change the agent’s execution mode; desktop coding still uses separate local sign-ins.

## Your first task

Setup has three independent scopes, offered in order: **deployment → organization → personal**. Deployment progress belongs to the whole installation and requires current app-administrator access. Organization progress belongs to the selected organization and requires `org:settings`; completing it once is visible to every authorized administrator there. Personal progress remains specific to your membership. An administrator can finish deployment setup before any organization exists, then create or choose one. An unfinished earlier scope takes priority, while completed scopes remain available to review. These stages guide setup; they do not block settings, security, sign-out or other modules.

Each scope stores its own completion timestamp and last visited screen. Visiting a screen never proves that settings were saved. Concurrent completions preserve the first completion; later visits cannot reopen it. Personal snoozing does not snooze shared setup for other administrators. Upgrading introduces unfinished deployment and organization stages even for existing administrators; existing personal completions and snoozes remain unchanged. No agent, provider call, invitation or optional configuration is required merely to record completion.

In a new organization, a new chat starts on the shipped **AgenticOS** unless you have starred another default.

Until it has a chat model, what you see depends on whether you may connect one (`models:manage` and `agents:edit`). If you may, the empty chat asks where the model should come from: a subscription, an API key or a local model. Anybody else sees the usual greeting, openers and composer.

**Subscription** signs you in to Claude, ChatGPT or Gemini and picks the account's everyday model. It stays yours: it answers only your own chats. **API key** tries the key on the provider's model list first, and a refused key is replaced by the next one you paste. **Local model** looks for Ollama on the server's own network and lists its models with their size; you can give another address.

A key or a local model connected here also publishes AgenticOS for the whole organization, if you may publish agents, so colleagues get answers too.

A first message sent before that is kept. It gets a setup reply with the same choice, saved in the chat history, without executing the draft or calling an AI provider. Once a model is connected, the agent starts on that message by itself.

Somebody who may not connect a model gets a request to send instead: an administrator of the organization, one who is available first, and a message you can change. It is sent as a direct message in your name and needs `members:view` and `rooms:create`; without them there is a link to email the organization's owner. The kept message starts when the model is there while the chat is open, or by **Start my request** later.

Ordinary drafts and archived agents remain unavailable for execution.

A first task never creates an agent of its own. Preparing one publishes the shipped AgenticOS on the chosen shared chat model, and needs `agents:edit` and `agents:publish`. A model already set in its draft is kept as somebody's choice, an AgenticOS already published is used as it is, and an archived one has to be restored under **Agents** first. Publication runs the usual model, budget and scope checks. Ordinary drafts and inaccessible agents do not become runnable through onboarding.

Closing the personal start offer snoozes it for this membership’s effective 1, 3 or 7 day interval, using server time. It can return if setup is unfinished and reminders are enabled. Leaving the last turn of the conversation by its **Go to the chat** button records completion for this membership. Optional fields, invitations, a model, an agent and an AI run are not required. Completion and a successful task are separate states.

Open **Get started** from the dashboard, the first-use offer or a page's help.
On desktop, the chat start notice is a translucent overlay above the console.
Both navigation columns retain their full height. It offers setup guidance to administrators
and an example to members, and can be dismissed.
An accepted organization invitation opens this same start in the organization
you joined. Registration tries to sign you in immediately; if that session
fails, the sign-in form keeps the destination and the account already created.

The start follows the person's authority and existing work:

| Person                                        | Guided start                                                                                    |
| --------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| Application administrator                     | A first run in two steps: a model and connecting it, then the first chat.                       |
| Organization administrator                    | The same first run, without the question about a company.                                       |
| New member account                            | A short conversation: only the questions the account has not answered, then the chat.           |
| Existing account joining another organization | The same conversation in that organization; a saved name and language are not asked again.      |

Whoever sets up the deployment or an organization, while its stage is
unfinished, has a first run in two steps. The bar at the top names the step.

- **Model.** Where agents get their AI model: **My subscription**, **API key** or
  **Local model**. An application administrator without a company is asked for its
  name first, or chooses **It's just me**. **Skip for now** goes straight to the
  chat, which asks for a model later.
- **Connect.** Signing in, pasting a key or picking a model of a local Ollama.
Once the model answers, the chat opens by itself. Its first messages are work to try:
comparing two offers, with the examples already in the message, looking something
up, or breaking down a project. They stay until the agent has given its first answer.

Connecting a model, or skipping it, records every stage as finished, so leaving never
starts setup again. If anyone could register and the deployment stage was still open,
registration switches to invitation only, and a notice in the chat says so.

If there is no agent yet and a shared chat model exists, AgenticOS is
published; a personal subscription becomes the model of your own chats only.

Everything else - who may join, two-step sign-in, tools, the team, your profile,
the budget and branding - keeps a working default. The Inbox holds the first of them until they are done: a
model, a first task, your mail or files, and the team.

**Get started** after setup is finished opens a summary in the conversation's
look: each chapter the person may set, with what was chosen and **Change**
beside each answer. Change asks that one question again and returns to the
summary. With no model connected the summary says so: as the AI answer to
change, for somebody who may connect one, and as waiting on an administrator
for anybody else.

A member's start is a shorter conversation in the organization they joined. It
asks for a name only when the account has none, a language only when the account
has never chosen one, their role, work and working hours only when the profile
does not hold them yet, and a focus only when more than one is offered. When no
published agent can answer them, it says so: somebody who may connect a model
(`connections:manage`) is told they can do it in the chat, and anybody else that an
administrator connects it, with a link to email the organization's owner.

The last turn has one button, **Go to the chat**: it opens a new chat with the agent
an administrator chose for members, or AgenticOS. Its sidebar row goes once the member
has sent a message in a chat in that organization.

A scripted AgenticOS companion explains each decision. These are interface messages,
not model responses, and they make no AI calls. Personal identity and work context
follow the account across organizations. Optional details can be skipped. A
successful save advances; a failed save is answered in place and keeps the
current question.

Deployment setup asks about registration, the destination of future accounts and
an optional announcement with a preview. It sends only edited fields. **Keep current
settings** discards this question's draft without writing it. Choosing a company
keeps the configured default role and does not move existing accounts. App branding,
voice, mobile push credentials and maintenance are optional cards linking to the
appropriate administrator section in a new tab. The walkthrough never activates
maintenance or uploads credentials automatically.

Organization setup offers budget presets and a slider. An
existing decimal cap is preserved. No limit is an explicit option; zero warns that
runs can be blocked. This is a ceiling for tracked usage, not a subscription or
prepaid credit. Advanced approvals, assistants and voice settings stay collapsed
and retain their usual permissions and save actions.

The URL keeps the current step, setup question and organization for a reload, and
the member conversation keeps its list of questions there too. It does not preserve
unsaved field edits, grant access or mark completion. A changed organization or
revoked authority cannot restore a privileged step. Finishing the personal stage records
membership completion even when optional fields and AI setup were skipped.

Legacy account completion applies to memberships joined by that timestamp. A later
membership starts separately. Existing personal chats and completed walkthroughs
continue to suppress automatic personal restarts; available published agents also hide ordinary
start offers. Registration and accepted-invitation entry links give a member with no
personal activity or completion a welcome even in a workspace that already has agents.
Older and failed chats count as activity without claiming a successful run. Explicit
Get started and resumed walkthroughs remain available. Ordinary sign-in opens chat
or the requested deep link.

The workspace name updates a labelled preview before creation. Existing organizations
use their uploaded logo or configured fallback avatar. Adjacent desktop cards share
a height. Step transitions and transient field highlights respect Motion preferences. Members choose a
recorded example in a split view with separate answer and source tabs. Switching
examples keeps the preview on the page. AI setup opens a dismissible dialog with
Escape support and focus restoration; no example selection calls a model.

Choose a fictional meeting note, a policy question or an offer comparison.
Review or edit the text before **Run this task**. Execution uses the selected
agent's model and normal spending limits, and may incur provider charges. No
screen, microphone, sandbox or external account is required by these text examples.

The example preview remains available without an agent. It makes
no model call, does not process your edits and does not count as a successful
run. A permitted builder can prepare the shipped AgenticOS on a deliberately
selected shared chat model, as described above; no separate assistant or budget is
created. Members without those rights see the owner's contact.

Your example choice and dismissal are stored per membership and follow you to
another device. The start also links to your latest completed personal web chat.
A completed run is evidence of execution, not a rating of its usefulness. Tours
are optional help; closing one does not create a successful run. Integrations,
files, agent building, team invitations and routines are optional next steps.

Member managers can check whether an existing teammate and they can run a common published agent. The preview returns only that answer, never private agent names, and makes no model call. It does not certify provider availability. Team invitations from a loopback address are blocked in this start; use a server address reachable by the recipient.

Completed chat turns keep the text delivered before an agent asks a question visible beside the final answer, including after the question is declined or the run resumes. Tool results and reasoning stay in the expandable work history. This applies to stored conversations and shared chat views; it does not infer answers from text length.

Run history distinguishes the person asking from the publisher whose authority admits an external request. An unlinked channel sender appears as their chat account, explicitly unverified, on desktop and phones; an anonymous request has no invented member identity. The column **Person** is visible by default. The run API retains `user_id` for its authority context and exposes `initiated_by_publisher_fallback` and `asked_in_chat` for truthful attribution. This presentation does not link accounts or grant access to a publisher’s personal connections.

Recent visuals prefer saved thumbnails; when a thumbnail is unavailable, a drawing is rebuilt for its owner and rendered in the isolated visual frame as its tile approaches the viewport. This fallback does not require a server browser.

Search is the magnifying-glass button beside the sidebar collapse control; the keyboard shortcut remains available. On desktop, the main workspace has a rounded frame beside the sidebar. Galleries place resource cards directly on the page.

The agent builder keeps Test, Open in chat and Publish prominent; Open in chat and continuing your conversation appear once the agent is published. More actions contains sharing, the visual map, continuing your conversation and export. Activity combines period, filters, column selection and export in one toolbar. Columns can show the author, surface, model and token count; cost, duration and start time stay in the main table.

On desktop, tabs label each destination. On phones, the section menu describes each destination before you open it. Settings sections are framed cards, while destructive actions retain their warning frame. In chat, project context appears above the composer and usage is available inside Chat controls. Page navigation preserves the shared layout without fading its contents.

Sidebar groups expand and collapse smoothly, and so do the chat list's groups and its Agents section. Folding or opening the navigation or the chat list slides it to its new width, and a chat's files, browser or computer panel slides in when it opens. Hidden destinations cannot receive focus, and collapsing the sidebar keeps the current destination visible. Motion follows your Appearance settings; reduced motion keeps these controls static.

In **Settings → Profile → Appearance**, choose **Shades**. **Soft** is the default in light and dark modes. The other options are **Deep**, **Contrast** and **Classic**. Choose **Classic** to restore the original colors. In the **Standard** style, shades also change the background, sidebar and panels. Other styles keep their own surfaces. You can change shades from **Appearance** in the account menu. Your browser or app remembers your choice on this device.

Choose **Reply font** in the account menu under **Appearance** or in **Settings → Profile → Appearance**. Agent replies, including steps and tables, use **Inter** by default. Switch to **Serif** or **Mono** to see the change in the open chat. The browser remembers your choice on this device. Code blocks and reports keep their own fonts.

**Reading and writing**, under **Appearance** in the same settings, holds three more choices for this device. **Text size** makes the chat smaller or larger. With **Enter sends the message** off, Enter starts a new line and Ctrl+Enter (⌘+Enter on a Mac) sends. With **Follow an answer as it is written** off, the chat stays at the start of a long answer and you scroll yourself.

**API & MCP** opens on **MCP clients**; **API keys** is its second tab, and `?access=api` links straight to it. Mobile setup is linked from **Account & security**. Under **Admin → Users**, open a user to review organizations, sessions and recent conversations in **Overview**. **Account actions** contains password reset and access changes, with their consequences beside each action. Profile is one column of cards - identity, agent context, appearance, chat home, chat and coding accounts and personal model keys - whose forms share one save bar. Forgetting what agents remember about you sits under account deletion in **Account & security**. List workspaces stretch to the available height. Organizations and Groups are reached through **Manage organizations** in the workspace switcher rather than duplicated in the sidebar. Page, list and table empty states share the same decorative illustration. Directory waits for permissions and list data before presenting its single empty-state creation action.

Personal settings have no separate Assistant tab. Page tips live in **Account & security**; the old `/settings/assistant` URL redirects there. **Inbox preferences** contains the personal nightly-suggestion delivery switch, while suggestion history and restoration remain in Inbox. Organization models, budgets, memory maintenance and Voice stay in **AI & services**. Form labels share a minimum row height, including inline help; standard inputs and selects use the same height, with larger touch targets on coarse pointers. Compact table filters retain their own size. MCP setup owns its frame rather than being wrapped in a second bordered container.

The model picker applies selections directly without a success notification. Use **Back to the agent's own model** to clear the conversation override. In the first run, **My subscription** lists each service as a tile with a direct **Connect** action; the member conversation has no subscription step. **Settings → Subscriptions** lists one row per account, with search, pagination and provider-reported usage windows; unknown limits remain explicitly unavailable.

The deployment and organization stages have three layouts, compared at `/onboarding?variant=conversation`, `?variant=studio` and `?variant=launchpad`. They share the same forms, permissions and saves: a conversational column, a studio with a side journey, and a wide launchpad. The administrator's first run and the member's start look the same whatever the parameter says. The design switch keeps the current step and mounted form drafts. Scripted guide messages reveal progressively, with a complete accessible message and static reduced-motion view.

The first run and these layouts connect a model through the normal provider catalog, existing Vault keys and inline connection forms, followed by the existing MCP catalog with personal and shared account scopes. Members without permission to manage connections use the model published with the agent. A model-independent starter can still use the person's saved model. Connecting MCP does not bind its tools to every agent.

Under **AI & services → Member setup**, organization administrators can hide **Models** and **First task** for invited members and select a published shared agent to open when they finish. Members see it when they have access. The member flow already skips tool configuration. With **Models** hidden, the selected default chat model is used for the AgenticOS starter when it has no published model.

Administrators can continue to team and deployment setup or go straight to AgenticOS, and to the Architect where the organization switched it on. Opening either agent sends no AI request; unavailable agents retain their setup guidance.

Studio is the default layout for those stages - opened from the Inbox or by an organization administrator - and the other layouts remain available through their preview parameters. Studio uses one form column and a compact journey rail, without repeated decorative character panels. Personal appearance uses a swipeable carousel of the account’s real avatar colors: browsing does not save a choice; selecting one uses the existing account save. Motion respects the app and operating-system preferences.

Studio keeps its heading and bottom actions in place while the current step moves between them. The avatar gallery snaps to a centered preview when dragged or browsed with the arrow keys; selecting a preview saves it. Reduced motion removes the spring and step movement. Unfinished setup is offered in the Inbox and over a new chat, without a banner across the workspace.

New accounts open `/onboarding` after password registration or their first OAuth or directory sign-in, including registration from an invitation. Addressed invitations can be reviewed and accepted here. Joining remains an explicit choice. Language is saved on the account and supplied to agents through `{{language}}` and the person briefing. It is a reply-language fallback, not a requirement to use the interface language for every message.

**API key** presents a hosted provider first, then its connection and model; **Local model** offers Ollama or a LiteLLM proxy on your network. Tools start with suggested services; **Browse all services** opens the complete MCP catalog.

When an agent asks a question, its card and the normal composer stay visible together. The composer keeps your draft and attachments; new messages wait in the queue while you answer through the card. Stopping a response pauses queued messages until you explicitly resume the queue. Natural completion continues the queue normally.

## Flat recent chat list

The Chats header offers **Most recent first (flat list)**. It combines project and ordinary chats in one list ordered by last activity, without project, unread or favourite headings. Favourites keep their stars but are not pinned above newer activity. Pagination uses this order on the server, so old favourites cannot displace recent chats from the first page. Existing agent, archive and API filters still apply. The choice is saved in this browser separately for each signed-in user; **Group chats by project** restores the default grouped view.

## Live browser and desktop { #live-environments }

The Browser toolbar uses one input-control icon with a tooltip and pressed state. Passive viewing has no visible status label. Compact visited-page links wrap together at the left edge, and the composer keeps Workspace beside the agent rather than spreading those controls across the row.

In your own private chat, the panel lists Browser and Desktop above the files. Browser and Desktop are available when the selected published agent enables that capability and you can run it. An empty project chat can first be created without sending a message or starting a model. Opening the panel never provisions an environment; **Open environment** explicitly starts one. A paired local computer uses the same Desktop pane: the live screen stays beside the chat, with **Take over** and **Give back**, and the pane reports when the screen is starting, disconnected or unavailable.

Browser also has a row of actual open pages, separate from the Workspace views. Select a page to keep its existing form and JavaScript state. The list contains only live registered targets owned by this conversation, with at most eight entries; historical links and foreign browser contexts never become tabs. Page metadata updates on the existing stream, within five seconds. Switching an idle page does not require Take over; agent control or another person’s input lease prevents selection. The screen waits for a fresh frame from the selected page before showing pixels or accepting input.

The rail keeps the available views together beside the live screen. Open **Environment options** for the lifetime policy, **Check availability** and **End environment**. End asks for confirmation. Opening and checking report progress or a controlled refusal. A hidden pane preserves its mounted view and draft address. Switching between Browser, Desktop and Files retains an already opened stream and its pixels; it does not blank the preview or perform another handshake.

Switching panes gives back any human input control while retaining passive viewing. Closing the whole Workspace disconnects its streams. Changing account, organization, conversation, agent, execution target or environment also detaches the old view. A genuine reconnect hides cached pixels until fresh readiness arrives. These viewer changes do not change the environment’s idle policy.

A run-lifetime environment closes after an agent run that actually uses it; an unrelated turn does not close an unused manually opened environment.

In conversation mode, the next eligible private web-chat turn adopts the same live browser target or desktop provider reference, including unsaved browser forms and JavaScript state. This is not a new browser populated with copied URLs or cookies. If the original resource expires or its owner is lost, the panel reports expiry rather than promising to restore it. One physical GUI driver holds control at a time; agent control blocks manual input until released. The selected agent/project execution target travels with reads, creation, End and streaming, so a changed selection never presents an old environment as the new target.

See [session lifetimes](sandbox.md#conversation-environments) for configuration and failure behavior.

Browser contexts are isolated per owner and conversation. A desktop follows its configured workspace or project scope: an agent-scoped or otherwise shared executor has a shared physical GUI. The driver lease serializes control; it does not make that shared desktop private. An owner-only menu protects who can attach this chat's view, not the screen content of a deliberately shared executor.

Delegates keep their own browser and desktop activity views. A delegate using the same remote desktop must acquire its physical driver before starting or driving that screen; another active driver prevents startup. An independent delegate browser is never substituted with the primary agent's saved environment.

## Narrow chat and page controls { #narrow-chat-controls }

In the main chat, the agent chip chooses the agent. The **Model** button beside the shield names the model and opens the model library; in a narrow chat it shows the model's logo alone. A ring round Send fills with the conversation's context use and turns amber near a limit and dark at it.

**Chat controls** (⋯) starts with the open conversation's own actions (share, rename, favourite, archive, delete), then local tools, notifications and a closed **Usage** row that shows the context share and the conversation's cost, opening onto every reading. On phones it floats above the transcript beside Files, so none of these needs the conversation list. The composer keeps attachments, agent, permission mode and Send in one row. The model library puts its provider selector above the model list on phones, leaving the full width for model names.

On phones, the chat menu opens with Workspace, Share and Status when available. Open **More actions** for Rename, Favourite, Archive and Delete, **Settings** for tools, connections, notifications and remembered approvals, or **Usage** for context and cost.

On phones, the dashboard's **Customize** is under its last card. Table search shares a row with compact filter, sort and view-settings buttons; **Group by** is inside view settings. Onboarding keeps short mobile action labels with their full accessible names. Project tracking dialogs leave space around focused fields so their focus outlines remain visible.
