import json
import venv
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import create_a_grove_py_module
import py_lib_py_module
import heading_hook_py_module
import install_what_arrived_py_module
import version_control_py_module


# The `@Grove` of a bakery has just taken new work in. Each `@Py Script` its
# steps would run is stood in for, and a test reads which ones ran.

_INSTALL = "install_dependencies_py_script"
_ARRIVED = "install_what_arrived_py_script"
_CHECK = "check_a_grove_py_script"


class _Grove:
	def __init__(self) -> None:
		self.ran: list[str] = []
		self.fails: dict[str, str] = {}
		self.gives: dict[str, dict] = {_INSTALL: {"mode": "lock"}}

	def run(self, name: str, *, root: Path, args=()) -> dict:
		self.ran.append(" ".join([name, *args]))
		if name in self.fails:
			raise RuntimeError(self.fails[name])
		return self.gives.get(name, {})


@pytest.fixture
def bakery() -> _Grove:
	return _Grove()


def _arrive(bakery: _Grove, *, tmp_path: Path) -> dict:
	return install_what_arrived_py_module.install_what_arrived(root=tmp_path, run_in_grove=bakery.run)


def test_the_install_runs_first_then_each_concept_then_the_check(bakery: _Grove, tmp_path: Path) -> None:
	oven = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="done")
	bakery.gives[_ARRIVED] = {"ok": True, "steps": [oven]}
	bakery.gives[_CHECK] = {"checks": [{"name": "git", "status": "ok"}, {"name": "launcher", "status": "warn"}]}
	result = _arrive(bakery, tmp_path=tmp_path)
	assert bakery.ran == [_INSTALL, f"{_ARRIVED} --concepts", _CHECK]
	assert result["ok"] is True
	assert [step["step"] for step in result["steps"]] == ["dependencies", "oven", "check"]
	assert result["install_dependencies"] == {"mode": "lock"}
	assert result["findings"] == [{"name": "launcher", "status": "warn"}]


def test_without_consumers_the_grove_still_installs_and_checks(bakery: _Grove, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [])
	bakery.gives[_ARRIVED] = install_what_arrived_py_module.verdict(install_what_arrived_py_module.install_concepts())
	result = _arrive(bakery, tmp_path=tmp_path)
	assert result["ok"] is True
	assert [step["step"] for step in result["steps"]] == ["dependencies", "check"]


def test_a_failed_install_holds_each_concept_and_is_said(bakery: _Grove, tmp_path: Path) -> None:
	bakery.fails[_INSTALL] = "pip refused\nflour==2.0"
	result = _arrive(bakery, tmp_path=tmp_path)
	assert result["ok"] is False
	assert [(step["step"], step["state"]) for step in result["steps"]] == [
		("dependencies", "failed"), ("concepts", "held"), ("check", "done")
	]
	assert "`pycli install_dependencies_py_script` (pip refused flour==2.0)" in result["reason"]
	assert f"`pycli {_ARRIVED} --concepts`" in result["reason"]


# The work that arrived is too old to hold this `@Workflow`, or a step of its own broke.
def test_a_grove_that_cannot_run_the_concepts_says_so(bakery: _Grove, tmp_path: Path) -> None:
	bakery.fails[_ARRIVED] = "no such `@Py Script`"
	result = _arrive(bakery, tmp_path=tmp_path)
	assert result["ok"] is False
	assert "no such `@Py Script`" in result["reason"]


_BAKERY = "Subconcepts/Cultivar/Instances/AIC/Attributes/Codex/Instances/AIC Codex/Subconcepts/Concept/Instances"
_ARRIVAL_HOOK = "`@Install What Arrived - Provides a Heading Hook - Runs When Work Arrives`"


def test_a_section_on_the_spec_offers_work_but_a_mention_does_not(test_grove: Path, monkeypatch) -> None:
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


