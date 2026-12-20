import json
import os
import subprocess
import shutil
from pathlib import Path

import pytest

import py_bootstrap
import orchard_py_module

import install_dependencies_py_module
import install_dependencies_py_script


def _write_dependency(
	root: Path,
	*,
	cultivar: str,
	packages: list[tuple[str, str]],
	npm_packages: list[tuple[str, str]] | None = None,
	ignore: list[str] | None = None,
	keep_searchable: list[str] | None = None,
	commands: list[tuple[str, str]] | None = None,
	ide_extensions: list[str] | None = None,
) -> None:
	folder = root / (
		f"Subconcepts/Cultivar/Instances/{cultivar}/Attributes/Dependency/"
		f"Instances/{cultivar} Dependency"
	)
	_write_declarations(
		folder / f"{cultivar} Dependency.mdai",
		packages=packages,
		npm_packages=npm_packages,
		ignore=ignore,
		keep_searchable=keep_searchable,
		commands=commands,
		ide_extensions=ide_extensions,
	)


def _write_grove_dependency(
	root: Path,
	*,
	packages: list[tuple[str, str]],
	npm_packages: list[tuple[str, str]] | None = None,
	ignore: list[str] | None = None,
	keep_searchable: list[str] | None = None,
	commands: list[tuple[str, str]] | None = None,
	ide_extensions: list[str] | None = None,
) -> Path:
	path = install_dependencies_py_module.grove_dependency_file(root)
	_write_declarations(
		path,
		packages=packages,
		npm_packages=npm_packages,
		ignore=ignore,
		keep_searchable=keep_searchable,
		commands=commands,
		ide_extensions=ide_extensions,
	)
	return path


def _write_declarations(
	path: Path,
	*,
	packages: list[tuple[str, str]],
	npm_packages: list[tuple[str, str]] | None,
	ignore: list[str] | None,
	keep_searchable: list[str] | None,
	commands: list[tuple[str, str]] | None,
	ide_extensions: list[str] | None = None,
) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	lines = [
		f"# {path.stem}",
		"",
		"---",
		"",
		"## Python Packages",
		"",
	]
	for name, specifier in packages:
		lines.extend([f"### {name}", ""])
		if specifier:
			lines.extend([specifier, ""])
	if npm_packages is not None:
		lines.extend(["---", "", "## Npm Packages", ""])
		for name, specifier in npm_packages:
			lines.extend([f"### {name}", ""])
			if specifier:
				lines.extend([specifier, ""])
	if commands is not None:
		lines.extend(["---", "", "## `@Command`s", ""])
		for name, floor in commands:
			lines.extend([f"### {name}", ""])
			if floor:
				lines.extend([floor, ""])
	if ide_extensions is not None:
		lines.extend(["---", "", "## IDE Extensions", ""])
		for name in ide_extensions:
			lines.extend([f"### {name}", ""])
	if ignore is not None:
		lines.extend(["---", "", "## Git Ignore", "", "```", *ignore, "```", ""])
	if keep_searchable is not None:
		lines.extend(["### Keep Searchable", "", "```", *keep_searchable, "```", ""])
	path.write_text("\n".join(lines), encoding="utf-8")


# The text of `package.json` as the install writes it from `declarations`.
def _package_json(declarations: install_dependencies_py_module.Declarations) -> str:
	return install_dependencies_py_module._package_json_text(
		install_dependencies_py_module._npm_ranges(declarations),
		floors=install_dependencies_py_module._floors(declarations),
	)


# The text of an ignore file: the lines it opens on, then `groups`.
def _with_header(name: str, *, groups: str) -> str:
	headers = {
		".gitignore": (
			"# pycli install_dependencies_py_script writes this file whole, from the Git Ignore of each Dependency and of the Grove Dependency Instance.",
			"# An ignore line of your own goes in .git/info/exclude.",
		),
		".ignore": (
			"# pycli install_dependencies_py_script writes this file whole, from the Keep Searchable of each Dependency and of the Grove Dependency Instance.",
			"# ripgrep and the search of the IDE leave out what .gitignore lists, and each line here brings a path back into both.",
		),
	}
	return "\n".join(headers[name]) + "\n" + groups


def test_normalize_pip_name_folds_case_and_separators() -> None:
	assert install_dependencies_py_module.normalize_pip_name("Pillow") == "pillow"
	assert install_dependencies_py_module.normalize_pip_name("pil_low") == "pil-low"
	assert install_dependencies_py_module.normalize_pip_name("A.B_C") == "a-b-c"
	assert (
		install_dependencies_py_module.normalize_pip_name("Pillow")
		== install_dependencies_py_module.normalize_pip_name("pillow")
	)


