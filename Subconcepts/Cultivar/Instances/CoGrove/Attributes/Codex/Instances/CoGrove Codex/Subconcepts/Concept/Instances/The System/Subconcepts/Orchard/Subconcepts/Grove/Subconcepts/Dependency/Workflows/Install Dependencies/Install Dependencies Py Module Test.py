import json
import threading
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import shutil
from pathlib import Path

import pytest

import py_bootstrap
import artifact_history_py_module
import concept_py_module
import dependency_py_module
import command_py_module
import ide_extension_management_py_module as extensions
import ide_py_module
import orchard_py_module

import install_dependencies_py_module
import py_py_module as python
import ts_py_module as ts
import install_dependencies_py_script
import version_control_py_module
import version_control_repository_py_module


pytestmark = pytest.mark.usefixtures("dependency_sections")


def _write_dependency(
	root: Path,
	*,
	concept: str,
	packages: list[tuple[str, str]],
	npm_packages: list[tuple[str, str]] | None = None,
	ignore: list[str] | None = None,
	keep_searchable: list[str] | None = None,
	commands: list[tuple[str, str]] | None = None,
	ide_extensions: list[str] | None = None,
) -> None:
	root.mkdir(parents=True, exist_ok=True)
	lines = [f"# {concept}", ""]
	def entries(kind, *, items):
		if not items:
			return
		lines.extend([f"### {kind}", ""])
		for name, value in items:
			lines.extend([f"#### {name}", ""])
			if value:
				lines.extend([value, ""])

	if packages:
		lines.extend(["---", "", "## Introduces Py Dependencies", ""])
		entries("Python Packages", items=packages)
	if npm_packages:
		lines.extend(["---", "", "## Introduces Ts Dependencies", ""])
		entries("Npm Packages", items=npm_packages)
	if commands or ide_extensions or ignore is not None:
		lines.extend(["---", "", "## Introduces MachineAI Dependencies", ""])
		entries("Commands", items=commands)
		entries("IDE Extensions", items=[(name, "") for name in ide_extensions or []])
	if ignore is not None:
		lines.extend(["### Version Control", "", "#### Ignores", "", "```", *ignore, "```", ""])
	if keep_searchable is not None:
		lines.extend(["#### Keep Searchable", "", "```", *keep_searchable, "```", ""])
	(root / f"{concept}.mdai").write_text("\n".join(lines), encoding="utf-8")


def _package_json(root: Path) -> str:
	return ts._package_json_text(ts.npm_ranges(ts.declared_packages(root)), floors=ts._floors(root))


def test_normalize_pip_name_folds_case_and_separators() -> None:
	assert python.normalize_pip_name("Pillow") == "pillow"
	assert python.normalize_pip_name("pil_low") == "pil-low"
	assert python.normalize_pip_name("A.B_C") == "a-b-c"
	assert (
		python.normalize_pip_name("Pillow")
		== python.normalize_pip_name("pillow")
	)


def test_exact_version_is_refused(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="GroveCron", packages=[("croniter", "==6.2.2")])
	with pytest.raises(ValueError) as raised:
		python.declared_packages(tmp_path)
	assert "requirements.lock" in str(raised.value)


@pytest.mark.parametrize(("kind", "value"), [
	("packages", ">=bad"), ("packages", "~=1"), ("packages", ">=1,<"),
	("npm_packages", ">="), ("npm_packages", "^1.0 || ?"), ("npm_packages", "file:../local"),
])
def test_bad_ranges_name_the_file_before_writing_anything(tmp_path: Path, kind: str, value: str) -> None:
	entries = {"packages": [], kind: [("tool", value)]}
	_write_dependency(tmp_path, concept="Reader", ignore=["*.notes"], **entries)
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Reader.mdai declares tool"):
		install_dependencies_py_module.install(tmp_path)
	assert not (tmp_path / ".gitignore").exists()
	assert not (tmp_path / ".venv").exists()


# The reader needs two tools and a place for drafts. Each file has its own problem.
def test_each_bad_file_is_reported_before_the_install_can_write(tmp_path: Path, monkeypatch) -> None:
	_write_dependency(tmp_path, concept="Desk", packages=[("paper", "==1")])
	_write_dependency(tmp_path, concept="Reader", packages=[], commands=[("press", "newest")])
	_write_dependency(tmp_path, concept="Drafts", packages=[], ignore=[])
	_write_dependency(tmp_path, concept="Shelf", packages=[], ignore=["*.shelf"])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(tmp_path)
	message = str(raised.value)
	assert "Desk.mdai declares paper" in message
	assert "Reader.mdai declares press" in message
	assert "Drafts.mdai needs a closed fence" in message
	assert "Shelf.mdai" not in message
	assert all(path.suffix == ".mdai" for path in tmp_path.iterdir())


def test_prereleases_and_compound_ranges_keep_their_meaning(tmp_path: Path) -> None:
	_write_dependency(
		tmp_path, concept="Reader", packages=[("paper", ">=1.0rc1, !=1.2.*, <2")],
		npm_packages=[("print", ">=1.2.3-beta.1 <2.0.0 || 4.x"), ("desk", "1.0 - 2.1")],
	)
	declarations = python.declared_packages(tmp_path)
	assert python.requirement_tokens(declarations) == ["paper>=1.0rc1,!=1.2.*,<2"]
	assert ts.npm_ranges(ts.declared_packages(tmp_path)) == {
		"desk": "1.0 - 2.1", "print": ">=1.2.3-beta.1 <2.0.0 || 4.x",
	}


