import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import grove_version_control_py_module
import py_cli_py_module
import py_lib_py_module
import heading_hook_py_module
import install_what_arrived_py_module
import install_what_arrived_py_script
import stub_artifacts_py_module
import version_control_py_module


# The `@Grove` of a bakery has just taken new work in. Each `@Py Script` its
# steps would run is stood in for, and a test reads which ones ran.

_INSTALL = "install_dependencies_py_script"
_ARRIVED = "install_what_arrived_py_script"
_CHECK = f"{_INSTALL} --check"
_CONCEPTS = f"{_ARRIVED} --concepts"


class _Grove:
	def __init__(self) -> None:
		self.ran: list[str] = []
		self.folders: set[Path] = set()
		self.fails: dict[str, str] = {}
		self.gives: dict[str, dict] = {
			_INSTALL: {"changed": [".venv"]},
			_ARRIVED: {"ok": True, "steps": [], "findings": []},
			_CHECK: {"ok": True, "checks": [{"name": "git", "status": "ok", "detail": "ready"}]},
		}

	def run_py_script(self, name: str, *, root: Path, args=()) -> dict:
		self.ran.append(" ".join([name, *args]))
		self.folders.add(root)
		if name == _INSTALL and args:
			name = self.ran[-1]
		if name in self.fails:
			raise RuntimeError(self.fails[name])
		return self.gives.get(name, {})


@pytest.fixture
def bakery(monkeypatch: pytest.MonkeyPatch, test_grove: Path) -> _Grove:
	grove = _Grove()
	monkeypatch.setattr(py_cli_py_module, "run_py_script", grove.run_py_script)
	return grove


def test_the_packages_come_before_the_steps_that_use_them(bakery: _Grove) -> None:
	oven = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="done")
	bakery.gives[_ARRIVED] = {"ok": True, "steps": [oven]}
	warning = {"name": "launcher", "status": "warn", "detail": "cannot check"}
	bakery.gives[_CHECK]["checks"].append(warning)
	result = install_what_arrived_py_module.install_what_arrived()
	assert bakery.ran == [_INSTALL, _CONCEPTS, _CHECK]
	assert result["ok"] is True
	assert [step["step"] for step in result["steps"]] == ["dependencies", "oven", "check"]
	assert result["install_dependencies"] == {"changed": [".venv"]}
	assert result["findings"] == [warning]


def test_the_steps_can_finish_while_the_final_check_still_fails(bakery: _Grove) -> None:
	missing = {"name": "ide extensions", "status": "fail", "detail": "missing reader.tool"}
	bakery.gives[_CHECK] = {"ok": False, "checks": [missing]}
	result = install_what_arrived_py_module.install_what_arrived()
	assert result["ok"] and not result["check"]["ok"]
	assert result["findings"] == [missing]


@pytest.mark.parametrize("report", [
	{}, {"ok": True, "checks": []}, {"ok": True, "checks": [{}]},
	{"ok": True, "checks": [{"name": "oven", "status": "cold", "detail": ""}]},
	{"ok": True, "checks": [{"name": "oven", "status": "fail", "detail": "cold"}]},
	{"ok": True, "checks": [{"name": "oven", "status": "ok", "detail": ""}] * 2},
])
def test_losing_the_report_is_a_failed_step(bakery: _Grove, report: dict) -> None:
	bakery.gives[_CHECK] = report
	result = install_what_arrived_py_module.install_what_arrived()
	assert not result["ok"] and result["check"] is None
	assert result["steps"][-1]["state"] == "failed"
	assert f'run `pycli -C "{py_bootstrap.GROVE_FOLDER_ROOT}" {_ARRIVED}`' in result["reason"]


# The packages are in place, and only the oven is left to heat.
def test_the_concepts_are_run_without_installing_again(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	oven = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="done")
	monkeypatch.setattr(install_what_arrived_py_module, "install_concepts", lambda: [oven])
	monkeypatch.setattr(install_what_arrived_py_module, "install_what_arrived", lambda: pytest.fail("installed again"))
	assert install_what_arrived_py_script.main(["--concepts"]) == 0
	assert json.loads(capsys.readouterr().out) == {"ok": True, "steps": [oven]}


def test_without_consumers_the_grove_still_installs_and_checks(bakery: _Grove, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [])
	bakery.gives[_ARRIVED] = install_what_arrived_py_module.verdict(install_what_arrived_py_module.install_concepts())
	result = install_what_arrived_py_module.install_what_arrived()
	assert result["ok"] is True
	assert [step["step"] for step in result["steps"]] == ["dependencies", "check"]


