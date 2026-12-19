"""The plugin's runtime needs no third-party package: the CLI runs with jsonschema and bs4 made unimportable."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "code-manifest"
FIXTURE = Path(__file__).parent / "fixtures" / "explain.report.json"

# Runs before anything else: any import of jsonschema or bs4 now fails, as on a machine with only the plugin.
BLOCKER = """
import sys

class Block:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in ("jsonschema", "bs4"):
            raise ImportError("blocked for the test: " + name)
        return None

sys.meta_path.insert(0, Block())
try:
    import jsonschema  # noqa: F401
except ImportError:
    pass
else:
    sys.exit(99)  # the block did not take: the test would prove nothing
from code_manifest import cli
sys.exit(cli.main(sys.argv[1:]))
"""


def run_cli(*args: str) -> subprocess.CompletedProcess:
    """The floor CLI in a fresh interpreter with the third-party packages blocked."""
    env = {**os.environ, "PYTHONPATH": str(PLUGIN)}
    return subprocess.run(
        [sys.executable, "-c", BLOCKER, *args], capture_output=True, text=True, env=env, check=False
    )


def test_schema_command_runs_without_jsonschema():
    """The schema command prints the schema with no third-party package installed."""
    done = run_cli("schema")
    assert done.returncode == 0, done.stderr
    assert '"schema_version"' in done.stdout


def test_usage_validates_a_report_without_jsonschema(tmp_path):
    """A valid report is saved; a report with an unknown key is refused and the reason is printed."""
    shutil.copy(FIXTURE, tmp_path / "report.json")
    ok = run_cli("usage", str(tmp_path), "--total-tokens", "5")
    assert ok.returncode == 0, ok.stderr
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["run"]["usage"] == {
        "total_tokens": 5
    }

    report = json.loads(FIXTURE.read_text(encoding="utf-8"))
    report["verdict"] = {"level": "pass"}
    (tmp_path / "report.json").write_text(json.dumps(report))
    bad = run_cli("usage", str(tmp_path), "--total-tokens", "5")
    assert bad.returncode == 1
    assert "'verdict' was unexpected" in bad.stderr
