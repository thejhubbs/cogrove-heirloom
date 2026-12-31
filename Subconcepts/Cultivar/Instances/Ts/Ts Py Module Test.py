import json
import os
import shutil
from pathlib import Path

import pytest

import dependency_py_module
import py_cli_py_module
import py_lib_py_module
import ts_module_py_module
import ts_py_module
import version_control_py_module
import version_control_repository_py_module


pytestmark = pytest.mark.usefixtures("dependency_sections")


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A print shop shows its orders on a page written in TypeScript. The page and
# the proofreader each ask for the npm packages they use, and one folder of
# packages serves them both. The shop's handbook says how new node and npm must be.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The author chooses versions, and the package file reads the way npm writes it.
def test_both_files_reach_one_package_file(tmp_path: Path, npm) -> None:
	_ask(tmp_path, file="Page", packages={"@scope/tool": "^1.2.0", "vitest": "^5.0.3"})
	_ask(tmp_path, file="Proofreader", packages={"vitest": "^5.0.3", "left-pad": ""})
	assert _chosen(tmp_path) == (
		"{\n"
		'  "name": "grove",\n'
		'  "private": true,\n'
		'  "type": "module",\n'
		'  "engines": {\n'
		'    "node": ">=20",\n'
		'    "npm": ">=9"\n'
		"  },\n"
		'  "devDependencies": {\n'
		'    "@scope/tool": "^1.2.0",\n'
		'    "left-pad": "*",\n'
		'    "vitest": "^5.0.3"\n'
		"  }\n"
		"}\n"
	)


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# Each range keeps its meaning, however the page spaces it.
def test_packages_are_read_with_their_ranges(tmp_path: Path) -> None:
	ranges = {
		"@scope/tool": "^1.2.0", "desk": "1.0 - 2.1", "left-pad": "", "print": ">=1.2.3-beta.1 <2.0.0 || 4.x",
	}
	_ask(tmp_path, file="Page", packages={**ranges, "spaced": ">=1.2   <2"})
	declarations = ts_py_module._declared_packages(tmp_path)
	assert {item.name: item.value for item in declarations} == {**ranges, "spaced": ">=1.2 <2"}
	assert {item.path for item in declarations} == {"Page.mdai"}


# But npm cannot use the range, or the name.
@pytest.mark.parametrize(("name", "value", "problem"), [
	("tool", ">=", "invalid npm range"), ("tool", "^1.0 || ?", "invalid npm range"), ("tool", "file:../local", "invalid npm range"),
	("two words", "^1.0", "valid name under Npm Packages"),
])
def test_a_request_npm_cannot_use_names_its_file(tmp_path: Path, name: str, value: str, problem: str) -> None:
	_ask(tmp_path, file="Page", packages={name: value})
	with pytest.raises(dependency_py_module.DeclarationError, match=f"Page.mdai.*{problem}"):
		ts_py_module._declared_packages(tmp_path)


# But the two files disagree about two of the packages.
def test_two_ranges_for_one_package_name_both_files(tmp_path: Path) -> None:
	_ask(tmp_path, file="Page", packages={"left-pad": "", "prettier": "^3.0.0", "vitest": "^5.0.3"})
	_ask(tmp_path, file="Proofreader", packages={"left-pad": "*", "prettier": "^2.0.0", "vitest": "^6.0.0"})
	with pytest.raises(dependency_py_module.DependencyError) as raised:
		_chosen(tmp_path)
	for said in ("prettier is given ^3.0.0 by Page.mdai and ^2.0.0", "vitest is given ^5.0.3 by Page.mdai and ^6.0.0 by Proofreader.mdai"):
		assert said in str(raised.value)
	assert "left-pad" not in str(raised.value)


# The page needs a newer Node, and npm reads the minimums from the package file.
def test_the_minimums_of_node_and_npm_reach_the_package_file(tmp_path: Path, npm) -> None:
	_ask(tmp_path, file="Page", packages={"vitest": "^5.0.3"}, commands={"node": ">=22.12", "npm": "", "git": ">=2.30"})
	_ask(tmp_path, file="Proofreader", commands={"node": ">=21", "npm": ">=10"})
	assert json.loads(_chosen(tmp_path))["engines"] == {"node": ">=22.12", "npm": ">=10"}


