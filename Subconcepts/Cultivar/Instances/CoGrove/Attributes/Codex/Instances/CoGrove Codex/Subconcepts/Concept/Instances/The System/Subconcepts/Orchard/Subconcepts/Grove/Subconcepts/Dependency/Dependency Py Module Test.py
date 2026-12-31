import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import artifact_history_py_module
import command_py_module
import concept_py_module
import py_cli_py_module
import py_py_module
import py_lib_py_module
import version_control_py_module
import dependency_py_module as dependency
import heading_hook_py_module
import install_dependencies_py_module as installer
import machineai_py_module
import system_probe_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Two private files name the same service. A shared file declares a tool.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_an_install_in_another_folder_cannot_read_the_choices_here(tmp_path: Path) -> None:
	with pytest.raises(ValueError, match="pycli -C"):
		_python_packages(tmp_path)


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_one_need_can_break_and_leave_the_others_to_report(monkeypatch) -> None:
	def unreadable():
		raise dependency.DependencyError("Desk.mdai has no price")

	def misspelled():
		raise ValueError("Desk.mdai asks for Breda")

	def broken(_):
		raise TypeError("unavailable")

	_providers(monkeypatch, offering={
		"Store": lambda source: [
			_need("service", status="warn"),
			dependency.Need(name="prices", read=unreadable, check=broken),
			dependency.Need(name="bread", read=misspelled, check=broken),
			dependency.Need(name="stock", check=broken),
		],
		"Reader": lambda source: [_need("tools"), dependency.Need(name="lamp", check=lambda _: ("maybe", "flickers"))],
	})
	report = dependency.inspect()
	assert not report["ok"]
	assert [(check["name"], check["status"]) for check in report["checks"]] == [
		("dependency declarations", "ok"), ("dependency providers", "ok"), ("service", "warn"), ("prices", "fail"),
		("bread", "fail"), ("stock", "fail"), ("tools", "ok"), ("lamp", "fail"),
	]
	details = {check["name"]: check["detail"] for check in report["checks"]}
	assert (details["prices"], details["bread"]) == ("Desk.mdai has no price", "Desk.mdai asks for Breda")
	assert details["stock"] == "TypeError: unavailable"
	assert "invalid status" in details["lamp"]
	with pytest.raises(dependency.DependencyError, match=r"^Desk.mdai has no price \| Desk.mdai asks for Breda\."):
		installer.install()


# A shop can open with a flickering lamp.
def test_a_warning_alone_leaves_the_report_ok(monkeypatch) -> None:
	_providers(monkeypatch, offering={"Store": lambda source: [_need("lamp", status="warn")]})
	report = dependency.inspect()
	assert report["ok"] and [item["name"] for item in dependency.findings(report)] == ["lamp"]


def test_a_new_provider_can_collect_inspect_and_repair_its_own_requirements(test_grove: Path, monkeypatch) -> None:
	# Only the manager, the print shop and the calendar take part in this example.
	files = py_lib_py_module.CommittedFiles().read_all()
	base = py_bootstrap.CULTIVAR_INSTANCES
	hook = "`@Printing - Provides a Heading Hook - Introduces Printing Dependencies`"
	files[f"{base}/Printing/Printing.mdai"] = (
		"# Printing\n\n---\n\n## Manages Dependencies\n\n`@Dependency - Provides a Heading Hook - Manages Dependencies`\n\n"
		"---\n\n## Provides a `@Heading Hook`\n\n### Introduces `@Printing` Dependencies\n\nName each font.\n"
	).encode()
	files[f"{base}/Town Calendar/Town Calendar.mdai"] = (
		f"# Town Calendar\n\n---\n\n## Introduces `@Printing` Dependencies\n\n{hook}\n\n### Fonts\n\n#### Town Sans\n"
	).encode()
	with heading_hook_py_module.one_scan(shared_files=files, include_artifacts=False):
		records = [
			row for row in heading_hook_py_module.records()
			if Path(row["path"]).name in {"Dependency.mdai", "Printing.mdai", "Town Calendar.mdai"}
		]
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda **_: records)
	installed = set()

	def printing(source):
		def missing() -> list[str]:
			fonts = dependency.read_group(
				source.root, hook=hook, kinds=("Fonts",), kind="Fonts",
				read=lambda answer, group: dependency.entries(answer, group=group, names_only=True),
			)
			return sorted(dependency.named_paths(fonts).keys() - installed)

		def supply(fonts: list[str]) -> list[str]:
			installed.update(fonts)
			return fonts

		return [dependency.Need(
			name="fonts", read=missing, check=lambda fonts: ("fail", ", ".join(fonts)) if fonts else ("ok", "ready"),
			prepare=lambda fonts, folder: dependency.Repair(apply=lambda undo: supply(fonts)),
		)]

	monkeypatch.setitem(sys.modules, "printing_py_module", SimpleNamespace(needs=printing))
	assert dependency.inspect()["checks"][2:] == [{"name": "fonts", "status": "fail", "detail": "Town Sans"}]
	assert not installed
	assert installer.install() == {"changed": ["Town Sans"]}
	assert dependency.inspect()["ok"]
	assert installer.install() == {"changed": []}
	assert not version_control_py_module.uncommitted_paths(root=test_grove)


