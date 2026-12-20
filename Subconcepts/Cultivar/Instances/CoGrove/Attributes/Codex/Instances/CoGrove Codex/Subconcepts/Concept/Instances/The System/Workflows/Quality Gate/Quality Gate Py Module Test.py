import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import quality_gate_py_module
from quality_gate_py_module import Check, Finding, GateInstance


_SHELF = GateInstance(cultivar="Shelf", concept="Shelf Gate", py_module="shelf_gate_py_module", path="Shelf/Shelf Gate Py Module.py")
_DESK = GateInstance(cultivar="Desk", concept="Desk Gate", py_module="desk_gate_py_module", path="Desk/Desk Gate Py Module.py")


@pytest.fixture(autouse=True)
def results_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	folder = tmp_path / "quality-gate"
	monkeypatch.setattr(quality_gate_py_module, "_results_folder", lambda: folder)
	return folder


def _gates(monkeypatch: pytest.MonkeyPatch, *, gates: dict[GateInstance, object]) -> None:
	monkeypatch.setattr(quality_gate_py_module, "discover_instances", lambda: list(gates))
	monkeypatch.setattr(quality_gate_py_module, "_load", lambda instance: gates[instance])


def _offering(*checks: Check) -> SimpleNamespace:
	return SimpleNamespace(checks=lambda: list(checks))


def _gives(*findings: Finding):
	return lambda: list(findings)


_ERROR = Finding(path="Shelf/Book.mdai", message="names nothing", code="broken", start_line=4, end_line=4)
_WARNING = Finding(path="Shelf/Book.mdai", message="could be better", code="soft", severity="warning")


def test_an_error_fails_its_check_and_the_gate(monkeypatch: pytest.MonkeyPatch) -> None:
	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="spines", tier="fast", run=_gives(_ERROR)))})
	payload = quality_gate_py_module.run()
	assert payload["ok"] is False
	assert payload["checks"] == [{"gate": "Shelf Gate", "check": "spines", "tier": "fast", "ok": False}]
	assert payload["findings"] == [
		{
			"gate": "Shelf Gate",
			"check": "spines",
			"path": "Shelf/Book.mdai",
			"message": "names nothing",
			"code": "broken",
			"severity": "error",
			"start_line": 4,
			"end_line": 4,
			"marked_by_extension": False,
		}
	]


def test_a_warning_is_given_and_fails_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="spines", tier="fast", run=_gives(_WARNING)))})
	payload = quality_gate_py_module.run()
	assert payload["ok"] is True
	assert [finding["code"] for finding in payload["findings"]] == ["soft"]


def test_the_fast_tier_runs_only_fast_checks_and_names_its_tier(monkeypatch: pytest.MonkeyPatch) -> None:
	ran: list[str] = []

	def check(name: str, *, tier: str) -> Check:
		return Check(name=name, tier=tier, run=lambda: ran.append(name) or [])

	_gates(monkeypatch, gates={_SHELF: _offering(check("lint", tier="fast"), check("tests", tier="full"))})
	payload = quality_gate_py_module.run(tier="fast")
	assert ran == ["lint"]
	assert payload["tier"] == "fast"
	assert [result["check"] for result in payload["checks"]] == ["lint"]


def test_a_check_that_raises_fails_on_the_py_module_of_its_gate(monkeypatch: pytest.MonkeyPatch) -> None:
	def broken() -> list[Finding]:
		raise KeyError("shelf")

	_gates(
		monkeypatch,
		gates={_SHELF: _offering(Check(name="spines", tier="fast", run=broken), Check(name="labels", tier="fast", run=_gives()))},
	)
	payload = quality_gate_py_module.run()
	assert [result["ok"] for result in payload["checks"]] == [False, True]
	(finding,) = payload["findings"]
	assert finding["path"] == _SHELF.path
	assert finding["code"] == "check-raised"
	assert "KeyError" in finding["message"]


