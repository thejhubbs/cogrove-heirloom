import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap

import concept_py_module
import dependency_py_module
import heading_hook_py_module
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

_PROVIDERS = {"MachineAI": machineai_py_module, "Py": python, "Ts": ts}


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The library installs, and later repairs the one thing that has gone stale.
# An author's drafts of the chosen versions have no say.
def test_an_install_follows_the_commit_and_repairs_only_what_differs(library: Path, python_in_step) -> None:
	_ask(library, file="Press", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	drafts = [library / name for name in (
		"requirements.lock", "package.json", "package-lock.json", ".gitignore", ".ignore", ".python-version", "pyproject.toml", ".nvmrc",
	)]
	for draft in drafts:
		draft.write_text("draft\n")

	assert "node_modules" in installer.install(library)["changed"]
	assert (library / "node_modules/installed").read_text() == ts._package_json(library)
	launcher = library / ".venv/bin/pycli_launcher.py"
	assert launcher.read_text() == "# Grove Python launcher 1\n"

	launcher.write_text("# stale\n")
	assert installer.install(library)["changed"] == [".venv/bin/pycli_launcher.py"]
	assert launcher.read_text() == "# Grove Python launcher 1\n"
	assert sum(line.startswith("ci --include") for line in _asked()) == 1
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
	_ask_for_languages(tmp_path)
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	version_control_py_module.commit_paths(["."], message="Ask for what we use", root=tmp_path)
	with pytest.raises(DependencyError) as raised:
		installer.install(tmp_path)
	message = str(raised.value)
	for said in (
		"declares paper", "declares press", "needs a closed fence",
		"ink is given ^1.0 by Desk.mdai and ^2.0 by Press.mdai",
	):
		assert said in message
	assert "Shelf.mdai" not in message
	assert not version_control_py_module.uncommitted_paths(root=tmp_path)


# The desk is still writing down that it needs a newer calendar. Until that is committed, the install goes by the commit.
def test_an_install_does_not_wait_for_a_request_nobody_committed(test_grove: Path, monkeypatch, python_in_step) -> None:
	tick = next(test_grove.rglob("GroveCron Tick.mdai"))
	tick.write_text(tick.read_text().split("#### croniter\n")[0] + "#### croniter\n\n>=2,<3\n")
	monkeypatch.setattr(ts, "_environment", lambda root, **kwargs: None)
	assert ".venv/bin/pycli_launcher.py" in installer.install(test_grove)["changed"]


# The press itself is missing from the machine. Buying one is up to the library, and the install does everything else.
def test_a_missing_program_does_not_stop_an_install(library: Path, python_in_step) -> None:
	_ask(library, file="Press", commands={"no-such-press": ""}, ignore=[".env"])
	_keep(library)
	assert ".venv/bin/pycli_launcher.py" in installer.install(library)["changed"]


# But an author committed new requests without the files that follow from them. Each is named with the command that writes it,
# even where this copy has the right file saved.
def test_a_commit_behind_its_requests_stops_the_install(library: Path) -> None:
	_ask(
		library, file="Desk", packages={"croniter": ">=1,<2"}, npm_packages={"vitest": "^5.0.3"},
		commands={"python": ">=3.14.2"}, ignore=[".env"],
	)
	_write(library, files={".gitignore": "undeclared/\n", "package.json": "{}\n"})
	version_control_repository_py_module.start_repository("dev", root=library)
	_as_cloned(library)
	_write(library, files=_ignore_files(library))
	with pytest.raises(DependencyError) as raised:
		installer.install(library)
	message = str(raised.value)
	for said in (
		".gitignore is out of step", ".ignore is out of step", ".python-version is out of step", "pyproject.toml is out of step",
		".nvmrc is out of step", "--resolve files and commit", "requirements.lock is missing", "--resolve python and commit",
		"package.json is out of step", "package-lock.json is missing", "--resolve npm and commit",
	):
		assert said in message
	assert _asked() == [] and version_control_py_module.uncommitted_paths(root=library) == [".gitignore", ".ignore"]


# But nobody says which Node the library needs, so its packages cannot be installed. Leaving them out would look like success.
def test_an_install_is_refused_while_nobody_gives_a_minimum(library: Path, python_in_step) -> None:
	_ask(library, file="Press", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	_ask(library, file="Languages", commands={"python": ">=3.14", "npm": ">=10"})
	with pytest.raises(DependencyError, match="package.json needs a minimum for node, and no shared file gives one"):
		installer.install(library)


# But the author commits the next version while the install waits for its turn.
def test_an_install_never_puts_an_earlier_version_over_a_new_commit(
	library: Path, monkeypatch: pytest.MonkeyPatch, python_in_step,
) -> None:
	_ask(library, file="Reader", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	changing_packages = dependency_py_module.changing_packages

	def wait(root: Path):
		_ask(library, file="Reader", npm_packages={"vitest": "^5.1.0"})
		version_control_py_module.commit_paths(_choices(library), message="Choose the next version", root=library)
		return changing_packages(root)

	with monkeypatch.context() as patch, pytest.raises(DependencyError, match=r"changed package-lock\.json meanwhile"):
		patch.setattr(dependency_py_module, "changing_packages", wait)
		installer.install(library)
	assert not (library / "node_modules").exists()
	assert "node_modules" in installer.install(library)["changed"]
	assert (library / "node_modules/installed").read_text() == ts._package_json(library)


# And somebody else commits a note meanwhile, which has nothing to do with the versions.
def test_a_commit_that_leaves_the_versions_alone_does_not_stop_an_install(
	library: Path, monkeypatch: pytest.MonkeyPatch, python_in_step,
) -> None:
	_ask(library, file="Reader", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	changing_packages = dependency_py_module.changing_packages

	def wait(root: Path):
		_ask(library, file="Note")
		version_control_py_module.commit_paths(["Note.mdai"], message="Leave a note", root=library)
		return changing_packages(root)

	monkeypatch.setattr(dependency_py_module, "changing_packages", wait)
	assert "node_modules" in installer.install(library)["changed"]


# The library's timers start from a copy of the launcher inside the environment, and a new environment comes without one.
def test_a_new_environment_gets_its_launcher(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_keep(library)
	launcher = library / ".venv/bin/pycli_launcher.py"
	launcher.write_text("# Grove Python launcher 1\n")

	def build(root: Path, **_: object) -> None:
		with pytest.raises(DependencyError, match="changing"), ts.PACKAGES.using(root):
			pytest.fail("A program started during the change")
		(root / ".venv/bin").mkdir(parents=True)

	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: "stale")
	monkeypatch.setattr(python, "_install_python", build)
	assert {".venv", ".venv/bin/pycli_launcher.py"} <= set(installer.install(library)["changed"])
	assert launcher.read_text() == "# Grove Python launcher 1\n"


# But the author commits the next version while pip fetches the one before it.
def test_a_commit_during_the_fetch_leaves_the_previous_environment(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(library, file="Desk", packages={"croniter": ">=1,<2"})
	_keep(library)
	held = library / ".venv/bin/previous"
	held.write_text("still here\n")

	def fetch(root: Path, **_: object) -> None:
		(root / ".venv/bin").mkdir(parents=True)
		lock = root / "requirements.lock"
		lock.write_text(lock.read_text().replace("croniter==1.0", "croniter==1.1"))
		version_control_py_module.commit_paths([lock.name], message="Choose the next version", root=root)

	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: "stale")
	monkeypatch.setattr(python, "_install_python", fetch)
	with pytest.raises(DependencyError, match=r"changed requirements\.lock meanwhile"):
		installer.install(library)
	assert held.read_text() == "still here\n"


# But the chosen version has been withdrawn, or pip is content with an environment that does not work. The library keeps the one it had.
@pytest.mark.parametrize(("returncode", "said"), [(1, "No matching distribution found for croniter==1.0"), (0, "no .venv")])
def test_a_failed_install_restores_the_previous_environment(
	library: Path, monkeypatch: pytest.MonkeyPatch, returncode: int, said: str,
) -> None:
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
			args, returncode, stdout="reported other packages\n" * 500, stderr="ERROR: No matching distribution found for croniter==1.0\n",
		)

	monkeypatch.setattr(python, "_create_venv", create)
	monkeypatch.setattr(python, "_run_pip", refuse)
	with pytest.raises(DependencyError) as raised:
		installer.install(library)
	assert said in str(raised.value) and "Desk.mdai" in str(raised.value)
	assert calls == [["install", "--require-virtualenv", "--no-deps", "croniter==1.0"]]
	assert lock.read_bytes() == chosen and held.read_text() == "still here\n"


# But the install is stopped once the new environment is ready.
def test_a_stopped_install_also_restores_the_previous_environment(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(library, file="Press", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	held = library / ".venv/bin/previous"
	held.write_text("still here\n")

	def stop() -> list[str]:
		raise KeyboardInterrupt

	monkeypatch.setattr(python, "_python_problem", lambda *args, **kwargs: "stale")
	monkeypatch.setattr(python, "_install_python", lambda root, **kwargs: (root / ".venv/bin").mkdir(parents=True))
	monkeypatch.setattr(ts, "_environment", lambda root, **kwargs: stop)
	with pytest.raises(KeyboardInterrupt):
		installer.install(library)
	assert held.read_text() == "still here\n"


# The packages are a link to a folder that is gone by now.
def test_a_link_that_leads_nowhere_gives_way_to_the_packages(library: Path, python_in_step) -> None:
	_ask(library, file="Press", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	(library / "node_modules").symlink_to(library / "gone")
	assert "node_modules" in installer.install(library)["changed"]
	assert (library / "node_modules/installed").is_file()


# But a program of an earlier commit still has the packages open, under one of these names.
# The new packages can be fetched meanwhile, and only their turn has to wait.
@pytest.mark.parametrize("name", ["packages-changing", "packages-in-use"])
def test_an_install_leaves_packages_in_use_where_they_are(
	library: Path, monkeypatch: pytest.MonkeyPatch, python_in_step, name: str,
) -> None:
	_ask(library, file="Press", npm_packages={"vitest": "^5.0.3"})
	_keep(library)
	monkeypatch.setattr(dependency_py_module, "_CHANGE_SECONDS", 0)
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
	monkeypatch.setattr(dependency_py_module, "_CHANGE_SECONDS", 0)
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
	assert not (library / ".venv/bin/pycli_launcher.py").exists()


# The install gets its files ready first and moves them into place in one step. That works only within the library's own disk.
def test_an_install_gets_its_files_ready_inside_the_folder(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_keep(library)
	places = []
	bread = dependency_py_module.Need(name="bread", prepare=lambda declared, folder: places.append(folder.parent))
	monkeypatch.setattr(dependency_py_module, "read_commit", lambda source: [(bread, None)])
	installer.install(library)
	(library / ".cache").mkdir()
	installer.install(library)
	assert places == [library, library / ".cache"]


# The desk needs a newer calendar and asks for new Python versions alone.
def test_only_the_requested_files_are_chosen(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	tick = next(test_grove.rglob("GroveCron Tick.mdai"))
	tick.write_text(tick.read_text().split("#### croniter\n")[0] + "#### croniter\n\n>=2,<3\n")
	(test_grove / "package-lock.json").write_text("draft\n")
	held = test_grove / ".venv/bin/previous"
	held.parent.mkdir(parents=True)
	held.write_text("still here\n")

	def choose(folder: Path, *, declarations) -> dict[str, str]:
		assert folder != test_grove
		return {"requirements.lock": python._lock_text(python._requirement_tokens(declarations), freeze="croniter==2.1\n")}

	_pip_chooses(monkeypatch, choose=choose)
	assert installer.resolve(test_grove, choice="python") == {"changed": ["requirements.lock"]}
	lock = (test_grove / "requirements.lock").read_text()
	assert "croniter>=2,<3" in lock.splitlines()[0].split() and lock.endswith("\ncroniter==2.1\n")
	for choice, name in (("npm", "package-lock.json"), ("python", "requirements.lock")):
		with pytest.raises(DependencyError, match=f"Writing {name} would replace"):
			installer.resolve(test_grove, choice=choice)
	assert (test_grove / "package-lock.json").read_text() == "draft\n" and held.read_text() == "still here\n"


# The author asks for the very Python in use and for another Node, and keeps one more file private. An earlier edit is still in one of
# the files that follow, and another holds a setting for the desk and the line endings of an old editor. Each file is written from the
# saved requests as a commit will hold it, and named until it is committed.
def test_the_files_that_follow_are_written_for_one_commit(test_grove: Path) -> None:
	running = ".".join(map(str, sys.version_info[:3]))
	saved = {
		"Py Language.mdai": (r"(#### python\n\n).*", rf"\g<1>>={running}"), "Ts Language.mdai": (r"(#### node\n\n).*", r"\1>=99.2"),
		"Env File.mdai": (r"\n\.env\n", "\n.env\n.env.old\n"),
	}
	changed = []
	for name, (old, new) in saved.items():
		page = next(test_grove.rglob(name))
		text, found = re.subn(old, new, page.read_text())
		assert found == 1
		page.write_text(text)
		changed.append(page.relative_to(test_grove).as_posix())
	(test_grove / ".nvmrc").write_text("22.24.4\n")
	project = test_grove / "pyproject.toml"
	held = project.read_text()
	project.write_text(held + "\n[tool.desk]\nlamp = true\n", newline="\r\n")
	written = installer.resolve(test_grove, choice="files")["changed"]
	assert sorted(written) == [".gitignore", ".nvmrc", ".python-version", "pyproject.toml"]
	assert (test_grove / ".python-version").read_text() == f"{running}\n" and (test_grove / ".nvmrc").read_text() == "99.2\n"
	settled = re.sub("(requires-python = ).*", rf'\g<1>">={running}"', held) + "\n[tool.desk]\nlamp = true\n"
	assert project.read_bytes() == settled.encode()
	assert ".env.old" in (test_grove / ".gitignore").read_text().splitlines()
	assert installer.resolve(test_grove, choice="files")["changed"] == written

	version_control_py_module.commit_paths([*changed, *written], message="Ask for other versions")
	assert installer.resolve(test_grove, choice="files") == {"changed": []}
	statuses = {item["name"]: item["status"] for item in dependency_py_module.inspect()["checks"]}
	assert {statuses[name] for name in written} == {"ok"}


# The author throws a page away, and what it asked for goes with it.
def test_a_page_the_author_threw_away_asks_for_nothing(test_grove: Path) -> None:
	next(test_grove.rglob("Env File.mdai")).unlink()
	assert installer.resolve(test_grove, choice="files") == {"changed": [".gitignore"]}
	assert ".env" not in (test_grove / ".gitignore").read_text().splitlines()


# But two branches each keep another file private, and their merge stops at the page and at the ignore file.
# The author settles the page, and the ignore file follows.
def test_a_merge_that_stops_at_a_file_that_follows_is_settled_by_writing_it(test_grove: Path) -> None:
	page = next(test_grove.rglob("Env File.mdai"))
	original = page.read_text()

	def ask(*lines: str) -> dict:
		page.write_text(original.replace("\n.env\n", "\n" + "\n".join((".env", *lines)) + "\n"))
		return installer.resolve(test_grove, choice="files")

	for branch, line in (("desk", ".env.desk"), ("press", ".env.press")):
		_git("checkout", "-q", "-b", branch, "dev", root=test_grove)
		assert ask(line) == {"changed": [".gitignore"]}
		_git("commit", "-qam", f"Keep {line} private", root=test_grove)
	with pytest.raises(subprocess.CalledProcessError):
		_git("merge", "desk", root=test_grove)
	assert "<<<<<<<" in (test_grove / ".gitignore").read_text()
	assert ask(".env.desk", ".env.press") == {"changed": [".gitignore"]}
	lines = (test_grove / ".gitignore").read_text().splitlines()
	assert {".env.desk", ".env.press"} < set(lines) and not any(line.startswith("<<<<<<<") for line in lines)


# But somebody wrote a line into one of the two ignore files by hand, the other is a link to something private,
# and an editor saved a third file in another encoding. All three give way and are named, and the target of the link stays.
def test_what_stands_in_place_of_a_file_that_follows_gives_way(test_grove: Path, tmp_path: Path) -> None:
	private = tmp_path / "private"
	private.write_text("private\n")
	with (test_grove / ".gitignore").open("a") as ignored:
		ignored.write("by hand\n")
	(test_grove / ".ignore").unlink()
	(test_grove / ".ignore").symlink_to(private)
	(test_grove / ".nvmrc").write_text("22\n", encoding="utf-16")
	assert installer.resolve(test_grove, choice="files") == {"changed": [".gitignore", ".ignore", ".nvmrc"]}
	assert private.read_text() == "private\n" and not (test_grove / ".ignore").is_symlink()
	assert not version_control_py_module.uncommitted_paths()


# But the ignore file is gone, and with it the lines that keep a copy of the code and the draft of a private page out of sight.
def test_a_lost_ignore_file_is_written_back(test_grove: Path) -> None:
	ignored = test_grove / ".gitignore"
	held = ignored.read_text()
	page = next(test_grove.rglob("GroveCron Tick.mdai"))
	for folder in (".cache/pycli/first", "Artifacts/Diary"):
		(test_grove / folder).mkdir(parents=True)
		(test_grove / folder / page.name).write_text(page.read_text())
	ignored.unlink()
	version_control_py_module.commit_paths([".gitignore"], message="Lose the ignore file")
	assert installer.resolve(test_grove, choice="files") == {"changed": [".gitignore"]}
	assert ignored.read_text() == held


# But the author asks for a Python that nobody here has. A commit that holds the number would stop every command in this folder.
def test_a_python_beyond_this_one_is_refused_before_a_file_holds_it(test_grove: Path) -> None:
	page = next(test_grove.rglob("Py Language.mdai"))
	page.write_text(re.sub(r"(#### python\n\n).*", r"\1>=91.1", page.read_text()))
	with pytest.raises(DependencyError, match=r"this is Python .* needs Python 91\.1 or newer"):
		installer.resolve(test_grove, choice="files")
	assert version_control_py_module.uncommitted_paths() == [page.relative_to(test_grove).as_posix()]


# But a page is a link to one elsewhere, and a commit would hold the link in place of its requests.
def test_nothing_is_written_from_a_page_that_is_a_link(test_grove: Path, tmp_path: Path) -> None:
	page = next(test_grove.rglob("Env File.mdai"))
	page.rename(tmp_path / page.name)
	page.symlink_to(tmp_path / page.name)
	with pytest.raises(DependencyError, match="Cannot resolve from a symbolic link: .*Env File.mdai"):
		installer.resolve(test_grove, choice="files")


# But no provider offers what the author asks for.
def test_an_unknown_choice_names_the_ones_there_are(test_grove: Path) -> None:
	with pytest.raises(DependencyError, match="^Choose --resolve .*files.*python.*npm"):
		installer.resolve(test_grove, choice="pip")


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
		return {item.name: item.value for item in (*python._declared_packages(test_grove), *ts._declared_packages(test_grove))}

	def choose(folder: Path, *, declarations) -> dict[str, str]:
		seen.append(read())
		raise DependencyError("stop before pip")

	_pip_chooses(monkeypatch, choose=choose)
	with pytest.raises(DependencyError, match="stop before pip"):
		installer.resolve(test_grove, choice="python")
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
		installer.resolve(test_grove, choice="python")
	assert lock.read_bytes() == original


# But the author staged another choice, although the saved file matches the commit.
def test_a_staged_choice_is_a_draft(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	lock = test_grove / "requirements.lock"
	original = lock.read_bytes()
	lock.write_text("a different choice\n")
	_git("add", "--", lock.name, root=test_grove)
	lock.write_bytes(original)
	_pip_chooses(monkeypatch, choose=lambda *args, **kw: pytest.fail("asked pip for a choice nobody may write"))
	with pytest.raises(DependencyError, match="Writing requirements.lock would replace"):
		installer.resolve(test_grove, choice="python")
	assert lock.read_bytes() == original
	assert _git("show", ":requirements.lock", root=test_grove) == "a different choice\n"


# But the author edits the lock while pip is choosing.
def test_an_edit_during_a_resolution_is_kept(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	lock = test_grove / "requirements.lock"

	def choose(folder: Path, *, declarations) -> dict[str, str]:
		lock.write_text("an edit\n")
		return {lock.name: "replacement"}

	_pip_chooses(monkeypatch, choose=choose)
	with pytest.raises(DependencyError, match="Writing requirements.lock would replace"):
		installer.resolve(test_grove, choice="python")
	assert lock.read_text() == "an edit\n"


# But somebody else commits a choice of their own meanwhile.
def test_a_lock_committed_during_a_resolution_is_kept(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	lock = test_grove / "requirements.lock"

	def choose(folder: Path, *, declarations) -> dict[str, str]:
		lock.write_text("their choice\n")
		version_control_py_module.commit_paths([lock.name], message="Choose first")
		return {lock.name: "replacement"}

	_pip_chooses(monkeypatch, choose=choose)
	with pytest.raises(DependencyError, match="A commit changed requirements.lock meanwhile"):
		installer.resolve(test_grove, choice="python")
	assert lock.read_text() == "their choice\n"


# And a lock saved in another encoding can still be chosen again.
def test_a_lock_nobody_can_read_can_be_replaced(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	lock = test_grove / "requirements.lock"
	lock.write_bytes(lock.read_text().encode("utf-16"))
	version_control_py_module.commit_paths([lock.name], message="Save the lock in another encoding")
	_pip_chooses(monkeypatch, choose=lambda folder, **kw: {lock.name: "replacement"})
	assert installer.resolve(test_grove, choice="python") == {"changed": [lock.name]}
	assert lock.read_text() == "replacement"


# But npm refuses.
def test_a_failed_resolution_changes_nothing(test_grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	page = next(test_grove.rglob("Ts Language.mdai"))
	page.write_text(page.read_text().replace("#### typescript\n", "#### library-datepicker\n\n^2.0.0\n\n#### typescript\n"))
	original = {path: path.read_bytes() for path in test_grove.iterdir() if path.is_file()}

	def refuse(folder: Path, *, args: list[str]) -> None:
		assert "--package-lock-only" in args
		raise DependencyError("npm refused")

	monkeypatch.setattr(ts, "_run_npm", refuse)
	with pytest.raises(DependencyError, match="npm refused"):
		installer.resolve(test_grove, choice="npm")
	assert {path: path.read_bytes() for path in test_grove.iterdir() if path.is_file()} == original


# The author asks for new versions, and the library's installation stays in use.
def test_resolve_does_not_run_the_install(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	monkeypatch.setattr(installer, "resolve", lambda *, choice: {"choice": choice})
	monkeypatch.setattr(installer, "install", lambda: pytest.fail("installed during a resolution"))
	assert install_dependencies_py_script.main(["--resolve", "npm"]) == 0
	assert json.loads(capsys.readouterr().out) == {"choice": "npm"}


# The desk asks what is wrong and wants nothing changed yet.
def test_inspection_reports_a_failed_check_without_running_a_repair(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	report = {"ok": False, "root": "/library", "checks": [{"name": "lamp", "status": "fail", "detail": "cold"}]}
	monkeypatch.setattr(dependency_py_module, "inspect", lambda: report)
	monkeypatch.setattr(installer, "install", lambda: pytest.fail("installed during inspection"))
	monkeypatch.setattr(installer, "resolve", lambda **kw: pytest.fail("resolved during inspection"))
	assert install_dependencies_py_script.main(["--check"]) == 0
	assert json.loads(capsys.readouterr().out) == report
	assert install_dependencies_py_script.main(["--check", "--resolve", "files"]) == 1
	assert "Choose" in json.loads(capsys.readouterr().out)["error"]

	def broken() -> dict:
		raise RuntimeError("cannot build a report")

	monkeypatch.setattr(dependency_py_module, "inspect", broken)
	assert install_dependencies_py_script.main(["--check"]) == 1
	assert "cannot build a report" in json.loads(capsys.readouterr().out)["error"]


# The one command installs and says what it changed.
def test_the_one_install_gives_what_the_install_returns(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	monkeypatch.setattr(installer, "install", lambda root=None: {"changed": [".venv"]})
	monkeypatch.setattr(dependency_py_module, "inspect", lambda: pytest.fail("inspected after the install"))
	assert install_dependencies_py_script.main([]) == 0
	assert json.loads(capsys.readouterr().out) == {"changed": [".venv"]}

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
		installer.resolve(_heirloom(tmp_path), choice="files")


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# The other providers look after things the library does not have. A copy of the `@Grove` has them all.
@pytest.fixture(autouse=True)
def _the_library_asks_its_own_providers(monkeypatch: pytest.MonkeyPatch) -> None:
	ask, grove = heading_hook_py_module.ask, py_bootstrap.GROVE_FOLDER_ROOT

	def asked(hook: str, **kwargs) -> list[heading_hook_py_module.Response]:
		answers = ask(hook, **kwargs)
		if py_bootstrap.GROVE_FOLDER_ROOT != grove:
			return answers
		return [answer for answer in answers if answer.section is None or answer.section["concept"] in _PROVIDERS]

	monkeypatch.setattr(heading_hook_py_module, "ask", asked)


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
	_ask_for_languages(root)
	return root


def _ask_for_languages(root: Path) -> None:
	_ask(root, file="Languages", commands={"python": ">=3.14", "node": ">=22.24", "npm": ">=10"})
	_write(root, files={"pyproject.toml": '[project]\nrequires-python = ">=3.14"\n'})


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
	# The library's history, with every file that follows from the requests and an environment that lacks its launcher.
	version_control_repository_py_module.start_repository("dev", root=root)
	(root / ".venv/bin").mkdir(parents=True)
	version_control_py_module.commit_paths(_in_step(root), message="Keep the choices", root=root)
	(root / "pycli_launcher.py").write_text("# draft\n")


def _choices(root: Path) -> list[str]:
	declarations = python._declared_packages(root)
	lock = python._lock_text(python._requirement_tokens(declarations), freeze="croniter==1.0\n" if declarations else "")
	text = ts._package_json(root)
	pins = {f"node_modules/{name}": {"version": "5.1.1"} for name in json.loads(text)["devDependencies"]}
	return _write(root, files={
		"pycli_launcher.py": "# Grove Python launcher 1\n", "requirements.lock": lock,
		"package.json": text, "package-lock.json": json.dumps({"packages": {"": json.loads(text), **pins}}),
	})


def _in_step(root: Path) -> list[str]:
	# Each file that follows from the requests, as `--resolve files` writes it.
	source = SimpleNamespace(root=root, paths=())
	needs = [need for provider in _PROVIDERS.values() for need in provider.needs(source) if need.choice == "files"]
	return [*_choices(root), *(name for need in needs for name in _write(root, files=need.resolve(root)))]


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
	monkeypatch.setattr(python, "_resolve_packages", choose)


def _git(*args: str, root: Path) -> str:
	return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout


def _heirloom(tmp_path: Path) -> Path:
	heirloom = orchard_py_module.heirloom_folder(tmp_path / "Orchard")
	heirloom.mkdir(parents=True)
	orchard_py_module.groves_folder(tmp_path / "Orchard").mkdir(parents=True)
	_git("init", "-q", root=heirloom)
	_ask_for_languages(heirloom)
	return heirloom


def _as_cloned(root: Path) -> None:
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", "cloned", root=root)