def test_a_failed_install_holds_each_concept_and_is_said(bakery: _Grove) -> None:
	bakery.fails[_INSTALL] = "pip refused\nflour==2.0"
	result = install_what_arrived_py_module.install_what_arrived()
	assert result["ok"] is False
	assert [(step["step"], step["state"]) for step in result["steps"]] == [
		("dependencies", "failed"), ("concepts", "held"), ("check", "done")
	]
	assert "`pycli install_dependencies_py_script` (pip refused flour==2.0)" in result["reason"]
	assert f"`pycli {_CONCEPTS}`" in result["reason"]


# The work that arrived is too old to hold this `@Workflow`, or a step of its own broke.
def test_a_grove_that_cannot_run_the_concepts_says_so(bakery: _Grove) -> None:
	bakery.fails[_ARRIVED] = "no such `@Py Script`"
	result = install_what_arrived_py_module.install_what_arrived()
	assert result["ok"] is False
	assert "no such `@Py Script`" in result["reason"]


_BAKERY = "Subconcepts/Cultivar/Instances/AIC/Attributes/Codex/Instances/AIC Codex/Subconcepts/Concept/Instances"
_ARRIVAL_HOOK = "`@Install What Arrived - Provides a Heading Hook - Runs When Work Arrives`"


def test_a_section_on_the_promise_facet_offers_work_but_a_mention_does_not(test_grove: Path, monkeypatch) -> None:
	for concept, text in {
		"Bakery Oven": f"## Runs When Work Arrives\n\n{_ARRIVAL_HOOK}\n\nHeat the oven.\n",
		"Bakery Counter": f"## Orders\n\nThe oven uses {_ARRIVAL_HOOK}.\n",
	}.items():
		path = test_grove / _BAKERY / concept / f"{concept}.mdai"
		path.parent.mkdir(parents=True)
		path.write_text(f"# {concept}\n\n---\n\n{text}", encoding="utf-8")
	version_control_py_module.commit_paths(["."], message="Open the bakery", root=test_grove)

	def equipment(section):
		return SimpleNamespace(install=lambda: [install_what_arrived_py_module.step(section["concept"], command_line="pycli heat", state="done")])

	monkeypatch.setattr(heading_hook_py_module, "consumer_module", equipment)
	steps = install_what_arrived_py_module.install_concepts()
	assert install_what_arrived_py_module.verdict(steps)["ok"]
	installers = [taken["step"] for taken in steps]
	assert "Bakery Oven" in installers
	assert "Bakery Counter" not in installers


def test_each_update_names_the_artifacts_a_grove_lacks(bakery: _Grove, test_grove: Path) -> None:
	template = f"{_BAKERY}/Bread List/Bread List File Template.mdai"
	path = test_grove / template
	path.parent.mkdir(parents=True)
	path.write_text(
		"# Bread List File Template\n\n---\n\n## Format\n\n```\n# Bread List Artifact\n\n---\n```\n", encoding="utf-8"
	)
	version_control_py_module.commit_paths([template], message="Keep a list of breads")
	wanted = install_what_arrived_py_module.install_what_arrived()["artifacts_wanted"]
	assert f"{_BAKERY}/Bread List/Artifacts/Bread List Artifact/Bread List Artifact.mdai" in wanted
	# Without its format, nobody can say what the template asks for.
	path.write_text("# Bread List File Template\n", encoding="utf-8")
	version_control_py_module.commit_paths([template], message="Lose the format")
	bakery.gives[_ARRIVED] = install_what_arrived_py_module.install_what_arrived()
	result = install_what_arrived_py_module.install_after_merge(_update("brought_in"))
	assert result["artifacts_wanted"] == [] and "Format" in result["artifacts_error"]


# The oven names every file it could not save, and the cause comes last. The
# reason is cut in the middle, so it still says what failed and why.
def test_a_long_reason_keeps_its_start_and_its_cause(monkeypatch: pytest.MonkeyPatch) -> None:
	paths = ", ".join(f"Subconcepts/Bakery/{'Oven ' * 30}/Artifacts/Tray {number}.mdai" for number in range(4))
	message = f"Could not save {paths}: Author identity unknown"

	def broken() -> list[dict]:
		raise RuntimeError(message)

	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [{"concept": "Oven Arrival"}])
	monkeypatch.setattr(heading_hook_py_module, "consumer_module", lambda section: SimpleNamespace(install=broken))
	(failed,) = install_what_arrived_py_module.install_concepts()
	reason = failed["reason"]
	assert len(message) > 400 and len(reason) <= 400 + len(" ... ")
	assert reason.startswith("Could not save Subconcepts/Bakery/Oven")
	assert reason.endswith("Tray 3.mdai: Author identity unknown")
	assert " ... " in reason


