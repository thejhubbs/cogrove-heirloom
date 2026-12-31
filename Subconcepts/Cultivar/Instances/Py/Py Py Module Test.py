import re
import subprocess
import sys
import venv
from pathlib import Path

import pytest

import dependency_py_module
import py_entry
import py_lib_py_module
import py_py_module
import version_control_py_module
import version_control_repository_py_module


pytestmark = pytest.mark.usefixtures("dependency_sections")


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A print shop runs on Python. The press and the front desk each ask for the
# packages they use, and one environment serves them both.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The press and the desk use some of the same packages, each in its own spelling. pip finds
# one version of each, and the ink that all of them need.
def test_both_files_reach_one_lock(tmp_path: Path, pip: list[list[str]]) -> None:
	_ask(tmp_path, file="Desk", packages={"Pillow": ">=9", "croniter": ""})
	_ask(tmp_path, file="Press", packages={"pillow": "<11", "croniter": ">=6.2.2,<7", "Ruff": ""})
	(tmp_path / "Notes.mdai").write_text("# Notes\n\n---\n\n## Python Packages\n\n### not-a-package\n\n>=1\n")
	assert _chosen(tmp_path) == (
		"# declared: croniter>=6.2.2,<7 pillow>=9,<11 ruff\n"
		"ink==3.1\ncroniter==1.5\npillow==1.5\nruff==1.5\n"
	)
	assert pip == [["install", "--require-virtualenv", "croniter>=6.2.2,<7", "pillow>=9,<11", "ruff"], ["freeze"]]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# The desk copies a name from an invoice, which writes it another way.
@pytest.mark.parametrize(("written", "name"), [("Pillow", "pillow"), ("pil_low", "pil-low"), ("A.B_C", "a-b-c")])
def test_one_package_has_one_name(tmp_path: Path, pip: list[list[str]], written: str, name: str) -> None:
	_ask(tmp_path, file="Desk", packages={written: ""})
	assert _chosen(tmp_path).splitlines()[0] == f"# declared: {name}"


# The press leaves out one release that smudged.
def test_a_compound_range_keeps_its_meaning(tmp_path: Path, pip: list[list[str]]) -> None:
	_ask(tmp_path, file="Press", packages={"paper": ">=1.0rc1, !=1.2.*, <2"})
	assert _chosen(tmp_path).splitlines()[0] == "# declared: paper>=1.0rc1,!=1.2.*,<2"


# But pip cannot use the range, or it holds the one version that belongs in the lock.
@pytest.mark.parametrize(("value", "problem"), [
	(">=bad", "not a pip version range"), ("~=1", "not a pip version range"), (">=1,<", "not a pip version range"),
	("==6.2.2", "belong in requirements.lock"),
])
def test_a_range_the_lock_cannot_answer_names_its_file(tmp_path: Path, value: str, problem: str) -> None:
	_ask(tmp_path, file="Desk", packages={"paper": value})
	with pytest.raises(dependency_py_module.DeclarationError, match=f"Desk.mdai:.: declares paper.*{problem}"):
		py_py_module._declared_packages(tmp_path)


# But no version of a package suits them both, or pip cannot say what it chose.
@pytest.mark.parametrize("refused", ["install", "freeze"])
def test_a_refusal_from_pip_names_both_files(
	tmp_path: Path, pip: list[list[str]], monkeypatch: pytest.MonkeyPatch, refused: str,
) -> None:
	_ask(tmp_path, file="Desk", packages={"Pillow": ">=9"})
	_ask(tmp_path, file="Press", packages={"pillow": "<9"})
	monkeypatch.setattr(
		py_py_module, "_run_pip",
		lambda python, *, root, args: subprocess.CompletedProcess(
			args, int(args[0] == refused), stdout="", stderr="No matching distribution"
		),
	)
	with pytest.raises(dependency_py_module.DependencyError) as raised:
		_chosen(tmp_path)
	said = str(raised.value)
	assert "Pillow>=9 (Desk.mdai)" in said and "pillow<9 (Press.mdai)" in said
	# A report that cuts a long reason keeps its end.
	assert said.endswith("No matching distribution")


