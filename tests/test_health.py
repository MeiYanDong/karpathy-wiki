from __future__ import annotations

import json
from typing import Any

from conftest import run_runtime


def test_h1_alias_receives_incoming_link(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "filename-does-not-match.md").write_text("# Alpha\n", encoding="utf-8")
    (wiki / "Beta.md").write_text("# Beta\n\nSee [[Alpha]].\n", encoding="utf-8")

    result = run_runtime("health_check.py", "--json", env=memory_env["env"])
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["missing_pages"] == []
    assert "filename-does-not-match.md" not in report["orphans"]
    assert report["orphans"] == ["Beta.md"]
    assert report["mismatched_titles"] == [
        {"filename": "filename-does-not-match.md", "title": "Alpha"}
    ]


def test_missing_link_is_reported_without_creating_page(memory_env: dict[str, Any]) -> None:
    wiki = memory_env["data"] / "wiki"
    (wiki / "Alpha.md").write_text("# Alpha\n\n[[Missing]]\n", encoding="utf-8")
    result = run_runtime("health_check.py", "--dry-run", "--json", env=memory_env["env"])
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["missing_pages"] == [{"referenced_by": ["Alpha.md"], "title": "Missing"}]
    assert not (wiki / "Missing.md").exists()
