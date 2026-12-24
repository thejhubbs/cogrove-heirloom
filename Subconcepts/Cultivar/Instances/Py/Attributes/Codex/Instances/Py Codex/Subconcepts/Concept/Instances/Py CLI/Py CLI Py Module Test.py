import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import py_bootstrap
import artifact_history_py_module
import create_a_grove_py_module
import cultivar_py_module
import py_lib_py_module
import user_profile_py_module
import version_control_py_module
import py_cli_py_module
import py_entry
import pycli_launcher


def test_preparation_uses_the_original_instructions_and_the_working_profile(test_grove: Path) -> None:
	source = py_lib_py_module.CommittedFiles()
	digest = source.named("Grove Version Control Digest.mdai")
	original = source.read_text(digest)
	code = test_grove / ".cache/pycli/first" / source.commit
	create_a_grove_py_module.copy_tracked(source=test_grove, destination=code)
	digest.write_text("# Grove Version Control Digest\n\nNew instructions.\n", encoding="utf-8")
	version_control_py_module.commit_paths([py_lib_py_module.grove_path(digest)], message="Change the instructions")
	profile = user_profile_py_module.profile_path()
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


def test_discover_py_cli_commands_reads_siblings_from_the_py_script_wrapper_folder(
	tmp_path: Path, monkeypatch
) -> None:
	# Nothing here is tracked by git, so a git-backed lookup cannot see it.
	cultivar = tmp_path / "Scratch Cultivar"
	folder = cultivar / "Scratch Tool"
	folder.mkdir(parents=True)
	(folder / "Scratch Tool Py Script Wrapper.mdai").write_text(
		"# Scratch Tool Py Script Wrapper\n\nDoes a scratch thing.\n",
		encoding="utf-8",
	)
	(folder / "Scratch Tool Py Script.py").write_text("", encoding="utf-8")
	monkeypatch.setattr(cultivar_py_module, "iter_peer_cultivars", lambda: [cultivar])

	py_cli_commands = py_cli_py_module.discover_py_cli_commands()

	assert py_cli_commands == [
		py_cli_py_module.PyCliCommand(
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
	monkeypatch.setattr(cultivar_py_module, "iter_peer_cultivars", lambda: [cultivar])

	py_cli_commands = py_cli_py_module.discover_py_cli_commands()

	assert py_cli_commands == [
		py_cli_py_module.PyCliCommand(
			cultivar="Scratch Cultivar",
			name="scratch_tool_py_service",
			concept="Scratch Tool",
			facet="Py Service",
			path=service,
			definition="Keeps a scratch thing running.",
		)
	]


def test_every_dispatchable_executable_wrapper_has_a_definition() -> None:
	missing = [
		py_cli_command.concept
		for py_cli_command in py_cli_py_module.discover_py_cli_commands()
		if not py_cli_command.definition
	]
	assert missing == []


def test_print_help_lists_each_definition_beside_its_name(capsys) -> None:
	py_cli_command = py_cli_py_module.PyCliCommand(
		cultivar="Scratch Cultivar",
		name="scratch_tool_py_script",
		concept="Scratch Tool",
		facet="Py Script",
		path=Path("Scratch Tool Py Script.py"),
		definition="Does a scratch thing.",
	)
	py_cli_py_module.print_help([py_cli_command])
	out = capsys.readouterr().out
	assert "scratch_tool_py_script  Does a scratch thing." in out
	assert "Each `@Py Service`" not in out


def test_print_help_lists_each_py_service_apart_from_each_py_script(capsys) -> None:
	py_cli_command = py_cli_py_module.PyCliCommand(
		cultivar="Scratch Cultivar",
		name="scratch_tool_py_script",
		concept="Scratch Tool",
		facet="Py Script",
		path=Path("Scratch Tool Py Script.py"),
		definition="Does a scratch thing.",
	)
	service = py_cli_py_module.PyCliCommand(
		cultivar="Scratch Cultivar",
		name="scratch_tool_py_service",
		concept="Scratch Tool",
		facet="Py Service",
		path=Path("Scratch Tool Py Service.py"),
		definition="Keeps a scratch thing running.",
	)
	py_cli_py_module.print_help([py_cli_command, service])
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
	monkeypatch.setattr(cultivar_py_module, "iter_peer_cultivars", lambda: [cultivar])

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
	monkeypatch.setattr(cultivar_py_module, "iter_peer_cultivars", lambda: [cultivar])

	code = py_cli_py_module.dispatch(["scratch_tool_py_service", "--thing", "No Such Thing"])

	assert code == 1
	assert json.loads(capfd.readouterr().out) == {"error": "no thing named No Such Thing"}


def test_child_env_prepends_grove_folder_root(monkeypatch) -> None:
	monkeypatch.setenv("PYTHONPATH", "elsewhere")
	entries = py_cli_py_module.child_env()["PYTHONPATH"].split(os.pathsep)
	assert entries[0] == str(py_bootstrap.GROVE_FOLDER_ROOT)
	assert entries[1:] == ["elsewhere"]


def test_child_env_without_existing_pythonpath(monkeypatch) -> None:
	monkeypatch.delenv("PYTHONPATH", raising=False)
	assert py_cli_py_module.child_env()["PYTHONPATH"] == str(
		py_bootstrap.GROVE_FOLDER_ROOT
	)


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
		env=py_cli_py_module.child_env(),
		capture_output=True,
		text=True,
	)
	assert result.returncode == 0, result.stderr
	assert result.stdout.strip() == str(py_bootstrap.GROVE_FOLDER_ROOT)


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


def _fake_grove(root: Path) -> Path:
	root.mkdir(parents=True, exist_ok=True)
	for marker in pycli_launcher.MARKERS:
		(root / marker).write_text("", encoding="utf-8")
	return root


def test_launcher_finds_nearest_grove_from_a_subfolder(tmp_path: Path) -> None:
	outer = _fake_grove(tmp_path / "outer")
	inner = _fake_grove(outer / "Groves/inner")
	deep = inner / "Subconcepts/Cultivar/Instances"
	deep.mkdir(parents=True)
	assert pycli_launcher.find_grove_folder_root(deep) == inner.resolve()
	assert pycli_launcher.find_grove_folder_root(outer / "Groves") == outer.resolve()


def test_launcher_requires_both_markers(tmp_path: Path) -> None:
	(tmp_path / "py_entry.py").write_text("", encoding="utf-8")
	assert pycli_launcher.find_grove_folder_root(tmp_path) is None


def test_launcher_finds_this_grove_from_its_own_tree() -> None:
	start = Path(py_cli_py_module.__file__).parent
	assert pycli_launcher.find_grove_folder_root(start) == py_bootstrap.GROVE_FOLDER_ROOT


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


def test_launcher_refuses_outside_any_grove(tmp_path: Path, capsys) -> None:
	assert pycli_launcher.main(["-C", str(tmp_path), "anything"]) == 1
	err = capsys.readouterr().err
	assert "no `@Grove` found" in err
	assert "-C" in err


def test_launcher_runs_the_located_entry_as_if_started_there(
	tmp_path: Path, capfd
) -> None:
	grove = _fake_grove(tmp_path / "grove")
	(grove / "py_entry.py").write_text(
		"import os, sys\n"
		"print(os.getcwd())\n"
		"print(sys.argv[1:])\n",
		encoding="utf-8",
	)
	sub = grove / "deeper"
	sub.mkdir()
	assert pycli_launcher.main(["-C", str(sub), "book", "--flag"]) == 0
	out = capfd.readouterr().out.splitlines()
	assert Path(out[0]).resolve() == sub.resolve()
	assert out[1] == "['book', '--flag']"


def _make_venv_python(root: Path) -> Path:
	path = root / ".venv/bin/python"
	path.parent.mkdir(parents=True)
	path.write_text("", encoding="utf-8")
	return path


def test_launcher_prefers_the_venv_python(tmp_path: Path, monkeypatch) -> None:
	grove = _fake_grove(tmp_path / "grove")
	venv_py = _make_venv_python(grove)
	seen: dict[str, object] = {}

	def fake_run(cmd, **kwargs):
		seen["cmd"] = cmd
		return subprocess.CompletedProcess(cmd, 0)

	monkeypatch.setattr(pycli_launcher.subprocess, "run", fake_run)
	assert pycli_launcher.main(["-C", str(grove), "book"]) == 0
	assert seen["cmd"][0] == str(venv_py)
	assert seen["cmd"][2:] == ["book"]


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


def _scratch_source(root: Path, *, folder: str, name: str) -> Path:
	source = root / "Subconcepts/Cultivar/Instances" / folder / name
	source.parent.mkdir(parents=True)
	source.write_text("", encoding="utf-8")
	return source


def test_a_moved_file_resolves_from_the_tree(tmp_path: Path) -> None:
	moved = _scratch_source(tmp_path, folder="New Home", name="Scratch Tool Py Module.py")
	stale = tmp_path / "Subconcepts/Cultivar/Instances/Old Home/Scratch Tool Py Module.py"
	finder = py_bootstrap._ModuleFinder(
		{"scratch_tool_py_module": stale}, grove_folder_root=tmp_path
	)
	spec = finder.find_spec("scratch_tool_py_module", None)
	assert spec is not None
	assert Path(spec.origin) == moved


def test_an_unlisted_file_resolves_from_the_tree(tmp_path: Path) -> None:
	py_script = _scratch_source(tmp_path, folder="Scratch Tool", name="Scratch Tool Py Script.py")
	finder = py_bootstrap._ModuleFinder({}, grove_folder_root=tmp_path)
	spec = finder.find_spec("scratch_tool_py_script", None)
	assert spec is not None
	assert Path(spec.origin) == py_script


@pytest.mark.parametrize("outside", ["../open.py", "/drafts/open.py"])
def test_an_index_cannot_reach_outside_the_code_folder(tmp_path: Path, outside: str) -> None:
	index = tmp_path / "Module Probe Cache Output.mdai"
	index.write_text(f"### open_py_module\n\nPath: `{outside}`\n", encoding="utf-8")
	with pytest.raises(RuntimeError, match="outside the code folder"):
		py_bootstrap.parse_centralized_module_cache(tmp_path)


def test_a_live_cache_entry_wins_without_a_walk(tmp_path: Path) -> None:
	cached = _scratch_source(tmp_path, folder="Scratch Tool", name="Scratch Tool Py Module.py")
	finder = py_bootstrap._ModuleFinder(
		{"scratch_tool_py_module": cached}, grove_folder_root=tmp_path
	)
	spec = finder.find_spec("scratch_tool_py_module", None)
	assert spec is not None
	assert Path(spec.origin) == cached
	assert finder._tree is None


def test_a_name_the_tree_lacks_is_left_to_fail(tmp_path: Path) -> None:
	_scratch_source(tmp_path, folder="Scratch Tool", name="Scratch Tool Py Module.py")
	finder = py_bootstrap._ModuleFinder({}, grove_folder_root=tmp_path)
	assert finder.find_spec("absent_tool_py_module", None) is None
	# A name with neither ending never costs a walk.
	assert finder.find_spec("scratch_tool", None) is None


def test_two_files_with_one_name_fail_on_a_miss(tmp_path: Path) -> None:
	_scratch_source(tmp_path, folder="First", name="Scratch Tool Py Module.py")
	_scratch_source(tmp_path, folder="Second", name="Scratch Tool Py Module.py")
	finder = py_bootstrap._ModuleFinder({}, grove_folder_root=tmp_path)
	with pytest.raises(RuntimeError, match="duplicate Programmatic Name"):
		finder.find_spec("scratch_tool_py_module", None)


def test_the_tree_and_the_caches_name_the_same_files() -> None:
	# Pins the finder's naming rule and walk root to the rendered caches:
	# with every entry treated as a miss, the tree gives each name the
	# path its cache entry holds.
	root = py_bootstrap.GROVE_FOLDER_ROOT
	cached = dict(py_bootstrap.parse_centralized_module_cache(root))
	cached.update(py_bootstrap.parse_centralized_script_cache(root))
	finder = py_bootstrap._ModuleFinder({}, grove_folder_root=root)
	from_tree = {name: finder._from_tree(name) for name in cached}
	assert from_tree == cached


def test_py_entry_refuses_without_a_venv(tmp_path: Path, monkeypatch, capsys) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	assert py_entry.main(["some_py_script"]) == 1
	payload = json.loads(capsys.readouterr().out)
	assert "install_dependencies_py_script" in payload["error"]


def test_py_entry_tells_a_python_below_the_floor_which_python_the_grove_needs() -> None:
	said = py_entry.below_the_floor((3, 9, 6), floor_text="3.14\n")
	assert "Python 3.9.6" in said
	assert "Python 3.14 or newer" in said


@pytest.mark.parametrize("version", [(3, 14, 0), (3, 15, 2), (4, 0, 0)])
def test_py_entry_says_nothing_to_a_python_at_the_floor_or_above(version: tuple) -> None:
	assert py_entry.below_the_floor(version, floor_text="3.14\n") == ""


def test_py_entry_allows_install_without_a_venv(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(py_cli_py_module, "dispatch", lambda argv=None: 0)
	assert py_entry.main(["install_dependencies_py_script"]) == 0


def test_py_entry_allows_the_grove_check_without_a_venv(tmp_path: Path, monkeypatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(py_cli_py_module, "dispatch", lambda argv=None: 0)
	assert py_entry.main(["check_a_grove_py_script"]) == 0
	assert py_entry.main(["operating_system_py_script"]) == 0
