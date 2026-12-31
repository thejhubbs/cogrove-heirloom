import fcntl
import json
import os
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

import py_entry

import concept_py_module
import dependency_py_module
import ide_py_module
import install_dependencies_py_module as installer
import install_dependencies_py_script
import machineai_py_module
import orchard_py_module
import py_py_module as python
import ts_py_module as ts
import version_control_py_module
import version_control_repository_py_module
from dependency_py_module import DependencyError


pytestmark = pytest.mark.usefixtures("dependency_sections")


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A library keeps its catalogue in a Grove. The desk, the press and the reading
# room each ask for what they use, and one install puts the folder in step.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The library installs, and later repairs the one thing that has gone stale.
# An author's drafts of the chosen versions have no say.
def test_an_install_follows_the_commit_and_repairs_only_what_differs(library: Path, python_in_step) -> None:
	_ask(library, file="Press", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	drafts = [library / name for name in ("requirements.lock", "package.json", "package-lock.json")]
	for draft in drafts:
		draft.write_text("draft\n")

	assert "node_modules" in installer.install(library)["changed"]
	assert (library / "node_modules/installed").read_text() == _package_json(library)
	launcher = library / ".venv/bin/pycli_launcher.py"
	assert launcher.read_text() == "# Grove Python launcher 1\n"

	launcher.write_text("# stale\n")
	assert installer.install(library)["changed"] == [".venv/bin/pycli_launcher.py"]
	assert launcher.read_text() == "# Grove Python launcher 1\n"
	assert sum(line.startswith("ci ") for line in _asked()) == 1
	assert all(draft.read_text() == "draft\n" for draft in drafts)


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# But four requests cannot be used, and each has its own problem.
def test_every_bad_request_is_reported_before_the_install_can_write(tmp_path: Path) -> None:
	_ask(tmp_path, file="Desk", packages={"paper": "==1"}, npm_packages={"ink": "^1.0"})
	_ask(tmp_path, file="Press", npm_packages={"ink": "^2.0"})
	_ask(tmp_path, file="Reader", commands={"press": "newest"})
	_ask(tmp_path, file="Drafts", ignore=[])
	_ask(tmp_path, file="Shelf", ignore=["*.shelf"])
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	version_control_py_module.commit_paths(["."], message="Ask for what we use", root=tmp_path)
	with pytest.raises(DependencyError) as raised:
		installer.install(tmp_path)
	message = str(raised.value)
	for said in (
		"Desk.mdai declares paper", "Reader.mdai declares press", "Drafts.mdai needs a closed fence",
		"ink is given ^1.0 by Desk.mdai and ^2.0 by Press.mdai",
	):
		assert said in message
	assert "Shelf.mdai" not in message
	assert message.endswith("The install has written nothing.")
	assert not version_control_py_module.uncommitted_paths(root=tmp_path)


# The press itself is missing from the machine. Buying one is up to the library, and the install does everything else.
def test_a_missing_program_does_not_stop_an_install(library: Path, python_in_step) -> None:
	_ask(library, file="Press", commands={"no-such-press": ""}, ignore=[".env"])
	_keep(library)
	assert ".gitignore" in installer.install(library)["changed"]


# But an update arrives while a file of an earlier kind still holds a package and an exclusion.
def test_an_update_stops_before_losing_a_request(tmp_path: Path) -> None:
	earlier = tmp_path / "Subconcepts/Cultivar/Instances/Extra/Attributes/Dependency/Instances/Extra Dependency/Extra Dependency.mdai"
	earlier.parent.mkdir(parents=True)
	earlier.write_text("# Extra Dependency\n\n---\n\n## Python Packages\n\n### croniter\n\n---\n\n## Git Ignore\n\n```\n.secret\n```\n")
	ignored = tmp_path / ".gitignore"
	ignored.write_text(".secret\n")
	environment = tmp_path / ".venv/held"
	environment.parent.mkdir()
	environment.touch()
	with pytest.raises(DependencyError) as raised:
		installer.install(tmp_path)
	for said in (earlier.relative_to(tmp_path).as_posix(), "Introduces Py Dependencies", "Introduces MachineAI Dependencies"):
		assert said in str(raised.value)
	assert ignored.read_text() == ".secret\n" and environment.exists()


# But an author is still working on one of the two ignore files.
def test_an_install_protects_a_draft_then_writes_both_ignore_files(library: Path, python_in_step) -> None:
	_ask(library, file="Reader", ignore=[".env", "drafts/"], searchable=["drafts/"])
	_keep(library)
	ignored, searchable = library / ".gitignore", library / ".ignore"
	ignored.write_text("# Old exclusions\n")
	searchable.write_text("# Old exceptions\n")
	version_control_py_module.commit_paths([ignored.name, searchable.name], message="Keep the old files", root=library)

	searchable.write_text("# Draft\n")
	with pytest.raises(DependencyError, match=r"Writing \.ignore would replace"):
		installer.install(library)
	assert ignored.read_text() == "# Old exclusions\n" and searchable.read_text() == "# Draft\n"

	searchable.write_text("# Old exceptions\n")
	assert {".gitignore", ".ignore"} <= set(installer.install(library)["changed"])
	assert ".env" in ignored.read_text().splitlines()
	assert "!drafts/" in searchable.read_text().splitlines()
	assert installer.install(library)["changed"] == []


# But the author saves the draft while npm is fetching the packages.
def test_a_draft_saved_during_the_install_is_also_protected(
	library: Path, monkeypatch: pytest.MonkeyPatch, python_in_step,
) -> None:
	_ask(library, file="Reader", npm_packages={"vitest": "^5.0.3"}, ignore=[".env"])
	_keep(library)
	version_control_py_module.commit_paths(
		_write(library, files=_ignore_files(library)), message="Keep the exclusions", root=library,
	)
	ignored = library / ".gitignore"
	run_npm = ts._run_npm

	def fetch(folder: Path, *, args: list[str]) -> None:
		ignored.write_text("# Draft\n")
		run_npm(folder, args=args)

	monkeypatch.setattr(ts, "_run_npm", fetch)
	with pytest.raises(DependencyError, match=r"Writing \.gitignore would replace"):
		installer.install(library)
	assert ignored.read_text() == "# Draft\n" and not (library / "node_modules").exists()


# But one of the two ignore files is a link to something private.
def test_a_link_in_place_of_a_shared_file_stops_the_install(library: Path, tmp_path: Path, python_in_step) -> None:
	_ask(library, file="Reader", ignore=[".env"])
	_keep(library)
	private = tmp_path / "private"
	private.write_text("private\n")
	(library / ".ignore").symlink_to(private)
	with pytest.raises(DependencyError, match=r"\.ignore must be a regular file.*written nothing"):
		installer.install(library)
	assert not (library / ".gitignore").exists() and private.read_text() == "private\n"


# But the author has a question beside the number the install would raise.
def test_a_new_minimum_never_mixes_into_a_draft(library: Path, python_in_step) -> None:
	_ask(library, file="Reader", commands={"python": ">=3.14"})
	_keep(library)
	project = library / "pyproject.toml"
	project.write_text('[project]\nrequires-python = ">=3.11"\n')
	version_control_py_module.commit_paths([project.name], message="Keep the earlier minimum", root=library)

	draft = '[project]\nrequires-python = ">=3.11" # An open question\n'
	project.write_text(draft)
	with pytest.raises(DependencyError, match="pyproject.toml.*uncommitted"):
		installer.install(library)
	assert project.read_text() == draft
	assert not (library / ".python-version").exists() and not (library / ".gitignore").exists()

	version_control_py_module.commit_paths([project.name], message="Keep the question", root=library)
	assert {".python-version", "pyproject.toml"} <= set(installer.install(library)["changed"])
	assert project.read_text() == draft.replace("3.11", "3.14")
	assert installer.install(library)["changed"] == []

	# Once the commit agrees with the request, even a draft of another minimum stays out of the install.
	version_control_py_module.commit_paths([project.name, ".python-version"], message="Raise the minimum", root=library)
	project.write_text(draft)
	assert installer.install(library)["changed"] == []
	assert project.read_text() == draft


# But a second author is raising a minimum in a file the install writes whole.
@pytest.mark.parametrize("name", [".python-version", ".nvmrc"])
def test_an_install_keeps_an_authors_new_minimum_until_commit(
	test_grove: Path, monkeypatch: pytest.MonkeyPatch, python_in_step, name: str,
) -> None:
	file = test_grove / name
	draft = file.read_text().strip() + ".4\n"
	file.write_text(draft)
	monkeypatch.setattr(ts, "_installed_node_problem", lambda *args, **kwargs: None)
	monkeypatch.setattr(ts, "_run_npm", lambda *args, **kwargs: pytest.fail("started npm while a draft needed protection"))
	with pytest.raises(DependencyError, match=f"Writing {name} would replace"):
		installer.install()
	assert file.read_text() == draft
	assert version_control_py_module.uncommitted_paths() == [name]


# The editor can follow the library's pages before the longest part of the install begins.
def test_a_fresh_install_writes_the_path_map_before_the_environment(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(library, file="Reader", ignore=[".cache/"])
	page = "Subconcepts/Cultivar/Instances/Alpha/Alpha Ts Module.ts"
	_write(library, files={page: "export {};\n"})
	_keep(library)
	version_control_py_module.commit_paths([page], message="Add a page", root=library)
	(library / page).rename((library / page).with_name("Draft Ts Module.ts"))

	def build(root: Path, **kwargs) -> None:
		entries = json.loads((root / ".cache/tsconfig.paths.json").read_bytes())["compilerOptions"]["paths"]
		assert entries == {"alpha_ts_module": ["../" + page]}
		raise RuntimeError("stop before pip")

	monkeypatch.setattr(python, "_install_python", build)
	with pytest.raises(RuntimeError, match="stop before pip"):
		installer.install(library)


# But the chosen version has been withdrawn, so the library keeps the environment it had.
def test_a_failed_install_restores_the_previous_environment(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(library, file="Desk", packages={"croniter": ">=1,<2"})
	_keep(library)
	held = library / ".venv/bin/previous"
	held.write_text("still here\n")
	lock = library / "requirements.lock"
	chosen = lock.read_bytes()
	calls = []

	def create(root: Path) -> Path:
		(root / ".venv").mkdir()
		return root / ".venv/bin/python"

	def refuse(python: Path, *, root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
		calls.append(args)
		return subprocess.CompletedProcess(
			args, 1, stdout="reported other packages\n" * 500, stderr="ERROR: No matching distribution found for croniter==1.0\n",
		)

	monkeypatch.setattr(python, "_create_venv", create)
	monkeypatch.setattr(python, "_run_pip", refuse)
	with pytest.raises(DependencyError) as raised:
		installer.install(library)
	assert "No matching distribution found for croniter==1.0" in str(raised.value) and "Desk.mdai" in str(raised.value)
	assert calls == [["install", "--require-virtualenv", "--no-deps", "croniter==1.0"]]
	assert lock.read_bytes() == chosen and held.read_text() == "still here\n"


# But the new environment is ready when the npm packages cannot take their place.
def test_a_later_failure_also_restores_the_previous_environment(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(library, file="Press", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	held = library / ".venv/bin/previous"
	held.write_text("still here\n")

	def refuse(path: Path, *, folder: Path) -> None:
		raise DependencyError(f"cannot move {path.name}")

	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: "stale")
	monkeypatch.setattr(python, "_install_python", lambda root, **kwargs: (root / ".venv/bin").mkdir(parents=True))
	monkeypatch.setattr(ts, "replacing", refuse)
	with pytest.raises(DependencyError, match="cannot move node_modules"):
		installer.install(library)
	assert held.read_text() == "still here\n"


# The desk's ignore rule lost its fence, which is no concern of someone who prints or typesets.
def test_a_package_user_is_held_up_by_no_other_request(tmp_path: Path) -> None:
	_ask(tmp_path, file="Desk", packages={"paper": ">=1"}, npm_packages={"ink": "^2.0"}, ignore=[])
	asked = []
	for provider in (python, ts):
		def problem(root: Path, provider=provider) -> None:
			asked.extend(item.name for item in provider.declared_packages(root))

		with installer.using_packages(tmp_path, packages=replace(provider.PACKAGES, problem=problem)) as changing:
			assert not changing()
	assert asked == ["paper", "ink"]


# A change waits for the last reader in this folder. Other folders keep working.
def test_changing_packages_waits_for_the_last_user_in_this_folder(tmp_path: Path) -> None:
	bread, cake = (replace(packages, problem=lambda root: None) for packages in (python.PACKAGES, ts.PACKAGES))
	reached = threading.Event()
	leave = threading.Event()

	def change() -> None:
		with installer.changing_packages(tmp_path):
			reached.set()
			assert leave.wait(5)

	def refused() -> None:
		with pytest.raises(DependencyError, match="changing"):
			with installer.using_packages(tmp_path, packages=cake):
				pytest.fail("The build started during the change")

	with ThreadPoolExecutor(max_workers=1) as pool:
		try:
			with installer.using_packages(tmp_path, packages=bread) as changing:
				with installer.using_packages(tmp_path, packages=cake):
					future = pool.submit(change)
					for _ in range(200):
						if changing():
							break
						reached.wait(0.01)
					assert changing()
					refused()
					with installer.using_packages(tmp_path / "other", packages=bread) as elsewhere:
						assert not elsewhere()
				assert not reached.is_set()
			assert reached.wait(3)
			refused()
		finally:
			leave.set()
		future.result()
	with installer.using_packages(tmp_path, packages=bread) as changing:
		assert not changing()


# But a program of an earlier commit still has the packages open. It knows the locks by these names.
# The new packages can be fetched meanwhile, and only their turn has to wait.
@pytest.mark.parametrize("name", ["packages-changing", "packages-in-use"])
def test_an_install_leaves_packages_in_use_where_they_are(
	library: Path, monkeypatch: pytest.MonkeyPatch, python_in_step, name: str,
) -> None:
	_ask(library, file="Press", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	monkeypatch.setattr(installer, "_CHANGE_SECONDS", 0)
	(library / ".cache").mkdir()
	with (library / ".cache" / name).open("a") as held:
		fcntl.flock(held, fcntl.LOCK_SH)
		with pytest.raises(DependencyError, match="still in use"):
			installer.install(library)
	assert any(line.startswith("ci ") for line in _asked()) and not (library / "node_modules").exists()
	assert "node_modules" in installer.install(library)["changed"]


# And with every package in place, the install changes a small file while the program keeps running.
def test_an_install_with_no_package_to_replace_waits_for_nobody(
	library: Path, monkeypatch: pytest.MonkeyPatch, python_in_step,
) -> None:
	_keep(library)
	monkeypatch.setattr(installer, "_CHANGE_SECONDS", 0)
	(library / ".cache").mkdir()
	with (library / ".cache/packages-in-use").open("a") as held:
		fcntl.flock(held, fcntl.LOCK_SH)
		assert ".venv/bin/pycli_launcher.py" in installer.install(library)["changed"]


# But only npm can say whether Node is new enough for the packages already in place.
def test_an_install_with_no_package_to_replace_still_asks_npm_about_node(library: Path, npm: Path, python_in_step) -> None:
	_ask(library, file="Press", commands={"node": ">=77"})
	_keep(library)
	npm.write_text("#!/bin/sh\nif [ \"$1\" = ci ]; then echo 'npm says so' >&2; exit 1; fi\necho '{}'\n")
	with pytest.raises(DependencyError, match="npm says so"):
		installer.install(library)
	assert not (library / ".nvmrc").exists()


# The install gets its files ready first and moves them into place in one step. That works only within the library's own disk.
def test_an_install_gets_its_files_ready_inside_the_folder(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_keep(library)
	ready = []
	monkeypatch.setattr(installer, "_install", lambda source, *, folder: ready.append(folder.parent) or [])
	installer.install(library)
	(library / ".cache").mkdir(exist_ok=True)
	installer.install(library)
	assert ready == [library, library / ".cache"]


# But the installed version agrees only with a draft. The folder is released for the install that will put it right.
def test_a_caller_needs_the_version_in_the_commit(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(library, file="Desk", packages={"croniter": ">=1,<2"})
	_keep(library)
	(library / "requirements.lock").write_text("# declared: croniter>=1,<2\ncroniter==1.1\n")
	monkeypatch.setattr(py_entry, "venv_python", lambda root: root / ".venv/bin/python")
	monkeypatch.setattr(python, "_venv_usable", lambda root: True)
	monkeypatch.setattr(python, "_distribution_versions", lambda python: {"croniter": "1.1"})
	with pytest.raises(DependencyError, match=r"croniter installed at 1.1, locked at 1.0.*install_dependencies_py_script"):
		with installer.using_packages(library, packages=python.PACKAGES):
			pytest.fail("The caller would have used the saved version")
	with installer.changing_packages(library):
		pass


# But the desk asks for something no install can supply, so nobody is sent to run one.
@pytest.mark.parametrize(("version", "ending"), [
	(">=2", "--resolve python and commit the choices."), ("newest", "which is not a pip version range."),
])
def test_a_caller_hears_only_the_remedy_that_helps(library: Path, version: str, ending: str) -> None:
	_ask(library, file="Desk", packages={"croniter": ">=1,<2"})
	_keep(library)
	_ask(library, file="Desk", packages={"croniter": version})
	with pytest.raises(DependencyError) as raised:
		with installer.using_packages(library, packages=python.PACKAGES):
			pytest.fail("The caller would have used packages nobody chose")
	assert "Desk.mdai" in str(raised.value) and str(raised.value).endswith(ending)


# The desk needs a newer calendar and asks for new Python versions alone.
def test_only_the_requested_files_are_chosen(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	tick = next(test_grove.rglob("GroveCron Tick.mdai"))
	tick.write_text(tick.read_text().split("#### croniter\n")[0] + "#### croniter\n\n>=2,<3\n")
	manifest = test_grove / "package.json"
	manifest.write_text("draft\n")
	held = test_grove / ".venv/bin/previous"
	held.parent.mkdir(parents=True)
	held.write_text("still here\n")

	def choose(folder: Path, *, source) -> None:
		assert folder != test_grove
		tokens = python._requirement_tokens(python.declared_packages(source.root))
		python._write_lock(folder, tokens=tokens, freeze="croniter==2.1\n")

	_pip_chooses(monkeypatch, choose=choose)
	assert installer.resolve(test_grove, packages="python") == {"changed": ["requirements.lock"]}
	lock = (test_grove / "requirements.lock").read_text()
	assert "croniter>=2,<3" in lock.splitlines()[0].split() and lock.endswith("\ncroniter==2.1\n")
	for packages, files in (
		("npm", "package.json"), ("python", "requirements.lock"), ("both", "requirements.lock, package.json"),
	):
		with pytest.raises(DependencyError, match=f"Writing {files} would replace"):
			installer.resolve(test_grove, packages=packages)
	assert manifest.read_text() == "draft\n" and held.read_text() == "still here\n"


# But no provider offers what the author asks for.
def test_an_unknown_choice_names_the_ones_there_are(test_grove: Path) -> None:
	with pytest.raises(DependencyError, match="Choose --resolve python, npm or both"):
		installer.resolve(test_grove, packages="pip")


# The library can ask for its calendar on the application, its charter or Loans alone.
@pytest.mark.parametrize("path", [
	"{application}.mdai",
	"{application} Charter.mdai",
	"Subconcepts/Cultivar/Instances/Library/Attributes/Codex/Instances/Library Codex/"
	"Subconcepts/Concept/Instances/Loans/Loans.mdai",
], ids=["application", "charter", "loans"])
def test_only_resolution_reads_a_request_before_it_is_committed(
	test_grove: Path, monkeypatch: pytest.MonkeyPatch, path: str,
) -> None:
	file = test_grove / path.format(application=concept_py_module.grove_promise_facet().stem)
	file.parent.mkdir(parents=True, exist_ok=True)
	file.write_text(
		f"# {file.stem}\n\n---\n\n## Introduces `@Py` Dependencies\n\n`@Py - Provides a Heading Hook - Introduces Py Dependencies`\n\n"
		"### Python Packages\n\n#### library-calendar\n\n>=3\n\n"
		"---\n\n## Introduces `@Ts` Dependencies\n\n`@Ts - Provides a Heading Hook - Introduces Ts Dependencies`\n\n"
		"### Npm Packages\n\n#### library-datepicker\n\n^2.0.0\n"
	)
	seen = []

	def read() -> dict[str, str]:
		return {item.name: item.value for item in (*python.declared_packages(test_grove), *ts.declared_packages(test_grove))}

	def choose(folder: Path, *, source) -> None:
		seen.append(read())
		raise DependencyError("stop before pip")

	_pip_chooses(monkeypatch, choose=choose)
	with pytest.raises(DependencyError, match="stop before pip"):
		installer.resolve(test_grove, packages="both")
	(saved,) = seen
	assert saved["library-calendar"] == ">=3" and saved["library-datepicker"] == "^2.0.0"
	assert not {"library-calendar", "library-datepicker"} & read().keys()

	version_control_py_module.commit_paths([file.relative_to(test_grove).as_posix()], message="Require the library calendar")
	assert read() == saved


# But a request still names a provider that is gone, and the new choice would leave its package out.
def test_resolution_cannot_drop_a_request_nobody_collects(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	tick = next(test_grove.rglob("GroveCron Tick.mdai"))
	tick.write_text(tick.read_text().replace(
		"## Introduces `@Py` Dependencies\n\n`@Py - Provides a Heading Hook - Introduces Py Dependencies`",
		"## Depends On\n\n`@Dependency - Provides a Heading Hook - Depends On`",
	))
	lock = test_grove / "requirements.lock"
	original = lock.read_bytes()
	_pip_chooses(monkeypatch, choose=lambda *args, **kw: pytest.fail("asked pip for incomplete choices"))
	with pytest.raises(DependencyError, match="GroveCron Tick.mdai.*Depends On` names no"):
		installer.resolve(test_grove, packages="python")
	assert lock.read_bytes() == original


# But the author staged another choice, although the saved file matches the commit.
def test_a_staged_choice_is_a_draft(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	lock = test_grove / "requirements.lock"
	original = lock.read_bytes()
	lock.write_text("a different choice\n")
	_git("add", "--", lock.name, root=test_grove)
	lock.write_bytes(original)
	_pip_chooses(monkeypatch, choose=lambda *args, **kw: pytest.fail("asked pip to replace a draft"))
	with pytest.raises(DependencyError, match="Writing requirements.lock would replace"):
		installer.resolve(test_grove, packages="python")
	assert lock.read_bytes() == original
	assert _git("show", ":requirements.lock", root=test_grove) == "a different choice\n"


# But the author edits the lock while pip is choosing.
def test_an_edit_during_a_resolution_is_kept(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	lock = test_grove / "requirements.lock"

	def choose(folder: Path, *, source) -> None:
		(folder / lock.name).write_text("replacement")
		lock.write_text("an edit\n")

	_pip_chooses(monkeypatch, choose=choose)
	with pytest.raises(DependencyError, match="Writing requirements.lock would replace"):
		installer.resolve(test_grove, packages="python")
	assert lock.read_text() == "an edit\n"


# And a lock saved in another encoding can still be chosen again.
def test_a_lock_nobody_can_read_can_be_replaced(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	lock = test_grove / "requirements.lock"
	lock.write_bytes(lock.read_text().encode("utf-16"))
	version_control_py_module.commit_paths([lock.name], message="Save the lock in another encoding")
	_pip_chooses(monkeypatch, choose=lambda folder, **kw: (folder / lock.name).write_text("replacement"))
	assert installer.resolve(test_grove, packages="python") == {"changed": [lock.name]}
	assert lock.read_text() == "replacement"


# But npm refuses after pip has chosen.
def test_a_failed_resolution_changes_neither_choice(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	original = {path: path.read_bytes() for path in test_grove.iterdir() if path.is_file()}

	def refuse(folder: Path, *, args: list[str]) -> None:
		assert "--package-lock-only" in args
		raise DependencyError("npm refused")

	monkeypatch.setattr(ts, "_run_npm", refuse)
	_pip_chooses(monkeypatch, choose=lambda folder, **kw: (folder / "requirements.lock").write_text("replacement"))
	with pytest.raises(DependencyError, match="npm refused"):
		installer.resolve(test_grove, packages="both")
	assert {path: path.read_bytes() for path in test_grove.iterdir() if path.is_file()} == original


# The author asks for new versions, and the library's installation stays in use.
def test_resolve_does_not_run_the_install(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	monkeypatch.setattr(installer, "resolve", lambda *, packages: {"packages": packages})
	assert install_dependencies_py_script.main(["--resolve", "npm"]) == 0
	assert json.loads(capsys.readouterr().out) == {"packages": "npm"}


# The desk asks what is wrong and wants nothing changed yet.
def test_inspection_reports_a_failed_check_without_running_a_repair(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	report = {"ok": False, "root": "/library", "checks": [{"name": "lamp", "status": "fail", "detail": "cold"}]}
	monkeypatch.setattr(dependency_py_module, "inspect", lambda: report)
	monkeypatch.setattr(installer, "install", lambda: pytest.fail("installed during inspection"))
	monkeypatch.setattr(installer, "resolve", lambda **kw: pytest.fail("resolved during inspection"))
	assert install_dependencies_py_script.main(["--check"]) == 0
	assert json.loads(capsys.readouterr().out) == report
	assert install_dependencies_py_script.main(["--check", "--resolve", "both"]) == 1
	assert "Choose" in json.loads(capsys.readouterr().out)["error"]

	def broken() -> dict:
		raise RuntimeError("cannot build a report")

	monkeypatch.setattr(dependency_py_module, "inspect", broken)
	assert install_dependencies_py_script.main(["--check"]) == 1
	assert "cannot build a report" in json.loads(capsys.readouterr().out)["error"]


# The one command installs and then says how the folder stands.
def test_the_one_install_gives_what_the_install_returns(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	monkeypatch.setattr(installer, "install", lambda root=None: {"changed": [".venv"]})
	monkeypatch.setattr(dependency_py_module, "inspect", lambda: {"ok": False, "checks": []})
	assert install_dependencies_py_script.main([]) == 0
	assert json.loads(capsys.readouterr().out) == {"changed": [".venv"], "check": {"ok": False, "checks": []}}

	def refused(root: Path | None = None) -> dict:
		raise DependencyError("pip refused the set")

	monkeypatch.setattr(installer, "install", refused)
	assert install_dependencies_py_script.main([]) == 1
	assert json.loads(capsys.readouterr().out) == {"error": "pip refused the set"}


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The public calls reach every edge.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# An `@Heirloom` is a clone in its own place. A folder beside it, or one with no history, is none.
def test_an_heirloom_is_told_apart_by_where_it_sits(tmp_path: Path) -> None:
	heirloom = _heirloom(tmp_path)
	planted = orchard_py_module.groves_folder(tmp_path / "Orchard") / "Sandbox"
	loose = tmp_path / "loose"
	for folder in (planted, loose):
		folder.mkdir()
	_git("init", "-q", root=planted)
	assert installer._in_heirloom(heirloom)
	assert not installer._in_heirloom(planted) and not installer._in_heirloom(loose)


# An author lets the shared files of an `@Heirloom` fall behind its requests.
def test_an_heirloom_names_each_shared_file_it_would_write_and_writes_nothing(tmp_path: Path, npm: Path) -> None:
	heirloom = _heirloom(tmp_path)
	_ask(heirloom, file="Desk", packages={"croniter": ">=1,<2"}, npm_packages={"vitest": "^5.0.3"}, ignore=[".env"])
	_write(heirloom, files={".gitignore": "undeclared/\n", "package.json": "{}\n"})
	_as_cloned(heirloom)
	with pytest.raises(DependencyError) as raised:
		installer.install(heirloom)
	message = str(raised.value)
	for said in (
		"An `@Heirloom` keeps its shared files as committed, and this install would change .gitignore, .ignore. ",
		"requirements.lock is missing",
		"package.json does not match the declarations",
	):
		assert said in message
	assert message.endswith("The install has written nothing.")
	assert not version_control_py_module.uncommitted_paths(root=heirloom)
	assert _asked() == []


# And a version file can fall behind alone, while the note beside another one stays its author's.
@pytest.mark.parametrize(("command", "minimum", "behind"), [
	("python", ">=3.14", ".python-version"), ("node", ">=22.24", ".nvmrc"),
])
def test_an_heirloom_names_the_one_version_file_that_is_behind(
	tmp_path: Path, npm: Path, command: str, minimum: str, behind: str,
) -> None:
	heirloom = _heirloom(tmp_path)
	_ask(heirloom, file="Desk", packages={"croniter": ">=1,<2"}, ignore=[".env"], commands={command: minimum})
	_in_step(heirloom)
	_write(heirloom, files={behind: "3\n", "pyproject.toml": '[project]\nrequires-python = ">=3.14"  # Keep this note.\n'})
	_as_cloned(heirloom)
	with pytest.raises(DependencyError) as raised:
		installer.install(heirloom)
	assert str(raised.value) == (
		f"An `@Heirloom` keeps its shared files as committed, and this install would change {behind}. "
		"Run pycli install_dependencies_py_script in the author's `@Grove` and commit the updated files. "
		"The install has written nothing."
	)
	assert not version_control_py_module.uncommitted_paths(root=heirloom)


# An `@Heirloom` installs the versions its author chose and keeps files of its own.
def test_an_heirloom_installs_the_committed_versions_and_saves_nothing(tmp_path: Path, npm: Path, python_in_step) -> None:
	heirloom = _heirloom(tmp_path)
	recommended = ide_py_module.recommended_extensions_path()
	_ask(
		heirloom, file="Reader", packages={"croniter": ">=1,<2"}, npm_packages={"vitest": "^5.0.3"},
		extensions=["reader.tool"], ignore=[".venv/", ".cache/", "node_modules/", "/" + recommended],
	)
	_in_step(heirloom)
	_as_cloned(heirloom)
	(heirloom / ".venv/bin").mkdir(parents=True)
	assert sorted(installer.install(heirloom)["changed"]) == sorted(
		[".cache/tsconfig.paths.json", ".venv/bin/pycli_launcher.py", "node_modules", recommended]
	)
	assert (heirloom / ".venv/bin/pycli_launcher.py").read_bytes() == (heirloom / "pycli_launcher.py").read_bytes()
	assert (heirloom / recommended).read_text() == ide_py_module.recommended_extensions_text(["reader.tool"])
	assert _asked() == [
		"ls --all --include=dev --json --package-lock-only",
		"ci --include=dev --engine-strict --no-audit --no-fund",
		"ls --all --include=dev --json --long",
	]
	assert installer.install(heirloom)["changed"] == []
	assert not version_control_py_module.uncommitted_paths(root=heirloom)


# But someone asks an `@Heirloom` to choose versions of its own.
def test_resolve_refuses_an_heirloom(tmp_path: Path) -> None:
	with pytest.raises(DependencyError, match="Heirloom"):
		installer.resolve(_heirloom(tmp_path), packages="both")


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

@pytest.fixture
def python_in_step(monkeypatch: pytest.MonkeyPatch) -> None:
	# The environment agrees with the lock, so no install has to build one.
	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: None)


@pytest.fixture
def npm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	# An npm that installs what it is asked for and takes down each call.
	command = tmp_path / "machine/npm"
	command.parent.mkdir()
	command.write_text(
		f'#!/bin/sh\necho "$@" >> "{command.parent}/asked"\n'
		'if [ "$1" = ci ]; then\n'
		"	mkdir node_modules && cp package.json node_modules/installed\n"
		"elif [ -f node_modules/installed ]; then\n"
		'	printf \'{"dependencies":{"vitest":{"version":"5.1.1","path":"%s/node_modules/vitest"}}}\' "$PWD"\n'
		"else\n"
		"	echo '{}'\n"
		"fi\n"
	)
	command.chmod(0o755)
	monkeypatch.setenv("PATH", f"{command.parent}{os.pathsep}{os.environ['PATH']}")
	return command


@pytest.fixture
def library(tmp_path: Path, npm: Path) -> Path:
	root = tmp_path / "library"
	root.mkdir()
	return root


def _ask(
	root: Path, *, file: str, packages: dict[str, str] | None = None, npm_packages: dict[str, str] | None = None,
	commands: dict[str, str] | None = None, extensions: list[str] | None = None,
	ignore: list[str] | None = None, searchable: list[str] | None = None,
) -> None:
	def group(kind: str, *, items: dict[str, str] | None) -> str:
		if not items:
			return ""
		return f"\n### {kind}\n" + "".join(f"\n#### {name}\n\n{value}\n" for name, value in items.items())

	fences = {
		name: "\n".join(["```", *lines, "```"])
		for name, lines in (("Ignores", ignore), ("Keep Searchable", searchable)) if lines is not None
	}
	text = f"# {file}\n"
	for provider, groups in (
		("Py", group("Python Packages", items=packages)),
		("Ts", group("Npm Packages", items=npm_packages)),
		("MachineAI", group("Commands", items=commands) + group("IDE Extensions", items=dict.fromkeys(extensions or [], ""))
			+ group("Version Control", items=fences)),
	):
		if groups:
			text += f"\n---\n\n## Introduces {provider} Dependencies\n{groups}"
	(root / f"{file}.mdai").write_text(text)


def _keep(root: Path) -> None:
	# The library's history, with the versions its author chose and an environment that lacks its launcher.
	version_control_repository_py_module.start_repository("dev", root=root)
	(root / ".venv/bin").mkdir(parents=True)
	version_control_py_module.commit_paths(_choices(root), message="Keep the choices", root=root)
	(root / "pycli_launcher.py").write_text("# draft\n")


def _choices(root: Path) -> list[str]:
	declarations = python.declared_packages(root)
	python._write_lock(
		root, tokens=python._requirement_tokens(declarations), freeze="croniter==1.0\n" if declarations else "",
	)
	text = _package_json(root)
	pins = {f"node_modules/{name}": {"version": "5.1.1"} for name in json.loads(text)["devDependencies"]}
	written = _write(root, files={
		"pycli_launcher.py": "# Grove Python launcher 1\n",
		"package.json": text, "package-lock.json": json.dumps({"packages": {"": json.loads(text), **pins}}),
	})
	return ["requirements.lock", *written]


def _in_step(root: Path) -> None:
	# Each file that follows from the requests, apart from the line for Python in `pyproject.toml`.
	_choices(root)
	_write(root, files=_ignore_files(root) | ts._version_file(root))


def _package_json(root: Path) -> str:
	return ts._package_json_text(ts._declared(root))


def _ignore_files(root: Path) -> dict[str, str]:
	return version_control_py_module.ignore_files(machineai_py_module.declared_ignores(root))


def _write(root: Path, *, files: dict[str, str]) -> list[str]:
	for name, text in files.items():
		(root / name).parent.mkdir(parents=True, exist_ok=True)
		(root / name).write_text(text)
	return list(files)


def _asked() -> list[str]:
	asked = Path(shutil.which("npm")).with_name("asked")
	return asked.read_text().splitlines() if asked.is_file() else []


def _pip_chooses(monkeypatch: pytest.MonkeyPatch, *, choose) -> None:
	monkeypatch.setattr(python, "PACKAGES", replace(python.PACKAGES, choose=choose))


def _git(*args: str, root: Path) -> str:
	return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout


def _heirloom(tmp_path: Path) -> Path:
	heirloom = orchard_py_module.heirloom_folder(tmp_path / "Orchard")
	heirloom.mkdir(parents=True)
	orchard_py_module.groves_folder(tmp_path / "Orchard").mkdir(parents=True)
	_git("init", "-q", root=heirloom)
	return heirloom


def _as_cloned(root: Path) -> None:
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", "cloned", root=root)
