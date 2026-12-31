import json
import os
import re
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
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
import version_control_repository_py_module
import dependency_py_module as dependency
import heading_hook_py_module
import ide_py_module
import install_dependencies_py_module as installer
import machineai_py_module
import system_probe_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A bakery keeps its price list and its packages in one folder. Its store, its desk and its kiosk each say what they need.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_an_install_in_another_folder_cannot_read_the_choices_here(tmp_path: Path) -> None:
	with pytest.raises(dependency.DependencyError, match="pycli -C"):
		_python_packages(tmp_path)


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_one_need_can_break_and_leave_the_others_to_report(monkeypatch) -> None:
	def unreadable():
		raise dependency.DeclarationError([("Desk.mdai", 5, "has no price")])

	def misspelled():
		raise dependency.DeclarationError([("Desk.mdai", 9, "nobody bakes Breda"), ("Desk.mdai", 5, "has no price")])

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
	assert details["prices"] == "Desk.mdai:5: has no price"
	assert details["bread"] == "Desk.mdai:9: nobody bakes Breda | Desk.mdai:5: has no price"
	assert details["stock"] == "TypeError: unavailable"
	assert "invalid status" in details["lamp"]
	with pytest.raises(dependency.DeclarationError) as raised:
		installer.install()
	assert raised.value.problems == [("Desk.mdai", 5, "has no price"), ("Desk.mdai", 9, "nobody bakes Breda")]


# But the prices cannot even be looked for. That is no problem of the commit, and nobody may take the commit for a good one.
def test_an_error_of_another_kind_stops_the_read(monkeypatch) -> None:
	def lost():
		raise dependency.DependencyError("Could not collect the prices")

	_providers(monkeypatch, offering={"Store": lambda source: [dependency.Need(name="prices", read=lost)]})
	with pytest.raises(dependency.DependencyError, match="Could not collect the prices"):
		dependency.read_commit(py_lib_py_module.CommittedFiles())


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
			prepare=lambda fonts, folder: lambda: supply(fonts),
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
		"path": "Desk.mdai", "line": 5, "mdai_heading": "Introduces MachineAI Dependencies",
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
		{"path": path, "line": 5, "mdai_heading": "Introduces MachineAI Dependencies", "answer": text}
		for path, text in [("One.mdai", "### Commands\n\n#### binder"), ("Two.mdai", problem)]
	])
	with pytest.raises(dependency.DeclarationError, match="Two.mdai"):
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
	with pytest.raises(dependency.DeclarationError) as raised:
		_python_packages(py_bootstrap.GROVE_FOLDER_ROOT)
	message = str(raised.value)
	assert "needs one H4" in message
	assert "has an unexpected" in message
	assert "Ledger.mdai" not in message
	assert len(message.splitlines()) == 1


def test_git_is_needed_even_before_a_venv(monkeypatch) -> None:
	def unavailable(hook, **_):
		raise RuntimeError("cannot list files")

	monkeypatch.setattr(heading_hook_py_module, "collect", unavailable)
	with pytest.raises(RuntimeError, match="cannot list files"):
		installer.install()


def test_a_provider_cannot_offer_to_take_requests_and_never_read_them() -> None:
	source = py_lib_py_module.CommittedFiles()
	files = source.read_all()
	path = source.named("Ts.mdai").relative_to(source.root).as_posix()
	files[path] = files[path].replace(b"`@Dependency - Provides a Heading Hook - Manages Dependencies`", b"Unplugged")
	with heading_hook_py_module.one_scan(shared_files=files, include_artifacts=False):
		*_, (rel, line, problem) = _disconnected(source)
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
		(rel, _, why), = _disconnected(source)
	assert rel == path and problem in why


# An update retired the hook a private file still names, so nobody would read what the file asks for.
def test_a_request_nobody_collects_stops_an_install_before_it_writes(test_grove: Path) -> None:
	service = next(test_grove.rglob("GroveCron.mdai")).parent
	private = service / "Artifacts/Diary/Diary.mdai"
	private.parent.mkdir(parents=True)
	hook = "`@Version Control - Provides a Heading Hook - Keeps Files Out of Version Control`"
	private.write_text(f"# Diary\n\n---\n\n## Keeps Files Out of Version Control\n\n{hook}\n\n```\ndiary.txt\n```\n")
	artifact_history_py_module.commit_paths([private.relative_to(test_grove).as_posix()], message="Keep the diary private")
	check = dependency.inspect()["checks"][0]
	assert (check["name"], check["status"]) == ("dependency declarations", "fail")
	for said in (
		f"Diary.mdai:5: {hook} names no `@Heading Hook`", "Places to settle first: 1.", 'under "Action needed" in the summary of each `@Landing`',
	):
		assert said in check["detail"]
	with pytest.raises(dependency.DependencyError, match="Diary.mdai:5"):
		installer.install()
	assert not (test_grove / ".cache/tsconfig.paths.json").exists()


