"""Tests always run offline (CLAUDE.md rule). Set before any project import."""

import os

os.environ["OFFLINE"] = "1"
