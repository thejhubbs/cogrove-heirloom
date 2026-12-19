from pathlib import Path
from types import SimpleNamespace

import pytest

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


def test_the_install_runs_first_then_each_cultivar_then_the_check(bakery: _Grove, tmp_path: Path) -> None:
	oven = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="done")
	bakery.gives[_ARRIVED] = {"ok": True, "steps": [oven]}
	bakery.gives[_CHECK] = {"checks": [{"name": "git", "status": "ok"}, {"name": "launcher", "status": "warn"}]}
	result = _arrive(bakery, tmp_path=tmp_path)
	assert bakery.ran == [_INSTALL, f"{_ARRIVED} --cultivars", _CHECK]
	assert result["ok"] is True
	assert [step["step"] for step in result["steps"]] == ["dependencies", "oven", "check"]
	assert result["install_dependencies"] == {"mode": "lock"}
	assert result["findings"] == [{"name": "launcher", "status": "warn"}]


def test_without_consumers_the_grove_still_installs_and_checks(bakery: _Grove, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(install_what_arrived_py_module.heading_hook_py_module, "collect", lambda hook: [])
	bakery.gives[_ARRIVED] = install_what_arrived_py_module.verdict(install_what_arrived_py_module.install_cultivars())
	result = _arrive(bakery, tmp_path=tmp_path)
	assert result["ok"] is True
	assert [step["step"] for step in result["steps"]] == ["dependencies", "check"]


def test_a_failed_install_holds_each_cultivar_and_is_said(bakery: _Grove, tmp_path: Path) -> None:
	bakery.fails[_INSTALL] = "pip refused\nflour==2.0"
	result = _arrive(bakery, tmp_path=tmp_path)
	assert result["ok"] is False
	assert [(step["step"], step["state"]) for step in result["steps"]] == [
		("dependencies", "failed"), ("cultivars", "held"), ("check", "done")
	]
	assert "`pycli install_dependencies_py_script` (pip refused flour==2.0)" in result["reason"]
	assert f"`pycli {_ARRIVED} --cultivars`" in result["reason"]


# The work that arrived is too old to hold this `@Workflow`, or a step of its own broke.
def test_a_grove_that_cannot_run_the_cultivars_says_so(bakery: _Grove, tmp_path: Path) -> None:
	bakery.fails[_ARRIVED] = "no such `@Py Script`"
	result = _arrive(bakery, tmp_path=tmp_path)
	assert result["ok"] is False
	assert "no such `@Py Script`" in result["reason"]


_BAKERY = "Subconcepts/Cultivar/Instances/AIC/Attributes/Codex/Instances/AIC Codex/Subconcepts/Concept/Instances"
_ARRIVAL_HOOK = "`@Install What Arrived - Provides a Heading Hook - Runs When Work Arrives`"


def test_a_section_on_the_spec_offers_work_but_a_mention_does_not(test_grove: Path) -> None:
	for concept, text in {
		"Bakery Oven": f"## Runs When Work Arrives\n\n{_ARRIVAL_HOOK}\n\nHeat the oven.\n",
		"Bakery Counter": f"## Orders\n\nThe oven uses {_ARRIVAL_HOOK}.\n",
	}.items():
		path = test_grove / _BAKERY / concept / f"{concept}.mdai"
		path.parent.mkdir(parents=True)
		path.write_text(f"# {concept}\n\n---\n\n{text}", encoding="utf-8")
	version_control_py_module.run_git("add", "-A", root=test_grove)
	version_control_py_module.run_git("commit", "-q", "-m", "Open the bakery", root=test_grove)
	installers = install_what_arrived_py_module._installers()
	assert "Bakery Oven" in installers
	assert "Bakery Counter" not in installers


def test_a_cultivar_that_raises_holds_up_no_other(monkeypatch: pytest.MonkeyPatch) -> None:
	done = install_what_arrived_py_module.step("shelf", command_line="pycli stock", state="done")

	def broken() -> list[dict]:
		raise ValueError("the oven is cold")

	modules = {
		"oven_arrival_py_module": SimpleNamespace(install=broken),
		"shelf_arrival_py_module": SimpleNamespace(install=lambda: [done]),
	}
	monkeypatch.setattr(install_what_arrived_py_module, "_installers", lambda: ["Oven Arrival", "Shelf Arrival"])
	monkeypatch.setattr(install_what_arrived_py_module.importlib, "import_module", modules.__getitem__)
	failed, other = install_what_arrived_py_module.install_cultivars()
	assert (failed["step"], failed["state"], failed["reason"]) == ("Oven Arrival", "failed", "the oven is cold")
	assert other == done


def test_each_consumer_offers_install() -> None:
	for concept in install_what_arrived_py_module._installers():
		name = install_what_arrived_py_module.py_lib_py_module.identifier_from_concept(concept) + "_py_module"
		assert callable(install_what_arrived_py_module.importlib.import_module(name).install)


def test_a_merge_that_brought_nothing_in_is_returned_as_it_is(bakery: _Grove, tmp_path: Path) -> None:
	result = {"ok": False, "status": "conflict"}
	assert install_what_arrived_py_module.install_after_merge(result, root=tmp_path, run_in_grove=bakery.run) is result
	assert bakery.ran == []