def test_exact_version_is_refused(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Local Cron", packages=[("croniter", "==6.2.2")])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.collect_declarations(tmp_path)
	assert "requirements.lock" in str(raised.value)


def test_declarations_union_ranges_and_ignore_fences(tmp_path: Path) -> None:
	_write_dependency(
		tmp_path,
		cultivar="Alpha",
		packages=[("Pillow", ">=9"), ("croniter", "")],
		ignore=["*.alpha", "shared"],
	)
	_write_dependency(
		tmp_path,
		cultivar="Beta",
		packages=[("pillow", "<11"), ("croniter", ">=6.2.2,<7"), ("Ruff", "")],
		ignore=["shared", "beta-out/"],
	)
	decoy = tmp_path / "Subconcepts/Cultivar/Instances/Alpha/Attributes/Dependency/Dependency.mdai"
	decoy.write_text(
		"# Dependency\n\n---\n\n## Python Packages\n\n### not-a-package\n\n>=1\n",
		encoding="utf-8",
	)

	declarations = install_dependencies_py_module.collect_declarations(tmp_path)
	tokens = install_dependencies_py_module.requirement_tokens(declarations)

	assert tokens == [
		"croniter>=6.2.2,<7",
		"pillow>=9,<11",
		"ruff",
	]
	assert [(git_ignore.cultivar, git_ignore.lines) for git_ignore in declarations.git_ignores] == [
		("Alpha", ("*.alpha", "shared")),
		("Beta", ("shared", "beta-out/")),
	]
	assert "not-a-package" not in tokens
	described = install_dependencies_py_module.describe_declarations(declarations)
	assert "Pillow>=9 (Alpha)" in described
	assert "pillow<11 (Beta)" in described
	assert "Ruff (Beta)" in described


def test_prose_outside_the_gitignore_fence_is_not_an_ignore_line(
	tmp_path: Path,
) -> None:
	_write_dependency(
		tmp_path,
		cultivar="Alpha",
		packages=[],
		ignore=["keep-me"],
	)
	path = tmp_path / (
		"Subconcepts/Cultivar/Instances/Alpha/Attributes/Dependency/Instances/"
		"Alpha Dependency/Alpha Dependency.mdai"
	)
	path.write_text(
		path.read_text(encoding="utf-8") + "\nnot a pattern\n",
		encoding="utf-8",
	)
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)
	assert [git_ignore.lines for git_ignore in declarations.git_ignores] == [("keep-me",)]


def test_keep_searchable_is_read_from_its_own_fence_under_git_ignore(tmp_path: Path) -> None:
	_write_dependency(
		tmp_path,
		cultivar="Alpha",
		packages=[],
		ignore=["**/Artifacts/", ".env"],
		keep_searchable=["**/Artifacts/"],
	)
	(git_ignore,) = install_dependencies_py_module.collect_declarations(tmp_path).git_ignores
	assert git_ignore.lines == ("**/Artifacts/", ".env")
	assert git_ignore.keep_searchable == ("**/Artifacts/",)
	assert git_ignore.path == tmp_path / (
		"Subconcepts/Cultivar/Instances/Alpha/Attributes/Dependency/Instances/Alpha Dependency/Alpha Dependency.mdai"
	)


def test_each_cultivar_has_its_group_under_its_plain_name(tmp_path: Path) -> None:
	_write_dependency(
		tmp_path,
		cultivar="Beta",
		packages=[],
		ignore=["beta-out/", "shared"],
	)
	_write_dependency(
		tmp_path,
		cultivar="Alpha",
		packages=[],
		ignore=["/Tended Codebases/", "*.alpha", "shared"],
		keep_searchable=["/Tended Codebases/"],
	)
	_write_dependency(tmp_path, cultivar="Gamma", packages=[("croniter", "")])

	files = install_dependencies_py_module._render_ignore_files(
		install_dependencies_py_module.collect_declarations(tmp_path)
	)

	assert files[".gitignore"] == _with_header(
		".gitignore",
		groups="\n# Alpha\n/Tended Codebases/\n*.alpha\nshared\n\n# Beta\nbeta-out/\nshared\n",
	)
	assert files[".ignore"] == _with_header(".ignore", groups="\n# Alpha\n!/Tended Codebases/\n")