# But the page is shared, and its line is in the committed ignore file already. Only the page is wrong, so nothing is
# said about the file, and writing the file now would lose the line.
def test_nothing_is_compared_with_the_requests_while_one_of_them_reaches_nobody(test_grove: Path) -> None:
	ignored = test_grove / ".gitignore"
	ignored.write_text(ignored.read_text() + "diary.txt\n")
	page = next(test_grove.rglob("GroveCron.mdai")).parent / "Subconcepts/Diary/Diary.mdai"
	page.parent.mkdir(parents=True)
	hook = "`@Version Control - Provides a Heading Hook - Keeps Files Out of Version Control`"
	page.write_text(f"# Diary\n\n---\n\n## Keeps Files Out of Version Control\n\n{hook}\n\n```\ndiary.txt\n```\n")
	paths = [path.relative_to(test_grove).as_posix() for path in (ignored, page)]
	version_control_py_module.commit_paths(paths, message="Keep the diary private")
	for act in (installer.install, lambda: installer.resolve(choice="files")):
		with pytest.raises(dependency.DependencyError) as raised:
			act()
		assert "Diary.mdai:5" in str(raised.value) and "--resolve" not in str(raised.value)
	assert "diary.txt" in ignored.read_text().splitlines()


def test_report_guards_every_check(test_grove: Path, monkeypatch) -> None:
	def boom(root, *, locked):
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
	with pytest.raises(dependency.DependencyError, match="Notes.mdai:7"):
		installer.install()
	monkeypatch.setattr(heading_hook_py_module, "disconnected", lambda: [])
	with pytest.raises(dependency.DependencyError, match="Service.mdai"):
		installer.install()


# Two providers write files under one word. If either will not load, its part would be missing from the commit.
def test_a_provider_that_will_not_load_stops_a_resolution(test_grove: Path, monkeypatch) -> None:
	def offering(name: str):
		return lambda source: [dependency.shared_file(source, file=f"{name}.list", text=lambda _: "A4\n")]

	_providers(monkeypatch, offering={"Printing": offering("letters"), "Service": None})
	with pytest.raises(dependency.DependencyError, match="Service.mdai"):
		installer.resolve(choice="files")
	assert not (test_grove / "letters.list").exists()
	_providers(monkeypatch, offering={"Printing": offering("letters"), "Service": offering("bills")})
	assert installer.resolve(choice="files") == {"changed": ["letters.list", "bills.list"]}
	assert (test_grove / "bills.list").read_text() == "A4\n"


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