# A broken report from the oven cannot keep the shelf out of the installation report.
@pytest.mark.parametrize(("bad", "problem"), [
	({}, "step"),
	({"step": "oven", "command_line": "heat", "state": "cold"}, "state"),
	({"step": "oven", "command_line": "heat", "state": "failed"}, "reason"),
	({"step": "oven", "command_line": "heat", "state": "held"}, "reason"),
	({"step": "oven", "command_line": "heat", "state": "done", "extra": object()}, "JSON"),
])
def test_a_bad_step_names_its_source_and_the_other_steps_reach_the_caller(monkeypatch, bad: dict, problem: str) -> None:
	done = install_what_arrived_py_module.step("shelf", command_line="pycli stock", state="done")
	modules = {
		"Oven Arrival": SimpleNamespace(install=lambda: [bad]),
		"Shelf Arrival": SimpleNamespace(install=lambda: [done]),
	}
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [{"concept": name} for name in modules])
	monkeypatch.setattr(heading_hook_py_module, "consumer_module", lambda section: modules[section["concept"]])
	result = install_what_arrived_py_module.verdict(install_what_arrived_py_module.install_concepts())
	assert not result["ok"]
	failed, other = result["steps"]
	assert (failed["step"], failed["state"]) == ("Oven Arrival", "failed")
	assert problem in failed["reason"]
	assert other == done
	json.dumps(result)


def test_a_failed_search_leaves_a_step_and_the_final_check_still_runs(bakery: _Grove, monkeypatch) -> None:
	def unavailable(hook, **_):
		raise OSError("cannot list files")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	bakery.gives[_ARRIVED] = install_what_arrived_py_module.verdict(install_what_arrived_py_module.install_concepts())
	result = install_what_arrived_py_module.install_what_arrived()
	assert bakery.ran[-1] == _CHECK
	assert not result["ok"]
	assert result["steps"][1]["step"] == _ARRIVAL_HOOK
	assert "cannot list files" in result["reason"]


def test_each_consumer_offers_install() -> None:
	for section in heading_hook_py_module.collect(_ARRIVAL_HOOK):
		assert callable(heading_hook_py_module.consumer_module(section).install)


def test_the_commit_that_arrived_chooses_the_steps_and_their_arguments(test_grove: Path, monkeypatch) -> None:
	source = py_lib_py_module.CommittedFiles()
	# No environment yet. The first step creates it, and the next one uses a
	# flag the earlier commit knows nothing about.
	assert not (test_grove / ".venv").exists()
	scripts = {
		"Install Dependencies": (
			"import json, sys, venv, py_bootstrap\n"
			"if sys.argv[1:] == ['--check']:\n"
			"    checks = [dict(name='oven', status='ok', detail='hot')]\n"
			"    print(json.dumps(dict(commit=py_bootstrap.CALL_COMMIT, ok=True, checks=checks)))\n"
			"else:\n"
			"    assert not sys.argv[1:]\n"
			"    venv.EnvBuilder(symlinks=True).create(py_bootstrap.GROVE_FOLDER_ROOT / '.venv')\n"
			"    print(json.dumps(dict(commit=py_bootstrap.CALL_COMMIT)))\n"
		),
		"Install What Arrived": (
			"import json, sys, py_bootstrap, install_what_arrived_py_module as install\n"
			"if sys.argv[1:] == ['--ovens']:\n"
			"    oven = install.step('oven', command_line='pycli heat', state='done', commit=py_bootstrap.CALL_COMMIT)\n"
			"    print(json.dumps(install.verdict([oven])))\n"
			"else:\n"
			"    assert not sys.argv[1:]\n"
			"    install._CONCEPTS_FLAG = '--ovens'\n"
			"    print(json.dumps(install.install_what_arrived()))\n"
		),
	}
	paths = [source.named(f"{name} Py Script.py") for name in scripts]
	for path, text in zip(paths, scripts.values(), strict=True):
		path.write_text(text, encoding="utf-8")
	arrived = version_control_py_module.commit_paths(
		[py_lib_py_module.grove_path(path) for path in paths], message="Bring in the new steps",
	)
	for path in paths:
		path.write_text('raise AssertionError("draft")\n', encoding="utf-8")
	(test_grove / "py_entry.py").unlink()
	monkeypatch.setattr(py_bootstrap, "CALL_COMMIT", source.commit)
	seen = []
	run_py_script = py_cli_py_module.run_py_script

	def run(name, *, root, args):
		seen.append((name, args))
		report = run_py_script(name, root=root, args=args)
		assert report["install_dependencies"]["commit"] == report["check"]["commit"] == arrived
		return report

	monkeypatch.setattr(py_cli_py_module, "run_py_script", run)
	result = install_what_arrived_py_module.install_after_merge(_update("brought_in"))
	assert result["ok"], result
	assert seen == [(_ARRIVED, ())]
	assert result["steps"][1]["commit"] == arrived
	assert py_lib_py_module.CommittedFiles().commit == source.commit
	assert not any((test_grove / ".cache/pycli").iterdir())


