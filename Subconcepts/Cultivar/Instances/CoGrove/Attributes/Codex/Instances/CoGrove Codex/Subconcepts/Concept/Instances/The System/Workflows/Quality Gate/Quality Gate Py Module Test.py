import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import artifact_history_py_module
import dependency_py_module
import mdai_linter_py_module
import py_lib_py_module
import py_py_module
import quality_gate_py_module
import ts_py_module
import version_control_py_module
from quality_gate_py_module import Check, Finding, _GateInstance


_SHELF = _GateInstance(cultivar="Shelf", concept="Shelf Gate", py_module="shelf_gate_py_module", path="Shelf/Shelf Gate Py Module.py")
_DESK = _GateInstance(cultivar="Desk", concept="Desk Gate", py_module="desk_gate_py_module", path="Desk/Desk Gate Py Module.py")


@pytest.fixture(autouse=True)
def results_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	folder = tmp_path / "quality-gate"
	monkeypatch.setattr(quality_gate_py_module, "_results_folder", lambda: folder)
	return folder


def _gates(monkeypatch: pytest.MonkeyPatch, *, gates: dict[_GateInstance, object]) -> None:
	monkeypatch.setattr(quality_gate_py_module, "_discover_instances", lambda files: list(gates))
	monkeypatch.setattr(quality_gate_py_module, "_load", lambda instance: gates[instance])


def _offering(*checks: Check) -> SimpleNamespace:
	return SimpleNamespace(checks=lambda: list(checks))


def _gives(*findings: Finding):
	return lambda files: list(findings)


_PYTHON, _NPM = (replace(packages, problem=lambda _: None) for packages in (py_py_module.PACKAGES, ts_py_module.PACKAGES))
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
			"content_sha256": None,
		}
	]


def test_a_warning_is_given_and_fails_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="spines", tier="fast", run=_gives(_WARNING)))})
	payload = quality_gate_py_module.run()
	assert payload["ok"] is True
	assert [finding["code"] for finding in payload["findings"]] == ["soft"]