def test_writing_the_ignore_files_drops_each_line_no_declaration_holds(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], ignore=[".env", "/build/"])
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)
	install_dependencies_py_module._write_ignore_files(tmp_path, declarations=declarations)
	gitignore = tmp_path / ".gitignore"
	gitignore.write_text(gitignore.read_text(encoding="utf-8") + "undeclared/\n", encoding="utf-8")
	(tmp_path / ".ignore").unlink()
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], ignore=[".env"])
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)

	written = install_dependencies_py_module._write_ignore_files(tmp_path, declarations=declarations)

	assert written == [".gitignore", ".ignore"]
	files = install_dependencies_py_module._render_ignore_files(declarations)
	assert gitignore.read_text(encoding="utf-8") == files[".gitignore"]
	assert (tmp_path / ".ignore").read_text(encoding="utf-8") == files[".ignore"]
	assert "/build/" not in files[".gitignore"].splitlines()


def test_ignore_files_that_hold_the_declared_lines_are_left_as_they_are(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], ignore=[".env"])
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)
	install_dependencies_py_module._write_ignore_files(tmp_path, declarations=declarations)
	assert install_dependencies_py_module._write_ignore_files(tmp_path, declarations=declarations) == []


def test_declared_line_round_trip() -> None:
	tokens = ["croniter>=6.2.2,<7", "pytest"]
	text = install_dependencies_py_module._declared_line(tokens) + "\ncroniter==6.2.2\n"
	assert install_dependencies_py_module.declared_tokens(text) == tokens
	assert install_dependencies_py_module.declared_tokens("croniter==6.2.2\n") is None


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
	assert install_dependencies_py_module.base_python(tmp_path) == outside.resolve()


def test_a_rebuild_inside_the_venv_starts_again_under_the_base_python_before_it_writes(
	tmp_path: Path, monkeypatch
) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[("croniter", ">=1,<2")], ignore=[".env"])
	venv = tmp_path / ".venv"
	venv.mkdir()
	monkeypatch.setattr(install_dependencies_py_module.sys, "prefix", str(venv))
	with pytest.raises(install_dependencies_py_module.NeedsBasePython):
		install_dependencies_py_module.install(tmp_path)
	assert not (tmp_path / ".gitignore").exists()


def test_lockfile_omits_the_grove_cultivar_egg_info(tmp_path: Path) -> None:
	(tmp_path / "pyproject.toml").write_text(
		'[project]\nname = "py-cli"\nversion = "0.1.0"\n',
		encoding="utf-8",
	)
	install_dependencies_py_module._write_lock(
		tmp_path,
		tokens=["pytest"],
		freeze="pytest==9.1.1\npy-cli==0.1.0\n",
	)
	text = (tmp_path / "requirements.lock").read_text(encoding="utf-8")
	assert "py-cli" not in text
	assert "pytest==9.1.1" in text


def test_dependency_files_are_the_instance_files(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Beta", packages=[])
	_write_dependency(tmp_path, cultivar="Alpha", packages=[("croniter", "")])
	found = install_dependencies_py_module.dependency_files(tmp_path)
	assert [name for name, _path in found] == ["Alpha", "Beta"]


def test_the_grove_dependency_instance_is_read_last_under_its_own_name(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Beta", packages=[])
	path = _write_grove_dependency(tmp_path, packages=[("croniter", ">=6,<7")])
	_write_dependency(tmp_path, cultivar="Alpha", packages=[])
	found = install_dependencies_py_module.dependency_files(tmp_path)
	assert found[-1] == (install_dependencies_py_module.GROVE_DEPENDENCY_INSTANCE, path)
	assert [name for name, _path in found] == ["Alpha", "Beta", "Grove Dependency Instance"]
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)
	assert [(package.name, package.cultivar) for package in declarations.packages] == [
		("croniter", "Grove Dependency Instance")
	]
	assert install_dependencies_py_module.requirement_tokens(declarations) == ["croniter>=6,<7"]


def test_the_grove_dependency_instance_sits_where_this_grove_holds_it(tmp_path: Path) -> None:
	here = install_dependencies_py_module.grove_dependency_file(py_bootstrap.GROVE_FOLDER_ROOT)
	there = install_dependencies_py_module.grove_dependency_file(tmp_path)
	assert here.is_file()
	assert there.relative_to(tmp_path) == here.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)


def test_the_ignore_lines_of_the_grove_sit_under_its_own_name(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], ignore=[".env"])
	_write_grove_dependency(tmp_path, packages=[], ignore=["/team-notes/"], keep_searchable=["/team-notes/"])

	files = install_dependencies_py_module._render_ignore_files(
		install_dependencies_py_module.collect_declarations(tmp_path)
	)

	assert files[".gitignore"] == _with_header(
		".gitignore",
		groups="\n# Alpha\n.env\n\n# Grove Dependency Instance\n/team-notes/\n",
	)
	assert files[".ignore"] == _with_header(".ignore", groups="\n# Grove Dependency Instance\n!/team-notes/\n")


