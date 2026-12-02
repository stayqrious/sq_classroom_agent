import importlib.util
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "ci_version.py"


def run(tmp_path, monkeypatch, capsys, *args, start='__version__ = "0.1.0"\n'):
    spec = importlib.util.spec_from_file_location("ci_version", TOOL)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    init = tmp_path / "__init__.py"
    if not init.exists():
        init.write_text('"""doc"""\n\n' + start)
    monkeypatch.setattr(tool, "INIT", init)
    monkeypatch.setattr(sys, "argv", ["ci_version.py", *args])
    tool.main()
    return capsys.readouterr().out.strip(), init.read_text()


def test_main_builds_keep_the_plain_version(tmp_path, monkeypatch, capsys):
    out, text = run(tmp_path, monkeypatch, capsys)
    assert out == "0.1.0" and '__version__ = "0.1.0"' in text


def test_branch_builds_get_a_dev_suffix_once(tmp_path, monkeypatch, capsys):
    out, text = run(tmp_path, monkeypatch, capsys, "--dev", "45")
    assert out == "0.1.0-dev.45" and '__version__ = "0.1.0-dev.45"' in text
    out, _ = run(tmp_path, monkeypatch, capsys)  # the numbers-only part, e.g. for Windows file details
    assert out == "0.1.0"
    out, text = run(tmp_path, monkeypatch, capsys, "--dev", "46")  # never 0.1.0-dev.45-dev.46
    assert out == "0.1.0-dev.46" and text.count("-dev") == 1
