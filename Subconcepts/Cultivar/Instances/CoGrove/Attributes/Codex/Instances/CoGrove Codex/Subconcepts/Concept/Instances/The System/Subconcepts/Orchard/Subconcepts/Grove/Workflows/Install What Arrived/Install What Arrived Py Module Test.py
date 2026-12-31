import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import py_cli_py_module
import py_lib_py_module
import heading_hook_py_module
import install_what_arrived_py_module
import install_what_arrived_py_script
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
		self.fails: dict[str, str] = {}
		self.gives: dict[str, dict] = {
			_INSTALL: {"changed": [".venv"]},
			_ARRIVED: {"ok": True, "steps": []},
			_CHECK: {"ok": True, "checks": [{"name": "git", "status": "ok", "detail": "ready"}]},
		}

	def run_py_script(self, name: str, *, root: Path, args=()) -> dict:
		self.ran.append(" ".join([name, *args]))
		if name == _INSTALL and args:
			name = self.ran[-1]
		if name in self.fails:
			raise RuntimeError(self.fails[name])
		return self.gives.get(name, {})


@pytest.fixture
def bakery(monkeypatch: pytest.MonkeyPatch) -> _Grove:
	grove = _Grove()
	monkeypatch.setattr(py_cli_py_module, "run_py_script", grove.run_py_script)
	return grove


def test_the_packages_come_before_the_steps_that_use_them(bakery: _Grove, tmp_path: Path) -> None:
	oven = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="done")
	bakery.gives[_ARRIVED] = {"ok": True, "steps": [oven]}
	warning = {"name": "launcher", "status": "warn", "detail": "cannot check"}
	bakery.gives[_CHECK]["checks"].append(warning)
	result = install_what_arrived_py_module.install_what_arrived(root=tmp_path)
	assert bakery.ran == [_INSTALL, _CONCEPTS, _CHECK]
	assert result["ok"] is True
	assert [step["step"] for step in result["steps"]] == ["dependencies", "oven", "check"]
	assert result["install_dependencies"] == {"changed": [".venv"]}
	assert result["findings"] == [warning]


def test_the_steps_can_finish_while_the_final_check_still_fails(bakery: _Grove, tmp_path: Path) -> None:
	missing = {"name": "ide extensions", "status": "fail", "detail": "missing reader.tool"}
	bakery.gives[_CHECK] = {"ok": False, "checks": [missing]}
	result = install_what_arrived_py_module.install_what_arrived(root=tmp_path)
	assert result["ok"] and not result["check"]["ok"]
	assert result["findings"] == [missing]


@pytest.mark.parametrize("report", [
	{}, {"ok": True, "checks": []}, {"ok": True, "checks": [{}]},
	{"ok": True, "checks": [{"name": "oven", "status": "cold", "detail": ""}]},
	{"ok": True, "checks": [{"name": "oven", "status": "fail", "detail": "cold"}]},
	{"ok": True, "checks": [{"name": "oven", "status": "ok", "detail": ""}] * 2},
])
def test_losing_the_report_is_a_failed_step(bakery: _Grove, tmp_path: Path, report: dict) -> None:
	bakery.gives[_CHECK] = report
	result = install_what_arrived_py_module.install_what_arrived(root=tmp_path)
	assert not result["ok"] and result["check"] is None
	assert result["steps"][-1]["state"] == "failed"
	assert f"retry `pycli {_ARRIVED}`" in result["reason"]


# The packages are in place, and only the oven is left to heat.
def test_the_concepts_are_run_without_installing_again(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	oven = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="done")
	monkeypatch.setattr(install_what_arrived_py_module, "install_concepts", lambda: [oven])
	monkeypatch.setattr(install_what_arrived_py_module, "install_what_arrived", lambda: pytest.fail("installed again"))
	assert install_what_arrived_py_script.main(["--concepts"]) == 0
	assert json.loads(capsys.readouterr().out) == {"ok": True, "steps": [oven]}


