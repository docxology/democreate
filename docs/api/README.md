# Offline preview API

Use this guide to choose the typed library entry point and its corresponding
local CLI workflow. The [generated API reference](../api.md) lists signatures.
The [schema guide](../schema.md) owns the authored format and timing fields.

## Validate a declarative document

Construct a `Demo` with ordered `Scene` objects. Each scene holds ordered
`Chunk` objects with narration text and optional actions. Use unique scene and
chunk IDs within the demo. `Demo.validate()` returns a list of structural
problems. `Pipeline().dry_run(demo)` raises `SchemaValidationError` when the
list is nonempty. Set `strict=False` to receive the list instead.

The file-based equivalent is `democreate inspect demo.json --json`. After
reading a demo, it prints the counts, estimated duration, validity and
problems. It exits with status 1 when structural validation finds problems.
See the [CLI reference](../cli.md#inspect) for command usage.

## Build a silent preview

The default library pipeline uses silent audio and a synthetic compositor.
Use a fresh local workspace for each run. This example requires no media assets.

```python
from democreate import Chunk, Demo, Pipeline, Scene, Workspace

demo = Demo(
    title="Draft report",
    scenes=[Scene(id="summary", chunks=[Chunk(id="intro", text="An example report.")])],
)
pipeline = Pipeline()
pipeline.dry_run(demo)
result = pipeline.run(demo, Workspace("output/report-preview"))
print(result.player_path)
```

`build_demo(demo, workspace)` is the one-call form. The run leaves the
authored demo intact and exposes the resolved copy as `result.demo`.

| Use | Read from `PipelineResult` |
| --- | --- |
| Inspect synchronized timing and clips | `timeline` and `clips` |
| Locate the synthetic frame sequence and manifest | `frame_paths` and `manifest_path` |
| Open the timed HTML image and caption preview | `player_path` |
| Read standalone captions, transcript and resolved source | `caption_paths`, `transcript_path` and `demo_path` |

The preview displays timed frames and captions. Audio clips are separate
files. For a local authored JSON or YAML file, follow the [silent CLI
reproduction](../reproduction.md#build-a-silent-preview). Its comparison
covers a fixed input, assets, settings and runtime. See the
[architecture guide](../architecture.md) for the pipeline boundaries.
