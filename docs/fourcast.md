# Record and edit a FourCast demo

Use `democreate edit` to combine a recording of the operator's Desk, the
audience's Program feed and a lesson video. The commands read local files
and write each verified delivery to a new directory.

Start with the [FourCast gallery](https://github.com/docxology/fourcast/blob/main/docs/in-action.md)
to see the cue, cut and return in context. The
[film list](fourcast-gallery.md) pairs each download with its lesson key.
The [release index](https://github.com/docxology/fourcast/releases/tag/demos-2026.1)
links the film groups and checksums.

For a quick trial without recordings, try the
[nine-second panel exercise](narrated-edits.md). It shows how captions
can direct a focus ring and reveal a calculation one row at a time.

## Choose your inputs

1. Extract the [lesson library](https://github.com/docxology/fourcast/releases/download/demos-2026.1/fourcast-lessons.zip).
   Use the matching agenda and lesson folder together. DemoCreate checks the
   exact agenda bytes, so keep the original when adapting a show.
2. Extract the [production files](https://github.com/docxology/fourcast/releases/download/demos-2026.1/fourcast-production.zip)
   to inspect the cut lists, narration, subtitles, timing and credits.
3. Supply your own Desk and Program recordings. Use the browser recorder
   below for the Desk. Record the Program feed separately, including the
   audio you want to keep.

## Record a browser viewport

Use a separate browser environment for recording. On Apple Silicon the
locked Playwright sync driver crashed during startup in a Python 3.15.2
environment. Python 3.14 passed the viewport recording and playback tests
on the same machine. These commands leave the project's main environment
alone. The smoke test records the public page at `example.com`.

```sh
uv run --locked --isolated --python 3.14 --extra browser python -m playwright install chromium
uv run --locked --isolated --python 3.14 --extra browser democreate edit record \
  examples/fourcast-browser.json --output output/viewport
```

For a rehearsal, copy the [browser recipe](../examples/fourcast-browser.json)
to a local file. Replace the first URL with your FourCast Desk address and
replace the sample heading checks and scroll with your own actions. Check
that Preview shows the expected lesson before the cut, then verify the
return scene. Run `democreate edit record` with your copy and a fresh output
directory. Keep any local URLs or session details out of shared recipes.

The recipe uses version-1 JSON. The first step must be `navigate`. Give
each step an `action` and the fields below.

| Action | Fields |
| --- | --- |
| `navigate` | `url`, an HTTP(S) URL or local file URI |
| `click` | `selector` |
| `click_xy` | `x`, `y` in viewport pixels |
| `fill` | `selector`, `value` |
| `scroll` | `dx`, `dy` in pixels |
| `wait` | `ms` |
| `assert_visible` | `selector` |
| `assert_text` | `selector`, `text` for visible exact normalized text |

Set `viewport.width` and `viewport.height` (default 1280 × 720),
`timeout_ms` per action (default 5,000), and `tail_ms` (default 750).
The fresh output directory contains a continuous, silent `viewport.webm` and
an `events.json` with monotonic start and end times from page readiness.
These timings are approximate relative to the first encoded frame. Events
contain step number, action, status and coordinate-click positions. Use
public-safe URLs, page states and inputs because the WebM records pixels.
The recorder leaves URLs, selectors, assertion strings and field values out
of event output and step errors. Clear debug environment variables
(`DEBUG`, `DEBUGP`, and `PWDEBUG`) before recording. From an async Python
caller, invoke the synchronous library function via `asyncio.to_thread`.
[Playwright recording reference](https://playwright.dev/python/docs/videos)

## Compose the edited cut

Install native FFmpeg with FFprobe, libx264 and AAC on PATH. Choose matching
physical events in finalized Desk and Program recordings to set the time offsets.
Use the same capture clock throughout the edit and check that both tracks
remain aligned near the end.

Run from the DemoCreate checkout. Replace `/capture` and `/audio` with your
local paths and `/packs` with the directory containing the extracted
`agendas` and `lessons` folders.

```sh
uv run democreate edit render examples/fourcast-edit.json \
  --desk /capture/desk.mkv --program /capture/program.mkv \
  --lesson /packs/lessons/synthobs --agenda /packs/agendas/synthobs.json \
  --narration /audio/narration.wav --output output/synthobs
uv run democreate edit verify output/synthobs
```

The [short recipe template](../examples/fourcast-edit.json) demonstrates Desk
with inset Program, a Program cutaway, a lesson excerpt, and a return to Desk.
Its 36-second timeline is a starting point. Compare it with the cut list
for the seven-minute SynthOBS edit in the production files. The
[full-show template](../examples/fourcast-full.json) takes 18 minutes of
continuous Program footage with `--program`. Both SynthOBS edits replace the
first 30 seconds of the lesson with the corrected chart and narration.
Use a separate recipe and output directory for each 75-second companion.

| Recipe field | Meaning |
| --- | --- |
| `version`, `title`, `clips` | Version 1, delivery title and ordered cut list |
| `offsets_ms.desk`, `offsets_ms.program` | Signed milliseconds to **add** to shared time to find the matching frame in that file |
| `narration_delay_ms` | Delay WAV start on the output timeline. Default 0 |
| `metadata` | Optional [MP4 credits](narrated-edits.md#put-credits-inside-the-mp4) checked against the encoded tags |
| `stems` | Optional [three-track delivery](narrated-edits.md#give-listeners-control-over-the-mix) with a WAV and audible source audio. Default false |
| `poster_ms` | Output time of the JPEG still. Defaults to up to 1,000 ms |
| `captions` | Output-timeline `{start_ms, end_ms, text}` cues. Alternatively pass `--captions cues.vtt` or `--captions cues.srt` |

Each clip requires `source` (`desk`, `program`, or `lesson`), `start_ms`
(inclusive) and `end_ms` (exclusive). Desk and Program use the shared
capture clock. Lesson ranges start at zero in the pack movie. Each source
cut is at least 34 ms. The cumulative output cut boundaries are rounded
to the nearest 30 fps frame, and the exact boundaries appear in the report.

- Use [`panel`](narrated-edits.md#give-each-line-one-job) on a clip to
  reveal measurements on the output caption clock or at cut-relative times.
- Use `inset: "program"` for an upper-right Program video over Desk or lesson.
  Use `capture_start_ms` to place the inset or live audio against a lesson cut.
- Set `audio` to `desk`, `program`, `lesson` or `mute`. Desk defaults to mute.
  Program and lesson default to their own audio. Lesson audio follows a
  lesson picture. An explicit audio selection requires that track to exist.
  The narration WAV is mixed after editing and its signal ducks the selected bed.
- Set `chapter` for an MP4 chapter and a noir title card over the opening
  picture. `card_ms` defaults to 1,200 ms and zero hides the card. If the
  first chapter starts after zero, the edit title labels the opening interval.
- Use `emphasis` with `x` and `y` in 0–1000 coordinates on the fitted main
  picture. `zoom` is 100–250 percent across the cut. The pointer ring
  defaults on. Set `cursor: false` to hide the ring. The ring and optional
  `callout` show between clip-relative `start_ms` and `end_ms`.

Lesson packs match the original public agenda bytes and carry a manifest,
movie, JPEG, VTT, SRT and transcript. DemoCreate checks the slug, expected
segment and asset digests, and checks the lesson movie's encode profile.
The report carries the pack's credits and rights. Lesson chapter markers are
remapped into selected ranges. Lesson captions
follow audible lesson audio. Output cues must be ordered and disjoint,
including remapped lesson cues. Supply authored output-time captions for the
rest of the film. The captions and transcript carry the supplied text.
Write inline captions and SRT as plain text. WebVTT character references
are decoded once before comparison. For example, `Collect &amp; compare.`
in WebVTT matches `Collect & compare.` in SRT. Generated WebVTT escapes
ampersands and angle brackets so literal text stays readable.

## Inspect the delivery

`video.mp4` is faststart 1920 × 1080 H.264 at 30 fps with yuv420p and 48 kHz
stereo AAC. It contains the supplied chapters and a selectable caption track
when cues are present. The output includes `poster.jpg`, `captions.vtt`,
`captions.srt`, `transcript.txt` and `report.json`. Verification checks
asset digests, caption/transcript agreement, poster geometry, video frame
count, stream duration, strict media decode, sampled picture variance and
audio energy when a track is selected. For chaptered films, verification
also requires a QuickTime text track and checks the chapter titles and
start times against the report. Check the beginning and end of the
show in a player and sample edit points for alignment, caption legibility
and mix balance. The report measures encoded content and does not measure
acoustic onset accuracy or subjective intelligibility.
[FFmpeg filters reference](https://ffmpeg.org/ffmpeg-filters.html)

## Compare a delivery with its original inputs

Run `democreate edit verify OUTPUT` when all you have is the finished
delivery. To check the edit decisions as well, supply the recipe and, for
lesson cuts, the corresponding pack and agenda. For example, from a
directory containing the film, recipe and lesson archives, run

```sh
democreate edit verify films/demo \
  --recipe recipes/demo.json \
  --lesson lessons/demo --agenda agendas/demo.json
```

The verifier reconstructs the edit title, frame count, duration, ordered
cuts with source offsets, chapters and caption times. A cut with selected
audio requires a report that expects audio. The lesson check compares the
bundle, agenda bytes, segment, credits and rights and verifies the pack's
files and movie profile. Supply `--lesson` and `--agenda` together. This
pair also works alone for a pack identity check. Rendering checks every
supplied pack, including a credited lesson in a Program-only edit.
If a native probe fails, the diagnostic names the stage and exit status.
Inspect the original file locally for detailed media-tool diagnostics.

When the render used an external subtitle file, pass the original
`--captions host.vtt` or SRT alongside `--recipe`. The final
`captions.vtt` can include extra cues from lesson clips. The verifier
reports the scope of each comparison under `provenance`.

| Result | Evidence |
| --- | --- |
| `timeline` | The supplied inputs reconstruct the reported timing and content. |
| `identity` | The supplied pack agrees with the recorded lesson fields. |
| `timeline_and_sha256`, `identity_and_sha256` | The input bytes also match the stored hashes. |
| `lesson_cues_only`, `sidecars_only` | The external host cues were unavailable or their source is unknown. The verifier checks remapped lesson cues when present and checks the caption files against the transcript. |

New renders record an `input_sha256` table for the recipe and any supplied
lesson manifest, lesson movie and external captions. Even a whitespace edit
changes the corresponding hash. Earlier deliveries lack these input hashes
and can support only the comparisons derived from their reports and media.
The report is unsigned. These checks cannot establish authorship, reproduce
the original recordings or prove that every effect appears as intended.