def test_a_bad_ignore_rule_does_not_hide_requirements_in_the_same_file(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Desk", packages=[("paper", ">=1")], commands=[("press", "")], ignore=[])
	declarations = python.declared_packages(tmp_path)
	assert python.requirement_tokens(declarations) == ["paper>=1"]
	assert [command.name for command in command_py_module.declared_commands(tmp_path)] == ["press"]
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Desk.mdai needs a closed fence"):
		install_dependencies_py_module.install(tmp_path)
	assert list(tmp_path.iterdir()) == [tmp_path / "Desk.mdai"]


def test_package_users_can_verify_both_installations_with_a_broken_ignore_fence(tmp_path: Path, monkeypatch) -> None:
	deps = install_dependencies_py_module
	_write_dependency(tmp_path, concept="Desk", packages=[("paper", ">=1")], npm_packages=[("ink", "^2.0")], ignore=[])
	verified = []

	def verify_python(root):
		assert python.requirement_tokens(python.declared_packages(root)) == ["paper>=1"]
		verified.append("python")

	def verify_npm(root):
		assert ts.npm_ranges(ts.declared_packages(root)) == {"ink": "^2.0"}
		verified.append("npm")

	monkeypatch.setattr(python, "verify_packages", verify_python)
	monkeypatch.setattr(ts, "verify_packages", verify_npm)
	for name in ("python", "npm"):
		with deps.using_packages(tmp_path, packages=name) as changing:
			assert not changing()
	assert verified == ["python", "npm"]


def test_invalid_npm_range_does_not_hide_stale_ignore_files(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Desk", packages=[], npm_packages=[("ink", "wrong")], ignore=["*.draft"])
	with pytest.raises(ValueError, match="invalid npm range"):
		ts.declared_packages(tmp_path)
	status, detail = version_control_py_module.check_ignore_files(tmp_path)
	assert status == "fail" and ".gitignore, .ignore" in detail
	assert list(tmp_path.iterdir()) == [tmp_path / "Desk.mdai"]


def test_declarations_union_ranges(tmp_path: Path) -> None:
	_write_dependency(
		tmp_path,
		concept="Alpha",
		packages=[("Pillow", ">=9"), ("croniter", "")],
		ignore=["*.alpha", "shared"],
	)
	_write_dependency(
		tmp_path,
		concept="Beta",
		packages=[("pillow", "<11"), ("croniter", ">=6.2.2,<7"), ("Ruff", "")],
		ignore=["shared", "beta-out/"],
	)
	decoy = tmp_path / "Decoy.mdai"
	decoy.write_text(
		"# Dependency\n\n---\n\n## Python Packages\n\n### not-a-package\n\n>=1\n",
		encoding="utf-8",
	)

	declarations = python.declared_packages(tmp_path)
	tokens = python.requirement_tokens(declarations)

	assert tokens == [
		"croniter>=6.2.2,<7",
		"pillow>=9,<11",
		"ruff",
	]
	assert "not-a-package" not in tokens
	described = python.describe_declarations(declarations)
	assert "Pillow>=9 (Alpha.mdai)" in described
	assert "pillow<11 (Beta.mdai)" in described
	assert "Ruff (Beta.mdai)" in described


def test_declared_line_round_trip() -> None:
	tokens = ["croniter>=6.2.2,<7", "pytest"]
	text = python._declared_line(tokens) + "\ncroniter==6.2.2\n"
	assert python.declared_tokens(text) == tokens
	assert python.declared_tokens("croniter==6.2.2\n") is None


def test_base_python_ignores_an_executable_inside_the_venv(tmp_path: Path) -> None:
	venv_py = tmp_path / ".venv/bin/python"
	venv_py.parent.mkdir(parents=True)
	venv_py.write_text("", encoding="utf-8")
	outside = tmp_path / "base/python3"
	outside.parent.mkdir()
	outside.write_text("", encoding="utf-8")
	cfg = tmp_path / ".venv/pyvenv.cfg"
	cfg.write_text(
		f"home = {outside.parent}\nexecutable = {venv_py}\n",
		encoding="utf-8",
	)
	assert python.base_python(tmp_path) == outside.resolve()


def test_a_rebuild_inside_the_venv_starts_again_under_the_base_python_before_it_writes(
	tmp_path: Path, monkeypatch
) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[("croniter", ">=1,<2")], ignore=[".env"])
	_with_launcher(tmp_path)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	monkeypatch.setattr(python.sys, "prefix", str(tmp_path / ".venv"))
	with pytest.raises(install_dependencies_py_module.NeedsBasePython):
		install_dependencies_py_module.install(tmp_path)
	assert not (tmp_path / ".gitignore").exists()


def test_lockfile_omits_the_grove_cultivar_egg_info(tmp_path: Path) -> None:
	(tmp_path / "pyproject.toml").write_text(
		'[project]\nname = "py-cli"\nversion = "0.1.0"\n',
		encoding="utf-8",
	)
	python._write_lock(
		tmp_path,
		tokens=["pytest"],
		freeze="pytest==9.1.1\npy-cli==0.1.0\n",
	)
	text = (tmp_path / "requirements.lock").read_text(encoding="utf-8")
	assert "py-cli" not in text
	assert "pytest==9.1.1" in text


def test_an_update_stops_before_losing_a_package_or_an_ignore_line(tmp_path: Path) -> None:
	peer = tmp_path / "Subconcepts/Cultivar/Instances/Extra/Attributes/Dependency/Instances/Extra Dependency/Extra Dependency.mdai"
	peer.parent.mkdir(parents=True)
	peer.write_text("# Extra Dependency\n\n---\n\n## Python Packages\n\n### croniter\n\n---\n\n## Git Ignore\n\n```\n.secret\n```\n")
	current = tmp_path / ".gitignore"
	current.write_text(".secret\n")
	environment = tmp_path / ".venv/held"
	environment.parent.mkdir()
	environment.touch()
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(tmp_path)
	assert peer.relative_to(tmp_path).as_posix() in str(raised.value)
	assert "Introduces Py Dependencies" in str(raised.value) and "Introduces MachineAI Dependencies" in str(raised.value)
	assert current.read_text() == ".secret\n" and environment.exists()
	_write_dependency(tmp_path, concept="Extra", packages=[("croniter", "")], ignore=[".secret"])
	peer.unlink()
	assert python.requirement_tokens(python.declared_packages(tmp_path)) == ["croniter"]
	assert ".secret\n" in version_control_py_module.ignore_files(tmp_path)[".gitignore"]


def test_an_npm_package_of_the_grove_joins_package_json_and_two_ranges_name_both(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")])
	_write_dependency(tmp_path, concept="Grove", packages=[], npm_packages=[("left-pad", "^1.3.0"), ("vitest", "^5.0.3")])
	text = _package_json(tmp_path)
	assert json.loads(text)["devDependencies"] == {"left-pad": "^1.3.0", "vitest": "^5.0.3"}

	_write_dependency(tmp_path, concept="Grove", packages=[], npm_packages=[("vitest", "^6.0.0")])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		_package_json(tmp_path)
	assert "vitest is given ^5.0.3 by Alpha.mdai and ^6.0.0 by Grove.mdai" in str(raised.value)


def test_this_grove_declares_the_gate_tools() -> None:
	declarations = python.declared_packages(py_bootstrap.GROVE_FOLDER_ROOT)
	tokens = python.requirement_tokens(declarations)
	assert "pytest" in tokens
	assert "ruff" in tokens
	assert "pip-audit" in tokens


def test_this_grove_declares_the_npm_packages_of_its_gate_and_its_extension() -> None:
	declarations = ts.declared_packages(py_bootstrap.GROVE_FOLDER_ROOT)
	declared = {(package.name, Path(package.path).stem) for package in declarations}
	assert {("typescript", "Ts Language"), ("vitest", "Ts Gate"), ("eslint", "ESLint")} <= declared
	assert {("@vscode/vsce", "CoGrove IDE Extension"), ("esbuild", "CoGrove IDE Extension")} <= declared


def test_npm_packages_are_read_with_their_ranges(tmp_path: Path) -> None:
	_write_dependency(
		tmp_path,
		concept="Alpha",
		packages=[("croniter", "")],
		npm_packages=[("@scope/tool", "^1.2.0"), ("left-pad", ""), ("spaced", ">=1.2   <2")],
	)
	declarations = ts.declared_packages(tmp_path)
	assert [(package.name, package.value, package.path) for package in declarations] == [
		("@scope/tool", "^1.2.0", "Alpha.mdai"),
		("left-pad", "", "Alpha.mdai"),
		("spaced", ">=1.2 <2", "Alpha.mdai"),
	]
	assert python.requirement_tokens(python.declared_packages(tmp_path)) == ["croniter"]


def test_package_json_holds_each_npm_package_the_way_npm_writes_it(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Beta", packages=[], npm_packages=[("vitest", "^5.0.3"), ("left-pad", "")])
	_write_dependency(tmp_path, concept="Alpha", packages=[], npm_packages=[("@scope/tool", "^1.2.0"), ("vitest", "^5.0.3")])
	text = _package_json(tmp_path)
	assert text == (
		"{\n"
		'  "name": "grove",\n'
		'  "private": true,\n'
		'  "type": "module",\n'
		'  "devDependencies": {\n'
		'    "@scope/tool": "^1.2.0",\n'
		'    "left-pad": "*",\n'
		'    "vitest": "^5.0.3"\n'
		"  }\n"
		"}\n"
	)


def test_an_npm_package_given_two_ranges_is_refused_with_both_paths_named(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")])
	_write_dependency(tmp_path, concept="Beta", packages=[], npm_packages=[("vitest", "^6.0.0")])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		_package_json(tmp_path)
	assert "vitest is given ^5.0.3 by Alpha.mdai and ^6.0.0 by Beta.mdai" in str(raised.value)


def test_no_range_and_the_any_range_are_one_range(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], npm_packages=[("left-pad", "")])
	_write_dependency(tmp_path, concept="Beta", packages=[], npm_packages=[("left-pad", "*")])
	text = _package_json(tmp_path)
	assert '"left-pad": "*"' in text


def test_each_command_is_held_to_its_highest_floor_with_each_file_that_declares_it(tmp_path: Path) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	assert command_py_module.declared_commands(tmp_path) == []
	_write_dependency(tmp_path, concept="Beta", packages=[], commands=[("node", ">=22.12"), ("npm", "")])
	_write_dependency(tmp_path, concept="Alpha", packages=[], commands=[("node", ">= 20")])
	_write_dependency(tmp_path, concept="Grove", packages=[], commands=[("node", ">=22.13"), ("jq", "")])

	found = command_py_module.declared_commands(tmp_path)

	assert [(item.name, item.floor, item.paths) for item in found] == [
		("jq", (), ("Grove.mdai",)),
		("node", (22, 13), ("Alpha.mdai", "Beta.mdai", "Grove.mdai")),
		("npm", (), ("Beta.mdai",)),
	]


def test_a_floor_that_is_no_lowest_version_is_refused(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], commands=[("node", "22.12")])

	with pytest.raises(ValueError, match="Alpha.mdai declares node"):
		command_py_module.declared_commands(tmp_path)


def test_package_json_gives_the_floors_of_node_and_npm_under_engines(tmp_path: Path) -> None:
	_write_dependency(
		tmp_path, concept="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")],
		commands=[("node", ">=22.12"), ("npm", ""), ("git", ">=2.30")],
	)
	_write_dependency(tmp_path, concept="Beta", packages=[], commands=[("node", ">=20"), ("npm", ">=10")])
	assert ts._floors(tmp_path) == {"node": (22, 12), "npm": (10,)}
	assert _package_json(tmp_path) == (
		"{\n"
		'  "name": "grove",\n'
		'  "private": true,\n'
		'  "type": "module",\n'
		'  "engines": {\n'
		'    "node": ">=22.12",\n'
		'    "npm": ">=10"\n'
		"  },\n"
		'  "devDependencies": {\n'
		'    "vitest": "^5.0.3"\n'
		"  }\n"
		"}\n"
	)