def test_an_npm_package_of_the_grove_joins_package_json_and_two_ranges_name_both(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")])
	_write_grove_dependency(tmp_path, packages=[], npm_packages=[("left-pad", "^1.3.0"), ("vitest", "^5.0.3")])
	text = _package_json(
		install_dependencies_py_module.collect_declarations(tmp_path)
	)
	assert json.loads(text)["devDependencies"] == {"left-pad": "^1.3.0", "vitest": "^5.0.3"}

	_write_grove_dependency(tmp_path, packages=[], npm_packages=[("vitest", "^6.0.0")])
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		_package_json(declarations)
	assert "vitest is given ^5.0.3 by Alpha and ^6.0.0 by Grove Dependency Instance" in str(raised.value)


def test_this_grove_dependency_instance_declares_nothing() -> None:
	root = py_bootstrap.GROVE_FOLDER_ROOT
	assert (
		install_dependencies_py_module.GROVE_DEPENDENCY_INSTANCE,
		install_dependencies_py_module.grove_dependency_file(root),
	) in install_dependencies_py_module.dependency_files(root)
	declarations = install_dependencies_py_module.collect_declarations(root)
	grove = install_dependencies_py_module.GROVE_DEPENDENCY_INSTANCE
	assert [package for package in declarations.packages if package.cultivar == grove] == []
	assert [package for package in declarations.npm_packages if package.cultivar == grove] == []
	assert [git_ignore for git_ignore in declarations.git_ignores if git_ignore.cultivar == grove and git_ignore.lines] == []


def test_this_grove_declares_the_gate_tools() -> None:
	declarations = install_dependencies_py_module.collect_declarations(
		py_bootstrap.GROVE_FOLDER_ROOT
	)
	tokens = install_dependencies_py_module.requirement_tokens(declarations)
	assert "pytest" in tokens
	assert "ruff" in tokens
	assert "pip-audit" in tokens


def test_this_grove_declares_the_npm_packages_of_its_gate_and_its_extension() -> None:
	declarations = install_dependencies_py_module.collect_declarations(
		py_bootstrap.GROVE_FOLDER_ROOT
	)
	declared = {(package.name, package.cultivar) for package in declarations.npm_packages}
	assert {("typescript", "Ts"), ("vitest", "Ts"), ("eslint", "Ts")} <= declared
	assert {("@vscode/vsce", "Mdai"), ("esbuild", "Mdai")} <= declared


def test_npm_packages_are_read_with_their_ranges(tmp_path: Path) -> None:
	_write_dependency(
		tmp_path,
		cultivar="Alpha",
		packages=[("croniter", "")],
		npm_packages=[("@scope/tool", "^1.2.0"), ("left-pad", ""), ("spaced", ">=1.2   <2")],
	)
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)
	assert [(package.name, package.specifier, package.cultivar) for package in declarations.npm_packages] == [
		("@scope/tool", "^1.2.0", "Alpha"),
		("left-pad", "", "Alpha"),
		("spaced", ">=1.2 <2", "Alpha"),
	]
	assert install_dependencies_py_module.requirement_tokens(declarations) == ["croniter"]


def test_package_json_holds_each_npm_package_the_way_npm_writes_it(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Beta", packages=[], npm_packages=[("vitest", "^5.0.3"), ("left-pad", "")])
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], npm_packages=[("@scope/tool", "^1.2.0"), ("vitest", "^5.0.3")])
	text = _package_json(
		install_dependencies_py_module.collect_declarations(tmp_path)
	)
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


def test_an_npm_package_given_two_ranges_is_refused_with_both_cultivars_named(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")])
	_write_dependency(tmp_path, cultivar="Beta", packages=[], npm_packages=[("vitest", "^6.0.0")])
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		_package_json(declarations)
	assert "vitest is given ^5.0.3 by Alpha and ^6.0.0 by Beta" in str(raised.value)


def test_no_range_and_the_any_range_are_one_range(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], npm_packages=[("left-pad", "")])
	_write_dependency(tmp_path, cultivar="Beta", packages=[], npm_packages=[("left-pad", "*")])
	text = _package_json(
		install_dependencies_py_module.collect_declarations(tmp_path)
	)
	assert '"left-pad": "*"' in text