def test_a_concept_that_raises_holds_up_no_other(monkeypatch: pytest.MonkeyPatch) -> None:
	done = install_what_arrived_py_module.step("shelf", command_line="pycli stock", state="done")

	def broken() -> list[dict]:
		raise ValueError("the oven is cold")

	modules = {
		"Oven Arrival": SimpleNamespace(install=broken),
		"Shelf Arrival": SimpleNamespace(install=lambda: [done]),
	}
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [{"concept": name} for name in modules])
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

	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [{"concept": "Oven Arrival"}])
	monkeypatch.setattr(heading_hook_py_module, "consumer_module", lambda section: SimpleNamespace(install=broken))
	(failed,) = install_what_arrived_py_module.install_concepts()
	reason = failed["reason"]
	assert len(message) > 400 and len(reason) <= 400 + len(" ... ")
	assert reason.startswith("Could not save Subconcepts/Bakery/Oven")
	assert reason.endswith("Tray 3.mdai: Author identity unknown")
	assert " ... " in reason
	assert install_what_arrived_py_module.said(RuntimeError(message)) == reason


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
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook: [{"concept": name} for name in modules])
	monkeypatch.setattr(heading_hook_py_module, "consumer_module", lambda section: modules[section["concept"]])
	result = install_what_arrived_py_module.verdict(install_what_arrived_py_module.install_concepts())
	assert not result["ok"]
	failed, other = result["steps"]
	assert (failed["step"], failed["state"]) == ("Oven Arrival", "failed")
	assert problem in failed["reason"]
	assert other == done
	json.dumps(result)


def test_a_failed_search_leaves_a_step_and_the_final_check_still_runs(bakery: _Grove, tmp_path: Path, monkeypatch) -> None:
	def unavailable(hook):
		raise OSError("cannot list files")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	bakery.gives[_ARRIVED] = install_what_arrived_py_module.verdict(install_what_arrived_py_module.install_concepts())
	result = _arrive(bakery, tmp_path=tmp_path)
	assert bakery.ran[-1] == _CHECK
	assert not result["ok"]
	assert result["steps"][1]["step"] == _ARRIVAL_HOOK
	assert "cannot list files" in result["reason"]


def test_each_consumer_offers_install() -> None:
	for section in heading_hook_py_module.collect(_ARRIVAL_HOOK):
		assert callable(heading_hook_py_module.consumer_module(section).install)


def test_each_step_after_a_merge_runs_the_code_that_arrived(test_grove: Path, monkeypatch) -> None:
	source = py_lib_py_module.CommittedFiles()
	venv.EnvBuilder(symlinks=True).create(test_grove / ".venv")
	scripts = [source.named(f"{name} Py Script.py") for name in ("Install Dependencies", "Install What Arrived", "Check a Grove")]
	for script in scripts:
		script.write_text(
			"import json, sys, py_bootstrap\n"
			"print(json.dumps(dict(commit=py_bootstrap.CALL_COMMIT, args=sys.argv[1:])))\n",
			encoding="utf-8",
		)
	arrived = version_control_py_module.commit_paths(
		[py_lib_py_module.grove_path(script) for script in scripts], message="Bring in the new steps",
	)
	for script in scripts:
		script.write_text('raise AssertionError("draft")\n', encoding="utf-8")
	(test_grove / "py_entry.py").unlink()
	monkeypatch.setattr(py_bootstrap, "CALL_COMMIT", source.commit)
	seen = []

	def run(name, **kwargs):
		report = create_a_grove_py_module.run_py_script(name, **kwargs)
		seen.append((name, report["commit"], report["args"]))
		return report

	result = install_what_arrived_py_module.install_after_merge({"ok": True, "status": "brought_in"}, run_in_grove=run)
	assert result["ok"]
	assert seen == [(_INSTALL, arrived, []), (_ARRIVED, arrived, ["--concepts"]), (_CHECK, arrived, [])]
	assert py_lib_py_module.CommittedFiles().commit == source.commit
	assert not any((test_grove / ".cache/pycli").iterdir())


def test_a_merge_that_brought_nothing_in_is_returned_as_it_is(bakery: _Grove, tmp_path: Path) -> None:
	result = {"ok": False, "status": "conflict"}
	assert install_what_arrived_py_module.install_after_merge(result, root=tmp_path, run_in_grove=bakery.run) is result
	assert bakery.ran == []