# The author chooses again. npm starts from the versions already chosen and runs nothing the packages bring.
def test_a_new_choice_starts_from_the_committed_one(tmp_path: Path, npm, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(tmp_path, file="Page", packages={"vitest": "^5.0.3"})
	_keep(tmp_path, pins={"node_modules/vitest": {"version": "5.1.1"}})
	lock = tmp_path / "package-lock.json"
	committed = lock.read_text()
	lock.write_text("draft\n")

	def choose(folder: Path, *, args: list[str]) -> None:
		assert "--ignore-scripts" in args and (folder / lock.name).read_text() == committed
		raise dependency_py_module.DependencyError("npm has seen enough")

	monkeypatch.setattr(ts_py_module, "_run_npm", choose)
	with pytest.raises(dependency_py_module.DependencyError, match="npm has seen enough"):
		_chosen(tmp_path)


# But the last choice was saved in another encoding. The author can still choose again.
def test_a_lock_nobody_can_read_can_be_chosen_again(tmp_path: Path, npm) -> None:
	_ask(tmp_path, file="Page", packages={"vitest": "^5.0.3"})
	_keep(tmp_path)
	lock = tmp_path / "package-lock.json"
	lock.write_bytes(lock.read_text().encode("utf-16"))
	version_control_py_module.commit_paths([lock.name], message="Save the lock in another encoding", root=tmp_path)
	assert json.loads(_chosen(tmp_path))["devDependencies"] == {"vitest": "^5.0.3"}


# But npm is content with a choice that an install would refuse, so the author never gets to commit it.
@pytest.mark.parametrize(("answers", "problem"), [
	({"chooses": '{"lockfileVersion": 1}'}, "Could not read package-lock.json"),
	({"locked": {"problems": ["invalid: vitest@5.1.1 node_modules/vitest"]}}, "npm ls finds invalid: vitest@5.1.1"),
], ids=["another format", "another range"])
def test_a_choice_an_install_would_refuse_is_not_given(tmp_path: Path, npm, answers: dict, problem: str) -> None:
	_ask(tmp_path, file="Page", packages={"vitest": "^5.0.3"})
	npm(**answers)
	with pytest.raises(dependency_py_module.DependencyError, match=problem):
		_chosen(tmp_path)


# Only the minimum of Node belongs in its version file, so npm's can be unreadable.
def test_the_minimum_of_node_reaches_its_version_file(tmp_path: Path) -> None:
	_keep(tmp_path)
	_ask(tmp_path, file="Page", commands={"node": ">=22.24", "npm": "wrong"})
	assert _need(".nvmrc", root=tmp_path).resolve(tmp_path) == {".nvmrc": "22.24\n"}


# npm looks through every package in the folder.
def test_npm_is_asked_about_the_whole_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	machine = tmp_path / "machine"
	machine.mkdir()
	_keep(tmp_path)
	(machine / "git").symlink_to(shutil.which("git"))
	monkeypatch.setenv("PATH", str(machine))
	status, detail = _check(tmp_path)
	assert status == "warn" and detail.startswith("npm is not on PATH")
	need = _need("node modules", root=tmp_path)
	with pytest.raises(dependency_py_module.DependencyError, match=r"^npm is not on PATH; install Node\.js$"):
		need.prepare(need.read(), _folder(tmp_path))
	_npm_answering(machine)
	assert _check(tmp_path)[0] == "ok"
	assert _asked(machine)[-1] == "ls --all --include=dev --json --long"


# But npm finds something missing, or gives no answer it is possible to read.
def test_what_npm_finds_reaches_the_reader(tmp_path: Path, npm) -> None:
	_keep(tmp_path)
	problems = ["missing: tslib@^2.6.2, required by @azure/core-auth@1.11.0", "missing: tslib@^2.2.0, required by @azure/identity@4.14.1"]
	npm(said={"problems": problems}, exit_code=1)
	status, detail = _check(tmp_path)
	assert status == "fail" and f"npm ls finds {problems[0]}, and 1 more" in detail
	assert py_cli_py_module.before_install("install_dependencies_py_script") in detail
	npm(said="not a tree", exit_code=1)
	assert "npm ls exits 1" in _check(tmp_path)[1]


# But a package is missing or out of range.
def test_each_problem_names_every_file_that_asks(tmp_path: Path, npm) -> None:
	for file in ("Page", "Proofreader"):
		_ask(tmp_path, file=file, packages={"esbuild": "^0.28.1"})
	_keep(tmp_path, pins={"node_modules/esbuild": {"version": "0.28.1"}})
	for found in ({"missing": True}, {"version": "0.18.0", "invalid": "^0.28.1"}):
		npm(said={"dependencies": {"esbuild": found}}, exit_code=1)
		status, detail = _check(tmp_path)
		assert status == "fail"
		for part in ("esbuild@0.28.1", "Page.mdai", "Proofreader.mdai", "install_dependencies_py_script"):
			assert part in detail


# But an installed version has drifted, and a saved lock that agrees with it cannot hide that.
def test_the_installed_version_answers_to_the_committed_lock(tmp_path: Path, npm) -> None:
	_ask(tmp_path, file="Page", packages={"esbuild": "^0.28.1"})
	_keep(tmp_path, pins={"node_modules/esbuild": {"version": "0.28.1"}})
	(tmp_path / "package.json").unlink()
	lock = tmp_path / "package-lock.json"
	lock.write_text(lock.read_text().replace("0.28.1", "0.28.2"))
	npm(said={"dependencies": {"esbuild": {"version": "0.28.2", "path": "<root>/node_modules/esbuild"}}})
	status, detail = _check(tmp_path)
	assert status == "fail" and "esbuild installed at 0.28.2, locked at 0.28.1" in detail
	npm(said={"dependencies": {"esbuild": {"version": "0.28.1", "path": "<root>/node_modules/esbuild"}}})
	assert _check(tmp_path)[0] == "ok"


# One package brings its own copy of another, and npm leaves out one meant for other machines.
def test_nested_copies_have_versions_of_their_own(tmp_path: Path, npm) -> None:
	_ask(tmp_path, file="Page", packages={"one": "^1"})
	_keep(tmp_path, pins={
		"node_modules/one": {"version": "1.0.0"},
		"node_modules/one/node_modules/two": {"version": "1.1.0"},
		"node_modules/two": {"version": "2.0.0"},
		"node_modules/elsewhere": {"version": "3.0.0", "optional": True},
	})
	copy = {"version": "1.1.0", "path": "<root>/node_modules/one/node_modules/two"}
	tree = {"dependencies": {
		"one": {"version": "1.0.0", "path": "<root>/node_modules/one", "dependencies": {"two": copy, "elsewhere": {}}},
		"two": {"version": "2.0.0", "path": "<root>/node_modules/two"},
	}}
	npm(said=tree)
	assert _check(tmp_path)[0] == "ok"
	copy["version"] = "1.2.0"
	npm(said=tree)
	assert "one/node_modules/two installed at 1.2.0, locked at 1.1.0" in _check(tmp_path)[1]
	tree["dependencies"]["three"] = {"version": "3.1.0", "path": "<root>/node_modules/three"}
	npm(said=tree)
	assert "three installed at 3.1.0, missing from package-lock.json" in _check(tmp_path)[1]


# But the committed package file is behind its requests, whatever the saved one says. An install cannot choose for the author.
def test_a_package_file_behind_its_requests_goes_back_to_its_author(tmp_path: Path, npm) -> None:
	for file in ("Page", "Proofreader"):
		_ask(tmp_path, file=file, packages={"esbuild": "^0.28.1"})
	_keep(tmp_path)
	manifest = tmp_path / "package.json"
	saved = manifest.read_bytes()
	manifest.write_text("{}")
	version_control_py_module.commit_paths([manifest.name], message="Stale manifest", root=tmp_path)
	manifest.write_bytes(saved)
	with pytest.raises(dependency_py_module.DependencyError, match="^package.json is out of step.*--resolve npm and commit"):
		_need("package.json", root=tmp_path).read()
	# npm chose the locked versions for what the pages ask today, so whoever uses the packages can go on.
	assert _need("node modules", root=tmp_path).read().pins == {}


# But somebody ran npm install by hand, and the page asks for a newer range of its own package.
def test_a_package_no_page_asks_for_is_named_before_it_is_lost(tmp_path: Path, npm) -> None:
	_ask(tmp_path, file="Page", packages={"vitest": "^5.0.3"})
	_keep(tmp_path)
	manifest = tmp_path / "package.json"
	manifest.write_text(manifest.read_text().replace('"vitest": "^5.0.3"', '"left-pad": "^1.3.0",\n    "vitest": "^4.0.0"'))
	version_control_py_module.commit_paths([manifest.name], message="Pad to the left", root=tmp_path)
	with pytest.raises(dependency_py_module.DependencyError, match="takes out left-pad, so first ask on a page"):
		_need("package.json", root=tmp_path).read()


# But the commit holds a lock chosen for something else, or one nobody can use, whatever the saved file says.
@pytest.mark.parametrize(("old", "new"), [
	('"^5.0.3"', '"^4.0.0"'), ('">=20"', '">=18"'), ('"grove"', '"shop"'), ('"version"', '"release"'), ('{"packages"', '"packages"'),
], ids=["another range", "another node", "another folder", "no version", "no JSON"])
def test_a_lock_that_is_not_one_exact_answer_goes_back_to_its_author(tmp_path: Path, npm, old: str, new: str) -> None:
	_ask(tmp_path, file="Page", packages={"vitest": "^5.0.3"})
	_keep(tmp_path, pins={"node_modules/vitest": {"version": "5.1.1"}})
	lock = tmp_path / "package-lock.json"
	chosen = lock.read_text()
	assert chosen.count(old) == 1
	lock.write_text(chosen.replace(old, new))
	version_control_py_module.commit_paths([lock.name], message="Keep another choice", root=tmp_path)
	lock.write_text(chosen)
	with pytest.raises(dependency_py_module.DeclarationError, match=r"package-lock.json.*--resolve npm and commit"):
		_need("node modules", root=tmp_path).read()


# But npm finds that the lock no longer answers the package file, or there is no lock.
def test_a_lock_that_does_not_answer_goes_back_to_its_author(tmp_path: Path, npm) -> None:
	_ask(tmp_path, file="Page", packages={"vitest": "^6.0.0"})
	_keep(tmp_path, pins={"node_modules/vitest": {"version": "5.1.1"}})
	npm(locked={"problems": ["invalid: vitest@5.1.1 node_modules/vitest", "missing: left-pad@^1.3.0"]})
	need = _need("node modules", root=tmp_path)
	with pytest.raises(dependency_py_module.DependencyError) as raised:
		need.prepare(need.read(), _folder(tmp_path))
	assert (
		"package-lock.json does not lock what package.json asks for "
		"(npm ls finds invalid: vitest@5.1.1 node_modules/vitest, and 1 more)"
	) in str(raised.value)
	assert "--resolve npm" in str(raised.value)
	version_control_py_module.commit_paths(_removed(tmp_path, name="package-lock.json"), message="Lose the lock", root=tmp_path)
	with pytest.raises(dependency_py_module.DependencyError, match="package-lock.json is missing"):
		_need("node modules", root=tmp_path).read()


# But npm refuses to install, and its own words say why.
def test_a_refused_install_gives_npms_words(tmp_path: Path, npm) -> None:
	_ask(tmp_path, file="Page", packages={"vitest": "^5.0.3"})
	_keep(tmp_path, pins={"node_modules/vitest": {"version": "5.1.1"}})
	npm(refuses=True)
	need = _need("node modules", root=tmp_path)
	assert need.packages is ts_py_module.PACKAGES
	with pytest.raises(dependency_py_module.DependencyError, match="npm says so"):
		need.prepare(need.read(), _folder(tmp_path))
	assert _asked(tmp_path)[-1] == "ci --include=dev --engine-strict --no-audit --no-fund"


# And packages already in place still need a Node that is new enough.
def test_reuse_still_holds_node_to_its_minimum(tmp_path: Path, npm) -> None:
	_ask(tmp_path, file="Page", commands={"node": ">=77"})
	_keep(tmp_path)
	npm(refuses=True)
	need = _need("node modules", root=tmp_path)
	with pytest.raises(dependency_py_module.DependencyError, match="npm says so"):
		need.prepare(need.read(), _folder(tmp_path))
	assert _asked(tmp_path)[-1].startswith("ci --dry-run --offline --ignore-scripts --include=dev --engine-strict")


# The page stops asking for its last package. npm makes no folder for none, and the one in place still holds the package.
def test_an_empty_folder_takes_the_place_of_the_last_package(tmp_path: Path) -> None:
	_keep(tmp_path)
	manifest = tmp_path / "node_modules/vitest/package.json"
	manifest.parent.mkdir()
	manifest.write_text('{"name":"vitest","version":"5.1.1"}')
	need = _need("node modules", root=tmp_path)
	repair = need.prepare(need.read(), _folder(tmp_path))
	shutil.rmtree(tmp_path / "node_modules")
	assert repair() == ["node_modules"] and not any((tmp_path / "node_modules").iterdir())


# A tool keeps a cache among the packages, and npm's hidden lock remembers an earlier version.
# Another file asks for a program in a way nobody can read.
def test_only_the_installed_packages_themselves_are_compared(tmp_path: Path) -> None:
	_ask(tmp_path, file="Page", packages={"vitest": "^5.0.3"})
	_ask(tmp_path, file="Desk", commands={"caddy": "newest"})
	_keep(tmp_path, pins={"node_modules/vitest": {"version": "5.1.1"}})
	packages = tmp_path / "node_modules"
	manifest = packages / "vitest/package.json"
	manifest.parent.mkdir()
	manifest.write_text('{"name":"vitest","version":"5.1.1"}')
	(packages / ".vite").mkdir()
	assert ts_py_module.PACKAGES.problem(tmp_path) is None
	shutil.copyfile(tmp_path / "package-lock.json", packages / ".package-lock.json")
	manifest.write_text('{"name":"vitest","version":"5.1.2"}')
	assert "vitest installed at 5.1.2, locked at 5.1.1" in ts_py_module.PACKAGES.problem(tmp_path)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The needs and the package choices reach every edge.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The `@IDE` adds a page to the path map as soon as it is saved. An install writes the pages of the commit.
def test_a_page_still_in_draft_leaves_the_path_map_with_a_warning(test_grove: Path) -> None:
	need = _need(ts_module_py_module.PATH_MAP, root=test_grove)
	paths = py_lib_py_module.CommittedFiles().paths
	ts_module_py_module.write_tsconfig_paths(test_grove, paths=paths)
	assert need.check(need.read())[0] == "ok"
	draft = "Subconcepts/Cultivar/Instances/Library/Menu Ts Module.ts"
	(test_grove / draft).parent.mkdir(parents=True)
	(test_grove / draft).write_text("export {}\n")
	ts_module_py_module.write_tsconfig_paths(test_grove, paths=[*paths, draft])
	status, detail = need.check(need.read())
	assert status == "warn" and "different from what an install writes" in detail


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def handbook(tmp_path: Path) -> None:
	_ask(tmp_path, file="Handbook", commands={"node": ">=20", "npm": ">=9"})


def _ask(root: Path, *, file: str, packages: dict[str, str] | None = None, commands: dict[str, str] | None = None) -> None:
	text = f"# {file}\n"
	for hook, kind, items in (("Ts", "Npm Packages", packages), ("MachineAI", "Commands", commands)):
		if items:
			text += f"\n---\n\n## Introduces {hook} Dependencies\n\n### {kind}\n"
			text += "".join(f"\n#### {name}\n\n{value}\n" for name, value in items.items())
	(root / f"{file}.mdai").write_text(text)


def _keep(root: Path, *, pins: dict | None = None) -> None:
	# The shop's history, with the versions its author chose and an empty folder for the packages.
	version_control_repository_py_module.start_repository("dev", root=root)
	text = ts_py_module._package_json(root)
	(root / "package.json").write_text(text)
	(root / "package-lock.json").write_text(json.dumps({"packages": {"": json.loads(text), **(pins or {})}}))
	version_control_py_module.commit_paths(["package.json", "package-lock.json"], message="Keep the npm choices", root=root)
	(root / "node_modules").mkdir()


def _removed(root: Path, *, name: str) -> list[str]:
	(root / name).unlink()
	return [name]


def _folder(root: Path) -> Path:
	folder = root / "ready"
	folder.mkdir(exist_ok=True)
	return folder


def _npm_answering(
	folder: Path, *, said: dict | str | None = None, locked: dict | None = None, exit_code: int = 0, refuses: bool = False,
	chooses: str = '{"packages": {"": %s}}',
) -> None:
	# npm gives each installed copy a path under the project it was asked about.
	tree = said if isinstance(said, str) else json.dumps(said or {})
	npm = folder / "npm"
	npm.write_text(
		f'#!/bin/sh\necho "$@" >> "{folder}/asked"\ncase "$*" in\n'
		f"install*) printf '{chooses}' \"$(cat package.json)\" > package-lock.json; exit 0 ;;\n"
		f"ci*) echo 'npm says so' >&2; exit {int(refuses)} ;;\n"
		f"*--package-lock-only*) echo '{json.dumps(locked or {})}'; exit 0 ;;\n"
		f"esac\necho '{tree}'\nexit {exit_code}\n".replace("<root>", "'\"$PWD\"'"),
	)
	npm.chmod(0o755)


@pytest.fixture
def npm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
	# An npm of the shop's own, which can be told what to answer.
	monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
	_npm_answering(tmp_path)
	return lambda **answers: _npm_answering(tmp_path, **answers)


def _asked(folder: Path) -> list[str]:
	return (folder / "asked").read_text().splitlines()


def _chosen(root: Path) -> str:
	if not (root / ".git").exists():
		version_control_repository_py_module.start_repository("dev", root=root)
		version_control_py_module.commit_paths(["."], message="Ask for what we use", root=root)
	texts = [_need(name, root=root).resolve(_folder(root)) for name in ("node modules", "package.json")]
	return texts[1]["package.json"]


def _need(name: str, *, root: Path) -> dependency_py_module.Need:
	need, = (need for need in ts_py_module.needs(py_lib_py_module.CommittedFiles(root=root)) if need.name == name)
	return need


def _check(root: Path) -> tuple[str, str]:
	need = _need("node modules", root=root)
	return need.check(need.read())