def test_each_command_is_held_to_its_highest_floor_with_each_cultivar_that_declares_it(tmp_path: Path) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	assert install_dependencies_py_module.declared_commands(install_dependencies_py_module.collect_declarations(tmp_path)) == []
	_write_dependency(tmp_path, cultivar="Beta", packages=[], commands=[("node", ">=22.12"), ("npm", "")])
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], commands=[("node", ">= 20")])
	_write_grove_dependency(tmp_path, packages=[], commands=[("node", ">=22.13"), ("jq", "")])

	found = install_dependencies_py_module.declared_commands(install_dependencies_py_module.collect_declarations(tmp_path))

	assert [(item.name, item.floor, item.cultivars) for item in found] == [
		("jq", (), ("Grove Dependency Instance",)),
		("node", (22, 13), ("Alpha", "Beta", "Grove Dependency Instance")),
		("npm", (), ("Beta",)),
	]


def test_a_floor_that_is_no_lowest_version_is_refused(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], commands=[("node", "22.12")])

	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Alpha declares node"):
		install_dependencies_py_module.collect_declarations(tmp_path)


def test_package_json_gives_the_floors_of_node_and_npm_under_engines(tmp_path: Path) -> None:
	_write_dependency(
		tmp_path, cultivar="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")],
		commands=[("node", ">=22.12"), ("npm", ""), ("git", ">=2.30")],
	)
	_write_dependency(tmp_path, cultivar="Beta", packages=[], commands=[("node", ">=20"), ("npm", ">=10")])
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)

	assert install_dependencies_py_module._floors(declarations) == {"node": (22, 12), "npm": (10,), "git": (2, 30)}
	assert _package_json(declarations) == (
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
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], commands=[("node", "^22")])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Alpha declares node with '\\^22'"):
		install_dependencies_py_module.collect_declarations(tmp_path)


def test_the_floor_of_python_is_written_into_python_version_and_requires_python(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], commands=[("python", ">=3.14"), ("pip", "")])
	_write_dependency(tmp_path, cultivar="Beta", packages=[], commands=[("python", "")])
	pyproject = tmp_path / "pyproject.toml"
	pyproject.write_text('[project]\nname = "py-cli"\nrequires-python = ">=3.9"\n\n[tool.ruff]\nsrc = []\n', encoding="utf-8")
	floors = install_dependencies_py_module._floors(install_dependencies_py_module.collect_declarations(tmp_path))

	written = install_dependencies_py_module._write_version_files(tmp_path, floors=floors)

	assert written == [".python-version", "pyproject.toml"]
	assert (tmp_path / ".python-version").read_text(encoding="utf-8") == "3.14\n"
	assert pyproject.read_text(encoding="utf-8") == (
		'[project]\nname = "py-cli"\nrequires-python = ">=3.14"\n\n[tool.ruff]\nsrc = []\n'
	)
	assert install_dependencies_py_module._write_version_files(tmp_path, floors=floors) == []


def test_the_floor_of_node_is_written_into_nvmrc(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], commands=[("node", ">=22.24"), ("npm", ">=10")])
	floors = install_dependencies_py_module._floors(install_dependencies_py_module.collect_declarations(tmp_path))

	written = install_dependencies_py_module._write_version_files(tmp_path, floors=floors)

	assert written == [".nvmrc"]
	assert (tmp_path / ".nvmrc").read_text(encoding="utf-8") == "22.24\n"
	assert not (tmp_path / "pyproject.toml").exists()
	assert install_dependencies_py_module._write_version_files(tmp_path, floors=floors) == []


def test_a_pyproject_with_no_requires_python_line_is_refused(tmp_path: Path) -> None:
	(tmp_path / "pyproject.toml").write_text('[project]\nname = "py-cli"\n', encoding="utf-8")
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="no requires-python line"):
		install_dependencies_py_module._write_version_files(tmp_path, floors={"python": (3, 14)})
	assert not (tmp_path / ".python-version").exists()


def test_package_json_is_written_only_where_its_text_differs(tmp_path: Path) -> None:
	text = _package_json(install_dependencies_py_module.Declarations())
	assert install_dependencies_py_module._write_package_json(tmp_path, text=text) is True
	assert install_dependencies_py_module._write_package_json(tmp_path, text=text) is False
	path = tmp_path / install_dependencies_py_module.NODE_PACKAGE_FILE_NAME
	path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
	assert install_dependencies_py_module._write_package_json(tmp_path, text=text) is True
	assert path.read_bytes() == text.encode("utf-8")