def test_a_floor_that_is_not_a_lowest_version_is_refused(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], commands=[("node", "^22")])
	with pytest.raises(ValueError, match="Alpha.mdai declares node with '\\^22'"):
		command_py_module.declared_commands(tmp_path)


def test_the_floor_of_python_is_written_into_python_version_and_requires_python(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], commands=[("python", ">=3.14"), ("pip", "")])
	_write_dependency(tmp_path, concept="Beta", packages=[], commands=[("python", "")])
	pyproject = tmp_path / "pyproject.toml"
	pyproject.write_text('[project]\nname = "py-cli"\nrequires-python = ">=3.9"\n\n[tool.ruff]\nsrc = []\n', encoding="utf-8")
	floors = command_py_module.minimums(tmp_path, names=("python",))

	written = python._write_version_files(tmp_path, floors=floors)

	assert written == [".python-version", "pyproject.toml"]
	assert (tmp_path / ".python-version").read_text(encoding="utf-8") == "3.14\n"
	assert pyproject.read_text(encoding="utf-8") == (
		'[project]\nname = "py-cli"\nrequires-python = ">=3.14"\n\n[tool.ruff]\nsrc = []\n'
	)
	assert python._write_version_files(tmp_path, floors=floors) == []


# The merge kept the explanation on the same line as the minimum.
@pytest.mark.parametrize("previous", ["3.14", "3.11"])
def test_the_installer_owns_only_the_minimum_in_the_project_table(tmp_path: Path, previous: str) -> None:
	project = tmp_path / "pyproject.toml"
	(tmp_path / ".python-version").write_bytes(b"3.14\n")
	other = (
		f'[tool.example]\r\nrequires-python = ">={previous}"\r\n'
		f'[project]\r\ndescription = """Example:\r\nrequires-python = ">={previous}"\r\n"""\r\n'
	)
	line = "\trequires-python  =  '>= {}'  # Keep the café open."
	project.write_bytes((other + line.format(previous)).encode())

	written = python._write_version_files(tmp_path, floors={"python": (3, 14)})

	assert written == ([] if previous == "3.14" else ["pyproject.toml"])
	assert project.read_bytes() == (other + line.format("3.14")).encode()
	assert python._write_version_files(tmp_path, floors={"python": (3, 14)}) == []


@pytest.mark.parametrize("text", [
	b'[tool.example]\nrequires-python = ">=3.11"\n',
	b'[project]\nrequires-python = ">=3.11,<4" # An upper bound\n',
	b'[project]\nrequires-python = ">=3.11"\nrequires-python = ">=3.12"\n',
	b'[project]\nrequires-python = ">=3.11" # \xff\n',
])
def test_a_minimum_the_installer_cannot_replace_leaves_every_version_file_alone(tmp_path: Path, text: bytes) -> None:
	project = tmp_path / "pyproject.toml"
	project.write_bytes(text)
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="pyproject.toml"):
		python._write_version_files(tmp_path, floors={"python": (3, 14), "node": (22,)})
	assert project.read_bytes() == text
	assert not (tmp_path / ".python-version").exists()
	assert not (tmp_path / ".nvmrc").exists()


@pytest.mark.parametrize("previous", ["Version Control", "Install Dependencies"])
def test_an_update_cannot_drop_exclusions_still_addressed_to_the_previous_provider(tmp_path: Path, monkeypatch, previous) -> None:
	grove = tmp_path / "grove"
	_write_dependency(grove, concept="Reader", packages=[], ignore=["*.draft"])
	_with_launcher(grove)
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	local = grove / "Local/Notes.mdai"
	local.parent.mkdir()
	hook = f"{previous} - Provides a Heading Hook - Keeps Files Out of Version Control"
	body = f"## Keeps Files Out of Version Control\n\n`@{hook}`\n\n```\n.env\n```\n"
	local.write_text("# Notes\n\n---\n\n" + body)
	ignored = grove / ".gitignore"
	ignored.write_text(".env\n")
	vc = version_control_py_module
	vc.commit_paths(["Local/Notes.mdai", ignored.name], message="Use the previous provider", root=grove)
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Local/Notes.mdai.*Version Control"):
		install_dependencies_py_module.install(grove)
	assert ignored.read_text() == ".env\n"
	assert not (grove / ".ignore").exists()

	# A prose mention of the old address asks for no exclusion.
	local.write_text(f"# Notes\n\nThe old hook was `@{hook}`.\n")
	vc.commit_paths(["Local/Notes.mdai"], message="Retire the declaration", root=grove)
	assert install_dependencies_py_module.install(grove)["ignore_files_written"] == [".gitignore", ".ignore"]