# But pip is content with a choice that an install would refuse, so the author never gets to commit it.
def test_a_choice_an_install_would_refuse_is_not_given(
	tmp_path: Path, pip: list[list[str]], monkeypatch: pytest.MonkeyPatch,
) -> None:
	_ask(tmp_path, file="Desk", packages={"Pillow": ">=9"})
	monkeypatch.setattr(py_py_module, "_python_problem", lambda *args, **kwargs: "pip check failed for requirements.lock")
	with pytest.raises(dependency_py_module.DependencyError, match="pip check failed"):
		_chosen(tmp_path)


# The press needs a newer Python, and `pycli` looks for the minimum in a file of its own.
# Another program with a minimum nobody can read is no concern of that file.
def test_the_minimum_reaches_its_version_file(tmp_path: Path) -> None:
	_ask(tmp_path, file="Press", commands={"python": ">=3.14"})
	_ask(tmp_path, file="Desk", commands={"python": "", "caddy": "newest"})
	assert _need(".python-version", root=_committed(tmp_path)).resolve(tmp_path) == {".python-version": "3.14\n"}


# pip and the linter look for it in the project file, where the author has a note beside it and settings of their own.
def test_the_minimum_reaches_the_project_file_and_leaves_the_rest(tmp_path: Path) -> None:
	_ask(tmp_path, file="Press", commands={"python": ">=3.14.2"})
	held = '[project]\n# requires-python = ">=3.9" was too old.\nrequires-python = ">=3.14" # Ask Ada first.\n\n[tool.desk]\nlamp = true\n'
	project = tmp_path / "pyproject.toml"
	project.write_text(held)
	need = _need("pyproject.toml", root=_committed(tmp_path))
	with pytest.raises(dependency_py_module.DependencyError, match="out of step.*--resolve files"):
		need.read()
	project.write_text(held + "chair = true\n")
	written = need.resolve(tmp_path)
	assert written == {"pyproject.toml": held.replace("3.14", "3.14.2") + "chair = true\n"}
	project.write_text(written["pyproject.toml"])
	version_control_py_module.commit_paths([project.name], message="Ask for a newer Python", root=tmp_path)
	need = _need("pyproject.toml", root=tmp_path)
	assert need.check(need.read())[0] == "ok"


# But the author wrote no line, two of them, or one that says more than a minimum. Only the author can settle that.
@pytest.mark.parametrize("line", [
	"", 'requires-python = ">=3.14"\nrequires-python = ">=3.13"', 'requires-python = ">=3.14,<4"',
])
def test_a_project_file_without_one_plain_minimum_is_left_to_its_author(tmp_path: Path, line: str) -> None:
	_ask(tmp_path, file="Press", commands={"python": ">=3.14"})
	(tmp_path / "pyproject.toml").write_text(f"[project]\n{line}\n")
	need = _need("pyproject.toml", root=_committed(tmp_path))
	for act in (need.read, lambda: need.resolve(tmp_path)):
		with pytest.raises(dependency_py_module.DependencyError, match='needs one line that begins with requires-python = ">=3.14"'):
			act()


# The shop has just been cloned and has no environment yet.
def test_a_missing_environment_names_the_committed_version(tmp_path: Path) -> None:
	_ask(tmp_path, file="Desk", packages={"uvicorn": ">=0.54,<1"})
	_keep(tmp_path, lock="# declared: uvicorn>=0.54,<1\nuvicorn==0.58.0\n")
	(tmp_path / "requirements.lock").unlink()
	status, detail = _check("venv", root=tmp_path)
	assert status == "fail"
	assert "install_dependencies_py_script" in detail and "uvicorn==0.58.0 (Desk.mdai)" in detail


# But the package is gone from the environment, or another version sits there.
def test_a_lock_alone_cannot_supply_a_package(tmp_path: Path, installed: dict[str, str]) -> None:
	for file in ("Desk", "Press"):
		_ask(tmp_path, file=file, packages={"croniter": ">=6,<7"})
	_keep(tmp_path, lock="# declared: croniter>=6,<7\ncroniter==6.2.4\n")
	for versions in ({}, {"croniter": "5.0.0"}):
		installed.update(versions)
		status, detail = _check("venv", root=tmp_path)
		assert status == "fail"
		for part in ("croniter", "Desk.mdai", "Press.mdai", "install_dependencies_py_script"):
			assert part in detail
	installed["croniter"] = "6.2.4"
	assert _check("venv", root=tmp_path)[0] == "ok"


