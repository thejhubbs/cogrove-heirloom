import json
import os
import re
import shutil
import subprocess
import sys
import time
import venv
from pathlib import Path

import pytest

import py_bootstrap

import artifact_history_py_module
import cultivar_py_module
import py_cli_py_module
import py_entry
import py_lib_py_module
import pycli_launcher
import version_control_py_module
import version_control_repository_py_module
import version_control_worktree_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The author moves a tool and edits its instructions while other calls
# are using it. Each call can still work on the files the author saved.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_every_dispatchable_executable_wrapper_has_a_definition() -> None:
	missing = [
		py_cli_command.concept
		for py_cli_command in py_cli_py_module._discover_py_cli_commands()
		if not py_cli_command.definition
	]
	assert missing == []


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_discover_py_cli_commands_reads_siblings_from_the_py_script_wrapper_folder(
	tmp_path: Path, monkeypatch
) -> None:
	# The dispatcher reads only the tree supplied for this call.
	cultivar = tmp_path / "Scratch Cultivar"
	folder = cultivar / "Scratch Tool"
	folder.mkdir(parents=True)
	(folder / "Scratch Tool Py Script Wrapper.mdai").write_text(
		"# Scratch Tool Py Script Wrapper\n\nDoes a scratch thing.\n",
		encoding="utf-8",
	)
	(folder / "Scratch Tool Py Script.py").write_text("", encoding="utf-8")
	monkeypatch.setattr(cultivar_py_module, "iter_peer_cultivars", lambda root: [cultivar])

	py_cli_commands = py_cli_py_module._discover_py_cli_commands()

	assert py_cli_commands == [
		py_cli_py_module._PyCliCommand(
			cultivar="Scratch Cultivar",
			name="scratch_tool_py_script",
			concept="Scratch Tool",
			facet="Py Script",
			path=folder / "Scratch Tool Py Script.py",
			definition="Does a scratch thing.",
		)
	]


def test_discover_py_cli_commands_finds_a_py_service_by_its_py_service_wrapper(
	tmp_path: Path, monkeypatch
) -> None:
	cultivar = tmp_path / "Scratch Cultivar"
	service = _scratch_service(cultivar, text="")
	monkeypatch.setattr(cultivar_py_module, "iter_peer_cultivars", lambda root: [cultivar])

	py_cli_commands = py_cli_py_module._discover_py_cli_commands()

	assert py_cli_commands == [
		py_cli_py_module._PyCliCommand(
			cultivar="Scratch Cultivar",
			name="scratch_tool_py_service",
			concept="Scratch Tool",
			facet="Py Service",
			path=service,
			definition="Keeps a scratch thing running.",
		)
	]


def test_print_help_lists_each_definition_beside_its_name(capsys) -> None:
	py_cli_command = py_cli_py_module._PyCliCommand(
		cultivar="Scratch Cultivar",
		name="scratch_tool_py_script",
		concept="Scratch Tool",
		facet="Py Script",
		path=Path("Scratch Tool Py Script.py"),
		definition="Does a scratch thing.",
	)
	py_cli_py_module._print_help([py_cli_command])
	out = capsys.readouterr().out
	assert "scratch_tool_py_script  Does a scratch thing." in out
	assert "Each `@Py Service`" not in out


def test_print_help_lists_each_py_service_apart_from_each_py_script(capsys) -> None:
	py_cli_command = py_cli_py_module._PyCliCommand(
		cultivar="Scratch Cultivar",
		name="scratch_tool_py_script",
		concept="Scratch Tool",
		facet="Py Script",
		path=Path("Scratch Tool Py Script.py"),
		definition="Does a scratch thing.",
	)
	service = py_cli_py_module._PyCliCommand(
		cultivar="Scratch Cultivar",
		name="scratch_tool_py_service",
		concept="Scratch Tool",
		facet="Py Service",
		path=Path("Scratch Tool Py Service.py"),
		definition="Keeps a scratch thing running.",
	)
	py_cli_py_module._print_help([py_cli_command, service])
	py_scripts, services = capsys.readouterr().out.split("Each `@Py Service`, by `@Cultivar`")
	assert "scratch_tool_py_script " in py_scripts
	assert "scratch_tool_py_service" not in py_scripts
	assert "scratch_tool_py_service  Keeps a scratch thing running." in services
	assert "scratch_tool_py_script " not in services


def test_dispatch_starts_a_service_with_each_argument_after_its_name(
	tmp_path: Path, monkeypatch, capfd
) -> None:
	cultivar = tmp_path / "Scratch Cultivar"
	_scratch_service(cultivar, text=_SCRATCH_SERVICE)
	monkeypatch.setattr(cultivar_py_module, "iter_peer_cultivars", lambda root: [cultivar])

	code = py_cli_py_module.dispatch(
		["scratch_tool_py_service", "--thing", "Scratch Thing", "--port", "18100"]
	)

	assert code == 0
	assert json.loads(capfd.readouterr().out) == [
		"--thing",
		"Scratch Thing",
		"--port",
		"18100",
	]