def test_an_install_protects_a_draft_then_repairs_and_rechecks_both_ignore_files(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	deps = install_dependencies_py_module
	vc = version_control_py_module
	grove = tmp_path / "grove"
	_write_dependency(grove, concept="Reader", packages=[], ignore=[".env", "drafts/"], keep_searchable=["drafts/"])
	_with_launcher(grove)
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	ignored = grove / ".gitignore"
	searchable = grove / ".ignore"
	ignored.write_text("# Old exclusions\n")
	searchable.write_text("# Old exceptions\n")
	vc.commit_paths([ignored.name, searchable.name], message="Keep the old files", root=grove)

	searchable.write_text("# Draft\n")
	status, detail = vc.check_ignore_files(grove)
	assert status == "fail" and ".gitignore, .ignore" in detail
	with pytest.raises(deps.InstallDependenciesError, match=r"\.ignore has uncommitted changes"):
		deps.install(grove)
	assert ignored.read_text() == "# Old exclusions\n"
	assert searchable.read_text() == "# Draft\n"

	searchable.write_text("# Old exceptions\n")
	assert deps.install(grove)["ignore_files_written"] == [".gitignore", ".ignore"]
	assert vc.check_ignore_files(grove)[0] == "ok"
	assert ".env" in ignored.read_text().splitlines()
	assert "!drafts/" in searchable.read_text().splitlines()
	assert deps.install(grove)["ignore_files_written"] == []


def test_a_draft_saved_while_checking_packages_is_also_protected(tmp_path: Path, monkeypatch) -> None:
	grove = tmp_path / "grove"
	_write_dependency(grove, concept="Reader", packages=[], ignore=[".env"])
	_with_launcher(grove)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	vc = version_control_py_module
	names = vc.write_ignore_files(grove, expected=vc.ignore_files(grove))
	vc.commit_paths(names, message="Keep the exclusions", root=grove)
	ignored = grove / ".gitignore"

	def save_draft(root, **kwargs):
		ignored.write_text("# Draft\n")

	monkeypatch.setattr(python, "_python_problem", save_draft)
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match=r"\.gitignore has uncommitted"):
		install_dependencies_py_module.install(grove)
	assert ignored.read_text() == "# Draft\n"


def test_an_install_never_mixes_a_new_minimum_into_an_authors_draft(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	deps = install_dependencies_py_module
	grove = tmp_path / "grove"
	_write_dependency(grove, concept="Reader", packages=[], commands=[("python", ">=3.14")])
	_with_launcher(grove)
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	project = grove / "pyproject.toml"
	project.write_text('[project]\nrequires-python = ">=3.11"\n')
	version_control_py_module.commit_paths([project.name], message="Keep the earlier minimum", root=grove)

	draft = '[project]\nrequires-python = ">=3.11" # An open question\n'
	project.write_text(draft)
	with pytest.raises(deps.InstallDependenciesError, match="pyproject.toml.*uncommitted"):
		deps.install(grove)
	assert project.read_text() == draft
	assert not (grove / ".python-version").exists()
	assert not (grove / ".gitignore").exists()

	version_control_py_module.commit_paths([project.name], message="Keep the question", root=grove)
	assert deps.install(grove)["version_files_written"] == [".python-version", "pyproject.toml"]
	assert project.read_text() == draft.replace("3.11", "3.14")
	assert deps.install(grove)["version_files_written"] == []

	# Once the commit agrees with the declaration, even a new draft minimum stays out of the install.
	version_control_py_module.commit_paths([project.name, ".python-version"], message="Raise the minimum", root=grove)
	project.write_text(draft)
	assert deps.install(grove)["version_files_written"] == []
	assert project.read_text() == draft


@pytest.mark.parametrize("name", [".python-version", ".nvmrc"])
def test_an_install_keeps_an_authors_new_minimum_until_commit(
	test_grove: Path, monkeypatch: pytest.MonkeyPatch, name: str,
) -> None:
	# A second author is still working on the minimum in one of the files.
	file = test_grove / name
	draft = file.read_text().strip() + ".4\n"
	file.write_text(draft)
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)
	monkeypatch.setattr(ts, "_installed_node_problem", lambda *args, **kwargs: None)
	monkeypatch.setattr(ts, "_run_npm", lambda *args, **kwargs: pytest.fail("started npm while a draft needed protection"))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match=f"{name} has uncommitted"):
		install_dependencies_py_module.install()
	assert file.read_text() == draft
	assert version_control_py_module.uncommitted_paths() == [name]


def test_the_floor_of_node_is_written_into_nvmrc(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], commands=[("node", ">=22.24"), ("npm", ">=10")])
	floor = ts._floors(tmp_path)["node"]

	written = ts._node_version(tmp_path, floor=floor, check_only=False)

	assert written == [".nvmrc"]
	assert (tmp_path / ".nvmrc").read_text(encoding="utf-8") == "22.24\n"
	assert not (tmp_path / "pyproject.toml").exists()
	assert ts._node_version(tmp_path, floor=floor, check_only=False) == []


def test_a_pyproject_with_no_requires_python_line_is_refused(tmp_path: Path) -> None:
	(tmp_path / "pyproject.toml").write_text('[project]\nname = "py-cli"\n', encoding="utf-8")
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="no requires-python line"):
		python._write_version_files(tmp_path, floors={"python": (3, 14)})
	assert not (tmp_path / ".python-version").exists()


def test_package_json_is_written_only_where_its_text_differs(tmp_path: Path) -> None:
	text = _package_json(tmp_path)
	assert ts._write_package_json(tmp_path, text=text) is True
	assert ts._write_package_json(tmp_path, text=text) is False
	path = tmp_path / ts.NODE_PACKAGE_FILE_NAME
	path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
	assert ts._write_package_json(tmp_path, text=text) is True
	assert path.read_bytes() == text.encode("utf-8")


def _locks(root: Path) -> None:
	declarations = python.declared_packages(root)
	python._write_lock(
		root, tokens=python.requirement_tokens(declarations),
		freeze="croniter==1.0\n" if declarations else "",
	)
	text = _package_json(root)
	(root / "package.json").write_text(text, encoding="utf-8")
	manifest = json.loads(text)
	packages = {"": manifest}
	for name in manifest["devDependencies"]:
		packages["node_modules/" + name] = {"version": "5.1.1"}
	(root / "package-lock.json").write_text(json.dumps({"lockfileVersion": 3, "packages": packages}), encoding="utf-8")


def _with_launcher(root: Path) -> None:
	version_control_repository_py_module.start_repository("dev", root=root)
	(root / ".venv/bin").mkdir(parents=True)
	launcher = root / "pycli_launcher.py"
	launcher.write_text("# Grove Python launcher 1\n", encoding="utf-8")
	_locks(root)
	version_control_py_module.commit_paths(
		[launcher.name, "requirements.lock", "package.json", "package-lock.json"], message="Keep the choices", root=root
	)
	launcher.write_text("# draft\n", encoding="utf-8")


def test_the_install_uses_the_commit_and_leaves_all_three_drafts_alone(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	grove = tmp_path / "grove"
	_write_dependency(grove, concept="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")])
	_with_launcher(grove)
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	for name in ("requirements.lock", "package.json", "package-lock.json"):
		(grove / name).write_text("draft\n", encoding="utf-8")

	result = install_dependencies_py_module.install(grove)

	assert (result["npm_declared"], result["package_json_written"]) == ({"vitest": "^5.0.3"}, False)
	assert (grove / "node_modules/installed").read_text(encoding="utf-8") == _package_json(grove)
	local = grove / ".venv/bin/pycli_launcher.py"
	assert local.read_text(encoding="utf-8") == "# Grove Python launcher 1\n"
	local.write_text("# stale\n", encoding="utf-8")
	assert install_dependencies_py_module.install(grove)["package_json_written"] is False
	assert local.read_text(encoding="utf-8") == "# Grove Python launcher 1\n"
	assert sum(line.startswith("ci ") for line in _asked(tmp_path)) == 1
	for name in ("requirements.lock", "package.json", "package-lock.json"):
		assert (grove / name).read_text(encoding="utf-8") == "draft\n"