@pytest.mark.parametrize("name", ["tools", "dependency providers", " "])
def test_needs_cannot_replace_each_other(monkeypatch, name: str) -> None:
	_providers(monkeypatch, offering={
		"Reader": lambda source: [_need("tools")], "Store": lambda source: [_need("shelf"), _need(name)],
	})
	report = dependency.inspect()
	assert _statuses(report) == {"dependency declarations": "ok", "dependency providers": "fail", "tools": "ok"}
	assert "Store.mdai" in report["checks"][1]["detail"] and repr(name) in report["checks"][1]["detail"]


@pytest.mark.parametrize("unrelated", [
	"### Version Control\n\n#### Ignores\n\nmissing fence",
	"### IDE Extensions\n\n#### invalid",
	"### IDE Extensions\n\nprose instead of an entry",
])
def test_a_named_group_can_be_read_beside_a_broken_one(monkeypatch, unrelated: str) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [{
		"path": "Desk.mdai", "mdai_heading": "Introduces MachineAI Dependencies",
		"answer": f"{unrelated}\n\n### Commands\n\n#### press",
	}])
	assert [item.name for item in machineai_py_module.declared_commands(py_bootstrap.GROVE_FOLDER_ROOT)] == ["press"]


def test_an_unknown_group_cannot_look_like_an_empty_group() -> None:
	with pytest.raises(ValueError, match="Choose one"):
		dependency.read_group(
			py_bootstrap.GROVE_FOLDER_ROOT, hook="Example", kinds=("Tools",), kind="Tool", read=lambda *_: [],
		)


@pytest.mark.parametrize("problem", [
	"### Commnds\n\n#### press",
	"### Commands\n\n#### two words",
	"### Commands\n\n#### press\n\n### Commands\n\n#### mill",
	"#### orphan",
])
def test_a_command_read_cannot_silently_lose_a_possible_command(monkeypatch, problem: str) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [
		{"path": path, "mdai_heading": "Introduces MachineAI Dependencies", "answer": text}
		for path, text in [("One.mdai", "### Commands\n\n#### binder"), ("Two.mdai", problem)]
	])
	with pytest.raises(ValueError, match="Two.mdai"):
		command_py_module.combined(machineai_py_module.declared_commands(py_bootstrap.GROVE_FOLDER_ROOT))


@pytest.mark.parametrize("answer", [
	"", "### Python Packages", "### Python Packages\n\n##### one",
	"### Python Packages\n\n#### two words", "### Python Packages\n\n#### --flag",
	"### Python Packages\n\n#### one\n\n##### two",
	"### Python Packages\n\n#### one\n\n### Python Packages\n\n#### two",
])
def test_a_malformed_section_names_its_file(monkeypatch, answer: str) -> None:
	_answers(monkeypatch, answers=[("Notes.mdai", answer)])
	with pytest.raises(dependency.DeclarationError, match="Notes.mdai"):
		_python_packages(py_bootstrap.GROVE_FOLDER_ROOT)