# A check that needs a different version cannot give a verdict on this commit.
def test_only_checks_with_their_packages_run(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	asked: list[tuple[str, Path]] = []
	ran: list[str] = []

	def current(root: Path) -> None:
		asked.append(("python", root))

	def outdated(root: Path) -> str:
		asked.append(("npm", root))
		return "esbuild installed at 0.28.2, locked at 0.28.1"

	python, npm = replace(_PYTHON, problem=current), replace(_NPM, problem=outdated)

	def check(name: str, *, packages: tuple[dependency_py_module.PackageSet, ...] = ()) -> Check:
		return Check(name=name, tier="fast", run=lambda files: ran.append(name) or [], packages=packages)

	_gates(monkeypatch, gates={_SHELF: _offering(
		check("build", packages=(npm,)), check("tests", packages=(python, npm)),
		check("lint", packages=(python,)), check("specs"),
	)})
	payload = quality_gate_py_module.run(tier="fast")
	assert not payload["ok"] and ran == ["lint", "specs"]
	assert sorted(asked) == [("npm", test_grove), ("python", test_grove)]
	assert [f["check"] for f in payload["findings"]] == ["build", "tests"]
	for finding in payload["findings"]:
		assert finding["path"] == "package-lock.json" and finding["code"] == "packages-unavailable"
		assert "0.28.2, locked at 0.28.1" in finding["message"] and "install_dependencies_py_script" in finding["message"]


# A test may import another package after it starts.
def test_a_gate_keeps_its_installation_for_the_run(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(dependency_py_module, "_CHANGE_SECONDS", 0)

	def use(files: quality_gate_py_module.CheckedFiles) -> list[Finding]:
		with pytest.raises(dependency_py_module.DependencyError, match="still in use"):
			with dependency_py_module.changing_packages(test_grove):
				pytest.fail("The install took the packages away")
		return []

	_gates(monkeypatch, gates={_SHELF: _offering(
		Check(name="tests", tier="full", run=use, packages=(_PYTHON,)),
		Check(name="specs", tier="fast", run=_gives()),
	)})
	assert quality_gate_py_module.run()["ok"]
	with dependency_py_module.changing_packages(test_grove):
		assert quality_gate_py_module.run(tier="fast")["ok"]
		result = quality_gate_py_module.run()
	assert not result["ok"]
	assert [(f["check"], f["path"]) for f in result["findings"]] == [("tests", "requirements.lock")]


def test_the_fast_tier_runs_only_fast_checks_and_names_its_tier(monkeypatch: pytest.MonkeyPatch) -> None:
	ran: list[str] = []

	def check(name: str, *, tier: str) -> Check:
		return Check(name=name, tier=tier, run=lambda files: ran.append(name) or [])

	_gates(monkeypatch, gates={_SHELF: _offering(check("lint", tier="fast"), check("tests", tier="full"))})
	payload = quality_gate_py_module.run(tier="fast")
	assert ran == ["lint"]
	assert payload["tier"] == "fast"
	assert [result["check"] for result in payload["checks"]] == ["lint"]


def test_a_check_that_raises_fails_on_the_py_module_of_its_gate(monkeypatch: pytest.MonkeyPatch) -> None:
	def broken(files) -> list[Finding]:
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


# But the shelf gives its packages by a word. The desk is checked all the same.
def test_a_check_that_names_no_package_set_fails_its_own_gate(monkeypatch: pytest.MonkeyPatch) -> None:
	def worded() -> list[Check]:
		return [Check(name="spines", tier="fast", run=_gives(), packages=("python",))]

	drawers = _offering(Check(name="drawers", tier="fast", run=_gives(), packages=(_PYTHON,)))
	_gates(monkeypatch, gates={_SHELF: SimpleNamespace(checks=worded), _DESK: drawers})
	payload = quality_gate_py_module.run(tier="fast")
	(finding,) = payload["findings"]
	assert (finding["path"], finding["code"]) == (_SHELF.path, "gate-unreadable")
	assert "`packages` of 'spines' holds 'python'" in finding["message"]
	assert [result["ok"] for result in payload["checks"]] == [False, True]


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
	payload = quality_gate_py_module.run()
	lines = capsys.readouterr().err.strip().splitlines()
	assert lines[-2] == "  Shelf Gate · spines: Shelf/Book.mdai:4: error [broken] names nothing"
	assert lines[-1] == (
		"Quality Gate (full): FAIL, 1 of 1 check(s) failed "
		f"[commit {payload['commit'][:12]}, artifacts {(payload['artifact_commit'] or 'none')[:12]}]"
	)


def test_a_tool_that_fails_unread_is_an_error() -> None:
	assert quality_gate_py_module.tool_findings([], returncode=0, path="package.json", tool="lint") == []
	(finding,) = quality_gate_py_module.tool_findings([], returncode=2, path="package.json", tool="lint")
	assert (finding.path, finding.code, finding.severity) == ("package.json", "tool-unread", "error")
	assert quality_gate_py_module.tool_findings([_ERROR], returncode=1, path="package.json", tool="lint") == [_ERROR]
	assert len(quality_gate_py_module.tool_findings([_WARNING], returncode=1, path="package.json", tool="lint")) == 2


def test_each_filed_gate_is_found_with_the_path_of_its_py_module() -> None:
	instances = {instance.concept: instance for instance in quality_gate_py_module._discover_instances()}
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
	folder = results_folder / payload["commit"] / (payload["artifact_commit"] or "none")
	assert json.loads((folder / "fast.json").read_text(encoding="utf-8")) == payload
	assert payload["started"].endswith("+00:00")
	assert [path.name for path in folder.iterdir()] == ["fast.json"]


def test_a_run_of_one_gate_keeps_nothing(monkeypatch: pytest.MonkeyPatch, results_folder: Path) -> None:
	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="spines", tier="fast", run=_gives()))})
	quality_gate_py_module.run(gate="Shelf Gate")
	assert not results_folder.exists()