# A tool can create its cache without changing any installed version.
def test_npm_sees_the_packages_with_or_without_its_hidden_lock(tmp_path: Path) -> None:
	deps = install_dependencies_py_module
	grove = tmp_path / "grove"
	_write_dependency(grove, concept="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")])
	_with_launcher(grove)
	packages = grove / "node_modules"
	manifest = packages / "vitest/package.json"
	manifest.parent.mkdir(parents=True)
	manifest.write_text('{"name":"vitest","version":"5.1.1"}')
	(packages / ".vite").mkdir()
	deps.verify_packages(grove, packages="npm")

	# A hidden lock can retain 5.1.1 when only the contents of a file change.
	shutil.copyfile(grove / "package-lock.json", packages / ".package-lock.json")
	manifest.write_text('{"name":"vitest","version":"5.1.2"}')
	with pytest.raises(deps.InstallDependenciesError, match="vitest installed at 5.1.2, locked at 5.1.1"):
		deps.verify_packages(grove, packages="npm")


def test_reuse_still_holds_node_to_its_floor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	grove = tmp_path / "grove"
	_write_dependency(grove, concept="Alpha", packages=[], commands=[("node", ">=77")])
	_with_launcher(grove)
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}", ci_exit=1).parent))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="npm says so"):
		install_dependencies_py_module.install(grove)
	assert _asked(tmp_path)[-1].startswith("ci --dry-run --offline --ignore-scripts --include=dev --engine-strict")
	assert not (grove / "node_modules").exists()


def test_a_fresh_install_seeds_the_local_map_from_the_commit_before_creating_the_venv(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	root = tmp_path / "grove"
	_write_dependency(root, concept="Alpha", packages=[], ignore=[".cache/"])
	version_control_repository_py_module.start_repository("dev", root=root)
	module = "Subconcepts/Cultivar/Instances/Alpha/Alpha Ts Module.ts"
	path = root / module
	path.parent.mkdir(parents=True)
	path.write_text("export {};\n", encoding="utf-8")
	_locks(root)
	version_control_py_module.commit_paths(
		[module, "requirements.lock", "package.json", "package-lock.json"], message="Add Alpha", root=root,
	)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	path.rename(path.with_name("Draft Ts Module.ts"))

	def before_install(root: Path, **kwargs) -> None:
		assert not (root / ".venv").exists()
		entries = json.loads((root / ".cache/tsconfig.paths.json").read_bytes())["compilerOptions"]["paths"]
		assert entries == {"alpha_ts_module": ["../" + module]}
		raise RuntimeError("stop before pip")

	monkeypatch.setattr(python, "_install_python", before_install)
	with pytest.raises(RuntimeError, match="stop before pip"):
		install_dependencies_py_module.install(root)


def test_the_install_writes_nothing_where_an_npm_package_is_given_two_ranges(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")], ignore=[".env"])
	_write_dependency(tmp_path, concept="Beta", packages=[], npm_packages=[("vitest", "^6.0.0")])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="by Alpha.mdai and"):
		install_dependencies_py_module.install(tmp_path)
	assert not (tmp_path / ".gitignore").exists()
	assert not (tmp_path / "package.json").exists()


def test_a_keep_searchable_line_its_git_ignore_does_not_hold_stops_the_install_before_it_writes(
	tmp_path: Path,
) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], ignore=[".env", "/notes/"], keep_searchable=["/notes/"])
	_write_dependency(tmp_path, concept="Beta", packages=[], ignore=[".env"], keep_searchable=["/drafts/"])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(tmp_path)
	assert (
		"Beta.mdai holds '/drafts/'"
	) in str(raised.value)
	assert "Alpha" not in str(raised.value)
	assert not (tmp_path / ".gitignore").exists()
	assert not (tmp_path / ".ignore").exists()


# PATH with `folder` first, so its `npm` stands in, and git is still found.
def _path_with(folder: Path) -> str:
	return f"{folder}{os.pathsep}{os.environ.get('PATH', '')}"


def test_npm_packages_that_do_not_install_are_refused_in_npms_words(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	grove = tmp_path / "grove"
	_write_dependency(grove, concept="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")])
	_with_launcher(grove)
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)
	# git stays reachable, so only npm is missing.
	only_git = tmp_path / "only-git"
	only_git.mkdir()
	(only_git / "git").symlink_to(shutil.which("git"))
	monkeypatch.setenv("PATH", str(only_git))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="npm is not on PATH"):
		install_dependencies_py_module.install(grove)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}", ci_exit=1).parent))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="npm says so"):
		install_dependencies_py_module.install(grove)


# ---------------------------------------------------------------------------
# Recommended extensions
# ---------------------------------------------------------------------------

def test_ide_extensions_are_read_once_without_case_with_each_file_that_declares_them(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Beta", packages=[], ide_extensions=["Pub.Tool", "pub.lint"])
	_write_dependency(tmp_path, concept="Alpha", packages=[], ide_extensions=["pub.tool"])
	_write_dependency(tmp_path, concept="Grove", packages=[], ide_extensions=["other.speller"])

	assert extensions.declared_extensions(tmp_path) == {
		"other.speller": ["Grove.mdai"],
		"pub.lint": ["Beta.mdai"],
		"pub.tool": ["Alpha.mdai", "Beta.mdai"],
	}


def test_an_invalid_extension_names_its_declarer_before_the_install_writes(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], ide_extensions=["--bad.id"])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Alpha.*--bad.id"):
		install_dependencies_py_module.install(tmp_path)
	assert not (tmp_path / ".gitignore").exists()


def test_the_recommendations_are_written_only_when_the_editor_would_change_them(tmp_path: Path) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[], ide_extensions=["pub.tool"])
	names = list(extensions.declared_extensions(tmp_path))
	recommend = extensions.recommend
	file = recommend(tmp_path, extension_ids=names)
	assert file
	assert (tmp_path / file).is_file()
	assert recommend(tmp_path, extension_ids=names) is None


def test_recommendations_follow_the_artifact_without_changing_the_shared_copy(test_grove: Path) -> None:
	path = ide_py_module.recommended_extensions_path()
	tracked = tuple(version_control_py_module.tracked_paths())
	assert path not in tracked
	assert not (test_grove / path).exists()

	def refresh() -> set[str]:
		assert not version_control_py_module.stale_ignore_files(test_grove, expected=version_control_py_module.ignore_files(test_grove))
		ids = list(extensions.declared_extensions(test_grove))
		assert extensions.recommend(test_grove, extension_ids=ids) == path
		assert (test_grove / path).read_text() == ide_py_module.recommended_extensions_text(ids)
		assert not version_control_py_module.uncommitted_paths()
		return set(ids)

	shared = refresh()
	harness = concept_py_module.Concept.parse("Codex Harness")
	artifact = harness.collector("Artifacts") / "Codex Harness Artifact" / "Codex Harness Artifact.mdai"
	artifact.parent.mkdir(parents=True)
	artifact.write_text(
		"# Codex Harness Artifact\n\n---\n\n## Introduces `@MachineAI` Dependencies\n\n`@MachineAI - Provides a Heading Hook - Introduces MachineAI Dependencies`\n\n"
		"### IDE Extensions\n\n#### reader.tool\n"
	)
	rel = artifact.relative_to(test_grove).as_posix()
	artifact_history_py_module.commit_paths([rel], message="Use the reader")
	assert refresh() == shared | {"reader.tool"}
	artifact.unlink()
	artifact_history_py_module.commit_paths([rel], message="Remove the reader")
	assert refresh() == shared


def test_this_grove_recommends_the_extension_of_each_gate_and_its_own() -> None:
	names = set(extensions.declared_extensions(py_bootstrap.GROVE_FOLDER_ROOT))
	assert {"charliermarsh.ruff", "dbaeumer.vscode-eslint", "local.cogrove-ide"} <= names


# ---------------------------------------------------------------------------
# An `@Heirloom`
# ---------------------------------------------------------------------------

