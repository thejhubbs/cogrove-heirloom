import json
import os
import shutil
from pathlib import Path

import pytest

import py_lib_py_module
import py_py_module
import ts_module_py_module
import ts_py_module
import version_control_py_module
import version_control_repository_py_module


pytestmark = pytest.mark.usefixtures("dependency_sections")


def test_node_modules_asks_npm_of_the_whole_tree(tmp_path: Path, monkeypatch) -> None:
	grove, machine = tmp_path / "grove", tmp_path / "machine"
	grove.mkdir()
	machine.mkdir()
	_node_files(grove)
	(machine / "git").symlink_to(shutil.which("git"))
	monkeypatch.setenv("PATH", str(machine))
	result = _check_node_modules(grove)
	assert result[0] == "warn"
	assert result[1].startswith("npm is not on PATH")
	_npm_answering(machine, exit_code=0)
	assert _check_node_modules(grove)[0] == "ok"
	assert (machine / "asked").read_text(encoding="utf-8").split() == ["ls", "--all", "--include=dev", "--json", "--long"]


def test_node_modules_names_what_npm_finds_and_the_install(tmp_path: Path, monkeypatch) -> None:
	_node_files(tmp_path)
	monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
	problems = ["missing: tslib@^2.6.2, required by @azure/core-auth@1.11.0", "missing: tslib@^2.2.0, required by @azure/identity@4.14.1"]
	_npm_answering(tmp_path, exit_code=1, said=json.dumps({"problems": problems}))
	result = _check_node_modules(tmp_path)
	assert result[0] == "fail"
	assert f"npm ls finds {problems[0]}, and 1 more" in result[1]
	assert py_py_module.before_install("install_dependencies_py_script") in result[1]
	_npm_answering(tmp_path, exit_code=1, said="not a tree")
	assert "npm ls exits 1" in _check_node_modules(tmp_path)[1]


def test_a_stale_manifest_and_an_incomplete_install_both_name_every_file(tmp_path: Path, monkeypatch) -> None:
	for file in ("Alpha", "Beta"):
		_package(tmp_path, file=file, name="esbuild", version="^0.28.1")
	_node_files(tmp_path, pins={"node_modules/esbuild": {"version": "0.28.1"}})
	manifest = tmp_path / "package.json"
	monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
	saved = manifest.read_bytes()
	manifest.write_text("{}")
	version_control_py_module.commit_paths([manifest.name], message="Stale manifest", root=tmp_path)
	manifest.write_bytes(saved)
	_npm_answering(tmp_path, exit_code=0)
	for installed in (None, {"missing": True}, {"version": "0.18.0", "invalid": "^0.28.1"}):
		if installed is not None:
			_npm_answering(tmp_path, exit_code=1, said=json.dumps({"dependencies": {"esbuild": installed}}))
		result = _check_node_modules(tmp_path)
		assert result[0] == "fail"
		for part in ("esbuild", "Alpha.mdai", "Beta.mdai", "install_dependencies_py_script"):
			assert part in result[1]
		if installed is None:
			assert "--resolve npm" in result[1]
			version_control_py_module.commit_paths([manifest.name], message="Restore the manifest", root=tmp_path)
		else:
			assert "esbuild@0.28.1" in result[1]
	manifest.unlink()
	lock = tmp_path / "package-lock.json"
	lock.write_text(lock.read_text().replace("0.28.1", "0.28.2"))
	for version in ("0.28.2", "0.28.1"):
		tree = {"dependencies": {"esbuild": {"version": version, "path": "<root>/node_modules/esbuild"}}}
		_npm_answering(tmp_path, exit_code=0, said=json.dumps(tree))
		result = _check_node_modules(tmp_path)
		if version == "0.28.1":
			assert result[0] == "ok"
		else:
			assert result[0] == "fail"
			assert "esbuild installed at 0.28.2, locked at 0.28.1" in result[1]


def test_nested_copies_have_separate_versions_and_npm_can_skip_an_optional_package(tmp_path: Path, monkeypatch) -> None:
	_package(tmp_path, file="Alpha", name="one", version="^1")
	_node_files(tmp_path, pins={
		"node_modules/one": {"version": "1.0.0"},
		"node_modules/one/node_modules/two": {"version": "1.1.0"},
		"node_modules/two": {"version": "2.0.0"},
		"node_modules/elsewhere": {"version": "3.0.0", "optional": True},
	})
	monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
	copy = {"version": "1.1.0", "path": "<root>/node_modules/one/node_modules/two"}
	tree = {"dependencies": {
		"one": {"version": "1.0.0", "path": "<root>/node_modules/one", "dependencies": {"two": copy, "elsewhere": {}}},
		"two": {"version": "2.0.0", "path": "<root>/node_modules/two"},
	}}
	_npm_answering(tmp_path, exit_code=0, said=json.dumps(tree))
	assert _check_node_modules(tmp_path)[0] == "ok"
	copy["version"] = "1.2.0"
	_npm_answering(tmp_path, exit_code=0, said=json.dumps(tree))
	result = _check_node_modules(tmp_path)
	assert "one/node_modules/two installed at 1.2.0, locked at 1.1.0" in result[1]


# The `@IDE` adds a page to the path map as soon as it is saved. An install writes the pages of the commit.
def test_a_page_still_in_draft_leaves_the_path_map_with_a_warning(test_grove: Path) -> None:
	source = py_lib_py_module.CommittedFiles()
	need = next(need for need in ts_py_module.needs(source) if need.name == "typescript path map")
	ts_module_py_module.write_tsconfig_paths(test_grove, paths=source.paths)
	assert need.check(need.read())[0] == "ok"
	draft = "Subconcepts/Cultivar/Instances/Library/Menu Ts Module.ts"
	ts_module_py_module.write_tsconfig_paths(test_grove, paths=[*source.paths, draft])
	status, detail = need.check(need.read())
	assert status == "warn" and "different from what an install writes" in detail


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _node_files(root: Path, *, pins: dict | None = None) -> None:
	version_control_repository_py_module.start_repository("dev", root=root)
	text = ts_py_module._package_json_text(ts_py_module._declared(root))
	(root / "package.json").write_text(text)
	(root / "package-lock.json").write_text(json.dumps({"packages": {"": json.loads(text), **(pins or {})}}))
	version_control_py_module.commit_paths(["package.json", "package-lock.json"], message="Keep the npm choices", root=root)
	(root / "node_modules").mkdir()


def _npm_answering(folder: Path, *, exit_code: int, said: str = "{}") -> None:
	# npm gives each installed copy a path under the project it was asked about.
	npm = folder / "npm"
	npm.write_text(
		f'#!/bin/sh\necho "$@" > "{folder}/asked"\n'
		'case "$*" in *--package-lock-only*) echo "{}"; exit 0 ;; esac\n'
		f"echo '{said}'\nexit {exit_code}\n".replace("<root>", "'\"$PWD\"'"),
		encoding="utf-8",
	)
	npm.chmod(0o755)


def _check_node_modules(root: Path) -> tuple[str, str]:
	source = py_lib_py_module.CommittedFiles(root=root)
	return ts_py_module._check_node_modules(source, declared=ts_py_module._declared(root))


def _package(root: Path, *, file: str, name: str, version: str) -> None:
	(root / f"{file}.mdai").write_text(
		f"# {file}\n\n---\n\n## Introduces Ts Dependencies\n\n### Npm Packages\n\n#### {name}\n\n{version}\n"
	)
