# Visuals

`draw` puts a drawing in the conversation - an SVG diagram,
a Mermaid flow, or a whole HTML document for anything interactive, `<canvas>` and
three.js included. `revise_visual` changes one by exact replacements.
`list_visuals` lists drawing and revision IDs by title, and `read_visual` reads
one back with its revisions applied. `preview_visual` renders a fresh copy
for the model, with a screenshot and bounded runtime diagnostics, before it is
saved as an App.

## Layout

| File | Holds |
|---|---|
| `_toolset.py` | `VisualsToolset`, its tools and their prompts, and validation and resolution for visuals |
| `_capability.py` | The `Visuals` dataclass: the toolset, and the instruction naming the conversation's earlier visuals |
| `__init__.py` | The registry entry and exports |

The frame, the library set and the document a visual becomes are
`app/services/visual.py`'s, beside the apps it shares them with.

## A visual is an app that has not been saved

The drawing is the `content` argument of the call. The console reads it while it
streams - `tool_call_delta` - and posts it into a frame, so it grows on screen as
it is written. The transcript stores the call with its arguments, so a reload and
a shared thread draw it again from there. The visual index stores metadata for
discovery surfaces such as the dashboard. The transcript stores the drawing source.

The frame is one fixed page on the content origin
(`/api/v1/artifact-content/visual-frame`), served with the very policy an app's
page gets: an opaque origin, no `allow-same-origin`, no popups, no forms,
`connect-src 'none'`, nothing remote but the deployment's own library set. A
drawing is model-written script that may have read hostile input, so it gets
exactly the app sandbox and not a second, weaker one.

Scripts run once, when the call is complete. While it streams the frame morphs
the markup in place with every script and `on*` handler removed, and when it is
done it replaces its whole document with the finished one, which is the only way
an import map and module scripts behave as they will once the same bytes are
saved as an app.

## How the model finds earlier visuals

Startup instructions name the 20 latest drawings and revisions in the conversation.
`list_visuals` lists all completed drawings and revisions by ID and title. The run
keeps each completed draw's source and each revision's edits until the run ends.
That lets the model find and read drawings after compaction, even before the
transcript is saved. The provider's tool-call IDs are scoped to the run's conversation.

`read_visual` retrieves one drawing's source with its revisions applied. An unknown
ID tells the model to use `list_visuals` when the conversation has drawings, or to
continue without one when the conversation is empty.

## Deliberately not side-effecting

A drawing changes nothing outside the conversation and is shown only to whoever
can read it. Saving one as an app is a person's decision in the console, or the
agent's through `publish_artifact`, which has its own rules.

## Preview before saving

`preview_visual` resolves the id through the same conversation-scoped lookup as
`read_visual`, then inlines only that conversation's stored images. It uses the
Apps renderer (`ARTIFACT_RENDER_CDP_URL` and the `browser` extra), not a browser
endpoint supplied by an agent. A fresh isolated context, the frame's sandbox,
and the bundled libraries bound what can run. Preview requests never use the
external tile proxy: even image-free source can encode private conversation text
in page-selected coordinates. The renderer serves bundled `AOWorldMap` SVG maps;
street-tile requests are blocked and reported. There is no tile opt-in or
background tile-fetch pool in the preview renderer.
The tool never inspects or resets the person's live page.

Viewport width is bounded to 240-1600 CSS pixels, with light or dark appearance.
Screenshots stop at 2400 pixels and report clipping. Diagnostics name uncaught
errors, console warnings/errors, policy refusals, blocked requests and dismissed
dialogs; each list has at most ten entries. A timeout or missing renderer is
explicit, and `preview_screenshot: false` keeps diagnostics for text-only models.

The renderer admits at most 2,048 browser events per preview and queues at most
256. ASCII JSON event payloads are limited to 64 KiB each and 1 MiB cumulatively.
Admission stops before enqueueing an excess event. Overflow aborts the render,
cancels its tasks, drops queued payloads and disposes the context; the tool
returns the limit message without an image. Draining the queue does not reset
the totals, and later renders have independent counters. The CDP transport caps
incoming messages at 4 MiB before JSON parsing, including screenshot replies;
PDFs arrive in 64 KiB chunks. Replies do not consume the event allowance.