# Whoever prints with the packages asks whether they are the ones in the commit.
# What the desk wants of another program is no concern of the press.
def test_a_user_of_the_packages_hears_of_nothing_else(tmp_path: Path, installed: dict[str, str]) -> None:
	_ask(tmp_path, file="Press", packages={"croniter": ">=6,<7"})
	_ask(tmp_path, file="Desk", commands={"caddy": "newest"})
	_keep(tmp_path, lock="# declared: croniter>=6,<7\ncroniter==6.2.4\n")
	(tmp_path / "requirements.lock").write_text("# declared: croniter>=6,<7\ncroniter==6.2.5\n")
	installed["croniter"] = "6.2.5"
	assert "croniter installed at 6.2.5, locked at 6.2.4" in py_py_module.PACKAGES.problem(tmp_path)
	installed["croniter"] = "6.2.4"
	assert py_py_module.PACKAGES.problem(tmp_path) is None


# But a package another one needs has drifted, and a saved correction hides it.
def test_an_indirect_version_must_agree_in_both_places(tmp_path: Path, installed: dict[str, str]) -> None:
	_ask(tmp_path, file="Desk", packages={"uvicorn": ">=0.54,<1"})
	direct = "# declared: uvicorn>=0.54,<1\nuvicorn==0.54.0\n"
	_keep(tmp_path, lock=direct + "Click==8.5.1\n")
	installed.update({"uvicorn": "0.54.0", "click": "8.5.0", "pip": "25.1"})
	(tmp_path / "requirements.lock").write_text(direct + "click==8.5.0\n")
	assert "click installed at 8.5.0, locked at 8.5.1" in _check("venv", root=tmp_path)[1]
	del installed["click"]
	assert "click missing from .venv, locked at 8.5.1" in _check("venv", root=tmp_path)[1]
	installed["click"] = "8.5.1"
	_keep(tmp_path, lock=direct)
	assert "click installed at 8.5.1, missing from requirements.lock" in _check("venv", root=tmp_path)[1]