def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _heirloom(tmp_path: Path) -> Path:
	heirloom = orchard_py_module.heirloom_folder(tmp_path / "Orchard")
	heirloom.mkdir(parents=True)
	orchard_py_module.groves_folder(tmp_path / "Orchard").mkdir(parents=True)
	_git("init", "-q", root=heirloom)
	return heirloom


def _as_cloned(root: Path) -> None:
	_git("add", "-A", root=root)
	_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "cloned", root=root)


def _in_step(root: Path) -> None:
	# Each file the install writes, as the declarations write it.
	floors = command_py_module.minimums(root, names=("python", "node"))
	for name, text in version_control_py_module.ignore_files(root).items():
		(root / name).write_text(text, encoding="utf-8")
	_locks(root)
	python._write_version_files(root, floors=floors)
	ts._node_version(root, floor=floors.get("node"), check_only=False)
	extensions.recommend(
		root, extension_ids=list(extensions.declared_extensions(root))
	)


def _npm_answering(folder: Path, *, ls_exit: int, ls_said: str, ci_exit: int = 0) -> Path:
	npm = folder / "npm"
	npm.write_text(
		"#!/bin/sh\n"
		f'echo "$@" >> "{folder}/asked"\n'
		'if [ "$1" = ci ]; then\n'
		'\tmkdir node_modules && cp package.json node_modules/installed\n'
		'\techo "npm says so" >&2\n'
		f"\texit {ci_exit}\n"
		"fi\n"
		'if [ -f node_modules/installed ]; then\n'
		'\tprintf \'{"dependencies":{"vitest":{"version":"5.1.1","path":"%s/node_modules/vitest"}}}\\n\' "$PWD"\n'
		"else\n"
		f"\tprintf '%s\\n' '{ls_said}'\n"
		"fi\n"
		f"exit {ls_exit}\n",
		encoding="utf-8",
	)
	npm.chmod(0o755)
	return npm


def _asked(folder: Path) -> list[str]:
	asked = folder / "asked"
	return asked.read_text(encoding="utf-8").splitlines() if asked.is_file() else []


def test_an_heirloom_is_told_apart_by_where_it_sits(tmp_path: Path) -> None:
	heirloom = _heirloom(tmp_path)
	planted = orchard_py_module.groves_folder(tmp_path / "Orchard") / "Sandbox"
	planted.mkdir()
	_git("init", "-q", root=planted)
	loose = tmp_path / "loose"
	loose.mkdir()
	assert install_dependencies_py_module._in_heirloom(heirloom) is True
	assert install_dependencies_py_module._in_heirloom(planted) is False
	# An `@Heirloom` is a clone, so a folder with no repository is none.
	assert install_dependencies_py_module._in_heirloom(loose) is False


def test_in_an_heirloom_the_install_names_each_tracked_file_it_would_write_and_writes_nothing(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(
		heirloom, concept="Alpha", packages=[("croniter", ">=1,<2")], npm_packages=[("vitest", "^5.0.3")], ignore=[".env"]
	)
	(heirloom / ".gitignore").write_text("undeclared/\n", encoding="utf-8")
	(heirloom / "package.json").write_text("{}\n", encoding="utf-8")
	_as_cloned(heirloom)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))

	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(heirloom)

	message = str(raised.value)
	for named in (
		".gitignore, which the declarations change",
		".ignore, which the declarations change",
		"requirements.lock, which is missing",
		"package.json, which the declarations change",
	):
		assert named in message
	assert message.endswith("The install has written nothing.")
	assert _git("status", "--porcelain", "--untracked-files=all", root=heirloom) == ""
	assert _asked(tmp_path) == []


def test_in_an_heirloom_a_version_file_the_floors_change_is_named_and_nothing_is_written(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(
		heirloom, concept="Alpha", packages=[("croniter", ">=1,<2")], ignore=[".env"], commands=[("python", ">=3.14")]
	)
	(heirloom / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.14"\n', encoding="utf-8")
	_in_step(heirloom)
	(heirloom / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.14"  # Keep this note.\n')
	(heirloom / ".python-version").write_text("3.13\n", encoding="utf-8")
	_as_cloned(heirloom)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))

	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(heirloom)

	assert ".python-version, which the declarations change" in str(raised.value)
	assert "pyproject.toml" not in str(raised.value)
	assert _git("status", "--porcelain", "--untracked-files=all", root=heirloom) == ""


def test_in_an_heirloom_an_nvmrc_the_floor_of_node_changes_is_named_and_nothing_is_written(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(
		heirloom, concept="Alpha", packages=[("croniter", ">=1,<2")], ignore=[".env"], commands=[("node", ">=22.24")]
	)
	_in_step(heirloom)
	(heirloom / ".nvmrc").write_text("20\n", encoding="utf-8")
	_as_cloned(heirloom)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))

	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(heirloom)

	assert ".nvmrc, which the declarations change" in str(raised.value)
	assert _git("status", "--porcelain", "--untracked-files=all", root=heirloom) == ""


def test_in_an_heirloom_a_package_lock_npm_finds_stale_stops_the_install_before_it_writes(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(
		heirloom, concept="Alpha", packages=[("croniter", ">=1,<2")], npm_packages=[("vitest", "^6.0.0")], ignore=[".env"]
	)
	_in_step(heirloom)
	_as_cloned(heirloom)
	problems = json.dumps({"problems": ["invalid: vitest@5.1.1 node_modules/vitest", "missing: left-pad@^1.3.0"]})
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=1, ls_said=problems).parent))

	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(heirloom)

	assert (
		"package-lock.json, which does not lock what package.json asks for "
		"(npm ls finds invalid: vitest@5.1.1 node_modules/vitest, and 1 more)"
	) in str(raised.value)
	assert "package.json, which" not in str(raised.value)
	assert _asked(tmp_path) == ["ls --all --include=dev --json --package-lock-only"]
	assert _git("status", "--porcelain", "--untracked-files=all", root=heirloom) == ""
	(heirloom / "package-lock.json").unlink()
	_as_cloned(heirloom)
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="package-lock.json, which is missing"):
		install_dependencies_py_module.install(heirloom)


def test_an_heirloom_writes_its_own_ignored_recommendations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	heirloom = _heirloom(tmp_path)
	path = ide_py_module.recommended_extensions_path()
	_write_dependency(
		heirloom, concept="Reader", packages=[], ide_extensions=["reader.tool"], ignore=[".venv/", ".cache/", "/" + path],
	)
	_in_step(heirloom)
	(heirloom / path).unlink()
	(heirloom / "pycli_launcher.py").write_text("# Grove Python launcher 1\n", encoding="utf-8")
	_as_cloned(heirloom)
	(heirloom / ".venv/bin").mkdir(parents=True)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)

	assert install_dependencies_py_module.install(heirloom)["recommended_extensions_written"]
	assert (heirloom / path).read_text() == ide_py_module.recommended_extensions_text(["reader.tool"])
	assert not install_dependencies_py_module.install(heirloom)["recommended_extensions_written"]
	assert not version_control_py_module.uncommitted_paths(root=heirloom)


