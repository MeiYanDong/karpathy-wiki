#!/usr/bin/env python3
"""Repository-local validation for Codex Skill metadata."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

import yaml

NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def load_yaml(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected a mapping: {path}")
    return value


def validate_skill(root: Path) -> list[str]:
    errors: list[str] = []
    skill_path = root / "SKILL.md"
    if not skill_path.is_file():
        return [f"missing {skill_path}"]
    text = skill_path.read_text(encoding="utf-8")
    match = re.match(r"\A---\n(.*?)\n---\n", text, flags=re.DOTALL)
    if not match:
        return [f"invalid YAML frontmatter: {skill_path}"]
    metadata = yaml.safe_load(match.group(1))
    if not isinstance(metadata, dict):
        return [f"frontmatter must be a mapping: {skill_path}"]
    name = metadata.get("name")
    description = metadata.get("description")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        errors.append(f"invalid skill name in {skill_path}")
    if not isinstance(description, str) or not description.strip():
        errors.append(f"missing description in {skill_path}")

    openai_path = root / "agents" / "openai.yaml"
    if openai_path.is_file():
        config = load_yaml(openai_path)
        interface = config.get("interface")
        if not isinstance(interface, dict):
            errors.append(f"missing interface mapping: {openai_path}")
        else:
            prompt = interface.get("default_prompt")
            if not isinstance(prompt, str) or f"${name}" not in prompt:
                errors.append(f"default_prompt must mention ${name}: {openai_path}")
            short = interface.get("short_description")
            if not isinstance(short, str) or not 25 <= len(short) <= 64:
                errors.append(f"short_description must be 25-64 characters: {openai_path}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Codex Skill files.")
    parser.add_argument("roots", nargs="+", type=Path)
    args = parser.parse_args()
    errors = [error for root in args.roots for error in validate_skill(root.resolve())]
    for error in errors:
        print(f"skill_validation_error={error}")
    print(f"skill_validation_errors={len(errors)}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
