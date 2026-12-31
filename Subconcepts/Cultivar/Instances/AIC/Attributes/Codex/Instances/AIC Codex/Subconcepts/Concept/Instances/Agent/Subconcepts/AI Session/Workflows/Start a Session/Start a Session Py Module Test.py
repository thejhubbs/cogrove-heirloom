import json
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

import py_bootstrap
import artifact_history_py_module
import concept_py_module
import heading_hook_py_module
import install_what_arrived_py_module
import orchard_py_module
import make_a_landing_py_module
import start_a_session_py_module
import start_a_session_py_script
import prepare_an_agent_py_module
import py_cli_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Each opening can bring changes into the primary Grove. Other callers can
# finish their own openings before the first report has even been read.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_on_the_dev_branch_with_the_staging_branch_current(grove: Path) -> None:
	payload, warnings = _tend()
	assert payload["bring_staging_in"]["status"] == "current"
	assert payload["version"] is None
	assert warnings == []


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_the_report_is_for_the_live_opening_alone(monkeypatch, tmp_path) -> None:
	problem = "A loan of The Long Way Home is three weeks overdue."
	report = _report(monkeypatch, tmp_path=tmp_path, raised_problems=[problem])
	assert report["warnings"] == [problem]
	assert list(report["files"]) == ["Start a Session Skill"]
	assert "Agent Standard" not in report["files"]


def test_tended_codebases(monkeypatch, tmp_path) -> None:
	root = tmp_path / "Grove" / "Tended Codebases"
	_git_init(root.parent)
	_git_init(root / "clean api")
	_git_init(root / "dirty web")
	(root / "dirty web/draft.ts").write_text("", encoding="utf-8")
	(root / "loose notes").mkdir()
	payload = _report(monkeypatch, tmp_path=tmp_path, codebases=root)
	assert payload["tended_codebases"] == [
		{"name": "clean api", "version_control_branch": "main", "dirty": False},
		{"name": "dirty web", "version_control_branch": "main", "dirty": True},
	]
	assert payload["warnings"] == [
		"Tended Codebases/loose notes is not a git repository",
	]


def test_no_tended_codebases(monkeypatch, tmp_path) -> None:
	payload = _report(monkeypatch, tmp_path=tmp_path)
	assert "tended_codebases" not in payload
	assert "warnings" not in payload


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

def test_a_broken_reading_is_a_warning_and_the_next_is_still_read(monkeypatch) -> None:
	def broken():
		raise RuntimeError("the shelf is locked")

	# Only a `@Concept` of the library, so the name is built and never written as a reference.
	shelf_count = "Shelf Count"
	overdue = "A loan of The Long Way Home is three weeks overdue."
	monkeypatch.setattr(
		heading_hook_py_module, "collect", lambda hook, **_: [{"concept": shelf_count}, {"concept": "Loan Ledger"}]
	)
	monkeypatch.setitem(sys.modules, "shelf_count_py_module", types.SimpleNamespace(problems=broken))
	monkeypatch.setitem(sys.modules, "loan_ledger_py_module", types.SimpleNamespace(problems=lambda: [overdue]))
	assert start_a_session_py_module._collect_problems() == [
		f"`@{shelf_count}` failed: the shelf is locked",
		overdue,
	]


# The shelf count sends something the opening report cannot print as lines.
@pytest.mark.parametrize("given", [[object()], "one loan overdue", None])
def test_a_bad_line_does_not_hide_the_other_warnings(monkeypatch, given: object) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [{"concept": "Shelf Count"}, {"concept": "Loan Ledger"}])
	monkeypatch.setitem(sys.modules, "shelf_count_py_module", types.SimpleNamespace(problems=lambda: given))
	monkeypatch.setitem(sys.modules, "loan_ledger_py_module", types.SimpleNamespace(problems=lambda: ["three loans overdue"]))
	failed, other = start_a_session_py_module._collect_problems()
	assert "Shelf Count" in failed and "problems()" in failed
	assert other == "three loans overdue"


def test_a_failed_search_is_one_warning(monkeypatch) -> None:
	def broken(hook, **_):
		raise OSError("the catalogue is gone")

	monkeypatch.setattr(heading_hook_py_module, "collect", broken)
	assert start_a_session_py_module._collect_problems() == [
		"Could not collect `@Start a Session - Provides a Heading Hook - Raises Problems`. the catalogue is gone"
	]