def test_the_install_writes_package_json_then_runs_npm_install_in_the_folder(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	grove = tmp_path / "grove"
	_write_dependency(grove, cultivar="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")])
	# The Python half finds its lockfile and `.venv` in place.
	monkeypatch.setattr(install_dependencies_py_module, "_running_in_venv", lambda root: False)
	monkeypatch.setattr(install_dependencies_py_module, "_lock_matches", lambda root, *, tokens: True)
	monkeypatch.setattr(install_dependencies_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(install_dependencies_py_module, "venv_python", lambda root: root / ".venv/bin/python")
	monkeypatch.setattr(install_dependencies_py_module, "_install_lock", lambda root, *, python, declarations, heirloom: True)
	monkeypatch.setenv("PATH", _path_with(_npm_stand_in(tmp_path, exit_code=0).parent))

	result = install_dependencies_py_module.install(grove)

	assert (result["npm_declared"], result["package_json_written"]) == ({"vitest": "^5.0.3"}, True)
	assert (grove / "package.json").read_text(encoding="utf-8") == _package_json(
		install_dependencies_py_module.collect_declarations(grove)
	)
	assert (tmp_path / "asked").read_text(encoding="utf-8").strip() == f"install --engine-strict --no-audit --no-fund in {grove}"
	assert install_dependencies_py_module.install(grove)["package_json_written"] is False


def test_the_install_writes_nothing_where_an_npm_package_is_given_two_ranges(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")], ignore=[".env"])
	_write_dependency(tmp_path, cultivar="Beta", packages=[], npm_packages=[("vitest", "^6.0.0")])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="by Alpha and"):
		install_dependencies_py_module.install(tmp_path)
	assert not (tmp_path / ".gitignore").exists()
	assert not (tmp_path / "package.json").exists()


def test_a_keep_searchable_line_its_git_ignore_does_not_hold_stops_the_install_before_it_writes(
	tmp_path: Path,
) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], ignore=[".env", "/notes/"], keep_searchable=["/notes/"])
	_write_dependency(tmp_path, cultivar="Beta", packages=[], ignore=[".env"], keep_searchable=["/drafts/"])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(tmp_path)
	assert (
		"Subconcepts/Cultivar/Instances/Beta/Attributes/Dependency/Instances/Beta Dependency/Beta Dependency.mdai holds '/drafts/'"
	) in str(raised.value)
	assert "Alpha" not in str(raised.value)
	assert not (tmp_path / ".gitignore").exists()
	assert not (tmp_path / ".ignore").exists()


def _npm_stand_in(folder: Path, *, exit_code: int) -> Path:
	# An `npm` of a few lines, which says what it was asked and where.
	npm = folder / "npm"
	npm.write_text(
		f'#!/bin/sh\necho "$@ in $(pwd)" > "{folder}/asked"\necho "npm says so"\nexit {exit_code}\n',
		encoding="utf-8",
	)
	npm.chmod(0o755)
	return npm


# PATH with `folder` first, so its `npm` stands in, and git is still found.
def _path_with(folder: Path) -> str:
	return f"{folder}{os.pathsep}{os.environ.get('PATH', '')}"


def test_npm_packages_that_do_not_install_are_refused_in_npms_words(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	grove = tmp_path / "grove"
	_write_dependency(grove, cultivar="Alpha", packages=[], npm_packages=[("vitest", "^5.0.3")])
	# The Python half finds its lockfile and `.venv` in place.
	monkeypatch.setattr(install_dependencies_py_module, "_running_in_venv", lambda root: False)
	monkeypatch.setattr(install_dependencies_py_module, "_lock_matches", lambda root, *, tokens: True)
	monkeypatch.setattr(install_dependencies_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(install_dependencies_py_module, "venv_python", lambda root: root / ".venv/bin/python")
	monkeypatch.setattr(install_dependencies_py_module, "_install_lock", lambda root, *, python, declarations, heirloom: True)
	# git stays reachable, so only npm is missing.
	only_git = tmp_path / "only-git"
	only_git.mkdir()
	(only_git / "git").symlink_to(shutil.which("git"))
	monkeypatch.setenv("PATH", str(only_git))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="npm is not on PATH"):
		install_dependencies_py_module.install(grove)
	monkeypatch.setenv("PATH", _path_with(_npm_stand_in(tmp_path, exit_code=1).parent))
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="npm says so"):
		install_dependencies_py_module.install(grove)


# ---------------------------------------------------------------------------
# Recommended extensions
# ---------------------------------------------------------------------------

def test_ide_extensions_are_read_once_without_case_with_each_cultivar_that_declares_them(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Beta", packages=[], ide_extensions=["Pub.Tool", "pub.lint"])
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], ide_extensions=["pub.tool"])
	_write_grove_dependency(tmp_path, packages=[], ide_extensions=["other.speller"])

	found = install_dependencies_py_module.declared_ide_extensions(
		install_dependencies_py_module.collect_declarations(tmp_path)
	)

	assert [(item.name, item.cultivars) for item in found] == [
		("other.speller", ("Grove Dependency Instance",)),
		("pub.lint", ("Beta",)),
		("pub.tool", ("Alpha", "Beta")),
	]