def test_without_consumers_the_grove_still_installs_and_checks(bakery: _Grove, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [])
	bakery.gives[_ARRIVED] = install_what_arrived_py_module.verdict(install_what_arrived_py_module.install_concepts())
	result = install_what_arrived_py_module.install_what_arrived(root=tmp_path)
	assert result["ok"] is True
	assert [step["step"] for step in result["steps"]] == ["dependencies", "check"]


def test_a_failed_install_holds_each_concept_and_is_said(bakery: _Grove, tmp_path: Path) -> None:
	bakery.fails[_INSTALL] = "pip refused\nflour==2.0"
	result = install_what_arrived_py_module.install_what_arrived(root=tmp_path)
	assert result["ok"] is False
	assert [(step["step"], step["state"]) for step in result["steps"]] == [
		("dependencies", "failed"), ("concepts", "held"), ("check", "done")
	]
	assert "`pycli install_dependencies_py_script` (pip refused flour==2.0)" in result["reason"]
	assert f"`pycli {_CONCEPTS}`" in result["reason"]


# The work that arrived is too old to hold this `@Workflow`, or a step of its own broke.
def test_a_grove_that_cannot_run_the_concepts_says_so(bakery: _Grove, tmp_path: Path) -> None:
	bakery.fails[_ARRIVED] = "no such `@Py Script`"
	result = install_what_arrived_py_module.install_what_arrived(root=tmp_path)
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


def test_a_concept_that_raises_holds_up_no_other(monkeypatch: pytest.MonkeyPatch) -> None:
	done = install_what_arrived_py_module.step("shelf", command_line="pycli stock", state="done")

	def broken() -> list[dict]:
		raise ValueError("the oven is cold")

	modules = {
		"Oven Arrival": SimpleNamespace(install=broken),
		"Shelf Arrival": SimpleNamespace(install=lambda: [done]),
	}
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [{"concept": name} for name in modules])
	monkeypatch.setattr(heading_hook_py_module, "consumer_module", lambda section: modules[section["concept"]])
	failed, other = install_what_arrived_py_module.install_concepts()
	assert (failed["step"], failed["state"], failed["reason"]) == ("Oven Arrival", "failed", "the oven is cold")
	assert other == done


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


def test_a_failed_search_leaves_a_step_and_the_final_check_still_runs(bakery: _Grove, tmp_path: Path, monkeypatch) -> None:
	def unavailable(hook, **_):
		raise OSError("cannot list files")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	bakery.gives[_ARRIVED] = install_what_arrived_py_module.verdict(install_what_arrived_py_module.install_concepts())
	result = install_what_arrived_py_module.install_what_arrived(root=tmp_path)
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
	result = install_what_arrived_py_module.install_after_merge({"ok": True, "status": "brought_in"})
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
	result = install_what_arrived_py_module.install_after_merge({"ok": True, "status": "brought_in"})
	assert result["status"] == "unfinished" and not result["ok"]
	assert "pycli heat" in result["reason"]
	assert result["steps"] == [held] and result["findings"] == [finding] and result["artifacts_wanted"] == wanted
	assert bakery.ran == [_ARRIVED]


@pytest.mark.parametrize("report", [
	{},
	{"ok": False, "steps": [], "findings": []},
	{"ok": True, "steps": [{}], "findings": []},
	{"ok": True, "steps": {}, "findings": []},
	{"ok": True, "steps": [], "findings": [{}]},
])
def test_an_incomplete_report_names_the_installation_to_retry(bakery: _Grove, tmp_path: Path, report: dict) -> None:
	bakery.gives[_ARRIVED] = report
	result = install_what_arrived_py_module.install_in_updated_grove(root=tmp_path)
	assert not result["ok"] and result["findings"] == []
	assert result["steps"][0]["state"] == "failed"
	assert f"`pycli {_ARRIVED}`" in result["reason"] and "incomplete report" in result["reason"]


def test_a_merge_that_brought_nothing_in_is_returned_as_it_is(bakery: _Grove, tmp_path: Path) -> None:
	result = {"ok": False, "status": "conflict"}
	assert install_what_arrived_py_module.install_after_merge(result, root=tmp_path) is result
	assert bakery.ran == []
