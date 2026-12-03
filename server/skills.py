"""Skills: skills/<name>/SKILL.md files with a small frontmatter header and a body.

    ---
    name: bid-no-bid
    description: One line saying when to use this skill.
    ---
    Body in Markdown...

Agents see only `name` + `description` (from list_skills) until they call the
load_skill tool, which returns the body. Frontmatter is parsed by hand (flat
`key: value` lines) so we don't need a YAML dependency.
"""

import re
from dataclasses import dataclass
from pathlib import Path

# Lowercase kebab-case only. This also blocks path tricks like "../secrets".
SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class SkillError(ValueError):
    """A SKILL.md is missing or malformed."""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    body: str


def parse_skill(text: str) -> Skill:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillError("SKILL.md must start with a '---' frontmatter line")
    try:
        end = next(i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---")
    except StopIteration:
        raise SkillError("SKILL.md frontmatter has no closing '---' line") from None

    meta: dict[str, str] = {}
    for line in lines[1:end]:
        if line.strip():
            key, sep, value = line.partition(":")
            if not sep:
                raise SkillError(f"bad frontmatter line (expected 'key: value'): {line!r}")
            meta[key.strip()] = value.strip()

    missing = [k for k in ("name", "description") if not meta.get(k)]
    if missing:
        raise SkillError(f"SKILL.md frontmatter is missing: {', '.join(missing)}")
    return Skill(name=meta["name"], description=meta["description"], body="\n".join(lines[end + 1 :]).strip())


def list_skills(skills_dir: Path) -> list[Skill]:
    """Every skills/<name>/SKILL.md, sorted by name."""
    return [parse_skill(p.read_text()) for p in sorted(skills_dir.glob("*/SKILL.md"))]


def read_skill(skills_dir: Path, name: str) -> Skill:
    """Load one skill by name. Raises SkillError if the name is invalid or unknown."""
    if not SKILL_NAME_RE.match(name):
        raise SkillError(f"skill names are lowercase-kebab-case, e.g. 'bid-no-bid'; got {name!r}")
    path = skills_dir / name / "SKILL.md"
    if not path.exists():
        raise SkillError(f"no skill named {name!r}")
    skill = parse_skill(path.read_text())
    if skill.name != name:
        raise SkillError(f"{path} declares name {skill.name!r}; it must match its folder {name!r}")
    return skill