# But neither the lock nor the environment holds what a package asks for in turn.
def test_pip_finds_a_requirement_missing_from_both(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	# Only distribution metadata is needed. This installation fetches no packages.
	monkeypatch.setenv("PIP_NO_INDEX", "1")
	_ask(tmp_path, file="Desk", packages={"server": ">=1,<2"})
	_keep(tmp_path, lock="# declared: server>=1,<2\nserver==1.5\n")
	venv.EnvBuilder(with_pip=True, symlinks=True).create(tmp_path / ".venv")
	site = next((tmp_path / ".venv/lib").glob("python*/site-packages"))
	metadata = site / "server-1.5.dist-info"
	metadata.mkdir()
	(metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: server\nVersion: 1.5\nRequires-Dist: helper\n")
	status, detail = _check("venv", root=tmp_path)
	assert status == "fail" and "helper" in detail
	(metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: server\nVersion: 1.5\n")
	assert _check("venv", root=tmp_path)[0] == "ok"


# But the shop has moved and taken its environment along. Python starts there, and the tools beside it look for the old address.
def test_an_environment_made_in_another_folder_is_a_problem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(py_py_module, "_pip_problem", lambda root, **kwargs: None)
	(tmp_path / "Old Street").mkdir()
	venv.EnvBuilder(symlinks=True).create(tmp_path / "Old Street/.venv")
	_keep(tmp_path / "Old Street", lock="# declared:\n")
	assert _check("venv", root=tmp_path / "Old Street")[0] == "ok"
	moved = (tmp_path / "Old Street").rename(tmp_path / "New Street")
	status, detail = _check("venv", root=moved)
	assert status == "fail" and "made for another folder" in detail and "install_dependencies_py_script" in detail


# But the shop asks for a newer Python by now than its environment was made with.
def test_an_environment_with_a_python_below_the_minimum_is_a_problem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(py_py_module, "_pip_problem", lambda root, **kwargs: None)
	venv.EnvBuilder(symlinks=True).create(tmp_path / ".venv")
	_keep(tmp_path, lock="# declared:\n")
	assert _check("venv", root=tmp_path)[0] == "ok"
	(tmp_path / ".python-version").write_text("91.1\n")
	monkeypatch.setattr(py_entry, "__file__", str(tmp_path / "py_entry.py"))
	status, detail = _check("venv", root=tmp_path)
	assert status == "fail" and "older than this `@Grove` needs" in detail and "install_dependencies_py_script" in detail


# But the commit holds no lock its author finished, whatever the saved file says.
@pytest.mark.parametrize("lock", [
	None,
	"croniter==1.0\n",
	"# declared: croniter\ncroniter==1.0\n",
	"# declared: croniter>=1,<2\n",
	"# declared: croniter>=1,<2\ncroniter>=1\n",
	"# declared: croniter>=1,<2\n-r other.lock\n",
	"# declared: croniter>=1,<2\ncroniter==1.*\n",
	"# declared: croniter>=1,<2\ncroniter==1.0\nCroniter==1.0\n",
])
def test_a_lock_that_is_not_one_exact_answer_goes_back_to_its_author(
	tmp_path: Path, installed: dict[str, str], lock: str | None,
) -> None:
	_ask(tmp_path, file="Press", packages={"croniter": ">=1,<2"})
	_keep(tmp_path, lock=lock)
	(tmp_path / "requirements.lock").write_text("# declared: croniter>=1,<2\ncroniter==1.0\n")
	installed["croniter"] = "1.0"
	with pytest.raises(dependency_py_module.DependencyError, match=r"requirements.lock.*--resolve python and commit what it writes with the pages that ask for it\.$"):
		_need("venv", root=tmp_path).read()


# But the desk that asked for a second package is gone, and the press asks for a newer range of its own.
def test_a_package_no_page_asks_for_is_named_before_it_is_lost(tmp_path: Path) -> None:
	_ask(tmp_path, file="Press", packages={"Cron_iter": ">=2,<3"})
	_keep(tmp_path, lock="# declared: cron-iter>=1,<2 tabulate>=0.9\ncron-iter==1.0\ntabulate==0.9\n")
	with pytest.raises(dependency_py_module.DependencyError, match="takes out tabulate, so first ask on a page"):
		_need("venv", root=tmp_path).read()


# But the install was started by the very Python it would replace.
def test_the_environment_cannot_be_built_from_inside_itself(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(tmp_path, file="Press", packages={"croniter": ">=1,<2"})
	_keep(tmp_path, lock="# declared: croniter>=1,<2\ncroniter==1.0\n")
	monkeypatch.setattr(py_py_module.sys, "prefix", str(tmp_path / ".venv"))
	need = _need("venv", root=tmp_path)
	assert need.packages is py_py_module.PACKAGES
	build = need.prepare(need.read(), tmp_path)
	with pytest.raises(dependency_py_module.DependencyError, match="from the interpreter inside it"):
		build()


# A timer starts the shop's tools through the launcher kept beside its Python.
def test_a_stale_launcher_in_the_environment_is_a_warning(tmp_path: Path, installed: dict[str, str]) -> None:
	local = _keep(tmp_path, lock="# declared:\n")
	name = local.relative_to(tmp_path).as_posix()
	working = tmp_path / "pycli_launcher.py"
	working.write_text("# draft\n")
	assert _check(name, root=tmp_path)[0] == "ok"
	for change in (lambda: local.write_bytes(working.read_bytes()), local.unlink):
		change()
		status, detail = _check(name, root=tmp_path)
		assert status == "warn" and "install_dependencies_py_script" in detail


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The Python that made the environment is the one to ask, wherever it sits.
def test_the_machine_answers_with_the_python_outside_the_environment(tmp_path: Path) -> None:
	assert py_py_module._machine_python(tmp_path) == Path(sys.executable)
	outside = tmp_path / "base/python3"
	inside = tmp_path / ".venv/bin/python"
	for path in (outside, inside):
		path.parent.mkdir(parents=True)
		path.write_text("")
	settings = tmp_path / ".venv/pyvenv.cfg"
	settings.write_text(f"executable = {outside}\n")
	assert py_py_module._machine_python(tmp_path) == outside
	settings.write_text(f"home = {outside.parent}\nexecutable = {inside}\n")
	assert py_py_module._machine_python(tmp_path) == outside


# Another Python answers for the modules and packages it holds itself.
def test_each_python_answers_for_itself() -> None:
	python = Path(sys.executable)
	assert py_py_module._missing_modules(python, names=("json", "no_such_module_here")) == ["no_such_module_here"]
	assert py_py_module._distribution_versions(python)["pytest"] == pytest.__version__


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# An `@Operating System` can ship Python without the part that makes an environment.
def test_a_python_without_venv_is_a_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_keep(tmp_path, lock=None)
	assert _check("python venv", root=tmp_path)[0] == "ok"
	monkeypatch.setattr(py_py_module, "_missing_modules", lambda python, *, names: ["ensurepip"])
	status, detail = _check("python venv", root=tmp_path)
	assert status == "warn" and "lacks venv;" in detail

	def unanswered(python: Path, *, names: tuple[str, ...]) -> list[str]:
		raise RuntimeError("exited 42")

	monkeypatch.setattr(py_py_module, "_missing_modules", unanswered)
	status, detail = _check("python venv", root=tmp_path)
	assert status == "warn" and "exited 42" in detail


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _ask(root: Path, *, file: str, packages: dict[str, str] | None = None, commands: dict[str, str] | None = None) -> None:
	text = f"# {file}\n"
	for hook, kind, items in (("Py", "Python Packages", packages), ("MachineAI", "Commands", commands)):
		if items:
			text += f"\n---\n\n## Introduces {hook} Dependencies\n\n### {kind}\n"
			text += "".join(f"\n#### {name}\n\n{value}\n" for name, value in items.items())
	(root / f"{file}.mdai").write_text(text)


def _keep(root: Path, *, lock: str | None) -> Path:
	# The shop's history, and the launcher its environment holds.
	if not (root / ".git").exists():
		version_control_repository_py_module.start_repository("dev", root=root)
	launcher = root / "pycli_launcher.py"
	launcher.write_text("# Grove Python launcher 1\n")
	names = [launcher.name]
	if lock is not None:
		(root / "requirements.lock").write_text(lock)
		names.append("requirements.lock")
	version_control_py_module.commit_paths(names, message="Keep the choices", root=root)
	local = root / ".venv/bin/pycli_launcher.py"
	local.parent.mkdir(parents=True, exist_ok=True)
	local.write_bytes(launcher.read_bytes())
	return local


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
	# What the shop's environment holds, without a Python to start.
	held: dict[str, str] = {}
	monkeypatch.setattr(py_entry, "venv_python", lambda root: root)
	monkeypatch.setattr(py_py_module, "_venv_problem", lambda root: None)
	monkeypatch.setattr(py_py_module, "_pip_problem", lambda root, **kwargs: None)
	monkeypatch.setattr(py_py_module, "_distribution_versions", lambda python: held)
	return held


@pytest.fixture
def pip(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
	# A pip of the shop's own, with one version of everything. It keeps each question.
	asked: list[list[str]] = []

	def answer(python: Path, *, root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
		asked.append(args)
		names = [re.split("[<>=!~]", item)[0] for item in asked[0][2:]]
		found = "ink==3.1\n" + "".join(f"{name}==1.5\n" for name in names)
		return subprocess.CompletedProcess(args, 0, stdout=found if args == ["freeze"] else "", stderr="")

	monkeypatch.setattr(py_py_module, "_create_venv", lambda root: root / ".venv/bin/python")
	monkeypatch.setattr(py_py_module, "_run_pip", answer)
	monkeypatch.setattr(py_py_module, "_python_problem", lambda *args, **kwargs: None)
	return asked


def _committed(root: Path) -> Path:
	version_control_repository_py_module.start_repository("dev", root=root)
	version_control_py_module.commit_paths(["."], message="Ask for what we use", root=root)
	return root


def _chosen(root: Path) -> str:
	need = _need("venv", root=_committed(root))
	folder = root / "ready"
	folder.mkdir()
	return need.resolve(folder)["requirements.lock"]


def _need(name: str, *, root: Path) -> dependency_py_module.Need:
	need, = (need for need in py_py_module.needs(py_lib_py_module.CommittedFiles(root=root)) if need.name == name)
	return need


def _check(name: str, *, root: Path) -> tuple[str, str]:
	need = _need(name, root=root)
	return need.check(need.read())