def test_the_steps_the_new_installer_left_are_reported_even_when_it_exited_cleanly(bakery: _Grove, test_grove: Path) -> None:
	held = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="held", reason="no flour")
	finding = {"name": "flour", "status": "warn", "detail": "none left"}
	wanted = [f"{_BAKERY}/Bread List/Artifacts/Bread List Artifact/Bread List Artifact.mdai"]
	bakery.gives[_ARRIVED] = {
		**install_what_arrived_py_module.verdict([held]), "findings": [finding], "artifacts_wanted": wanted,
	}
	result = install_what_arrived_py_module.install_after_merge(_update("brought_in"))
	assert result["status"] == "unfinished" and not result["ok"]
	assert "pycli heat" in result["reason"]
	assert result["steps"] == [held] and result["findings"] == [finding] and result["artifacts_wanted"] == wanted
	assert bakery.ran == [_ARRIVED]


# Whoever plants stands in another folder, so the installation runs in the new one, and the line to run names it.
@pytest.mark.parametrize("report", [
	{},
	{"ok": False, "steps": [], "findings": []},
	{"ok": True, "steps": [{}], "findings": []},
	{"ok": True, "steps": {}, "findings": []},
	{"ok": True, "steps": [], "findings": [{}]},
])
def test_an_incomplete_report_says_how_to_finish(
	bakery: _Grove, test_grove: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report: dict
) -> None:
	bakery.gives[_ARRIVED] = report
	with monkeypatch.context() as patch:
		patch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
		result = install_what_arrived_py_module.install_in_updated_grove({"ok": True, "status": "planted"}, root=test_grove)
	assert bakery.folders == {test_grove}
	assert (result["ok"], result["status"], result["findings"]) == (False, "unfinished", [])
	assert result["steps"][0]["state"] == "failed"
	assert "incomplete report" in result["reason"] and f'run `pycli -C "{test_grove}" {_ARRIVED}`' in result["reason"]


def test_an_update_that_brought_nothing_in_is_returned_as_it_is(bakery: _Grove, test_grove: Path) -> None:
	# The baker's own bread needs no update to install it.
	install_what_arrived_py_module.install_what_arrived()
	_bake(test_grove, bread="rye")
	bakery.ran.clear()
	for result in (_update("conflict"), _update("current")):
		assert install_what_arrived_py_module.install_after_merge(result) is result
	assert bakery.ran == []


# The update that brought in the rye was cut off before it installed. The next
# one finds nothing new, so it installs the rye and says what the first would have.
def test_the_next_update_finishes_one_that_was_cut_off(bakery: _Grove, test_grove: Path) -> None:
	install_what_arrived_py_module.install_what_arrived()
	_deliver(test_grove, bread="rye")
	oven = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="done")
	bakery.gives[_ARRIVED] = {"ok": True, "steps": [oven], "findings": []}
	bakery.ran.clear()
	result = install_what_arrived_py_module.install_after_merge(_update("current"))
	assert (result["ok"], result["status"], _titles(result)) == (True, "brought_in", ["Deliver rye"])
	assert result["steps"] == [oven]
	assert bakery.ran == [_ARRIVED]