def test_in_an_heirloom_npm_installs_what_the_lock_locks_and_saves_nothing(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(
		heirloom, concept="Alpha", packages=[("croniter", ">=1,<2")], npm_packages=[("vitest", "^5.0.3")], ignore=[".env", ".venv/", ".cache/", "node_modules/"]
	)
	_in_step(heirloom)
	recommended = heirloom / ide_py_module.recommended_extensions_path()
	recommended.write_text(ide_py_module.recommended_extensions_text(["other.tool"]))
	(heirloom / "pycli_launcher.py").write_text("# Grove Python launcher 1\n", encoding="utf-8")
	_as_cloned(heirloom)
	(heirloom / ".venv/bin").mkdir(parents=True)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)
	(heirloom / "requirements.lock").write_text("draft\n", encoding="utf-8")

	result = install_dependencies_py_module.install(heirloom)

	assert (result["mode"], result["ignore_files_written"], result["package_json_written"]) == ("lock", [], False)
	assert (heirloom / "requirements.lock").read_text(encoding="utf-8") == "draft\n"
	(heirloom / "requirements.lock").write_text("# declared: croniter>=1,<2\ncroniter==1.0\n", encoding="utf-8")
	assert json.loads((heirloom / ".cache/tsconfig.paths.json").read_bytes())["compilerOptions"]["paths"] == {}
	assert (heirloom / ".venv/bin/pycli_launcher.py").read_bytes() == (heirloom / "pycli_launcher.py").read_bytes()
	assert result["recommended_extensions_written"] is False
	assert recommended.read_text() == ide_py_module.recommended_extensions_text(["other.tool"])
	assert _asked(tmp_path) == [
		"ls --all --include=dev --json --package-lock-only",
		"ci --include=dev --engine-strict --no-audit --no-fund",
		"ls --all --include=dev --json --long",
	]
	assert _git("status", "--porcelain", "--untracked-files=all", root=heirloom) == ""


def test_in_an_heirloom_a_stale_lockfile_is_refused_before_any_start_under_the_base_python(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(heirloom, concept="Alpha", packages=[("croniter", ">=1,<2")], ignore=[".env"])
	_in_step(heirloom)
	(heirloom / "requirements.lock").write_text("# declared: croniter\ncroniter==1.0\n", encoding="utf-8")
	_as_cloned(heirloom)
	venv = heirloom / ".venv"
	venv.mkdir()
	monkeypatch.setattr(python.sys, "prefix", str(venv))
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	with pytest.raises(
		install_dependencies_py_module.InstallDependenciesError,
		match="requirements.lock, which was resolved from another declared set",
	):
		install_dependencies_py_module.install(heirloom)


# A change waits for the last user of this folder. Other folders keep working.
def test_changing_packages_waits_for_the_last_user_in_this_folder(tmp_path: Path, monkeypatch) -> None:
	deps = install_dependencies_py_module
	monkeypatch.setattr(deps, "verify_packages", lambda *args, **kwargs: None)
	reached = threading.Event()
	leave = threading.Event()

	def change() -> None:
		with deps.changing_packages(tmp_path):
			reached.set()
			assert leave.wait(5)

	def refused() -> None:
		with pytest.raises(deps.InstallDependenciesError, match="changing"):
			with deps.using_packages(tmp_path, packages="npm"):
				pytest.fail("The build started during the change")

	with ThreadPoolExecutor(max_workers=1) as pool:
		try:
			with deps.using_packages(tmp_path, packages="python") as changing:
				with deps.using_packages(tmp_path, packages="npm"):
					future = pool.submit(change)
					for _ in range(200):
						if changing():
							break
						reached.wait(0.01)
					assert changing()
					refused()
					with deps.using_packages(tmp_path / "other", packages="python") as elsewhere:
						assert not elsewhere()
				assert not reached.is_set()
			assert reached.wait(3)
			refused()
		finally:
			leave.set()
		future.result()
	with deps.using_packages(tmp_path, packages="python") as changing:
		assert not changing()


# A failed verification releases the folder for the install that will put it right.
def test_a_caller_needs_the_pin_in_the_commit_even_with_a_matching_draft(tmp_path: Path, monkeypatch) -> None:
	deps = install_dependencies_py_module
	_write_dependency(tmp_path, concept="Alpha", packages=[("croniter", ">=1,<2")])
	_with_launcher(tmp_path)
	(tmp_path / "requirements.lock").write_text("# declared: croniter>=1,<2\ncroniter==1.1\n")
	monkeypatch.setattr(python, "venv_python", lambda root: root / ".venv/bin/python")
	monkeypatch.setattr(python, "venv_usable", lambda root: True)
	monkeypatch.setattr(python, "_distribution_versions", lambda python: {"croniter": "1.1"})
	with pytest.raises(deps.InstallDependenciesError, match=r"croniter installed at 1.1, locked at 1.0.*install_dependencies_py_script"):
		with deps.using_packages(tmp_path, packages="python"):
			pytest.fail("The test would have used the saved version")
	with deps.changing_packages(tmp_path):
		pass


def test_an_unavailable_pin_stops_the_install_and_restores_the_previous_environment(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	grove = tmp_path / "grove"
	_write_dependency(grove, concept="Alpha", packages=[("croniter", ">=1,<2")])
	_with_launcher(grove)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	local = grove / ".venv/bin/previous"
	local.write_text("still here\n")
	lock = grove / "requirements.lock"
	chosen = lock.read_bytes()
	calls = []

	def create(root):
		(root / ".venv").mkdir()
		return root / ".venv/bin/python"

	def refused(python, *, root, args):
		calls.append(args)
		return subprocess.CompletedProcess(args, 1, stdout="reported other packages\n" * 500, stderr=(
			"ERROR: No matching distribution found for croniter==1.0\n"
		))

	monkeypatch.setattr(python, "_create_venv", create)
	monkeypatch.setattr(python, "_run_pip", refused)
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(grove)
	assert "No matching distribution found for croniter==1.0" in str(raised.value)
	assert "Alpha.mdai" in str(raised.value)
	assert calls == [["install", "--require-virtualenv", "--no-deps", "croniter==1.0"]]
	assert lock.read_bytes() == chosen
	assert local.read_text() == "still here\n"


@pytest.mark.parametrize("pin", ["", "croniter>=1", "-r other.lock", "croniter==1.*", "croniter==1.0\nCroniter==1.0"])
def test_an_incomplete_or_ambiguous_commit_cannot_borrow_a_saved_pin(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pin: str,
) -> None:
	_write_dependency(tmp_path, concept="Alpha", packages=[("croniter", ">=1,<2")])
	_with_launcher(tmp_path)
	lock = tmp_path / "requirements.lock"
	good = lock.read_bytes()
	lock.write_text(f"# declared: croniter>=1,<2\n{pin}\n")
	version_control_py_module.commit_paths([lock.name], message="Break the lock", root=tmp_path)
	lock.write_bytes(good)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="--resolve python"):
		install_dependencies_py_module.install(tmp_path)
	assert lock.read_bytes() == good
	assert not (tmp_path / ".gitignore").exists()


def test_only_the_author_resolves_and_only_the_requested_files(
	test_grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	tick = next(test_grove.rglob("GroveCron Tick.mdai"))
	tick.write_text(tick.read_text().split("#### croniter\n")[0] + "#### croniter\n\n>=2,<3\n")
	manifest = test_grove / "package.json"
	manifest.write_text("draft\n")
	previous = test_grove / ".venv/bin/previous"
	previous.parent.mkdir(parents=True)
	previous.write_text("still here\n")

	def choose(folder, *, source):
		assert folder != test_grove
		declarations = python.declared_packages(source.root)
		python._write_lock(
			folder, tokens=python.requirement_tokens(declarations), freeze="croniter==2.1\n",
		)

	monkeypatch.setattr(python, "resolve_packages", choose)
	assert install_dependencies_py_module.resolve(test_grove, packages="python") == {
		"mode": "resolve", "packages": "python", "files_written": ["requirements.lock"]
	}
	lock = test_grove / "requirements.lock"
	assert "croniter>=2,<3" in lock.read_text().splitlines()[0].split()
	assert lock.read_text().endswith("\ncroniter==2.1\n")
	for packages, file in (("npm", "package.json"), ("python", "requirements.lock")):
		with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match=f"{file} has uncommitted"):
			install_dependencies_py_module.resolve(test_grove, packages=packages)
	assert manifest.read_text() == "draft\n"
	assert previous.read_text() == "still here\n"


# The library can ask for its calendar on the application, its charter or Loans alone.
@pytest.mark.parametrize("path", [
	"{application}.mdai",
	"{application} Charter.mdai",
	"Subconcepts/Cultivar/Instances/Library/Attributes/Codex/Instances/Library Codex/"
	"Subconcepts/Concept/Instances/Loans/Loans.mdai",
], ids=["application", "charter", "loans"])
def test_only_resolution_reads_a_new_shared_declaration(
	test_grove: Path, monkeypatch: pytest.MonkeyPatch, path: str,
) -> None:
	deps = install_dependencies_py_module
	application = concept_py_module.grove_promise_facet().stem
	file = test_grove / path.format(application=application)
	file.parent.mkdir(parents=True, exist_ok=True)
	file.write_text(
		f"# {file.stem}\n\n---\n\n## Introduces `@Py` Dependencies\n\n`@Py - Provides a Heading Hook - Introduces Py Dependencies`\n\n"
		"### Python Packages\n\n#### library-calendar\n\n>=3\n\n"
		"---\n\n## Introduces `@Ts` Dependencies\n\n`@Ts - Provides a Heading Hook - Introduces Ts Dependencies`\n\n"
		"### Npm Packages\n\n#### library-datepicker\n\n^2.0.0\n"
	)
	seen = []

	def read():
		return (
			python.requirement_tokens(python.declared_packages(test_grove)),
			ts.npm_ranges(ts.declared_packages(test_grove)),
		)

	def choose(folder, *, source):
		seen.append(read())
		raise deps.InstallDependenciesError("stop before pip")

	monkeypatch.setattr(python, "resolve_packages", choose)
	with pytest.raises(deps.InstallDependenciesError, match="stop before pip"):
		deps.resolve(test_grove, packages="both")
	(saved,) = seen
	assert "library-calendar>=3" in saved[0]
	assert saved[1]["library-datepicker"] == "^2.0.0"
	current = read()
	assert "library-calendar>=3" not in current[0]
	assert "library-datepicker" not in current[1]

	version_control_py_module.commit_paths([file.relative_to(test_grove).as_posix()], message="Require the library calendar")
	assert read() == saved


def test_resolution_cannot_drop_a_request_still_addressed_to_the_old_provider(
	test_grove: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	tick = next(test_grove.rglob("GroveCron Tick.mdai"))
	tick.write_text(tick.read_text().replace(
		"## Introduces `@Py` Dependencies\n\n`@Py - Provides a Heading Hook - Introduces Py Dependencies`",
		"## Depends On\n\n`@Dependency - Provides a Heading Hook - Depends On`",
	))
	lock = test_grove / "requirements.lock"
	original = lock.read_bytes()
	monkeypatch.setattr(python, "resolve_packages", lambda *args, **kw: pytest.fail("asked pip for incomplete choices"))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="GroveCron Tick.mdai.*Move Depends On"):
		install_dependencies_py_module.resolve(test_grove, packages="python")
	assert lock.read_bytes() == original


def test_a_staged_choice_is_a_draft_even_if_the_saved_file_matches_the_commit(test_grove: Path, monkeypatch) -> None:
	lock = test_grove / "requirements.lock"
	original = lock.read_bytes()
	lock.write_text("a different choice\n")
	_git("add", "--", lock.name, root=test_grove)
	lock.write_bytes(original)
	monkeypatch.setattr(python, "resolve_packages", lambda *args, **kw: pytest.fail("asked pip to replace a draft"))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="requirements.lock has uncommitted"):
		install_dependencies_py_module.resolve(test_grove, packages="python")
	assert lock.read_bytes() == original
	assert _git("show", ":requirements.lock", root=test_grove) == "a different choice\n"