# A broken list from the desk must leave the shelves free to report.
def test_a_bad_requirement_in_each_file_reaches_the_reader(monkeypatch) -> None:
	_answers(monkeypatch, answers=[
		("Desk.mdai", "### Python Packages"),
		("Ledger.mdai", "### Python Packages\n\n#### calendar"),
		("Shelves.mdai", "### Unrecognized"),
	])
	with pytest.raises(ValueError) as raised:
		_python_packages(py_bootstrap.GROVE_FOLDER_ROOT)
	message = str(raised.value)
	assert "Desk.mdai needs one H4" in message
	assert "Shelves.mdai has an unexpected" in message
	assert "Ledger.mdai" not in message
	assert len(message.splitlines()) == 1


def test_git_is_needed_even_before_a_venv(monkeypatch) -> None:
	def unavailable(hook, **_):
		raise RuntimeError("cannot list files")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	with pytest.raises(dependency.DependencyError, match="cannot list files") as raised:
		installer.install()
	assert "Manages Dependencies" in str(raised.value)


def test_a_provider_cannot_offer_to_take_requests_and_never_read_them() -> None:
	source = py_lib_py_module.CommittedFiles()
	files = source.read_all()
	path = source.named("Ts.mdai").relative_to(source.root).as_posix()
	files[path] = files[path].replace(b"`@Dependency - Provides a Heading Hook - Manages Dependencies`", b"Unplugged")
	with heading_hook_py_module.one_scan(shared_files=files, include_artifacts=False):
		(rel, line, problem), = dependency.declaration_problems()
	assert rel == path and "until Ts answers" in problem
	assert files[path].decode().splitlines()[line - 1] == "### Introduces `@Ts` Dependencies"


@pytest.mark.parametrize(("facet", "times", "problem"), [
	("Ts Language.mdai", 1, "on the Cultivar's Promise Facet"), ("Ts.mdai", 2, "Ts answers Manages Dependencies more than once"),
])
def test_only_a_cultivar_can_answer_for_itself_and_only_once(facet: str, times: int, problem: str) -> None:
	source = py_lib_py_module.CommittedFiles()
	files = source.read_all()
	path = source.named(facet).relative_to(source.root).as_posix()
	files[path] += b"\n---\n\n## Looks After Tools\n\n`@Dependency - Provides a Heading Hook - Manages Dependencies`\n"
	with heading_hook_py_module.one_scan(shared_files=files, include_artifacts=False):
		assert len([a for a in heading_hook_py_module.collect(dependency._MANAGES) if a["path"] == path]) == times
		(rel, _, why), = dependency.declaration_problems()
	assert rel == path and problem in why


# An update retired the hook a private file still names, so nobody would read what the file asks for.
def test_a_request_nobody_collects_stops_an_install_before_it_writes(test_grove: Path) -> None:
	ignored = test_grove / ".gitignore"
	original = ignored.read_bytes()
	service = next(test_grove.rglob("GroveCron.mdai")).parent
	private = service / "Artifacts/Diary/Diary.mdai"
	private.parent.mkdir(parents=True)
	hook = "`@Version Control - Provides a Heading Hook - Keeps Files Out of Version Control`"
	private.write_text(f"# Diary\n\n---\n\n## Keeps Files Out of Version Control\n\n{hook}\n\n```\ndiary.txt\n```\n")
	artifact_history_py_module.commit_paths([private.relative_to(test_grove).as_posix()], message="Keep the diary private")
	check = dependency.inspect()["checks"][0]
	assert (check["name"], check["status"]) == ("dependency declarations", "fail")
	for said in (f"Diary.mdai:5: {hook} names no `@Heading Hook`", 'under "Action needed" in the summary of each `@Landing`'):
		assert said in check["detail"]
	with pytest.raises(dependency.DependencyError, match="Diary.mdai:5.*written nothing"):
		installer.install()
	assert ignored.read_bytes() == original