# The spelt arrives before anybody heard of the rye.
def test_an_update_that_brings_more_says_what_the_one_cut_off_brought_as_well(bakery: _Grove, test_grove: Path) -> None:
	installed = version_control_py_module.current_commit()
	install_what_arrived_py_module.install_what_arrived()
	_deliver(test_grove, bread="rye")
	was = version_control_py_module.current_commit()
	_deliver(test_grove, bread="spelt")
	merged = {**_update("brought_in"), "was": was}
	merged.update(grove_version_control_py_module.arriving(merged["commit"], head=was))
	assert _titles(merged) == ["Deliver spelt"]
	result = install_what_arrived_py_module.install_after_merge(merged)
	assert (result["was"], result["files"], _titles(result)) == (installed, 2, ["Deliver spelt", "Deliver rye"])


# The spelt would land on the baker's own bread, so this update stops before it brings anything in.
def test_an_update_that_stops_says_what_the_one_cut_off_brought_as_well(bakery: _Grove, test_grove: Path) -> None:
	installed = version_control_py_module.current_commit()
	install_what_arrived_py_module.install_what_arrived()
	_deliver(test_grove, bread="rye")
	head = version_control_py_module.current_commit()
	_deliver(test_grove, bread="spelt")
	spelt = version_control_py_module.current_commit()
	_git("reset", "-q", "--hard", head, root=test_grove)
	bakery.ran.clear()
	stopped = {**_update("conflict"), **grove_version_control_py_module.arriving(spelt, head=head)}
	assert _titles(stopped) == ["Deliver spelt"]
	result = install_what_arrived_py_module.install_after_merge(stopped)
	assert (result["status"], result["since"], _titles(result)) == ("conflict", installed, ["Deliver spelt", "Deliver rye"])
	# A merge somebody left open keeps this update from looking at anything.
	assert install_what_arrived_py_module.install_after_merge(_update("merge_open")) == _update("merge_open")
	assert bakery.ran == []


# The bakery last installed on another branch, which holds the rye already. This
# branch gets the rye only now.
def test_on_another_branch_the_account_starts_where_the_two_parted(bakery: _Grove, test_grove: Path) -> None:
	parted = version_control_py_module.current_commit()
	_git("switch", "-qc", "counter", root=test_grove)
	_deliver(test_grove, bread="rye")
	install_what_arrived_py_module.install_what_arrived()
	rye = version_control_py_module.current_commit()
	_git("switch", "-qc", "cellar", parted, root=test_grove)
	_deliver(test_grove, bread="spelt")
	was = version_control_py_module.current_commit()
	_git("merge", "-q", "-m", "Take the rye", rye, root=test_grove)
	merged = {**_update("brought_in"), "commit": rye, "was": was}
	result = install_what_arrived_py_module.install_after_merge(merged)
	assert (result["was"], result["since"], _titles(result)) == (parted, parted, ["Deliver rye"])


# A failed step can go through the next time. A step held for a person would ask
# the same question again.
def test_only_a_failed_step_leaves_the_installation_to_the_next_update(bakery: _Grove, test_grove: Path) -> None:
	installed = version_control_py_module.current_commit()
	install_what_arrived_py_module.install_what_arrived()
	_deliver(test_grove, bread="rye")
	bakery.fails[_INSTALL] = "pip refused flour==2.0"
	install_what_arrived_py_module.install_what_arrived()
	assert install_what_arrived_py_module.install_after_merge(_update("current"))["was"] == installed
	bakery.fails.clear()
	held = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="held", reason="no flour")
	bakery.gives[_ARRIVED] = install_what_arrived_py_module.verdict([held])
	assert not install_what_arrived_py_module.install_what_arrived()["ok"]
	assert install_what_arrived_py_module.install_after_merge(_update("current")) == _update("current")


# Rye and oat arrive in one update, and somebody closes the terminal during the first installation in this bakery. The next one
# fails once barley has arrived.
def test_a_first_installation_that_never_finishes_is_left_to_the_next_update(bakery: _Grove, test_grove: Path, monkeypatch) -> None:
	before = version_control_py_module.current_commit()
	_git("switch", "-qc", "mill", root=test_grove)
	_deliver(test_grove, bread="rye")
	_deliver(test_grove, bread="oat")
	_git("switch", "-q", "dev", root=test_grove)
	_git("merge", "-q", "--ff-only", "mill", root=test_grove)
	with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
		patch.setattr(py_cli_py_module, "run_py_script", _closed)
		install_what_arrived_py_module.install_what_arrived()
	_deliver(test_grove, bread="barley")
	bakery.fails[_INSTALL] = "pip refused flour==2.0"
	install_what_arrived_py_module.install_what_arrived()
	result = install_what_arrived_py_module.install_after_merge(_update("current"))
	assert (result["status"], result["was"]) == ("brought_in", before)
	assert _titles(result) == ["Deliver barley", "Deliver oat", "Deliver rye"]


