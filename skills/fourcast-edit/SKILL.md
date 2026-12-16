---
name: fourcast-edit
description: Record a public-safe browser walkthrough and compose synchronized Desk, Program and FourCast lesson media with DemoCreate.
---

# FourCast editing with DemoCreate

Read [the edit guide](../../docs/fourcast.md) for the version-1 recipe and CLI.
Copy the [edited-cut template](../../examples/fourcast-edit.json) or the
[full-show template](../../examples/fourcast-full.json) into the production
workspace. Keep the original source media and public agenda JSON alongside
the recipe used to make a delivery.

1. Use already authorized local recordings or record a public-safe viewport
   with `democreate edit record RECIPE --output NEW_DIRECTORY`. Inspect
   `events.json` and use `viewport.webm` as a Desk input.
2. Align Desk and Program on the same visible or audible event. Author signed
   offsets, chapter names, and source ranges. Keep authored captions on the
   output clock and include the pack's unchanged public agenda when using a
   lesson.
3. Run `democreate edit render RECIPE --output NEW_DIRECTORY` with the needed
   `--desk`, `--program`, `--lesson`, `--agenda`, `--narration` and `--captions`
   flags. Render a short edit first to verify crop, inset, caption and mix
   choices.
4. Run `democreate edit verify DELIVERY` and inspect representative review
   points in a video player. Hand off the MP4, JPEG, captions, transcript,
   report and source recipe to the editor responsible for the show.
