# Versioning and releases

DemoCreate uses calendar versions for development snapshots. The current
version `2026.12.30` follows `YYYY.MM.DD[.N]`. Use a numeric revision for
another version on the same day. Python distribution metadata and `uv.lock`
use the PEP 440 spelling with unpadded numeric fields.

Keep the project version, package literal, citation, manuscript, metadata,
claim ledger and prospective plans synchronized. Add a planned heading after
`Unreleased` in the changelog. Regenerate the API reference and run the
[verification checks](../verification.md).

The [0.8.0 engineering receipt](../release-0.8.0.md) records the unpublished
candidate. The latest archived release is 0.6.2. Preserve existing tags,
DOIs and dated observations. The [acoustic study](../manuscript-status.md)
still blocks publication. Before a release, refresh the derived docs, run
the tests and prepare release notes under `docs/releases/`. Obtain maintainer
authorization before tagging or publishing.