# Somebody closes the terminal after the last step, before the report is out.
def test_an_installation_without_a_report_is_left_to_the_next_update(bakery: _Grove, test_grove: Path, monkeypatch) -> None:
	installed = version_control_py_module.current_commit()
	install_what_arrived_py_module.install_what_arrived()
	_deliver(test_grove, bread="rye")
	with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
		patch.setattr(stub_artifacts_py_module, "named_artifacts", _closed)
		install_what_arrived_py_module.install_what_arrived()
	assert install_what_arrived_py_module.install_after_merge(_update("current"))["was"] == installed


# The rye arrives while the oven still heats for the bread before it.
def test_what_arrives_during_an_installation_is_left_to_the_next_update(bakery: _Grove, test_grove: Path, monkeypatch) -> None:
	installed = version_control_py_module.current_commit()

	def meanwhile(name: str, *, root: Path, args=()) -> dict:
		if not bakery.ran:
			_deliver(root, bread="rye")
		return bakery.run_py_script(name, root=root, args=args)

	monkeypatch.setattr(py_cli_py_module, "run_py_script", meanwhile)
	install_what_arrived_py_module.install_what_arrived()
	assert install_what_arrived_py_module.install_after_merge(_update("current"))["was"] == installed


# A new bakery holds only the baker's own rye. Its first installation fails, and so does the one after the oat arrives. Then the
# baker sends the oat back.
def test_a_new_folder_is_installed_until_an_installation_has_finished(bakery: _Grove, test_grove: Path) -> None:
	# Git keeps this commit where it keeps the one from before a merge.
	_git("reset", "-q", root=test_grove)
	_bake(test_grove, bread="rye")
	bakery.fails[_INSTALL] = "pip refused flour==2.0"
	install_what_arrived_py_module.install_what_arrived()
	_deliver(test_grove, bread="oat")
	install_what_arrived_py_module.install_what_arrived()
	_git("reset", "-q", "--hard", "HEAD~1", root=test_grove)
	bakery.ran.clear()
	result = install_what_arrived_py_module.install_after_merge(_update("current"))
	assert (result["ok"], result["status"], result["was"], _titles(result)) == (True, "brought_in", result["head"], [])
	assert bakery.ran == [_ARRIVED]


# An older version took the rye in, and nobody can tell whether it finished, because it left no note.
def test_without_a_note_the_next_update_installs_and_names_only_what_it_brings(bakery: _Grove, test_grove: Path) -> None:
	_deliver(test_grove, bread="rye")
	result = install_what_arrived_py_module.install_after_merge(_update("current"))
	assert (result["status"], result["was"], _titles(result)) == ("brought_in", result["head"], [])


# The history that held the noted commit was taken back.
def test_a_note_that_names_no_commit_leaves_the_installation_to_the_next_update(bakery: _Grove, test_grove: Path) -> None:
	install_what_arrived_py_module.install_what_arrived()
	(test_grove / ".cache/installed-commit").write_text("0" * 40, encoding="utf-8")
	assert install_what_arrived_py_module.install_after_merge(_update("current"))["status"] == "brought_in"


# Somebody closes the terminal.
def _closed(*_, **__) -> None:
	raise KeyboardInterrupt


# What an update reports before anything is installed.
def _update(status: str) -> dict:
	head = version_control_py_module.current_commit()
	return {"ok": status in ("current", "brought_in"), "status": status, "head": head, "commit": head}


def _titles(result: dict) -> list[str]:
	return [landing["title"] for landing in result["landings"]]


def _bake(root: Path, *, bread: str) -> str:
	(root / f"{bread}.txt").write_text(bread, encoding="utf-8")
	return version_control_py_module.commit_paths([f"{bread}.txt"], message=f"Bake {bread}", root=root)


# A `@Landing` with one bread, which moves the files of the bakery and installs nothing.
def _deliver(root: Path, *, bread: str) -> None:
	_git("switch", "-qC", "delivery", root=root)
	_bake(root, bread=bread)
	_git("switch", "-q", "-", root=root)
	_git("merge", "-q", "--no-ff", "-m", f"Deliver {bread}", "delivery", root=root)


def _git(*args: str, root: Path) -> None:
	subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True, capture_output=True)