def test_a_gate_whose_checks_cannot_be_read_fails_in_any_tier(monkeypatch: pytest.MonkeyPatch) -> None:
	def unreadable() -> list[Check]:
		raise ImportError("no shelf")

	_gates(monkeypatch, gates={_SHELF: SimpleNamespace(checks=unreadable)})
	payload = quality_gate_py_module.run(tier="fast")
	assert payload["ok"] is False
	assert [(finding["path"], finding["code"]) for finding in payload["findings"]] == [(_SHELF.path, "gate-unreadable")]


def test_one_gate_runs_alone(monkeypatch: pytest.MonkeyPatch) -> None:
	_gates(
		monkeypatch,
		gates={
			_SHELF: _offering(Check(name="spines", tier="fast", run=_gives(_ERROR))),
			_DESK: _offering(Check(name="drawers", tier="fast", run=_gives())),
		},
	)
	payload = quality_gate_py_module.run(gate="Desk Gate")
	assert payload["ok"] is True
	assert [result["gate"] for result in payload["checks"]] == ["Desk Gate"]


def test_a_tier_or_gate_that_names_nothing_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
	_gates(monkeypatch, gates={_SHELF: _offering()})
	with pytest.raises(ValueError):
		quality_gate_py_module.run(tier="quick")
	with pytest.raises(ValueError):
		quality_gate_py_module.run(gate="Attic Gate")


def test_the_errors_and_the_verdict_end_stderr(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="spines", tier="fast", run=_gives(_ERROR, _WARNING)))})
	quality_gate_py_module.run()
	lines = capsys.readouterr().err.strip().splitlines()
	assert lines[-2] == "  Shelf Gate · spines: Shelf/Book.mdai:4: error [broken] names nothing"
	assert lines[-1] == "Quality Gate (full): FAIL, 1 of 1 check(s) failed"


def test_a_tool_that_fails_unread_is_an_error() -> None:
	assert quality_gate_py_module.tool_findings([], returncode=0, path="package.json", tool="lint") == []
	(finding,) = quality_gate_py_module.tool_findings([], returncode=2, path="package.json", tool="lint")
	assert (finding.path, finding.code, finding.severity) == ("package.json", "tool-unread", "error")
	assert quality_gate_py_module.tool_findings([_ERROR], returncode=1, path="package.json", tool="lint") == [_ERROR]
	assert len(quality_gate_py_module.tool_findings([_WARNING], returncode=1, path="package.json", tool="lint")) == 2


def test_each_filed_gate_is_found_with_the_path_of_its_py_module() -> None:
	instances = {instance.concept: instance for instance in quality_gate_py_module.discover_instances()}
	assert instances["CoGrove Gate"].py_module == "cogrove_gate_py_module"
	assert instances["CoGrove Gate"].path.endswith("/Instances/CoGrove Gate/CoGrove Gate Py Module.py")


def test_stderr_gives_the_first_line_of_a_message_and_stdout_all_of_it(
	monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
	long = Finding(path="Shelf/Shelf Test.py", message="assert 1 == 2\n\nUse -v to get more diff", code="test-failed")
	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="tests", tier="full", run=_gives(long)))})
	payload = quality_gate_py_module.run()
	assert payload["findings"][0]["message"] == long.message
	assert "Use -v" not in capsys.readouterr().err


def test_a_whole_run_keeps_its_payload_as_the_file_of_its_tier(monkeypatch: pytest.MonkeyPatch, results_folder: Path) -> None:
	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="spines", tier="fast", run=_gives(_ERROR)))})
	payload = quality_gate_py_module.run(tier="fast")
	assert json.loads((results_folder / "fast.json").read_text(encoding="utf-8")) == payload
	assert payload["started"].endswith("+00:00")
	assert [path.name for path in results_folder.iterdir()] == ["fast.json"]


def test_a_run_of_one_gate_keeps_nothing(monkeypatch: pytest.MonkeyPatch, results_folder: Path) -> None:
	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="spines", tier="fast", run=_gives()))})
	quality_gate_py_module.run(gate="Shelf Gate")
	assert not results_folder.exists()