def test_an_invalid_extension_names_its_declarer_before_the_install_writes(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], ide_extensions=["--bad.id"])
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="Alpha.*--bad.id"):
		install_dependencies_py_module.install(tmp_path)
	assert not (tmp_path / ".gitignore").exists()


def test_the_recommendations_are_written_only_when_the_editor_would_change_them(tmp_path: Path) -> None:
	_write_dependency(tmp_path, cultivar="Alpha", packages=[], ide_extensions=["pub.tool"])
	declarations = install_dependencies_py_module.collect_declarations(tmp_path)
	names = [item.name for item in install_dependencies_py_module.declared_ide_extensions(declarations)]
	recommend = install_dependencies_py_module._recommend
	file = recommend(tmp_path, extension_ids=names, check_only=True)
	assert file and not (tmp_path / file).exists()
	assert recommend(tmp_path, extension_ids=names) == file
	assert (tmp_path / file).is_file()
	assert recommend(tmp_path, extension_ids=names) is None


def test_this_grove_recommends_the_extension_of_each_gate_and_its_own() -> None:
	names = {
		item.name
		for item in install_dependencies_py_module.declared_ide_extensions(
			install_dependencies_py_module.collect_declarations(py_bootstrap.GROVE_FOLDER_ROOT)
		)
	}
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
	declarations = install_dependencies_py_module.collect_declarations(root)
	for name, text in install_dependencies_py_module._render_ignore_files(declarations).items():
		(root / name).write_text(text, encoding="utf-8")
	(root / "package.json").write_text(
		_package_json(declarations), encoding="utf-8"
	)
	install_dependencies_py_module._write_version_files(
		root, floors=install_dependencies_py_module._floors(declarations)
	)
	install_dependencies_py_module._recommend(
		root, extension_ids=[item.name for item in install_dependencies_py_module.declared_ide_extensions(declarations)]
	)
	install_dependencies_py_module._write_lock(
		root, tokens=install_dependencies_py_module.requirement_tokens(declarations), freeze="croniter==1.0\n"
	)
	(root / "package-lock.json").write_text('{"lockfileVersion": 3}\n', encoding="utf-8")


def _npm_answering(folder: Path, *, ls_exit: int, ls_said: str) -> Path:
	# An `npm` of a few lines, which keeps each line it was asked, answers
	# `ls` with `ls_said`, and installs nothing.
	npm = folder / "npm"
	npm.write_text(
		"#!/bin/sh\n"
		f'echo "$@" >> "{folder}/asked"\n'
		'if [ "$1" = ls ]; then\n'
		f"\tprintf '%s\\n' '{ls_said}'\n"
		f"\texit {ls_exit}\n"
		"fi\n",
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
		heirloom, cultivar="Alpha", packages=[("croniter", ">=1,<2")], npm_packages=[("vitest", "^5.0.3")], ignore=[".env"]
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
		heirloom, cultivar="Alpha", packages=[("croniter", ">=1,<2")], ignore=[".env"], commands=[("python", ">=3.14")]
	)
	(heirloom / "pyproject.toml").write_text('[project]\nrequires-python = ">=3.14"\n', encoding="utf-8")
	_in_step(heirloom)
	(heirloom / ".python-version").write_text("3.13\n", encoding="utf-8")
	_as_cloned(heirloom)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))

	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(heirloom)

	assert ".python-version, which the declarations change" in str(raised.value)
	assert "pyproject.toml" not in str(raised.value)
	assert _git("status", "--porcelain", "--untracked-files=all", root=heirloom) == ""


def test_in_an_heirloom_recommended_extensions_the_declarations_change_are_named_and_nothing_is_written(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(
		heirloom, cultivar="Alpha", packages=[("croniter", ">=1,<2")], ignore=[".env"], ide_extensions=["pub.tool"]
	)
	_in_step(heirloom)
	recommended = install_dependencies_py_module._recommend(heirloom, extension_ids=[], check_only=True)
	assert recommended
	(heirloom / recommended).write_text("{}\n", encoding="utf-8")
	_as_cloned(heirloom)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))

	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module.install(heirloom)

	assert f"{recommended}, which the declarations change" in str(raised.value)
	assert _git("status", "--porcelain", "--untracked-files=all", root=heirloom) == ""