def test_a_broken_install_still_gives_the_skill_that_arrived(test_grove: Path, monkeypatch) -> None:
	previous = _head(test_grove)
	skill = next(test_grove.rglob("Start a Session Skill.mdai"))
	_append(skill, text="\nSettle the oven first.\n")
	_commit_all(test_grove, message="Settle the oven first")
	monkeypatch.setattr(py_bootstrap, "CALL_COMMIT", previous)

	def fails(*_args: object, **_kwargs: object) -> dict:
		raise RuntimeError("no .venv in this `@Grove`")

	monkeypatch.setattr(py_cli_py_module, "run_py_script", fails)
	report = start_a_session_py_module._raised_problems()
	assert report["files"][skill.stem] == skill.read_text(encoding="utf-8")
	assert report["problems"] == [
		"Collecting the problems each `@Concept` raises failed: no .venv in this `@Grove`"
	]


def test_the_problems_stand_when_the_new_skill_cannot_be_read(test_grove: Path, monkeypatch) -> None:
	skill = next(test_grove.rglob("Start a Session Skill.mdai"))
	skill.unlink()
	_commit_all(test_grove, message="Remove the instructions")
	monkeypatch.setattr(start_a_session_py_module, "_collect_problems", lambda: ["the oven is off"])
	report = start_a_session_py_module.read_after_update()
	assert "files" not in report
	assert report["problems"][0] == "the oven is off"
	assert "Reading `@Start a Session Skill` failed" in report["problems"][1]


def test_on_the_dev_branch_the_version_is_named(grove: Path) -> None:
	_run("tag", "v0.2", "staging", root=grove)
	payload, warnings = _tend()
	assert payload["version"] == "v0.2.0-pre-alpha"
	assert warnings == []


_NOTE = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/Note.mdai"


def test_opening_a_session_leaves_new_edited_and_removed_artifacts_alone(grove: Path) -> None:
	removed = _NOTE.replace("Note", "Removed")
	added = _NOTE.replace("Note", "Added")
	edit = _write(grove, rel=_NOTE, text="original")
	gone = _write(grove, rel=removed, text="still committed")
	head = artifact_history_py_module.commit_paths([_NOTE, removed], message="Save the notes", root=grove)
	edit.write_text("unfinished", encoding="utf-8")
	gone.unlink()
	new = _write(grove, rel=added, text="new draft")

	_, warnings = _tend()

	assert warnings == []
	assert edit.read_text(encoding="utf-8") == "unfinished"
	assert not gone.exists()
	assert new.read_text(encoding="utf-8") == "new draft"
	assert _run(f"--git-dir={artifact_history_py_module.history_folder(root=grove)}", "rev-parse", "HEAD", root=grove).strip() == head