def test_dispatch_returns_a_services_refusal_as_its_own(
	tmp_path: Path, monkeypatch, capfd
) -> None:
	cultivar = tmp_path / "Scratch Cultivar"
	_scratch_service(cultivar, text=_SCRATCH_SERVICE)
	monkeypatch.setattr(cultivar_py_module, "iter_peer_cultivars", lambda root: [cultivar])

	code = py_cli_py_module.dispatch(["scratch_tool_py_service", "--thing", "No Such Thing"])

	assert code == 1
	assert json.loads(capfd.readouterr().out) == {"error": "no thing named No Such Thing"}


# The shell someone works in has Python settings of its own.
def test_a_command_takes_no_python_settings_from_the_caller(monkeypatch) -> None:
	for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONPYCACHEPREFIX", "PYTHONUTF8"):
		monkeypatch.setenv(name, "elsewhere")
	env = py_cli_py_module._child_env()
	assert env["PYTHONPATH"] == str(py_bootstrap.CODE_FOLDER) and env["PYTHONUTF8"] == "1"
	assert not {"PYTHONHOME", "PYTHONPYCACHEPREFIX"} & env.keys()


def test_child_resolves_py_bootstrap_from_this_grove(tmp_path) -> None:
	# `-S` skips site-packages entirely, so no installed copy can satisfy
	# the import; cwd is elsewhere, so neither can the working directory.
	# Only the dispatcher's PYTHONPATH is left to bind `py_bootstrap`.
	result = subprocess.run(
		[
			sys.executable,
			"-S",
			"-c",
			"import py_bootstrap; print(py_bootstrap.GROVE_FOLDER_ROOT)",
		],
		cwd=str(tmp_path),
		env=py_cli_py_module._child_env(),
		capture_output=True,
		text=True,
	)
	assert result.returncode == 0, result.stderr
	assert result.stdout.strip() == str(py_bootstrap.GROVE_FOLDER_ROOT)


@pytest.mark.parametrize(("status", "out", "err", "said"), [
	(1, '{"error": "no .venv in this Grove"}', "noise", "no .venv in this Grove"),
	(1, "", "the oven is off", "the oven is off"),
	(2, "", "", "exit 2"),
	(0, "warm", "", "non-JSON stdout: 'warm'"),
	(0, '["warm"]', "", """non-JSON stdout: '["warm"]'"""),
])
def test_run_py_script_says_why_there_is_no_answer(tmp_path: Path, monkeypatch, status: int, out: str, err: str, said: str) -> None:
	monkeypatch.setattr(
		py_cli_py_module, "run_command",
		lambda name, *, root, args: subprocess.CompletedProcess([name, *args], status, stdout=out, stderr=err),
	)
	with pytest.raises(RuntimeError, match=f"heat_the_oven_py_script .*{re.escape(str(tmp_path))}.* {re.escape(said)}$"):
		py_cli_py_module.run_py_script("heat_the_oven_py_script", root=tmp_path, args=["--flag"])


def test_run_py_script_passes_on_what_a_script_says_beside_its_answer(tmp_path: Path, monkeypatch, capsys) -> None:
	monkeypatch.setattr(
		py_cli_py_module, "run_command",
		lambda name, *, root, args: subprocess.CompletedProcess([name], 0, stdout='{"ok": false}', stderr="the oven is warm\n"),
	)
	assert py_cli_py_module.run_py_script("heat_the_oven_py_script", root=tmp_path) == {"ok": False}
	assert capsys.readouterr() == ("", f"{tmp_path.name}: heat_the_oven_py_script\nthe oven is warm\n")


def test_launcher_split_args_peels_only_a_leading_dash_c() -> None:
	assert pycli_launcher.split_args(["-C", "x", "book", "--k"]) == (
		Path("x"),
		["book", "--k"],
	)
	assert pycli_launcher.split_args(["-Cx", "book"]) == (Path("x"), ["book"])
	assert pycli_launcher.split_args(["book", "-C", "x"]) == (
		None,
		["book", "-C", "x"],
	)
	assert pycli_launcher.split_args([]) == (None, [])


# A schedule can name anything, even something the launcher would read as its own.
def test_a_name_starting_with_a_dash_goes_on_to_dispatch() -> None:
	given = py_cli_py_module.command_line("-Celsewhere", args=["-C", "x"])[3:]
	assert pycli_launcher.split_args(given) == (Path("."), ["-Celsewhere", "-C", "x"])


def test_launcher_refuses_outside_any_grove(tmp_path: Path, capsys) -> None:
	assert pycli_launcher.main(["-C", str(tmp_path), "anything"]) == 1
	err = capsys.readouterr().err
	assert "no `@Grove` found" in err
	assert "-C" in err


def test_py_entry_reruns_under_the_venv(tmp_path: Path, monkeypatch) -> None:
	venv_py = _make_venv_python(tmp_path)
	seen: dict[str, object] = {}

	def fake_run(cmd, **kwargs):
		seen["cmd"] = cmd
		return subprocess.CompletedProcess(cmd, 7)

	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(py_entry.subprocess, "run", fake_run)
	assert py_entry.main(["some_py_script"]) == 7
	assert seen["cmd"][0] == str(venv_py)
	assert seen["cmd"][1] == str(Path(py_entry.__file__).resolve())
	assert seen["cmd"][2:] == ["some_py_script"]