def test_each_check_keeps_the_same_versions_after_another_commit(
	test_grove: Path, monkeypatch: pytest.MonkeyPatch, results_folder: Path
) -> None:
	book = test_grove / _ERROR.path
	book.parent.mkdir()
	book.write_text("first\n")
	first = version_control_py_module.commit_paths([_ERROR.path], message="File the book")
	private = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Notes/Notes.mdai"
	notes = test_grove / private
	notes.parent.mkdir(parents=True)
	notes.write_text("kept\n")
	kept = artifact_history_py_module.commit_paths([private], message="Keep the notes")
	book.write_text("second\n")
	notes.write_text("draft\n")
	opened: list[Path] = []
	seen: list[tuple] = []

	def read(files: quality_gate_py_module.CheckedFiles) -> list[Finding]:
		opened.append(files.root)
		seen.append((
			files.commit, files.artifact_commit, (files.root / _ERROR.path).read_text(),
			(files.root / private).read_text(), (files.root / private).stat().st_mode & 0o777,
		))
		return [_ERROR]

	def change(files: quality_gate_py_module.CheckedFiles) -> list[Finding]:
		read(files)
		version_control_py_module.commit_paths([_ERROR.path], message="Revise the book")
		artifact_history_py_module.commit_paths([private], message="Revise the notes")
		return []

	_gates(monkeypatch, gates={_SHELF: _offering(
		Check(name="change", tier="fast", run=change), Check(name="read", tier="fast", run=read),
	)})
	older = quality_gate_py_module.run(tier="fast")
	assert seen == [(first, kept, "first\n", "kept\n", 0o600)] * 2
	assert opened[0] == opened[1] and not opened[0].exists()
	assert older["commit"] == first and older["artifact_commit"] == kept
	assert older["findings"][0]["content_sha256"] == hashlib.sha256(b"first\n").hexdigest()
	assert book.read_text() == "second\n" and notes.read_text() == "draft\n"

	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="read", tier="fast", run=read))})
	newer = quality_gate_py_module.run(tier="fast")
	assert newer["commit"] != first and newer["artifact_commit"] != kept
	assert seen[-1][2:4] == ("second\n", "draft\n")
	# The first run reaches disk again after the later one.
	quality_gate_py_module._write_result(older)
	for payload in (older, newer):
		cached = results_folder / payload["commit"] / payload["artifact_commit"] / "fast.json"
		assert json.loads(cached.read_bytes()) == payload


# `pycli` runs the gate from a copy of the commit that holds no links. To `@Git` a link is
# a file that holds the path of its target.
def test_a_committed_link_reaches_the_checks(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	(test_grove / "latest.md").symlink_to("README.md")
	commit = version_control_py_module.commit_paths(["latest.md"], message="Point to the newest page")
	monkeypatch.setattr(py_bootstrap, "CALL_COMMIT", commit)
	read: list[str] = []

	def check(files: quality_gate_py_module.CheckedFiles) -> list[Finding]:
		read.append((files.root / "latest.md").read_text())
		return []

	_gates(monkeypatch, gates={_SHELF: _offering(Check(name="read", tier="fast", run=check))})
	assert quality_gate_py_module.run(tier="fast")["ok"] and read == ["README.md"]


def test_a_missing_work_snapshot_cannot_give_a_clean_verdict(
	test_grove: Path, monkeypatch: pytest.MonkeyPatch, results_folder: Path
) -> None:
	monkeypatch.setattr(py_lib_py_module, "is_work_grove", lambda **kwargs: True)
	with pytest.raises(artifact_history_py_module.NoSnapshot):
		quality_gate_py_module.run(tier="fast")
	assert not results_folder.exists()


def test_lint_and_the_gate_resolve_the_same_heading_with_a_draft_open(stage_lint_grove) -> None:
	# Keep the gate and one `@Facet` variant for discovery.
	test_grove = stage_lint_grove("Mdai Gate.mdai", "Facet.mdai", "Standard.mdai")
	writer = test_grove / "Writer.mdai"
	target = test_grove / "Book.mdai"
	writer.write_text("# Writer\n\n---\n\n## Reads\n\nSee `@Book - Chapter`.\n")
	target.write_text("# Book\n\n---\n")
	chosen = version_control_py_module.commit_paths([writer.name, target.name], message="Reference the missing chapter")
	target.write_text("# Book\n\n---\n\n## Chapter\n\nThe new chapter.\n")

	def problems() -> list[str]:
		return [item["code"] for item in mdai_linter_py_module.lint_ecosystem()["findings_by_path"].get(writer.name, [])]

	before = problems()
	assert before == ["concept-reference-heading-missing"]
	report = quality_gate_py_module.run(tier="fast", gate="Mdai Gate")
	assert report["commit"] == chosen and report["artifact_commit"] is None
	assert [item["code"] for item in report["findings"] if item["path"] == writer.name] == before
	version_control_py_module.commit_paths([target.name], message="File the chapter")
	target.unlink()
	assert problems() == []