def test_opening_a_heirloom_on_the_main_branch_creates_no_private_history(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Orchard"
	orchard_py_module.groves_folder(orchard).mkdir(parents=True)
	heirloom = _grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	note = _write(heirloom, rel=_NOTE, text="draft")
	assert _tend() == ({}, [])
	assert note.read_text(encoding="utf-8") == "draft"
	assert not artifact_history_py_module.history_folder(root=heirloom).exists()


def test_on_the_dev_branch_bring_staging_in_is_run(grove: Path) -> None:
	_on_staging_branch(grove, rel="m.txt", text="m")
	payload, warnings = _tend()
	result = payload["bring_staging_in"]
	assert (result["status"], result["files"]) == ("brought_in", 1)
	assert _head(grove) == _head(grove, ref="staging")
	assert warnings == []


def test_a_landing_from_the_dev_branch_is_brought_in_by_the_next_start(grove: Path, monkeypatch) -> None:
	monkeypatch.setattr(make_a_landing_py_module.readme_py_module, "write", lambda: False)
	# The edges of an `@AI Session` on the `@Dev Branch`: the start runs `@Bring Staging In`,
	# the end makes a `@Landing`, and the next start takes it in. The verdict of the
	# `@Quality Gate` is stood in for; it takes minutes.
	monkeypatch.setattr(
		make_a_landing_py_module.quality_gate_py_module, "run",
		lambda: {"ok": True, "commit": _head(grove), "tier": "full", "checks": [], "findings": []},
	)
	_on_staging_branch(grove, rel="m.txt", text="m")
	_write(grove, rel="d.txt", text="d")
	_commit_all(grove, message="dev")
	payload, _ = _tend()
	assert payload["bring_staging_in"]["status"] == "brought_in"
	dev_branch = _head(grove)
	result = make_a_landing_py_module.make_a_landing(name="d-file", title="Add d", summary="Adds d.")
	assert result["status"] == "landed"
	assert _head(grove) == dev_branch
	assert _head(grove, ref="staging^2") == dev_branch
	payload, _ = _tend()
	arrived = payload["bring_staging_in"]
	# The `@Landing` is named, and it changed nothing in the folder it came from.
	assert (arrived["status"], arrived["files"]) == ("brought_in", 0)
	assert [landing["title"] for landing in arrived["landings"]] == ["Add d"]
	assert _head(grove, ref="staging") == _head(grove, ref="dev")


def test_a_blocked_start_says_why(grove: Path) -> None:
	_on_staging_branch(grove, rel="README.md", text="one\nSTAGING\nthree\n")
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	head = _head(grove)
	payload, warnings = _tend()
	result = payload["bring_staging_in"]
	assert result["status"] == "blocked"
	assert result["blocking"] == ["README.md"]
	assert "README.md" in result["reason"]
	assert not _merge_open(grove)
	assert _head(grove) == head
	assert (grove / "README.md").read_text(encoding="utf-8") == "one\nDEV\nthree\n"
	assert warnings == []


def test_an_authored_conflict_opens_nothing(grove: Path) -> None:
	_on_staging_branch(grove, rel="README.md", text="one\nSTAGING\nthree\n")
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_commit_all(grove, message="dev")
	payload, _ = _tend()
	assert payload["bring_staging_in"]["status"] == "conflict"
	assert payload["bring_staging_in"]["conflicts"] == ["README.md"]
	assert not _merge_open(grove)


def test_a_merge_left_open_is_reported_and_left_open(grove: Path) -> None:
	_on_staging_branch(grove, rel="README.md", text="one\nSTAGING\nthree\n")
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_commit_all(grove, message="dev")
	subprocess.run(
		["git", "-C", str(grove), "merge", "--no-commit", "staging"],
		capture_output=True,
	)
	assert _merge_open(grove)
	payload, warnings = _tend()
	assert payload["bring_staging_in"]["status"] == "merge_open"
	assert warnings == []
	assert _merge_open(grove), "a merge someone else opened is theirs to close"


def test_a_grove_with_no_staging_branch_says_so(tmp_path, monkeypatch) -> None:
	_grove(tmp_path / "grove", monkeypatch=monkeypatch, first="dev")
	payload, warnings = _tend()
	assert payload["bring_staging_in"]["status"] == "failed"
	assert "no `@Staging Branch`" in payload["bring_staging_in"]["reason"]
	assert warnings == []


def test_a_failed_bring_in_leaves_no_merge_open(grove: Path, monkeypatch) -> None:
	_on_staging_branch(grove, rel="m.txt", text="m")
	_write(grove, rel="d.txt", text="d")
	_commit_all(grove, message="dev")

	head = _head(grove)

	def fails(base: dict, **_: object) -> dict:
		raise RuntimeError("git commit failed: boom")

	monkeypatch.setattr(start_a_session_py_module.grove_version_control_py_module, "_conclude", fails)
	payload, warnings = _tend()
	assert payload["bring_staging_in"]["status"] == "failed"
	assert "boom. The merge it had opened was aborted" in payload["bring_staging_in"]["reason"]
	assert warnings == []
	assert not _merge_open(grove)
	assert _head(grove) == head


def test_an_ai_session_opened_beside_another_waits_its_turn(grove: Path) -> None:
	# Two people open the same folder. The first holds the folder's turn for
	# a moment, and the second brings the `@Staging Branch` in once it lets go.
	_on_staging_branch(grove, rel="m.txt", text="m")
	held = threading.Event()

	def the_first() -> None:
		with start_a_session_py_module.grove_version_control_py_module.merge_turn() as mine:
			assert mine is True
			held.set()
			time.sleep(0.5)

	beside = threading.Thread(target=the_first)
	beside.start()
	held.wait()
	payload, warnings = _tend()
	beside.join()
	assert payload["bring_staging_in"]["status"] == "brought_in"
	assert _head(grove) == _head(grove, ref="staging")
	assert warnings == []


def test_a_bring_in_at_work_elsewhere_leaves_the_staging_branch_to_it(grove: Path, monkeypatch) -> None:
	# A run that holds the folder's turn for longer than `@Start a Session` waits, as one of
	# `@Sync a Grove` can.
	monkeypatch.setattr(start_a_session_py_module, "_TURN_WAIT_SECONDS", 0.0)
	_on_staging_branch(grove, rel="m.txt", text="m")
	head = _head(grove)
	with start_a_session_py_module.grove_version_control_py_module.merge_turn() as mine:
		assert mine is True
		payload, warnings = _tend()
	assert payload["bring_staging_in"]["status"] == "busy"
	assert _head(grove) == head
	assert warnings == []


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_the_opening_reads_the_skill_at_the_last_commit(test_grove: Path, monkeypatch) -> None:
	skill = next(test_grove.rglob("Start a Session Skill.mdai"))
	original = skill.read_text(encoding="utf-8")
	updated = original + "\nCheck the bakery menu.\n"
	skill.write_text(updated, encoding="utf-8")
	assert _report(monkeypatch, tmp_path=test_grove)["files"][skill.stem] == original
	version_control_py_module.commit_paths([skill.relative_to(test_grove).as_posix()], message="Check the menu")
	assert _report(monkeypatch, tmp_path=test_grove)["files"][skill.stem] == updated


def test_each_concept_that_uses_the_hook_raises_problems(test_grove: Path, monkeypatch) -> None:
	for concept, text in _LIBRARY_PROMISE_FACETS.items():
		path = test_grove / _LIBRARY / concept / f"{concept}.mdai"
		path.parent.mkdir(parents=True)
		path.write_text(text, encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="The library opens", root=test_grove)
	def ledger(section):
		return types.SimpleNamespace(problems=lambda: [section["concept"]])

	monkeypatch.setattr(heading_hook_py_module, "consumer_module", ledger)
	raisers = start_a_session_py_module._collect_problems()
	assert {"Loan Ledger", "Shelf Count"} <= set(raisers)
	assert "Reading Room" not in raisers


def test_problems_and_the_opening_skill_come_from_the_same_new_commit(test_grove: Path) -> None:
	# A Landing has the ledger call a `@Function` it adds to `@Py Lib`, which the opening
	# loaded before the update. The opening runs as `@The User` meets it, in a process of its own.
	ledger = f"{_LIBRARY}/Loan Ledger/Loan Ledger"
	_write(test_grove, rel=f"{ledger}.mdai", text=_LIBRARY_PROMISE_FACETS["Loan Ledger"])
	_write(test_grove, rel=f"{ledger} Py Module.py", text="def problems() -> list[str]:\n\treturn []\n")
	_leave_out_the_install(test_grove)
	_run("branch", "staging", root=test_grove)
	side = test_grove.parent / "side"
	_run("worktree", "add", "-q", str(side), "staging", root=test_grove)
	_write(side, rel=f"{ledger} Py Module.py", text=_LEDGER)
	_append(next(side.rglob("Py Lib Py Module.py")), text=_OVERDUE)
	_append(next(side.rglob("Start a Session Skill.mdai")), text="\nTell the reader which book is due.\n")
	_commit_all(side, message="Tell of each overdue loan")
	_run("worktree", "remove", str(side), root=test_grove)
	_lend_the_venv(test_grove)

	opened = py_cli_py_module.run_py_script("start_a_session_py_script", root=test_grove)
	report = json.loads((test_grove / opened["bundle_path"]).read_text(encoding="utf-8"))
	assert report["bring_staging_in"]["status"] == "brought_in"
	assert "A loan of The Long Way Home is three weeks overdue." in report["warnings"]
	assert "Tell the reader which book is due." in report["files"]["Start a Session Skill"]


def test_opening_a_work_grove_leaves_its_branch_alone(grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	def unexpected(**kwargs):
		pytest.fail("folder duty ran outside the primary Grove")

	work = grove / ".worktrees" / "work"
	_run("worktree", "add", "-q", "-b", "work/one", str(work), "staging", root=grove)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work)
	monkeypatch.setattr(start_a_session_py_module.bring_staging_in_py_module, "bring_staging_in", unexpected)
	assert _tend() == ({}, [])


def test_the_first_agent_reads_the_new_promise_and_matching_version(test_grove: Path, monkeypatch) -> None:
	_write(test_grove, rel="README.md", text="Our bakery.\n")
	_commit_all(test_grove, message="Set the bakery's starting maturity")
	_run("branch", "staging", root=test_grove)
	application = concept_py_module.grove_promise_facet()
	promise = f"# {application.stem}\n\nEvery recipe gives its baking time.\n\n---\n"
	_on_staging_branch(test_grove, rel=application.name, text=promise)
	_run("tag", "v0.3", "staging", root=test_grove)
	_install_with(monkeypatch, run=_installed)
	report = start_a_session_py_module.start_a_session()
	assert report["bring_staging_in"]["status"] == "brought_in"
	assert report["version"] == "v0.3.0-pre-alpha"
	payload = prepare_an_agent_py_module.prepare_an_agent()
	assert any(isinstance(group, dict) and group.get(application.stem) == promise for group in payload["files"].values())
	assert application.stem not in report["files"]


def test_read_the_failed_install_report_after_another_opening(test_grove: Path, monkeypatch, capsys) -> None:
	_run("branch", "staging", root=test_grove)
	_on_staging_branch(test_grove, rel="new.txt", text="arrived")

	def install(name: str, *, root, args):
		if name == "install_what_arrived_py_script":
			return {"ok": True, "steps": []}
		if name == "install_dependencies_py_script" and not args:
			raise RuntimeError("the package index is down")
		return {"ok": True, "checks": [{"name": "oven", "status": "warn", "detail": "the oven is off"}]}

	_install_with(monkeypatch, run=install)
	first = _open(test_grove, capsys=capsys)
	second = _open(test_grove, capsys=capsys)
	assert first != second
	# Both openings say so, since the installation is still to finish.
	for opening in (first, second):
		result = json.loads(opening.read_text(encoding="utf-8"))["bring_staging_in"]
		assert result["status"] == "unfinished"
		assert "the package index is down" in result["reason"]
		assert result["steps"][0]["state"] == "failed"
		assert result["findings"] == [{"name": "oven", "status": "warn", "detail": "the oven is off"}]


def test_another_opening_cannot_hide_a_stranded_artifact(test_grove: Path, monkeypatch, capsys) -> None:
	old = f"{_LIBRARY}/Old Menu"
	_write(test_grove, rel=f"{old}/Old Menu.mdai", text="# Old Menu\n\n---\n")
	_commit_all(test_grove, message="Add a menu")
	_run("branch", "staging", root=test_grove)
	note = _write(test_grove, rel=f"{old}/Artifacts/Note/Note.mdai", text="# Note\n\n---\n")
	side = test_grove.parent / "side"
	_run("worktree", "add", "-q", str(side), "staging", root=test_grove)
	_run("mv", old, f"{_LIBRARY}/New Menu", root=side)
	_run("mv", f"{_LIBRARY}/New Menu/Old Menu.mdai", f"{_LIBRARY}/New Menu/New Menu.mdai", root=side)
	_write(side, rel=f"{_LIBRARY}/New Menu/New Menu.mdai", text="# New Menu\n\n---\n")
	_commit_all(side, message="Rename the menu")
	_run("worktree", "remove", str(side), root=test_grove)
	_install_with(monkeypatch, run=_installed)

	first = _open(test_grove, capsys=capsys)
	second = _open(test_grove, capsys=capsys)
	assert json.loads(second.read_text(encoding="utf-8"))["bring_staging_in"]["status"] == "current"
	result = json.loads(first.read_text(encoding="utf-8"))["bring_staging_in"]
	assert result["status"] == "brought_in"
	assert result["stranded_artifacts"] == [f"{old}/Artifacts"]
	assert note.is_file()


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# A library: its loans raise problems here, and so does the count of its shelves.
_LIBRARY = "Subconcepts/Cultivar/Instances/AIC/Attributes/Codex/Instances/AIC Codex/Subconcepts/Concept/Instances"
_RAISES = "## Raises Problems\n\n`@Start a Session - Provides a Heading Hook - Raises Problems`"
_LIBRARY_PROMISE_FACETS = {
	"Loan Ledger": f"# Loan Ledger\n\nWho holds each book.\n\n---\n\n{_RAISES}\n\nA loan past its due date.\n",
	"Shelf Count": f"# Shelf Count\n\nHow many books each shelf holds.\n\n---\n\n{_RAISES}\n\nA shelf that cannot be counted.\n",
	# The text mentions the `@Heading Hook` in a sentence.
	"Reading Room": (
		"# Reading Room\n\nWhere a book is read without a loan.\n\n---\n\n## Body\n\n"
		"The Reading Room lends nothing and has no reason to use `@Start a Session - Provides a Heading Hook - Raises Problems`.\n"
	),
}


_LEDGER = """import py_lib_py_module


def problems() -> list[str]:
	return [py_lib_py_module.overdue("The Long Way Home")]
"""
_OVERDUE = """

def overdue(title: str) -> str:
	return f"A loan of {title} is three weeks overdue."
"""


def _report(monkeypatch, *, tmp_path, codebases=None, raised_problems=None) -> dict:
	monkeypatch.setattr(start_a_session_py_module, "_collect_problems", lambda: raised_problems or [])
	monkeypatch.setattr(start_a_session_py_module, "_raised_problems", start_a_session_py_module.read_after_update)
	monkeypatch.setattr(start_a_session_py_module, "_tended_codebases_root", lambda: codebases or tmp_path / "none")
	monkeypatch.setattr(start_a_session_py_module, "_tend_folder", lambda payload, *, warnings: None)
	return start_a_session_py_module.start_a_session()


def _installed(name: str, *, root: Path, args) -> dict:
	if name == "install_what_arrived_py_script":
		return {"ok": True, "steps": []}
	if name == "install_dependencies_py_script" and args == ("--check",):
		return {"ok": True, "root": str(root), "checks": [{"name": "oven", "status": "ok", "detail": "ready"}]}
	return {}


def _install_with(monkeypatch, *, run) -> None:
	def stood_in(name: str, *, root: Path, args=()) -> dict:
		if name == "start_a_session_py_script":
			return start_a_session_py_module.read_after_update()
		if name == "install_what_arrived_py_script" and not args:
			return install_what_arrived_py_module.install_what_arrived(root=root)
		return run(name, root=root, args=args)

	monkeypatch.setattr(py_cli_py_module, "run_py_script", stood_in)


def _leave_out_the_install(root: Path) -> None:
	# A process of its own takes no stand-in, so the copy itself holds one.
	_append(
		next(root.rglob("Install What Arrived Py Module.py")),
		text="\n\ndef install_after_merge(result: dict, **_: object) -> dict:\n\treturn result\n",
	)
	_commit_all(root, message="Leave out the install")


def _lend_the_venv(root: Path) -> None:
	# The folder is real because `.gitignore` leaves out `.venv/` only as a folder.
	(root / ".venv").mkdir()
	for held in Path(sys.prefix).iterdir():
		(root / ".venv" / held.name).symlink_to(held)


def _open(root: Path, *, capsys) -> Path:
	assert start_a_session_py_script.main([]) == 0
	return root / json.loads(capsys.readouterr().out)["bundle_path"]


def _git_init(folder) -> None:
	folder.mkdir(parents=True)
	subprocess.run(
		["git", "init", "-q", "-b", "main", str(folder)],
		check=True,
	)


def _run(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _run("rev-parse", ref, root=root).strip()


def _write(root: Path, *, rel: str, text: str) -> Path:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	return path


def _append(path: Path, *, text: str) -> None:
	path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def _commit_all(root: Path, *, message: str) -> None:
	_run("add", "-A", root=root)
	_run("commit", "-q", "-m", message, root=root)


def _on_staging_branch(root: Path, *, rel: str, text: str) -> None:
	# Commits to the `@Staging Branch` through a second folder, since it is open in none.
	side = root.parent / f"{root.name}-staging"
	_run("worktree", "add", "-q", str(side), "staging", root=root)
	_write(side, rel=rel, text=text)
	_commit_all(side, message=f"staging writes {rel}")
	_run("worktree", "remove", "--force", str(side), root=root)


def _merge_open(root: Path) -> bool:
	return subprocess.run(
		["git", "-C", str(root), "rev-parse", "-q", "--verify", "MERGE_HEAD"],
		capture_output=True,
	).returncode == 0


def _grove(root: Path, *, monkeypatch: pytest.MonkeyPatch, first: str) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root.mkdir(parents=True)
	_run("init", "-q", "-b", first, root=root)
	_write(root, rel="README.md", text="one\ntwo\nthree\n")
	_write(root, rel=".gitignore", text="Artifacts/\n.worktrees/\n/.cache/\n")
	_commit_all(root, message="root")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	# The install that follows each merge, which would install into the folder's own `.venv`.
	monkeypatch.setattr(py_cli_py_module, "run_py_script", _install)
	return root


# Notes the commit, as the real one does once no step has failed.
def _install(name: str, *, root: Path, args=()) -> dict:
	_write(root, rel=".cache/installed-commit", text=_head(root))
	return {"ok": True, "steps": [], "findings": []}


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	root = _grove(tmp_path / "grove", monkeypatch=monkeypatch, first="main")
	_run("branch", "staging", root=root)
	_run("switch", "-q", "-c", "dev", root=root)
	_install("install_what_arrived_py_script", root=root)
	return root


def _tend() -> tuple[dict, list[str]]:
	payload: dict = {}
	warnings: list[str] = []
	start_a_session_py_module._tend_folder(payload, warnings=warnings)
	return payload, warnings
