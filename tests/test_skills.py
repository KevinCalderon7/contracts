"""load_skill tool and SKILL.md parsing. No network involved."""

import asyncio
import json
import re

import pytest
from mcp.server.mcpserver.exceptions import ToolError

import server.app as app
from config import settings
from server import skills


def call(args: dict) -> dict:
    result = asyncio.run(app.mcp.call_tool("load_skill", args))
    return json.loads(result.content[0].text)


def test_load_bid_no_bid_returns_body_without_frontmatter():
    out = call({"name": "bid-no-bid"})
    assert out["name"] == "bid-no-bid"
    assert out["description"]
    assert out["body"].startswith("# Bid/no-bid rubric")
    assert "---" not in out["body"].splitlines()[0]


def test_bid_no_bid_weights_sum_to_100():
    body = skills.read_skill(settings.skills_dir, "bid-no-bid").body
    weights = {k: int(w) for k, w in re.findall(r"^\| `(\w+)` \| (\d+) \|", body, re.MULTILINE)}
    assert len(weights) == 7
    assert sum(weights.values()) == 100


def test_every_skill_folder_parses_and_matches_its_name():
    found = skills.list_skills(settings.skills_dir)
    assert found, "no skills found"
    for s in found:
        assert skills.read_skill(settings.skills_dir, s.name) == s


@pytest.mark.parametrize("name", ["nope", "../config", "Bid-No-Bid", ""])
def test_unknown_or_bad_name_lists_available_skills(name):
    with pytest.raises(ToolError, match=r"Available skills: \[.*'bid-no-bid'.*\]"):
        call({"name": name})


@pytest.mark.parametrize(
    "text, msg",
    [
        ("no frontmatter", "must start with"),
        ("---\nname: x\n", "no closing"),
        ("---\nname: x\n---\nbody", "missing: description"),
        ("---\nname x\n---\nbody", "bad frontmatter line"),
    ],
)
def test_parse_skill_rejects_malformed_files(text, msg):
    with pytest.raises(skills.SkillError, match=msg):
        skills.parse_skill(text)


def test_parse_skill_keeps_colons_in_description():
    s = skills.parse_skill("---\nname: a\ndescription: Use when: always\n---\n\nBody\n")
    assert s.description == "Use when: always"
    assert s.body == "Body"
