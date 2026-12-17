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

## Direct a narrated explanation

Use [the nine-second exercise](../../docs/narrated-edits.md) to test the
renderer without a recording. Then adapt
[the panel recipe](../../examples/fourcast-panels.json) to the authorized
footage.

1. Write the question and the result first. Time the voice from the
   actual WAV, including pauses. Put each caption on the output clock.
   Check a technical term, a number and a unit by ear.
2. Hold a readable picture. Add a panel with one to four rows, units,
   a source and a short interpretation. Trigger each row with a final
   one-based `caption` number or clip-relative `at_ms`. Recheck numbering
   after inserting lessons. Move the ring to the evidence, away from the
   panel. Use `motion: cut` for reduced motion. Reserve a crop for details
   viewers cannot resolve at full size.
3. Add public-facing title and credits to the edit. Keep one mixed track
   unless separate distribution of the unmasked source and narration is
   cleared. To deliver both, use `stems: true` with audible source audio
   and `--narration`.
4. Verify against the recipe and original external captions. Compare each
   `panels` frame with the encoded image, check subtitles and tags in a
   player, and listen to every track before sharing selected exports.
   A voice file or source recording can contain material absent from the
   intended presentation.
