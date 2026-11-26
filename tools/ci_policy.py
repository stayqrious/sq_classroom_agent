"""Write the policy CI's install tests use: python tools/ci_policy.py OUT NAME [--no-class].

It is site/policy.json with class hours all day, every day (or never, with --no-class), and
one throwaway program (NAME) as the only app closed. The real Windows policy closes every app not allowed, which
on a CI runner would include the runner itself.
"""

import json
import sys
from pathlib import Path

out, name = sys.argv[1], sys.argv[2]
no_class = "--no-class" in sys.argv[3:]
policy = json.loads((Path(__file__).resolve().parent.parent / "site" / "policy.json").read_text())
policy["schedule"] = {
    "timezone": "UTC",
    "windows": [] if no_class else [{"days": [1, 2, 3, 4, 5, 6, 7], "start": "00:00", "end": "23:59"}],
    "skip_dates": [],
    # A local file carries no time, so in CI the agent's time is unknown: follow the schedule's intent.
    "when_time_unknown": "allow" if no_class else "restrict",
}
policy["processes"] = {"mode": "blocklist", "allow": [], "block": [name]}
Path(out).write_text(json.dumps(policy))
