"""Print a pilot policy to stdout. Never write to the shared site."""
import json
from pathlib import Path

policy = json.loads((Path(__file__).resolve().parents[1] / "site/policy.json").read_text())
policy["processes"]["macos"] = {"mode": "desktop_allowlist", "allow": ["com.google.Chrome"]}
print(json.dumps(policy, indent=2))
