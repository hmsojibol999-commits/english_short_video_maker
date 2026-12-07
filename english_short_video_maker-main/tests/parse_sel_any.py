"""Reads a v1/v2 selection JSON on stdin and prints the parsed result (used by test_core.js)."""
import json, sys
from dataclasses import asdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine.selection import parse_selection_any
s = parse_selection_any(sys.stdin.read(), int(sys.argv[1]))
print(json.dumps(asdict(s), default=str))