# A shell can find `pycli` inside `.venv` first. Rebuilding from there would
# take away the Python that runs the install.
@pytest.mark.parametrize("command", ["install_dependencies_py_script", "install_what_arrived_py_script"])
def test_a_command_that_can_rebuild_the_venv_runs_outside_it(tmp_path: Path, monkeypatch, command: str) -> None:
	venv_py = _make_venv_python(tmp_path)
	base = tmp_path / "base/python3"
	seen: list[list[str]] = []

	def fake_run(cmd, **kwargs):
		seen.append(cmd)
		return subprocess.CompletedProcess(cmd, 7)

	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(py_entry.subprocess, "run", fake_run)
	monkeypatch.setattr(py_entry.sys, "executable", str(venv_py))
	monkeypatch.setattr(py_entry.sys, "prefix", str(tmp_path / ".venv"))
	monkeypatch.setattr(py_entry.sys, "_base_executable", str(base))
	assert py_entry.main([command]) == 7
	assert seen == [[str(base), str(Path(py_entry.__file__).resolve()), command]]


def test_py_entry_refuses_without_a_venv(tmp_path: Path, monkeypatch, capsys) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	assert py_entry.main(["some_py_script"]) == 1
	payload = json.loads(capsys.readouterr().out)
	assert "install_dependencies_py_script" in payload["error"]


@pytest.mark.parametrize(("floor", "old", "new_enough"), [
	("3.14", (3, 9, 6), [(3, 14, 0), (3, 15, 2), (4, 0, 0)]), ("3.14.3", (3, 14, 1), [(3, 14, 3), (3, 15, 0)]),
])
def test_only_a_python_below_the_floor_is_told_which_one_the_grove_needs(
	tmp_path: Path, monkeypatch, floor: str, old: tuple, new_enough: list[tuple],
) -> None:
	monkeypatch.setattr(py_entry, "__file__", str(tmp_path / "py_entry.py"))
	assert py_entry.below_the_floor(old) == ""
	(tmp_path / ".python-version").write_text(f"{floor}\n", encoding="utf-8")
	said = py_entry.below_the_floor(old)
	assert f"Python {'.'.join(map(str, old))}," in said and f"Python {floor} or newer" in said
	assert [py_entry.below_the_floor(version) for version in new_enough] == ["" for _ in new_enough]
	(tmp_path / ".python-version").write_text("3.0\n", encoding="utf-8")
	assert py_entry.below_the_floor(old) == "" and py_entry.below_the_floor(old, held=f"{floor}\n") == said


