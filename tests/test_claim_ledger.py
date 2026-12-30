"""Validate structured claim/evidence references without testing copied prose."""

from __future__ import annotations

import ast
import hashlib
import json
import re
import tomllib
from datetime import date
from importlib.metadata import version
from pathlib import Path

import pytest
import yaml
from packaging.version import Version

ROOT = Path(__file__).resolve().parent.parent
VALID_STATUS = {"asserted", "estimate", "verified", "historical", "planned"}


@pytest.fixture(scope="module")
def ledger() -> dict:
    return yaml.safe_load((ROOT / "data/claim_ledger.yaml").read_text())


def test_claim_records_are_complete_and_unique(ledger: dict) -> None:
    claims = ledger["claims"]
    assert claims
    ids = [claim["id"] for claim in claims]
    assert len(ids) == len(set(ids))
    for claim in claims:
        for key in (
            "id", "claim", "value", "unit", "direction",
            "backed_by", "source", "status",
        ):
            assert key in claim
            assert claim[key] is not None
            assert claim[key] != ""
        assert claim["status"] in VALID_STATUS
        if claim["status"] == "historical":
            assert claim.get("evidence_note")
        if claim["status"] == "verified":
            assert claim.get("receipt"), "Verified claims require a specific run receipt"


def test_declared_evidence_anchors_resolve(ledger: dict) -> None:
    """Check referenced gate, hypothesis, condition and metric IDs structurally."""
    for claim in ledger["claims"]:
        ref = claim["backed_by"]
        match = re.search(r"([\w./-]+\.yaml):([\w]+)#([\w]+)", ref)
        if not match:
            continue
        filename, section, anchor = match.groups()
        document = yaml.safe_load((ROOT / filename).read_text())
        target = document[section]
        if isinstance(target, list):
            assert anchor in {item["id"] for item in target}
        elif isinstance(target, dict):
            assert target.get("id") == anchor or anchor in target
        condition = re.search(r"condition=([\w]+)", ref)
        if condition:
            assert condition.group(1) in {item["id"] for item in document["conditions"]}


def test_evidence_source_paths_resolve(ledger: dict) -> None:
    bases = (ROOT, ROOT / "src/democreate")
    for claim in ledger["claims"]:
        cited = claim["backed_by"] + " " + claim["source"]
        for token in re.findall(r"[\w./-]+\.(?:py|yaml|toml|json)", cited):
            if token.startswith("output/"):
                continue  # Historical/generated artifacts are not shipped receipts.
            assert any((base / token).is_file() for base in bases), token


def test_current_metadata_versions_agree(ledger: dict) -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text())
    codemeta = json.loads((ROOT / "codemeta.json").read_text())
    zenodo = json.loads((ROOT / ".zenodo.json").read_text())
    experiment = yaml.safe_load((ROOT / "docs" / "experiment-plan.yaml").read_text())
    manuscript = yaml.safe_load((ROOT / "docs/manuscript/config.yaml").read_text())
    gates = yaml.safe_load((ROOT / "docs" / "engineering-gates.yaml").read_text())
    versions = {
        gates["version"],
        ledger["version"], citation["version"],
        citation["preferred-citation"]["version"], codemeta["version"],
        zenodo["version"], experiment["version"], manuscript["paper"]["version"],
    }
    assert versions == {project["version"]}
    assert (
        citation["title"] == codemeta["name"]
        == zenodo["title"] == ledger["title"]
    )
    assert (
        set(citation["keywords"]) == set(codemeta["keywords"])
        == set(zenodo["keywords"])
    )


def test_development_version_matches_release_plan() -> None:
    import democreate

    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    current = project["version"]
    assert current == democreate.__version__
    assert re.fullmatch(r"[0-9]{4}[.][0-9]{2}[.][0-9]{2}(?:[.][1-9][0-9]*)?", current)
    date.fromisoformat(current[:10].replace(".", "-"))
    locked = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    (package,) = [item for item in locked if item["name"] == project["name"]]
    assert version(project["name"]) == package["version"] == str(Version(current))
    headings = re.findall(r"^## .+$", (ROOT / "CHANGELOG.md").read_text(), re.MULTILINE)
    planned = f"## [{current}] (planned)"
    assert headings[:2] == ["## [Unreleased]", planned]
    assert headings.count(planned) == 1
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text())
    for current_record in (citation, citation["preferred-citation"]):
        assert not {"date-released", "doi"}.intersection(current_record)
        assert all(item["type"] != "doi" for item in current_record.get("identifiers", []))
    archived = next(ref for ref in citation["references"] if ref.get("version") == "0.6.2")
    assert archived["date-released"] == "2026-06-04"
    assert archived["doi"] == "10.5281/zenodo.20693217"
    assert any(item["value"] == "10.5281/zenodo.20693216" for item in archived["identifiers"])


def test_display_parameters_match_source_and_occurrences(ledger: dict) -> None:
    """Bind illustrative settings to source declarations and exact manuscript lines."""
    rows = {item["id"]: item for item in ledger["claims"]}
    for key in ("C46", "C47", "C48"):
        row = rows[key]
        path, symbol = row["backed_by"].split("#")
        assert row["source_path"] == path and row["status"] == "asserted"
        module = ast.parse((ROOT / path).read_text())
        function = next(
            f for f in module.body if isinstance(f, ast.FunctionDef) and f.name == symbol
        )
        if symbol == "normalize_audio":
            defaults = dict(zip(function.args.kwonlyargs, function.args.kw_defaults, strict=True))
            target = next(v for k, v in defaults.items() if k.arg == "tp")
            assert target is not None and row["value"] == ast.literal_eval(target)
        elif symbol == "make_waveform":
            (progress,) = (
                node.value for node in ast.walk(function)
                if isinstance(node, ast.keyword) and node.arg == "progress"
            )
            assert row["value"] == f"{ast.literal_eval(progress):.0%}"
        else:
            assert symbol == "make_typing_filmstrip"
            (steps,) = (
                node.args[0] for node in ast.walk(function)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "enumerate" and isinstance(node.args[0], ast.Tuple)
            )
            assert row["value"] == f"{ast.literal_eval(steps)[1]:.0%}"
        for occurrence in row["manuscript_occurrences"]:
            lines = (ROOT / occurrence["path"]).read_text().splitlines()
            (matched,) = (
                line for line in lines
                if hashlib.sha256(line.strip().encode()).hexdigest() == occurrence["line_sha256"]
            )
            assert matched.replace("−", "-").count(str(row["value"])) == 1