def test_failed_resolution_changes_neither_choice(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	original = {path: path.read_bytes() for path in test_grove.iterdir() if path.is_file()}

	def refuse(folder, *, args):
		assert "--package-lock-only" in args
		raise install_dependencies_py_module.InstallDependenciesError("npm refused")

	monkeypatch.setattr(ts, "_run_npm", refuse)
	monkeypatch.setattr(python, "resolve_packages", lambda folder, **kw: (folder / "requirements.lock").write_text("replacement"))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="npm refused"):
		install_dependencies_py_module.resolve(test_grove, packages="both")
	assert {path: path.read_bytes() for path in test_grove.iterdir() if path.is_file()} == original


def test_resolve_refuses_an_heirloom(tmp_path: Path) -> None:
	heirloom = _heirloom(tmp_path)
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Heirloom"):
		install_dependencies_py_module.resolve(heirloom, packages="both")


# ---------------------------------------------------------------------------
# The one install
# ---------------------------------------------------------------------------

def test_resolve_does_not_run_the_install(monkeypatch, capsys) -> None:
	monkeypatch.setattr(install_dependencies_py_module, "resolve", lambda *, packages: {"packages": packages})
	assert install_dependencies_py_script.main(["--resolve", "npm"]) == 0
	assert json.loads(capsys.readouterr().out) == {"packages": "npm"}


def test_inspection_reports_a_failed_check_without_running_a_repair(monkeypatch, capsys) -> None:
	report = {"ok": False, "root": "/bakery", "checks": [{"name": "oven", "status": "fail", "detail": "cold"}]}
	monkeypatch.setattr(dependency_py_module, "inspect", lambda: report)
	monkeypatch.setattr(install_dependencies_py_module, "install", lambda: pytest.fail("installed during inspection"))
	monkeypatch.setattr(install_dependencies_py_module, "resolve", lambda **kw: pytest.fail("resolved during inspection"))
	assert install_dependencies_py_script.main(["--check"]) == 0
	assert json.loads(capsys.readouterr().out) == report
	assert install_dependencies_py_script.main(["--check", "--resolve", "both"]) == 1
	assert "Choose" in json.loads(capsys.readouterr().out)["error"]

	def broken():
		raise RuntimeError("cannot build a report")

	monkeypatch.setattr(dependency_py_module, "inspect", broken)
	assert install_dependencies_py_script.main(["--check"]) == 1
	assert "cannot build a report" in json.loads(capsys.readouterr().out)["error"]


def test_the_one_install_gives_what_the_install_returns(
	monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
	monkeypatch.setattr(install_dependencies_py_module, "install", lambda root=None: {"mode": "lock"})
	monkeypatch.setattr(dependency_py_module, "inspect", lambda: {"ok": False, "checks": []})
	assert install_dependencies_py_script.main([]) == 0
	assert json.loads(capsys.readouterr().out) == {"mode": "lock", "check": {"ok": False, "checks": []}}

	def refused(root: Path | None = None) -> dict:
		raise install_dependencies_py_module.InstallDependenciesError("pip refused the set")

	monkeypatch.setattr(install_dependencies_py_module, "install", refused)
	assert install_dependencies_py_script.main([]) == 1
	assert json.loads(capsys.readouterr().out) == {"error": "pip refused the set"}


def test_a_run_that_rebuilds_the_venv_leaves_the_rest_to_the_run_under_the_base_python(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	def needs_base_python(root: Path | None = None) -> dict:
		raise install_dependencies_py_module.NeedsBasePython()

	monkeypatch.setattr(install_dependencies_py_module, "install", needs_base_python)
	monkeypatch.setattr(python, "rerun_with_base_python", lambda file, root=None: 7)
	assert install_dependencies_py_script.main([]) == 7