def test_report_guards_every_check(test_grove: Path, monkeypatch) -> None:
	def boom(source, *, declarations):
		raise RuntimeError("broken virtual environment")

	monkeypatch.setattr(py_py_module, "_check_venv", boom)
	report = dependency.inspect()
	statuses = _statuses(report)
	assert report["ok"] is False
	assert statuses["venv"] == "fail"
	assert "broken virtual environment" in next(
		item["detail"] for item in report["checks"] if item["name"] == "venv"
	)
	assert statuses["git"] != "fail"
	json.dumps(report)


def test_no_missing_hook_can_give_an_all_clear(monkeypatch) -> None:
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [])
	report = dependency.inspect()
	assert not report["ok"]
	assert any("Manages Dependencies" in item["detail"] for item in report["checks"])


def test_failure_to_collect_is_a_finding(monkeypatch) -> None:
	def unavailable(hook, **_):
		raise RuntimeError("git ls-files failed")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	report = dependency.inspect()
	assert not report["ok"]
	assert _statuses(report) == {"dependency declarations": "fail", "dependency providers": "fail"}
	assert all("git ls-files failed" in check["detail"] for check in report["checks"])


# An install without the service's needs could choose or write half of what the `@Grove` asks for.
def test_a_provider_that_will_not_load_stops_the_install_and_leaves_the_others_to_report(monkeypatch) -> None:
	_providers(monkeypatch, offering={
		"Kiosk": lambda source: [_need("launcher", status="fail")], "Service": None, "Editor": lambda source: [_need("editor")],
	})
	monkeypatch.setattr(heading_hook_py_module, "disconnected", lambda: [("Notes.mdai", 7, "names no hook")])
	report = dependency.inspect()
	assert _statuses(report) == {
		"dependency declarations": "fail", "dependency providers": "fail", "launcher": "fail", "editor": "ok",
	}
	assert "Notes.mdai:7" in report["checks"][0]["detail"] and "Service.mdai" in report["checks"][1]["detail"]
	with pytest.raises(dependency.DependencyError, match="Notes.mdai:7.*Service.mdai"):
		installer.install()


# The code of a provider comes from the commit. An author still writing one can choose versions for another.
def test_a_provider_that_will_not_load_holds_up_only_a_choice_it_could_offer(test_grove: Path, monkeypatch) -> None:
	paper = dependency.PackageSet(
		name="paper", files=("paper.lock",), choose=lambda folder, *, source: (folder / "paper.lock").write_text("A4\n"),
		problem=lambda root: None,
	)
	_providers(monkeypatch, offering={
		"Printing": lambda source: [dependency.Need(name="paper", check=lambda _: ("ok", "seen"), packages=paper)], "Service": None,
	})
	for packages in ("both", "ink"):
		with pytest.raises(dependency.DependencyError, match="Service.mdai"):
			installer.resolve(packages=packages)
	assert installer.resolve(packages="paper") == {"changed": ["paper.lock"]}
	assert (test_grove / "paper.lock").read_text() == "A4\n"


# The shop bakes with packages of two kinds. A delivery waits for the last baker, while the shop next door keeps baking.
def test_a_change_waits_for_the_last_user_in_this_folder(tmp_path: Path) -> None:
	bread, cake = _packages("bread"), _packages("cake")
	reached = threading.Event()
	leave = threading.Event()

	def change() -> None:
		with dependency.changing_packages(tmp_path):
			reached.set()
			assert leave.wait(5)

	def refused() -> None:
		with pytest.raises(dependency.DependencyError, match="changing"):
			with cake.using(tmp_path):
				pytest.fail("The build started during the change")

	with ThreadPoolExecutor(max_workers=1) as pool:
		try:
			with bread.using(tmp_path) as changing:
				with cake.using(tmp_path):
					future = pool.submit(change)
					for _ in range(200):
						if changing():
							break
						reached.wait(0.01)
					assert changing()
					refused()
					with bread.using(tmp_path / "other") as elsewhere:
						assert not elsewhere()
				assert not reached.is_set()
			assert reached.wait(3)
			refused()
		finally:
			leave.set()
		future.result()
	with bread.using(tmp_path) as changing:
		assert not changing()