def test_py_entry_allows_install_without_a_venv(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(py_entry.sys, "prefix", sys.base_prefix)
	monkeypatch.setattr(py_cli_py_module, "dispatch", lambda argv=None, **kwargs: 0)
	assert py_entry.main(["install_dependencies_py_script"]) == 0
	assert py_entry.main(["install_what_arrived_py_script"]) == 0
	assert py_entry.main(["install_what_arrived_py_script", "--concepts"]) == 1


def test_py_entry_allows_the_grove_check_without_a_venv(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(py_entry.sys, "prefix", sys.base_prefix)
	monkeypatch.setattr(py_cli_py_module, "dispatch", lambda argv=None, **kwargs: 0)
	assert py_entry.main(["install_dependencies_py_script", "--check"]) == 0
	assert py_entry.main(["operating_system_py_script"]) == 0
	assert py_entry.main(["set_up_an_orchard_py_script"]) == 0


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

def test_the_install_command_offers_the_override_only_on_a_managed_python(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_cli_py_module.sysconfig, "get_path", lambda name: str(tmp_path))
	command = py_cli_py_module._pip_install()
	assert command.endswith(" --install-launcher")
	assert "pip install --user ." not in command
	(tmp_path / "EXTERNALLY-MANAGED").write_text("", encoding="utf-8")
	assert py_cli_py_module._pip_install() == command + " --break-system-packages"


@pytest.mark.parametrize("facet", ["Py Module", "Py Script"])
def test_only_the_ambiguous_import_fails(tmp_path: Path, facet: str) -> None:
	first = _scratch_source(tmp_path, folder="First", name=f"Scratch Tool {facet}.py")
	second = _scratch_source(tmp_path, folder="Second", name=first.name)
	other = _scratch_source(tmp_path, folder="Third", name="Other Tool Py Module.py")
	finder = py_bootstrap._ModuleFinder(tmp_path)
	spec = finder.find_spec("other_tool_py_module", None)
	assert spec is not None and Path(spec.origin) == other
	name = py_lib_py_module.identifier_from_concept(first.stem)
	with pytest.raises(RuntimeError, match="duplicate Programmatic Name") as caught:
		finder.find_spec(name, None)
	assert name in str(caught.value)
	assert str(first) in str(caught.value) and str(second) in str(caught.value)


def test_only_importable_files_in_the_shared_tree_supply_names(tmp_path: Path) -> None:
	source = _scratch_source(tmp_path, folder="Tools", name="Scratch Tool Py Script.py")
	for folder in ("Artifacts", "node_modules", "dist", ".hidden"):
		_scratch_source(tmp_path, folder=f"Tools/{folder}/Nested", name=source.name)
	(tmp_path / source.name).touch()
	(source.parent / "Scratch Tool Py Module Test.py").touch()
	finder = py_bootstrap._ModuleFinder(tmp_path)
	spec = finder.find_spec("scratch_tool_py_script", None)
	assert spec is not None and Path(spec.origin) == source
	assert finder.find_spec("scratch_tool_py_module_test", None) is None
	assert finder.find_spec("absent_tool_py_module", None) is None


def test_a_link_cannot_supply_an_import_from_outside_the_code_folder(tmp_path: Path) -> None:
	code = tmp_path / "code"
	source = _scratch_source(tmp_path, folder="Draft", name="Scratch Tool Py Module.py")
	tools = code / "Subconcepts/Cultivar/Instances/Tools"
	tools.mkdir(parents=True)
	(tools / source.name).symlink_to(source)
	(tools / "Draft").symlink_to(source.parent, target_is_directory=True)
	assert py_bootstrap._ModuleFinder(code).find_spec("scratch_tool_py_module", None) is None
	other = tmp_path / "other"
	other.mkdir()
	(other / "Subconcepts").symlink_to(tmp_path / "Subconcepts", target_is_directory=True)
	assert py_bootstrap._ModuleFinder(other).find_spec("scratch_tool_py_module", None) is None


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_each_python_import_resolves_to_the_file_that_supplies_its_name() -> None:
	finder = py_bootstrap._ModuleFinder(py_bootstrap.CODE_FOLDER)
	for rel in version_control_py_module.listed_paths(name="*.py"):
		if rel.endswith((" Py Module.py", " Py Script.py")):
			source = py_bootstrap.CODE_FOLDER / rel
			name = py_lib_py_module.identifier_from_concept(source.stem)
			spec = finder.find_spec(name, None)
			assert spec is not None and Path(spec.origin) == source


def test_launcher_refuses_an_empty_or_unrecognized_inner_history(test_grove: Path, capsys) -> None:
	inner = test_grove / "other"
	inner.mkdir()
	version_control_repository_py_module.start_repository("dev", root=inner)
	assert pycli_launcher.main(["-C", str(inner)]) == 1
	(inner / "py_entry.py").write_text('raise AssertionError("ran an unrelated entry")\n', encoding="utf-8")
	(inner / "py_bootstrap.py").touch()
	version_control_py_module.commit_paths(["."], message="Unrelated files", root=inner)
	assert pycli_launcher.main(["-C", str(inner)]) == 1
	assert "py_entry.py" in capsys.readouterr().err
	(inner / "py_entry.py").unlink()
	version_control_py_module.commit_paths(["py_entry.py"], message="Remove the entry", root=inner)
	assert pycli_launcher.main(["-C", str(inner)]) == 1
	assert str(inner) in capsys.readouterr().err


def test_the_commit_cannot_change_between_finding_the_folder_and_reading_the_entry(
	test_grove: Path, monkeypatch, capfd
) -> None:
	first = version_control_py_module.current_commit()
	read = pycli_launcher.read_entry

	def advance(root, *, commit):
		assert root == test_grove and commit == first
		(root / "py_entry.py").write_text("# Unrecognized\n", encoding="utf-8")
		version_control_py_module.commit_paths(["py_entry.py"], message="Replace the entry")
		return read(root, commit=commit)

	with monkeypatch.context() as patch:
		patch.setattr(pycli_launcher, "read_entry", advance)
		assert pycli_launcher.main(["-C", str(test_grove), "operating_system_py_script", "--help"]) == 0
	assert "operating_system_py_script" in capfd.readouterr().out
	assert pycli_launcher.main(["-C", str(test_grove), "operating_system_py_script", "--help"]) == 1
	assert "py_entry.py" in capfd.readouterr().err


# A request chooses its commit, and another commit arrives before its server starts.
def test_a_start_at_a_chosen_commit_takes_nothing_from_a_later_one(test_grove: Path) -> None:
	source = py_lib_py_module.CommittedFiles()
	launcher = source.read_text(test_grove / "pycli_launcher.py")
	(test_grove / ".python-version").write_text("91.1\n", encoding="utf-8")
	version_control_py_module.commit_paths([".python-version"], message="Raise the floor")
	for name in ("pycli_launcher.py", "py_entry.py", "py_bootstrap.py"):
		(test_grove / name).unlink()
	words = ["install_dependencies_py_script", "--check", "--help"]

	def run(command: list[str]) -> subprocess.CompletedProcess[str]:
		return subprocess.run(command, cwd=test_grove, capture_output=True, text=True, timeout=30)

	chosen = run(py_cli_py_module.command_line(words[0], args=words[1:], commit=source.commit))
	assert chosen.returncode == 0 and "usage:" in chosen.stdout
	latest = run(py_cli_py_module.command_line(words[0], args=words[1:]))
	assert latest.returncode == 1 and "Python 91.1" in json.loads(latest.stdout)["error"]
	# A server started from an earlier commit looks for this line, then passes the file as text.
	assert launcher.startswith("# Grove Python launcher 1\n")
	assert run([sys.executable, "-I", "-c", launcher, "--from-clone", source.commit, *words]).stdout == chosen.stdout
	assert not any((test_grove / ".cache/pycli").iterdir())


# The author's terminal starts inside the `.venv`, where pip has no user site to install into.
@pytest.mark.parametrize("options, status", [([], 0), (["--break-system-packages"], 1)])
def test_the_machines_pip_gets_only_the_two_package_files_from_the_chosen_commit(
	test_grove: Path, monkeypatch, options: list[str], status: int,
) -> None:
	commit = version_control_py_module.current_commit()
	files = {name: (test_grove / name).read_bytes() for name in ("pycli_launcher.py", "pyproject.toml")}
	for name in files:
		(test_grove / name).write_text("newer", encoding="utf-8")
	version_control_py_module.commit_paths(list(files), message="Replace both package files")
	(test_grove / "setup.py").write_text("draft", encoding="utf-8")
	(test_grove / "pycli_launcher.py").unlink()
	monkeypatch.setattr(sys, "prefix", str(test_grove / ".venv"))
	monkeypatch.setattr(sys, "_base_executable", "/machine/python3")
	monkeypatch.setenv("PYTHONPATH", str(test_grove))
	run = subprocess.run
	packages = []

	def intercept(command, **kwargs):
		if command[0] == "git":
			return run(command, **kwargs)
		assert command == ["/machine/python3", "-m", "pip", "install", "--user", *options, "."]
		assert "PYTHONPATH" not in kwargs["env"]
		folder = Path(kwargs["cwd"])
		packages.append(folder)
		assert {file.name: file.read_bytes() for file in folder.iterdir()} == files
		(folder / "build").mkdir()
		return subprocess.CompletedProcess(command, status)

	monkeypatch.setattr(subprocess, "run", intercept)
	assert _install_launcher(*options, root=test_grove, commit=commit) == status
	assert len(packages) == 1 and not packages[0].exists()
	assert not (test_grove / "build").exists()


def test_installing_the_launcher_cannot_change_the_pip_destination(test_grove: Path) -> None:
	commit = version_control_py_module.current_commit()
	with pytest.raises(RuntimeError, match="usage"):
		_install_launcher("--target", "somewhere", root=test_grove, commit=commit)


def test_the_committed_floor_and_install_rules_apply_before_the_venv(test_grove: Path) -> None:
	floor = test_grove / ".python-version"
	floor.write_text("91.1\n", encoding="utf-8")
	refusal = _launch(test_grove, "assemble_files_py_script", status=1)
	assert "install_dependencies_py_script" in json.loads(refusal)["error"]
	assert "usage:" in _launch(test_grove, "install_dependencies_py_script", "--check", "--help")
	version_control_py_module.commit_paths([".python-version"], message="Raise the floor")
	refusal = _launch(test_grove, "install_dependencies_py_script", "--check", "--help", status=1)
	assert "Python 91.1" in json.loads(refusal)["error"]


# A fresh clone will not install until one of its files is corrected.
def test_a_correction_can_be_committed_before_the_first_install(test_grove: Path) -> None:
	(test_grove / "note.txt").write_text("corrected\n", encoding="utf-8")
	said = _launch(test_grove, "commit_a_writeset_py_script", "--message", "Correct the note", "--paths", '["note.txt"]')
	assert json.loads(said) == {"committed": version_control_py_module.current_commit()}
	assert not (test_grove / ".venv").exists() and not version_control_py_module.uncommitted_paths()


def test_a_work_grove_keeps_its_interpreter_and_directory_after_a_saved_deletion(test_grove: Path) -> None:
	pocket = test_grove / ".worktrees/pocket"
	version_control_worktree_py_module.open_worktree(
		pocket, name="work/pocket", commit=version_control_py_module.current_commit(),
	)
	_install_python(pocket)
	sub = pocket / "folder with spaces"
	sub.mkdir()
	tool = _scratch_service(pocket / py_bootstrap.CULTIVAR_INSTANCES / "Py", text=_TELL_WHERE)
	version_control_py_module.commit_paths([str(tool.parent.relative_to(pocket))], message="Add the service", root=pocket)
	(pocket / "py_entry.py").unlink()
	(pocket / "py_bootstrap.py").unlink()
	args = ["scratch_tool_py_service", "two words", "-C", "untouched"]
	reply = json.loads(_launch(sub, *args))
	assert reply == [str(pocket), str(sub), str(pocket / ".venv/bin/python"), args[1:]]
	assert not any((pocket / ".cache/pycli").iterdir())
	assert not (test_grove / ".cache/pycli").exists()


def test_service_discovery_and_dispatch_change_together_at_commit(test_grove: Path) -> None:
	_install_python(test_grove)
	service = _scratch_service(test_grove / py_bootstrap.CULTIVAR_INSTANCES / "Py", text=_SCRATCH_SERVICE)
	name = "scratch_tool_py_service"
	assert name not in _launch(test_grove, "--help")
	_launch(test_grove, name, status=1)
	folder = py_lib_py_module.grove_path(service.parent)
	version_control_py_module.commit_paths([folder], message="Add a service")
	assert name in _launch(test_grove)
	for file in service.parent.iterdir():
		file.unlink()
	assert json.loads(_launch(test_grove, name, "two words")) == ["two words"]
	assert json.loads(_launch(test_grove, name, "--thing", "No Such Thing", status=1))["error"]
	version_control_py_module.commit_paths([folder], message="Remove a service")
	assert name not in _launch(test_grove)
	_launch(test_grove, name, status=1)
	assert not any((test_grove / ".cache/pycli").iterdir())


def test_a_saved_input_uses_the_committed_default_until_the_default_is_committed(test_grove: Path) -> None:
	_install_python(test_grove)
	source = py_lib_py_module.CommittedFiles()
	file = test_grove / "note.mdai"
	file.write_text("Original", encoding="utf-8")
	version_control_py_module.commit_paths([file.name], message="Write a note")
	args = ["assemble_files_py_script", file.name]
	assert json.loads(_launch(test_grove, *args))["files"] == {"note": "Original"}

	file.write_text("Draft", encoding="utf-8")
	wrapper = source.named("Assemble Files Py Script Wrapper.mdai")
	text = source.read_text(wrapper).replace('"stem"', '"name"').replace("JSON key strategy:", "New key strategy:")
	wrapper.write_text(text, encoding="utf-8")
	for name in ("Assemble Files Py Script.py", "Assemble Files Py Module.py", "py_entry.py", "py_bootstrap.py"):
		source.named(name).write_text('raise AssertionError("draft")', encoding="utf-8")
	assert "New key strategy" not in _launch(test_grove, args[0], "--help")
	assert json.loads(_launch(test_grove, *args))["files"] == {"note": "Draft"}
	result = _launch(
		test_grove, "commit_a_writeset_py_script", "--message", "Change the default",
		"--paths", json.dumps([py_lib_py_module.grove_path(wrapper)]),
	)
	assert json.loads(result)["committed"]
	assert "New key strategy" in _launch(test_grove, args[0], "--help")
	assert json.loads(_launch(test_grove, *args))["files"] == {"note.mdai": "Draft"}
	assert py_lib_py_module.CommittedFiles().read_text(file) == "Original"
	assert not any((test_grove / ".cache/pycli").iterdir())


# A service finishes by importing a file that moved while it was running.
@pytest.mark.skipif(os.name != "posix", reason="The service handles SIGTERM on Unix")
def test_a_service_can_still_import_its_version_while_stopping(test_grove: Path) -> None:
	_install_python(test_grove)
	service = _scratch_service(test_grove / py_bootstrap.CULTIVAR_INSTANCES / "Py", text=_AT_SHUTDOWN)
	module = py_lib_py_module.CommittedFiles().named("Assemble Files Py Module.py")
	module.write_text('value = "first"\n', encoding="utf-8")
	old = py_lib_py_module.grove_path(module)
	first = version_control_py_module.commit_paths(
		[py_lib_py_module.grove_path(service.parent), old], message="Stage a delayed import",
	)
	name = "scratch_tool_py_service"
	with subprocess.Popen(
		[sys.executable, "-I", pycli_launcher.__file__, name, "--wait"],
		cwd=test_grove, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
	) as running:
		try:
			assert running.stdout.readline().strip() == "ready"
			moved = service.with_name(module.name)
			moved.write_text('value = "second"\n', encoding="utf-8")
			# Both paths exist on disk. Only one belongs to the call.
			assert json.loads(_launch(test_grove, name)) == ["first", first, first]
			module.unlink()
			second = version_control_py_module.commit_paths(
				[old, py_lib_py_module.grove_path(moved)], message="Move the file",
			)
			assert json.loads(_launch(test_grove, name)) == ["second", second, second]
		finally:
			running.terminate()
			out, err = running.communicate(timeout=20)
	assert running.returncode == 0, err
	assert json.loads(out) == ["first", first, second]
	assert not any((test_grove / ".cache/pycli").iterdir())


# The command moved a file for as long as it runs.
@pytest.mark.skipif(os.name != "posix", reason="A command is asked to stop on Unix")
def test_a_command_can_put_things_back_when_its_time_is_up(test_grove: Path, monkeypatch) -> None:
	_run_out_of_time(test_grove, monkeypatch=monkeypatch, text=(
		"import pathlib, signal, sys, time\n"
		"signal.signal(signal.SIGTERM, lambda *_: sys.exit())\n"
		"desk, away = pathlib.Path('letter.txt'), pathlib.Path('away.txt')\n"
		"away.write_text('Dear reader')\n"
		"try:\n"
		"	pathlib.Path('ready').touch()\n"
		"	time.sleep(30)\n"
		"finally:\n"
		"	away.rename(desk)\n"
	))
	assert (test_grove / "letter.txt").read_text(encoding="utf-8") == "Dear reader"
	assert not any((test_grove / ".cache/pycli").iterdir())


# The command waits for another one, which does not listen when it is asked to stop.
@pytest.mark.skipif(os.name != "posix", reason="The launcher receives SIGALRM on Unix")
def test_a_timeout_ends_the_command_and_the_call_inside_it(test_grove: Path, monkeypatch) -> None:
	# Longer than an interrupted Python waits for its programs by itself.
	monkeypatch.setattr(py_cli_py_module, "_STOP_SECONDS", 0.5)
	_run_out_of_time(test_grove, monkeypatch=monkeypatch, text=(
		"import os, pathlib, signal, sys, time\n"
		"import py_bootstrap, py_cli_py_module, py_lib_py_module\n"
		"def wait():\n"
		"	py_cli_py_module.run_command('scratch_tool_py_service', root=pathlib.Path.cwd(), args=['inner'])\n"
		"if not sys.argv[1:]:\n"
		"	sys.exit(py_lib_py_module.run_main(wait))\n"
		"signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
		"pathlib.Path('inner').write_text(str(os.getpid()))\n"
		"pathlib.Path('ready').touch()\n"
		"time.sleep(30)\n"
		"pathlib.Path('finished.txt').touch()\n"
	))
	# The launcher of the call inside removes its own copy.
	deadline = time.monotonic() + 20
	while any((test_grove / ".cache/pycli").iterdir()) and time.monotonic() < deadline:
		time.sleep(0.02)
	assert not any((test_grove / ".cache/pycli").iterdir())
	with pytest.raises(ProcessLookupError):
		os.kill(int((test_grove / "inner").read_text()), 0)
	assert not (test_grove / "finished.txt").exists()


def test_launcher_compares_the_installed_copy_to_the_commit_of_this_call(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	site_packages = tmp_path / "site-packages"
	site_packages.mkdir()
	working = test_grove / "pycli_launcher.py"
	installed = site_packages / working.name
	original = working.read_bytes()
	installed.write_bytes(original.replace(b"\n", b"\r\n"))
	monkeypatch.setattr(py_cli_py_module, "_site_packages_folders", lambda: [site_packages])
	monkeypatch.setattr(py_cli_py_module.shutil, "which", lambda name: None)
	missing = py_cli_py_module.check_launcher(py_lib_py_module.CommittedFiles())
	assert missing[0] == "fail"
	install = py_cli_py_module._pip_install()
	assert install in missing[1]
	monkeypatch.setattr(py_cli_py_module.shutil, "which", lambda name: "pycli")
	working.write_text("draft", encoding="utf-8")
	assert py_cli_py_module.check_launcher(py_lib_py_module.CommittedFiles())[0] == "ok"
	first = version_control_py_module.current_commit()
	version_control_py_module.commit_paths([working.name], message="Change the launcher")
	working.unlink()
	with monkeypatch.context() as patch:
		patch.setattr(py_bootstrap, "CALL_COMMIT", first)
		assert py_cli_py_module.check_launcher(py_lib_py_module.CommittedFiles())[0] == "ok"
	changed = py_cli_py_module.check_launcher(py_lib_py_module.CommittedFiles())
	assert changed[0] == "warn"
	assert "differs" in changed[1] and install in changed[1]
	installed.write_text("draft", encoding="utf-8")
	assert py_cli_py_module.check_launcher(py_lib_py_module.CommittedFiles())[0] == "ok"
	installed.unlink()
	unknown = py_cli_py_module.check_launcher(py_lib_py_module.CommittedFiles())
	assert unknown[0] == "warn" and install in unknown[1]


def test_run_py_script_reads_the_destination_commit_and_its_working_input(test_grove: Path, monkeypatch) -> None:
	source = py_lib_py_module.CommittedFiles()
	pocket = test_grove / ".worktrees/pocket"
	version_control_worktree_py_module.open_worktree(pocket, name="work/pocket", commit=source.commit)
	venv.EnvBuilder(symlinks=True).create(pocket / ".venv")
	wrapper = source.named("Assemble Files Py Script Wrapper.mdai").relative_to(test_grove)
	(pocket / wrapper).write_text(source.read_text(test_grove / wrapper).replace('"stem"', '"name"'), encoding="utf-8")
	(pocket / "note.mdai").write_text("Draft", encoding="utf-8")
	for name in ("py_entry.py", "py_bootstrap.py", "pycli_launcher.py"):
		(pocket / name).unlink()
	monkeypatch.setenv("PYTHONPATH", str(test_grove))
	monkeypatch.setenv("PYTHONHOME", str(test_grove))

	def read() -> dict:
		return py_cli_py_module.run_py_script("assemble_files_py_script", root=pocket, args=["note.mdai"])["files"]

	assert read() == {"note": "Draft"}
	version_control_py_module.commit_paths([wrapper.as_posix()], message="Use the whole name", root=pocket)
	assert read() == {"note.mdai": "Draft"}
	assert not any((pocket / ".cache/pycli").iterdir())
	assert not (test_grove / ".cache/pycli").exists()


def test_preparation_uses_the_original_instructions_and_the_working_profile(test_grove: Path) -> None:
	source = py_lib_py_module.CommittedFiles()
	digest = source.named("Grove Version Control Digest.mdai")
	original = source.read_text(digest)
	code = test_grove / ".cache/pycli/first" / source.commit
	shutil.copytree(test_grove, code, ignore=shutil.ignore_patterns(".git", ".cache"))
	digest.write_text("# Grove Version Control Digest\n\nNew instructions.\n", encoding="utf-8")
	version_control_py_module.commit_paths([py_lib_py_module.grove_path(digest)], message="Change the instructions")
	profile = source.named("User Profile.mdai").parent / "Artifacts/User Profile Artifact/User Profile Artifact.mdai"
	profile.parent.mkdir(parents=True, exist_ok=True)
	profile.write_text("Use the working profile.", encoding="utf-8")
	artifact_history_py_module.commit_paths([py_lib_py_module.grove_path(profile)], message="Write a profile")
	profile.write_text("An unfinished edit.", encoding="utf-8")

	script = source.named("Prepare an Agent Py Script.py").relative_to(test_grove)
	result = subprocess.run(
		[sys.executable, "-B", str(code / script)], cwd=test_grove,
		env={**os.environ, "PYTHONPATH": str(code)}, capture_output=True, text=True,
	)
	assert result.returncode == 0, result.stderr or result.stdout
	path = test_grove / json.loads(result.stdout)["bundle_path"]
	assert path.parent == test_grove / ".cache"
	bundle = json.loads(path.read_text(encoding="utf-8"))
	assert bundle["commit"] == source.commit
	assert bundle["files"][digest.stem] == original
	assert bundle["files"][profile.stem] == "Use the working profile."


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# A stand-in for a service: it turns back a thing it does not hold, as a
# service refuses to start, and otherwise prints what it was started with.
# It ends at once, where a service would stay up.
_SCRATCH_SERVICE = """import json
import sys

arguments = sys.argv[1:]
if arguments[:2] == ["--thing", "No Such Thing"]:
	print(json.dumps({"error": "no thing named No Such Thing"}))
	sys.exit(1)
print(json.dumps(arguments))
"""


def _scratch_service(cultivar: Path, *, text: str) -> Path:
	folder = cultivar / "Scratch Tool"
	folder.mkdir(parents=True)
	(folder / "Scratch Tool Py Service Wrapper.mdai").write_text(
		"# Scratch Tool Py Service Wrapper\n\nKeeps a scratch thing running.\n",
		encoding="utf-8",
	)
	service = folder / "Scratch Tool Py Service.py"
	service.write_text(text, encoding="utf-8")
	return service


def _run_out_of_time(root: Path, *, text: str, monkeypatch) -> None:
	_install_python(root)
	service = _scratch_service(root / py_bootstrap.CULTIVAR_INSTANCES / "Py", text=text)
	version_control_py_module.commit_paths([py_lib_py_module.grove_path(service.parent)], message="Wait for the timeout")
	# Let the command itself start before the clock runs out, even on a slow machine.
	communicate = subprocess.Popen.communicate

	def expire(running, *, timeout):
		while not (root / "ready").exists() and running.poll() is None:
			time.sleep(0.01)
		return communicate(running, timeout=timeout)

	with monkeypatch.context() as patch, pytest.raises(subprocess.TimeoutExpired):
		patch.setattr(subprocess.Popen, "communicate", expire)
		py_cli_py_module.run_command("scratch_tool_py_service", root=root, timeout=0.01)


def _install_launcher(*options: str, root: Path, commit: str) -> int:
	return py_entry.start(root=root, commit=commit, cwd=root, argv=["--install-launcher", *options])


def _make_venv_python(root: Path) -> Path:
	path = root / ".venv/bin/python"
	path.parent.mkdir(parents=True)
	path.write_text("", encoding="utf-8")
	return path


def _scratch_source(root: Path, *, folder: str, name: str) -> Path:
	source = root / "Subconcepts/Cultivar/Instances" / folder / name
	source.parent.mkdir(parents=True)
	source.write_text("", encoding="utf-8")
	return source


_AT_SHUTDOWN = """import json, signal, sys, threading
import py_bootstrap
import py_lib_py_module
import version_control_py_module
if "--wait" in sys.argv:
	stop = threading.Event()
	signal.signal(signal.SIGTERM, lambda *_: stop.set())
	print("ready", flush=True)
	assert stop.wait(timeout=15)
import assemble_files_py_module
print(json.dumps([
	assemble_files_py_module.value,
	py_lib_py_module.CommittedFiles().commit,
	version_control_py_module.current_commit(),
]))
"""


_TELL_WHERE = """import json, os, sys
import py_bootstrap
print(json.dumps([str(py_bootstrap.GROVE_FOLDER_ROOT), os.getcwd(), sys.executable, sys.argv[1:]]))
"""


def _install_python(root: Path) -> None:
	venv.EnvBuilder(symlinks=True).create(root / ".venv")


def _launch(*args: str | Path, status: int = 0) -> str:
	result = subprocess.run(
		[sys.executable, "-I", pycli_launcher.__file__, "-C", *args],
		capture_output=True, text=True, timeout=30,
	)
	assert result.returncode == status, result.stderr or result.stdout
	return result.stdout