# Nobody moves the packages while they are being compared.
def test_packages_stay_in_place_while_they_are_compared(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(dependency, "_CHANGE_SECONDS", 0)

	def problem(root: Path) -> None:
		with pytest.raises(dependency.DependencyError, match="still in use"):
			with dependency.changing_packages(root):
				pytest.fail("The flour changed under the label")

	with _packages("bread", problem=problem).using(tmp_path):
		pass


# But something is wrong with the packages. Nobody is sent to run an install that cannot help,
# and the folder is free again for whoever puts it right.
@pytest.mark.parametrize(("found", "said"), [
	("flour is stale", "flour is stale. Run pycli install_dependencies_py_script."),
	(dependency.DependencyError("Have the baker choose the flour."), "Have the baker choose the flour."),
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
	(tmp_path / "prices").write_text("bread 3\nunasked\n")
	for file, text in (("prices", "bread 3\n"), ("window/today", "rye\n")):
		need = _kept(tmp_path, file=file, text=text)
		status, detail = need.check(need.read())
		assert status == "warn" and "Run pycli install" in detail and "commit" not in detail
		assert _apply(need) == [file]
		assert (tmp_path / file).read_text() == text
		assert need.check(need.read())[0] == "ok" and _apply(need) == []


# An editor still has the old list open.
def test_a_kept_file_is_replaced_in_one_step(tmp_path: Path) -> None:
	(tmp_path / "prices").write_text("bread 2\n")
	with (tmp_path / "prices").open() as reader:
		_apply(_kept(tmp_path, file="prices", text="bread 3\n"))
		assert reader.read() == "bread 2\n"
	assert (tmp_path / "prices").read_text() == "bread 3\n"


# The shop gets a new window after somebody looked at the list in the old one.
def test_a_kept_file_returns_to_a_folder_that_was_replaced(tmp_path: Path) -> None:
	need = _kept(tmp_path, file="window/today", text="rye\n")
	_apply(need)
	write = need.prepare(need.read(), tmp_path)
	(tmp_path / "window").rename(tmp_path / "old")
	(tmp_path / "window").mkdir()
	assert write() == ["window/today"]
	assert (tmp_path / "window/today").read_text() == "rye\n"


# The shop itself can be reached through a link.
def test_a_kept_file_arrives_through_a_link_to_the_shop(tmp_path: Path) -> None:
	(tmp_path / "shop").mkdir()
	(tmp_path / "side door").symlink_to(tmp_path / "shop")
	assert _apply(_kept(tmp_path / "side door", file="prices", text="bread 3\n")) == ["prices"]
	assert (tmp_path / "shop/prices").read_text() == "bread 3\n"


# But this shop has committed a list of its own.
def test_a_kept_file_never_replaces_one_the_commit_holds(tmp_path: Path) -> None:
	(tmp_path / "prices").write_text("bread 4\n")
	need = _kept(tmp_path, file="prices", text="bread 3\n", committed=("prices",))
	assert need.check(need.read())[0] == "ok" and _apply(need) == []
	assert (tmp_path / "prices").read_text() == "bread 4\n"


# But a folder stands where the list belongs.
def test_a_folder_cannot_stand_in_for_a_kept_file(tmp_path: Path) -> None:
	(tmp_path / "window").mkdir()
	need = _kept(tmp_path, file="window", text="rye\n")
	for act in (lambda: need.check(need.read()), lambda: _apply(need)):
		with pytest.raises(dependency.DependencyError, match="window must be a regular file"):
			act()


# Only an author can put a committed file right. The commit counts, whatever a copy has saved.
def test_a_committed_file_is_judged_by_its_commit_and_goes_back_to_its_author(tmp_path: Path) -> None:
	(tmp_path / "prices").write_text("bread 3\n")
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	version_control_py_module.commit_paths(["prices"], message="Set the prices", root=tmp_path)
	(tmp_path / "prices").write_text("bread 3\nAda owes 2\n")
	need = _shared(tmp_path, file="prices", text=lambda held: held)
	assert need.check(need.read())[0] == "ok" and need.prepare(need.read(), tmp_path) is None
	for file, text, written in (
		("prices", lambda held: held.replace("3", "4"), "bread 4\nAda owes 2\n"), ("window", lambda held: held + "rye\n", "rye\n"),
	):
		need = _shared(tmp_path, file=file, text=text)
		with pytest.raises(dependency.DependencyError, match=f"^{file} is out of step.*--resolve files and commit"):
			need.read()
		assert need.resolve(tmp_path) == {file: written}


# But somebody added rye to the list by hand, and bread has a new price. Writing the list again would lose only the rye.
def test_what_no_page_asks_for_is_named_before_it_is_lost(tmp_path: Path) -> None:
	(tmp_path / "prices").write_text("bread 3\nrye 4\n")
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	version_control_py_module.commit_paths(["prices"], message="Set the prices", root=tmp_path)
	need = _shared(tmp_path, file="prices", text=lambda held: "bread 5\n", names=lambda text: [line.split()[0] for line in text.splitlines()])
	# A long message keeps its end, so the command stands last.
	with pytest.raises(dependency.DependencyError, match="takes out rye, so first ask .*--resolve files and commit .* ask for it[.]$"):
		need.read()


# But the author saved the list in an encoding of another system.
def test_a_committed_file_nobody_can_read_is_named(tmp_path: Path) -> None:
	(tmp_path / "prices").write_text("bread 3\n", encoding="utf-16")
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	version_control_py_module.commit_paths(["prices"], message="Set the prices", root=tmp_path)
	with pytest.raises(dependency.DeclarationError, match="Cannot read prices as UTF-8"):
		_shared(tmp_path, file="prices", text=lambda held: held).read()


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
	need = _kept(shop, file="window/today", text="rye\n")
	for act in (lambda: need.check(need.read()), lambda: _apply(need)):
		with pytest.raises(dependency.DependencyError, match="window/today must be a regular file"):
			act()
	assert private.read_text() == "private\n"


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
	assert statuses["connectors"] == statuses[".gitignore"] == statuses[".nvmrc"] == "ok"
	assert statuses["ide extensions"] == "warn"
	assert not (test_grove / ".venv").exists()
	assert not version_control_py_module.uncommitted_paths()


# The desk has only saved that it keeps one more file private. The report goes by the commit, so nothing is behind yet.
def test_an_inspection_reads_no_request_before_it_is_committed(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setenv("PATH", str(_only_python_and_git(tmp_path)))
	page = next(test_grove.rglob("Env File.mdai"))
	page.write_text(page.read_text().replace("\n.env\n", "\n.env\n.env.old\n"))
	assert _statuses(dependency.inspect())[".gitignore"] == "ok"


def test_a_broken_exclusion_and_a_missing_command_each_reach_the_report(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	machine = _only_python_and_git(tmp_path)
	monkeypatch.setenv("PATH", str(machine))
	path = next(test_grove.rglob("GroveDb Data.mdai"))
	path.write_text(path.read_text().replace("```\n*.db\n*.db.tmp\n```", "*.db\n*.db.tmp"))
	version_control_py_module.commit_paths([path.relative_to(test_grove).as_posix()], message="Lose the fence")
	report = dependency.inspect()
	details = {item["name"]: item["detail"] for item in report["checks"]}
	assert _statuses(report)[".gitignore"] == "fail"
	assert "needs a closed fence" in details[".gitignore"]
	assert [name for name, detail in details.items() if "closed fence" in detail] == [".gitignore", ".ignore"]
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
	kept = {".cache/tsconfig.paths.json", ide_py_module.recommended_extensions_path(), ".venv/bin/pycli_launcher.py"}
	assert kept <= {name for name, status in statuses.items() if status == "warn"}
	committed = {".gitignore", ".ignore", ".python-version", "pyproject.toml", ".nvmrc", "package.json"}
	for name in {"dependency declarations", "dependency providers", "cultivars", *committed}:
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
	# A provider of the `@Grove`'s own adds its checks to these.
	assert set(statuses) >= {
		"dependency declarations", "dependency providers", "git", "git identity", "forge sign-in", "cultivars", "connectors",
		"command requests", "commands", "ide extensions", "python venv", "launcher", "venv", "node modules", *kept, *committed,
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
	original = re.sub(r"(#### npm\n\n).*", r"\1>=10", language.read_text())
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
	assert "declares npm with 'wrong'" in details["commands"]
	assert "caddy not found on PATH" in details["commands"]
	assert "npm 9.5" not in details["commands"]
	assert "wrong" in details["node modules"]
	assert "wrong" not in details["venv"] and "wrong" not in details[".nvmrc"]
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
			{"concept": "Notes", "path": path, "line": 5, "mdai_heading": "Introduces Py Dependencies", "answer": text}
			for path, text in answers if "Introduces Py Dependencies" in hook
		]

	monkeypatch.setattr(heading_hook_py_module, "collect", give)


def _python_packages(root: Path) -> list[dependency.Requirement]:
	return py_py_module._declared_packages(root)


def _disconnected(source: py_lib_py_module.CommittedFiles) -> list[dependency.Problem]:
	requests, *_ = dependency.needs(source)
	with pytest.raises(dependency.DeclarationError) as raised:
		requests.read()
	return raised.value.problems


def _statuses(report: dict) -> dict[str, str]:
	return {item["name"]: item["status"] for item in report["checks"]}


def _need(name: str, *, status: str = "ok") -> dependency.Need:
	return dependency.Need(name=name, check=lambda _: (status, "seen"))


def _packages(name: str, *, problem: Callable[[Path], str | None] = lambda root: None) -> dependency.PackageSet:
	return dependency.PackageSet(folder=name, lockfile=f"{name}.lock", problem=problem)


def _providers(monkeypatch, *, offering: dict) -> None:
	monkeypatch.setattr(dependency, "cultivar_answers", lambda hook: ([], []))
	monkeypatch.setattr(heading_hook_py_module, "disconnected", lambda: [])
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [
		{"concept": name, "path": f"{name}.mdai", "line": 5} for name in offering
	])
	for name, needs in offering.items():
		module = None if needs is None else SimpleNamespace(needs=needs)
		monkeypatch.setitem(sys.modules, f"{name.casefold()}_py_module", module)


def _shared(shop: Path, *, file: str, text: Callable[[str], str], **more) -> dependency.Need:
	return dependency.shared_file(py_lib_py_module.CommittedFiles(root=shop), file=file, text=text, **more)


def _kept(shop: Path, *, file: str, text: str, committed: tuple[str, ...] = ()) -> dependency.Need:
	return dependency.kept_file(SimpleNamespace(root=shop, paths=committed), file=file, text=lambda: text)


def _apply(need: dependency.Need) -> list[str]:
	return need.prepare(need.read(), Path())()


def _only_python_and_git(tmp_path: Path) -> Path:
	machine = tmp_path / "bin"
	machine.mkdir()
	(machine / "git").symlink_to(shutil.which("git"))
	(machine / "python").symlink_to(sys.executable)
	return machine