# But something is wrong with the packages. Nobody is sent to run an install that cannot help,
# and the folder is free again for whoever puts it right.
@pytest.mark.parametrize(("found", "said"), [
	("flour is stale", "flour is stale. Run pycli install_dependencies_py_script."),
	(dependency.DependencyError("Have the baker choose the flour."), "Have the baker choose the flour."),
	(ValueError("Desk.mdai asks for no flour"), "Desk.mdai asks for no flour"),
])
def test_packages_with_a_problem_are_left_alone(tmp_path: Path, monkeypatch, found: str | Exception, said: str) -> None:
	def problem(root: Path) -> str:
		if isinstance(found, Exception):
			raise found
		return found

	with pytest.raises(dependency.DependencyError) as raised:
		with _packages("bread", problem=problem).using(tmp_path):
			pytest.fail("The shop baked anyway")
	assert str(raised.value) == said
	monkeypatch.setattr(dependency, "_CHANGE_SECONDS", 0)
	with dependency.changing_packages(tmp_path):
		pass


def test_a_kept_file_loses_each_line_no_declaration_holds(tmp_path: Path) -> None:
	shop, folder = tmp_path / "shop", tmp_path / "ready"
	shop.mkdir()
	(shop / "prices").write_text("bread 3\nunasked\n")
	need = _kept(shop, texts={"prices": "bread 3\n", "window/today": "rye\n"})
	status, detail = need.check(need.read())
	assert status == "fail" and "prices, window/today" in detail
	assert need.prepare(need.read(), folder).shared() == ["prices", "window/today"]
	assert _apply(need, folder=folder) == ["prices", "window/today"]
	assert (shop / "prices").read_text() == "bread 3\n" and (shop / "window/today").read_text() == "rye\n"
	assert need.check(need.read())[0] == "ok"
	assert _apply(need, folder=folder) == []


# A checkout can store the same text with other line endings.
def test_a_kept_file_with_the_same_lines_is_left_as_it_is(tmp_path: Path) -> None:
	(tmp_path / "prices").write_bytes(b"bread 3\r\n")
	assert _apply(_kept(tmp_path, texts={"prices": "bread 3\n"}), folder=tmp_path / "ready") == []
	assert (tmp_path / "prices").read_bytes() == b"bread 3\r\n"


# An editor still has the old list open.
def test_a_kept_file_is_replaced_in_one_step(tmp_path: Path) -> None:
	(tmp_path / "prices").write_text("bread 2\n")
	with (tmp_path / "prices").open() as reader:
		_apply(_kept(tmp_path, texts={"prices": "bread 3\n"}), folder=tmp_path / "ready")
		assert reader.read() == "bread 2\n"
	assert (tmp_path / "prices").read_text() == "bread 3\n"


# But a folder stands where the list belongs.
def test_a_folder_cannot_stand_in_for_a_kept_file(tmp_path: Path) -> None:
	(tmp_path / "prices").mkdir()
	need = _kept(tmp_path, texts={"window": "rye\n", "prices": "bread 3\n"})
	with pytest.raises(dependency.DependencyError, match="prices must be a regular file"):
		_apply(need, folder=tmp_path / "ready")
	assert not (tmp_path / "window").exists()


# Only an author can put a shared file right. A copy writes a file of its own.
def test_a_private_file_out_of_date_is_a_warning_and_asks_nobody_to_commit(tmp_path: Path) -> None:
	need = _kept(tmp_path, texts={"prices": "bread 3\n"}, shared=False)
	status, detail = need.check(need.read())
	assert status == "warn" and "commit" not in detail
	assert need.prepare(need.read(), tmp_path).shared() == []
	assert _apply(need, folder=tmp_path / "ready") == ["prices"]


