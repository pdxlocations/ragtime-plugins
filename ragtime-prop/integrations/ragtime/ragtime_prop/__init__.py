"""Shared plugin metadata from the installed Ragtime manifest."""
import json
from pathlib import Path

VERSION = json.loads((Path(__file__).resolve().parents[1] / 'plugin.json').read_text(encoding='utf-8'))['version']