def test_in_an_heirloom_an_nvmrc_the_floor_of_node_changes_is_named_and_nothing_is_written(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(
		heirloom, cultivar="Alpha", packages=[("croniter", ">=1,<2")], ignore=[".env"], commands=[("node", ">=22.24")]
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
		heirloom, cultivar="Alpha", packages=[("croniter", ">=1,<2")], npm_packages=[("vitest", "^6.0.0")], ignore=[".env"]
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
	assert _asked(tmp_path) == ["ls --all --package-lock-only --json"]
	assert _git("status", "--porcelain", "--untracked-files=all", root=heirloom) == ""
	(heirloom / "package-lock.json").unlink()
	with pytest.raises(install_dependencies_py_module.InstallDependenciesError, match="package-lock.json, which is missing"):
		install_dependencies_py_module.install(heirloom)


def test_in_an_heirloom_npm_installs_what_the_lock_locks_and_saves_nothing(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(
		heirloom, cultivar="Alpha", packages=[("croniter", ">=1,<2")], npm_packages=[("vitest", "^5.0.3")], ignore=[".env"]
	)
	_in_step(heirloom)
	_as_cloned(heirloom)
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	# The Python half finds its lockfile and `.venv` in place.
	monkeypatch.setattr(install_dependencies_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(install_dependencies_py_module, "venv_python", lambda root: root / ".venv/bin/python")
	installed: list[bool] = []
	monkeypatch.setattr(
		install_dependencies_py_module,
		"_install_lock",
		lambda root, *, python, declarations, heirloom: installed.append(heirloom) or True,
	)

	result = install_dependencies_py_module.install(heirloom)

	assert (result["mode"], result["ignore_files_written"], result["package_json_written"]) == ("lock", [], False)
	assert installed == [True]
	assert _asked(tmp_path) == ["ls --all --package-lock-only --json", "install --no-save --engine-strict --no-audit --no-fund"]
	assert _git("status", "--porcelain", "--untracked-files=all", root=heirloom) == ""


def test_in_an_heirloom_a_stale_lockfile_is_refused_before_any_start_under_the_base_python(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	heirloom = _heirloom(tmp_path)
	_write_dependency(heirloom, cultivar="Alpha", packages=[("croniter", ">=1,<2")], ignore=[".env"])
	_in_step(heirloom)
	(heirloom / "requirements.lock").write_text("# declared: croniter\ncroniter==1.0\n", encoding="utf-8")
	_as_cloned(heirloom)
	venv = heirloom / ".venv"
	venv.mkdir()
	monkeypatch.setattr(install_dependencies_py_module.sys, "prefix", str(venv))
	monkeypatch.setenv("PATH", _path_with(_npm_answering(tmp_path, ls_exit=0, ls_said="{}").parent))
	with pytest.raises(
		install_dependencies_py_module.InstallDependenciesError,
		match="requirements.lock, which was resolved from another declared set",
	):
		install_dependencies_py_module.install(heirloom)


def test_a_lockfile_pip_refuses_is_resolved_again_outside_an_heirloom_and_kept_in_one(tmp_path: Path) -> None:
	# A `python` of a few lines, whose pip refuses what it is asked.
	python = tmp_path / "python"
	python.write_text("#!/bin/sh\necho 'ERROR: No matching distribution found for croniter==0.0'\nexit 1\n", encoding="utf-8")
	python.chmod(0o755)
	lock = tmp_path / "requirements.lock"
	lock.write_text("# declared: croniter\ncroniter==0.0\n", encoding="utf-8")
	declarations = install_dependencies_py_module.Declarations()

	with pytest.raises(install_dependencies_py_module.InstallDependenciesError) as raised:
		install_dependencies_py_module._install_lock(tmp_path, python=python, declarations=declarations, heirloom=True)
	assert "an `@Heirloom` keeps requirements.lock as cloned" in str(raised.value)
	assert "No matching distribution" in str(raised.value)
	assert lock.is_file()
	assert install_dependencies_py_module._install_lock(
		tmp_path, python=python, declarations=declarations, heirloom=False
	) is False
	assert not lock.exists()


# ---------------------------------------------------------------------------
# The one install
# ---------------------------------------------------------------------------

def test_the_one_install_gives_what_the_install_returns(
	monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
	monkeypatch.setattr(install_dependencies_py_module, "install", lambda root=None: {"mode": "lock"})
	assert install_dependencies_py_script.main([]) == 0
	assert json.loads(capsys.readouterr().out) == {"mode": "lock"}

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
	monkeypatch.setattr(install_dependencies_py_module, "rerun_with_base_python", lambda file, root=None: 7)
	assert install_dependencies_py_script.main([]) == 7
