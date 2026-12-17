# Build a narrated edit around the evidence

In [*Within the Wind*](https://github.com/docxology/fourcast/tree/main/examples/within-the-wind)
the viewer can follow a measurement, see what changed in the picture and
listen to the arrangement with or without the voice. The new DemoCreate
controls adapt those techniques to other source material. The film predates
these controls.

## Try a nine-second edit with no recording

The [sample recipe](../examples/fourcast-panels.json) asks how much sound
fits inside a single video frame. It reveals two rates and their quotient.
Three squares stand in for controls in a screen recording. The picture
stays fixed while the focus ring moves with the captions.

From the checkout, with FFmpeg, ffprobe and libx264 available, run

```sh
mkdir -p output
ffmpeg -nostdin -n -v error -f lavfi \
  -i 'color=0x24272d:s=960x540:r=30:d=9,drawgrid=w=48:h=27:t=1:c=white@0.1,drawbox=x=619:y=130:w=10:h=10:t=fill:c=white,drawbox=x=715:y=238:w=10:h=10:t=fill:c=white,drawbox=x=811:y=346:w=10:h=10:t=fill:c=white' \
  -c:v libx264 -threads 2 output/grid.mp4
uv run democreate edit render examples/fourcast-panels.json \
  --desk output/grid.mp4 --output output/sample
uv run democreate edit verify output/sample --recipe examples/fourcast-panels.json
```

Choose fresh output names when rerunning. Open `output/sample/video.mp4`
and enable subtitles. This first pass is deliberately silent. The 270-frame
edit reveals the rows at frames 21, 93 and 176, then clears the panel at
frame 264. The JPEG poster shows the completed calculation.

For a spoken pass, record the three caption lines with the gaps in the
recipe. Add `--narration voice.wav` and change the output to
`output/spoken`. You can also supply a WAV assembled from
[measured speech clips](audio.md). A narration delay shifts the waveform
only. Place the captions on the final output clock, including the delay.

## Give each line one job

Start each explanation with a question the picture can answer. Name the
measurement, show its units, then explain what the value changes. Give
viewers a beat to read the result before the next cut.

Add an optional `panel` to a [version 1 edit clip](fourcast.md).
A panel holds one to four rows. It appears with the first row, retains
earlier rows for comparison and clears at the cut or its own `end_ms`.
For example, this row waits for the third subtitle cue and points at a
feature in the right half of the picture.

```json
{
  "heading": "One frame of sound",
  "source": "Calculated from the output rates",
  "side": "left",
  "motion": "rise",
  "rows": [
    {
      "caption": 3,
      "label": "Per channel",
      "value": "1,600",
      "detail": "48,000 / 30 gives the samples in one frame.",
      "focus": {"x": 850, "y": 650}
    }
  ]
}
```

| Control | How it works |
| --- | --- |
| `heading`, `source` | Required. Use a short claim and a source or method, up to 36 and 54 characters respectively. |
| `label`, `value`, `detail` | Required per row. Limits are 24, 18 and 54 characters. Wide text must fit at 20 px or larger. Shorten an overlong line. |
| `caption` | One-based cue number in the **final** track, after merging host and lesson cues. The row follows the cue start. Include the original `--captions` file when verifying external cues against the recipe. |
| `at_ms` | Alternative to `caption`. Milliseconds from this cut's first output frame. Choose exactly one timing field per row. |
| `end_ms` | Optional exclusive end in clip-relative milliseconds. Omit to hold until the cut. |
| `focus` | Optional ring until the next row or panel end. Coordinates run from 0 to 1000 across the **finished** picture after any crop. Disable the emphasis cursor if using a ring. |
| `side` | Left by default. Use `right` to free up the left side. A Program inset needs the panel on the left. |
| `motion` | Default `rise` lifts each row 16 px over seven frame intervals. Choose `cut` for instant reveals without movement. Both leave the camera alone. |

Reveals use the first output frame whose rounded millisecond timestamp
reaches the cue. They must follow the chapter card, occur on distinct
increasing frames and precede the panel end. Use `card_ms: 0` to begin
immediately. Check `report.json` for absolute zero-based frame numbers
under `panels`. Inspect the rendered picture for overlap, font coverage and
subtitle clearance. A timing comparison cannot tell whether the ring points
to the correct control.

## Give listeners control over the mix

The default delivery has one stereo AAC track. With a narration WAV, the
voice ducks the selected source. To let viewers isolate either part, add
`"stems": true` at the recipe root. Choose at least one cut with actual source
audio, supply `--narration`, and check rights for **each isolated track**.
The silent grid above has no source audio. Use footage with cleared sound
for this option.

| Track | Contents |
| --- | --- |
| Narrated mix | Default playback with narration, ducking and limiting |
| Source audio | Selected cut audio before ducking, with silence for muted cuts |
| Narration only | Narration with the same delay and padding as the mix |

The renderer checks the track order, labels, default selection, stereo AAC
profile, timing and decoded energy. `quality.mean_volume_db` describes the
first track. `quality.stem_volume_db` covers each optional track. These are
FFmpeg volume measurements in dB. Check speech intelligibility and the
balance of voice and music by ear. Listen for private conversations in the
isolated source, even if the mixed track sounds clear.

## Put credits inside the MP4

Keep the film title at the recipe root. Add a `metadata` object containing
any of `artist`, `album`, `date`, `genre`, `copyright`, `description` and
`comment`. Use single-line values of up to 500 printable characters.
For example, credit the creator in `artist`, summarize the question in
`description` and identify the data source or synthetic voice in `comment`.
Only include details intended for public display.

`edit verify` compares the declared tags with the encoded file. Include
`--recipe` for a separate comparison of the requested tags, panel cues and
track choices with the report. The report is unsigned. Keep the source
recordings, voice files and editorial notes in the production workspace.