@pytest.mark.parametrize("linked", ["window", "window/today"])
def test_a_link_cannot_make_a_kept_file_replace_something_elsewhere(tmp_path: Path, linked: str) -> None:
	other = tmp_path / "other"
	other.mkdir()
	private = other / "today"
	private.write_text("private\n")
	shop = tmp_path / "shop"
	link = shop / linked
	link.parent.mkdir(parents=True)
	link.symlink_to(other if linked == "window" else private)
	need = _kept(shop, texts={"prices": "bread 3\n", "window/today": "rye\n"})
	for use in (need.check, lambda texts: need.prepare(texts, tmp_path / "ready").shared()):
		with pytest.raises(dependency.DependencyError, match="window/today must be a regular file"):
			use(need.read())
	with pytest.raises(dependency.DependencyError, match="window/today must be a regular file"):
		_apply(need, folder=tmp_path / "ready")
	assert private.read_text() == "private\n" and not (shop / "prices").exists()


def test_the_report_keeps_the_command_and_package_failures_separate(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	machine = _only_python_and_git(tmp_path)
	monkeypatch.setenv("PATH", str(machine))
	path = next(test_grove.rglob("Ts Language.mdai"))
	path.write_text(path.read_text().replace("#### typescript\n", "#### type script\n"))
	version_control_py_module.commit_paths([path.relative_to(test_grove).as_posix()], message="Break the TypeScript name")
	report = dependency.inspect()
	details = {item["name"]: item["detail"] for item in report["checks"]}
	statuses = _statuses(report)
	assert statuses["commands"] == statuses["node modules"] == "fail"
	for name in ("caddy", "node", "npm"):
		assert f"{name} not found on PATH" in details["commands"]
	assert "type script" not in details["commands"]
	assert "Ts Language.mdai" in details["node modules"] and "type script" in details["node modules"]
	assert statuses["connectors"] == statuses["ignore files"] == "ok"
	assert statuses["ide extensions"] == "warn"
	assert not (test_grove / ".venv").exists()
	assert not version_control_py_module.uncommitted_paths()


def test_a_broken_exclusion_and_a_missing_command_each_reach_the_report(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	machine = _only_python_and_git(tmp_path)
	monkeypatch.setenv("PATH", str(machine))
	path = next(test_grove.rglob("GroveDb Data.mdai"))
	path.write_text(path.read_text().replace("```\n*.db\n*.db.tmp\n```", "*.db\n*.db.tmp"))
	version_control_py_module.commit_paths([path.relative_to(test_grove).as_posix()], message="Lose the fence")
	report = dependency.inspect()
	details = {item["name"]: item["detail"] for item in report["checks"]}
	assert _statuses(report)["ignore files"] == "fail"
	assert "GroveDb Data.mdai needs a closed fence" in details["ignore files"]
	assert [name for name, detail in details.items() if "closed fence" in detail] == ["ignore files"]
	assert "caddy not found on PATH" in details["commands"]
	assert "npm is not on PATH" in details["node modules"]
	assert ".venv" in details["venv"]
	assert not (test_grove / ".venv").exists()
	assert not version_control_py_module.uncommitted_paths()


def test_all_checks_run_before_installation(test_grove: Path, tmp_path: Path) -> None:
	# With just Python and git on PATH, no editor, harness or remote service can be contacted.
	machine = _only_python_and_git(tmp_path)
	assert not (test_grove / ".venv").exists()
	for name in ("py_entry.py", "py_bootstrap.py", "pycli_launcher.py"):
		(test_grove / name).write_text('raise AssertionError("ran the draft")', encoding="utf-8")
	env = {**os.environ, "PATH": str(machine), "PYTHONPATH": ""}
	result = subprocess.run(
		[shutil.which("bash"), "-c", py_cli_py_module.before_install("install_dependencies_py_script --check")],
		env=env, cwd=test_grove, capture_output=True, text=True, check=True,
	)
	report = json.loads(result.stdout)
	statuses = _statuses(report)
	assert report["ok"] is False
	assert statuses["venv"] == statuses["launcher"] == "fail"
	assert "harness" not in statuses and "user profile" not in statuses
	assert statuses["forge sign-in"] == "ok"
	assert statuses["connectors"] == "ok"
	assert statuses["commands"] == "fail"
	assert statuses["ide extensions"] == "warn"
	assert {name for name, status in statuses.items() if status == "warn"} >= {"typescript path map", "recommended extensions"}
	for name in (
		"dependency declarations", "dependency providers", "ignore files", "python version files", "node version file", "cultivars",
	):
		assert statuses[name] == "ok"
	details = {item["name"]: item["detail"] for item in report["checks"]}
	assert py_cli_py_module._pip_install() in details["launcher"]
	install = py_cli_py_module.before_install("install_dependencies_py_script")
	assert install in details["venv"]
	assert "npm is not on PATH" in details["node modules"]
	help_text = subprocess.run(
		[shutil.which("bash"), "-c", install + " --help"],
		env=env, cwd=test_grove, capture_output=True, text=True, check=True,
	).stdout
	assert "install_dependencies_py_script" in help_text
	assert not (test_grove / ".venv").exists()
	assert "Could not check installed extensions" in details["ide extensions"]
	assert "nothing declared" in details["connectors"]
	assert "claude" not in details["commands"] and "codex" not in details["commands"]
	assert set(statuses) == {
		"dependency declarations", "dependency providers", "git", "git identity", "forge sign-in", "cultivars", "connectors",
		"commands", "ide extensions", "recommended extensions", "ignore files", "python venv", "launcher",
		"python version files", "venv", "node version file", "typescript path map", "node modules",
	}
	assert all(set(check) == {"name", "status", "detail"} for check in report["checks"])


def test_an_unusable_interpreter_cannot_prevent_inspection(test_grove: Path, tmp_path: Path) -> None:
	machine = _only_python_and_git(tmp_path)
	broken = test_grove / ".venv/bin/python"
	broken.parent.mkdir(parents=True)
	broken.write_text("#!/bin/sh\nexit 42\n")
	broken.chmod(0o755)
	result = subprocess.run(
		[shutil.which("bash"), "-c", py_cli_py_module.before_install("install_dependencies_py_script --check")],
		env={**os.environ, "PATH": str(machine), "PYTHONPATH": ""}, cwd=test_grove, capture_output=True, text=True, check=True,
	)
	report = json.loads(result.stdout)
	assert not report["ok"] and report["root"] == str(test_grove)
	assert _statuses(report)["venv"] == "fail" and _statuses(report)["cultivars"] == "ok"
	assert any("Python will not start" in check["detail"] for check in report["checks"])
	assert broken.read_text() == "#!/bin/sh\nexit 42\n"
	assert not version_control_py_module.uncommitted_paths(root=test_grove)


def test_one_bad_npm_minimum_still_leaves_caddy_visible(test_grove: Path, tmp_path: Path) -> None:
	machine = _only_python_and_git(tmp_path)
	npm = machine / "npm"
	npm.write_text("#!/bin/sh\necho 9.5\n")
	npm.chmod(0o755)
	application = concept_py_module.grove_promise_facet()
	application.write_text(
		application.read_text().rstrip() + "\n\n---\n\n## Introduces `@MachineAI` Dependencies\n\n"
		"`@MachineAI - Provides a Heading Hook - Introduces MachineAI Dependencies`\n\n"
		"### `@Command`s\n\n#### npm\n\n>=9\n"
	)
	language = next(test_grove.rglob("Ts Language.mdai"))
	original = language.read_text()
	language.write_text(original.replace("#### npm\n\n>=10", "#### npm\n\nwrong"))
	paths = [file.relative_to(test_grove).as_posix() for file in (language, application)]
	version_control_py_module.commit_paths(paths, message="Ask twice for npm and leave one minimum unreadable")

	def inspect():
		result = subprocess.run(
			[shutil.which("bash"), "-c", py_cli_py_module.before_install("install_dependencies_py_script --check")],
			env={**os.environ, "PATH": str(machine), "PYTHONPATH": ""}, cwd=test_grove, capture_output=True, text=True, check=True,
		)
		report = json.loads(result.stdout)
		assert not report["ok"] and _statuses(report)["commands"] == "fail"
		return {item["name"]: item["detail"] for item in report["checks"]}

	details = inspect()
	assert "Ts Language.mdai declares npm with 'wrong'" in details["commands"]
	assert "caddy not found on PATH" in details["commands"]
	assert "npm 9.5" not in details["commands"]
	assert "wrong" in details["node modules"]
	assert "wrong" not in details["venv"] and "wrong" not in details["node version file"]
	language.write_text(original)
	version_control_py_module.commit_paths(paths[:1], message="Restore the higher npm minimum")
	commands = inspect()["commands"]
	assert "npm 9.5, 10 or newer is needed" in commands
	assert all(path in commands for path in paths)
	assert "caddy not found on PATH" in commands
	assert not (test_grove / ".venv").exists()
	assert not version_control_py_module.uncommitted_paths()


def test_a_failed_repair_still_returns_the_checks_after_an_update(test_grove: Path, tmp_path: Path) -> None:
	machine = _only_python_and_git(tmp_path)
	broken = test_grove / ".venv/bin/python"
	broken.parent.mkdir(parents=True)
	broken.write_text("#!/bin/sh\nexit 42\n")
	broken.chmod(0o755)
	result = subprocess.run(
		[shutil.which("bash"), "-c", py_cli_py_module.before_install("install_what_arrived_py_script")],
		env={**os.environ, "PATH": str(machine), "PYTHONPATH": ""}, cwd=test_grove, capture_output=True, text=True, check=True,
	)
	report = json.loads(result.stdout)
	assert not report["ok"] and not report["check"]["ok"]
	assert [step["state"] for step in report["steps"]] == ["failed", "held", "done"]
	assert "npm" in report["steps"][0]["reason"]
	assert _statuses(report["check"])["venv"] == "fail"
	assert _statuses(report["check"])["cultivars"] == "ok"
	assert report["findings"] == [item for item in report["check"]["checks"] if item["status"] != "ok"]
	assert broken.read_text() == "#!/bin/sh\nexit 42\n"
	assert not version_control_py_module.uncommitted_paths()


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _answers(monkeypatch, *, answers: list[tuple[str, str]]) -> None:
	def give(hook, **_):
		return [
			{"concept": "Notes", "path": path, "mdai_heading": "Introduces Py Dependencies", "answer": text}
			for path, text in answers if "Introduces Py Dependencies" in hook
		]

	monkeypatch.setattr(heading_hook_py_module, "collect", give)


def _python_packages(root: Path) -> list[dependency.Requirement]:
	return next(need for need in py_py_module.needs(SimpleNamespace(root=root)) if need.name == "venv").read()


def _statuses(report: dict) -> dict[str, str]:
	return {item["name"]: item["status"] for item in report["checks"]}


def _need(name: str, *, status: str = "ok") -> dependency.Need:
	return dependency.Need(name=name, check=lambda _: (status, "seen"))


def _packages(name: str, *, problem: Callable[[Path], str | None] = lambda root: None) -> dependency.PackageSet:
	return dependency.PackageSet(name=name, files=(f"{name}.lock",), choose=lambda folder, *, source: None, problem=problem)


def _providers(monkeypatch, *, offering: dict) -> None:
	monkeypatch.setattr(dependency, "declaration_problems", lambda: [])
	monkeypatch.setattr(heading_hook_py_module, "disconnected", lambda: [])
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [
		{"concept": name, "path": f"{name}.mdai"} for name in offering
	])
	for name, needs in offering.items():
		module = None if needs is None else SimpleNamespace(needs=needs)
		monkeypatch.setitem(sys.modules, f"{name.casefold()}_py_module", module)


def _kept(root: Path, *, texts: dict[str, str], shared: bool = True) -> dependency.Need:
	return dependency.kept_files(root, name="price lists", expected=lambda: texts, shared=shared)


def _apply(need: dependency.Need, *, folder: Path) -> list[str]:
	with ExitStack() as undo:
		return need.prepare(need.read(), folder).apply(undo)


def _only_python_and_git(tmp_path: Path) -> Path:
	machine = tmp_path / "bin"
	machine.mkdir()
	(machine / "git").symlink_to(shutil.which("git"))
	(machine / "python").symlink_to(sys.executable)
	return machine
