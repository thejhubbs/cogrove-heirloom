import subprocess
import sys
import venv
from contextlib import ExitStack
from pathlib import Path

import pytest

import dependency_py_module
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

# The press and the desk use some of the same packages, each in its own spelling.
def test_two_files_share_one_set_of_requirements(tmp_path: Path) -> None:
	_ask(tmp_path, file="Desk", packages={"Pillow": ">=9", "croniter": ""})
	_ask(tmp_path, file="Press", packages={"pillow": "<11", "croniter": ">=6.2.2,<7", "Ruff": ""})
	(tmp_path / "Notes.mdai").write_text("# Notes\n\n---\n\n## Python Packages\n\n### not-a-package\n\n>=1\n")
	declarations = py_py_module.declared_packages(tmp_path)
	assert py_py_module.requirement_tokens(declarations) == ["croniter>=6.2.2,<7", "pillow>=9,<11", "ruff"]
	described = py_py_module.describe_declarations(declarations)
	for said in ("Pillow>=9 (Desk.mdai)", "pillow<11 (Press.mdai)", "Ruff (Press.mdai)"):
		assert said in described


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# The desk copies a name from an invoice, which writes it another way.
@pytest.mark.parametrize(("written", "name"), [("Pillow", "pillow"), ("pil_low", "pil-low"), ("A.B_C", "a-b-c")])
def test_one_package_has_one_name(written: str, name: str) -> None:
	assert py_py_module.normalize_pip_name(written) == name


# The press leaves out one release that smudged.
def test_a_compound_range_keeps_its_meaning(tmp_path: Path) -> None:
	_ask(tmp_path, file="Press", packages={"paper": ">=1.0rc1, !=1.2.*, <2"})
	declarations = py_py_module.declared_packages(tmp_path)
	assert py_py_module.requirement_tokens(declarations) == ["paper>=1.0rc1,!=1.2.*,<2"]


# But pip cannot use the range, or it holds the one version that belongs in the lock.
@pytest.mark.parametrize(("value", "problem"), [
	(">=bad", "not a pip version range"), ("~=1", "not a pip version range"), (">=1,<", "not a pip version range"),
	("==6.2.2", "belong in requirements.lock"),
])
def test_a_range_the_lock_cannot_answer_names_its_file(tmp_path: Path, value: str, problem: str) -> None:
	_ask(tmp_path, file="Desk", packages={"paper": value})
	with pytest.raises(ValueError, match=f"Desk.mdai declares paper.*{problem}"):
		py_py_module.declared_packages(tmp_path)


# The lock opens with the requirements it answers.
@pytest.mark.parametrize(("text", "tokens"), [
	("# declared: croniter>=6.2.2,<7 pytest\ncroniter==6.2.2\n", ["croniter>=6.2.2,<7", "pytest"]),
	("# declared:\n", []), ("croniter==6.2.2\n", None),
])
def test_a_lock_says_what_it_was_resolved_from(text: str, tokens: list[str] | None) -> None:
	assert py_py_module.declared_tokens(text) == tokens


# The author asks pip for new versions and gets each package it chose.
def test_pip_chooses_from_the_declared_ranges(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(tmp_path, file="Desk", packages={"paper": ">=1,<2"})
	_keep(tmp_path, lock="# declared: paper>=1,<2\npaper==1.0\n")
	asked = []

	def pip(python: Path, *, root: Path, args: list[str], **kwargs) -> subprocess.CompletedProcess[str]:
		asked.append(args)
		return subprocess.CompletedProcess(args, 0, stdout="ink==3.1\npaper==1.5\n", stderr="")

	monkeypatch.setattr(py_py_module, "_create_venv", lambda root: root / ".venv/bin/python")
	monkeypatch.setattr(py_py_module, "_run_pip", pip)
	monkeypatch.setattr(py_py_module, "_python_problem", lambda *args, **kwargs: None)
	folder = tmp_path / "ready"
	folder.mkdir()
	py_py_module.PACKAGES.choose(folder, source=py_lib_py_module.CommittedFiles(root=tmp_path))
	assert asked == [["install", "--require-virtualenv", "paper>=1,<2"], ["freeze"]]
	assert (folder / "requirements.lock").read_text() == "# declared: paper>=1,<2\nink==3.1\npaper==1.5\n"


# The press needs a newer Python, and two tools each read the minimum from a file of their own.
# Another program with a minimum nobody can read is no concern of theirs.
def test_the_minimum_reaches_both_version_files(tmp_path: Path) -> None:
	_ask(tmp_path, file="Press", commands={"python": ">=3.14"})
	_ask(tmp_path, file="Desk", commands={"python": "", "caddy": "newest"})
	project = '[project]\nname = "shop"\nrequires-python = ">=3.9"\n\n[tool.ruff]\nsrc = []\n'
	assert _version_files(tmp_path, project=project) == {
		".python-version": "3.14\n", "pyproject.toml": project.replace("3.9", "3.14"),
	}


# The author keeps a note beside the number and quotes the line elsewhere.
def test_only_the_number_in_the_project_table_changes(tmp_path: Path) -> None:
	_ask(tmp_path, file="Press", commands={"python": ">=3.14"})
	quoted = (
		'[tool.example]\r\nrequires-python = ">=3.11"\r\n'
		'[project]\r\ndescription = """Example:\r\nrequires-python = ">=3.11"\r\n"""\r\n'
	)
	line = "\trequires-python  =  '>= {}'  # Keep the café open."
	files = _version_files(tmp_path, project=quoted + line.format("3.11"))
	assert files["pyproject.toml"] == quoted + line.format("3.14")


# And once the commit holds the minimum, a draft beside it is the author's alone.
def test_a_project_file_that_agrees_is_left_to_its_author(tmp_path: Path) -> None:
	_ask(tmp_path, file="Press", commands={"python": ">=3.14"})
	project = '[project]\nrequires-python = ">=3.14"  # Keep this note.\n'
	assert _version_files(tmp_path, project=project) == {".python-version": "3.14\n"}


# But the line is missing, or says something only its author can weigh.
@pytest.mark.parametrize("project", [
	'[project]\nname = "shop"\n',
	'[tool.example]\nrequires-python = ">=3.11"\n',
	'[project]\nrequires-python = ">=3.11,<4" # An upper bound\n',
	'[project]\nrequires-python = ">=3.11"\nrequires-python = ">=3.12"\n',
	b'[project]\nrequires-python = ">=3.11" # \xff\n',
])
def test_a_minimum_that_takes_judgment_is_refused(tmp_path: Path, project: str | bytes) -> None:
	_ask(tmp_path, file="Press", commands={"python": ">=3.14"})
	with pytest.raises(dependency_py_module.DependencyError, match="pyproject.toml"):
		_version_files(tmp_path, project=project)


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


# But the commit holds no lock its author finished, whatever the saved file says.
@pytest.mark.parametrize("lock", [
	None,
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
	need = _need("venv", root=tmp_path)
	with pytest.raises(dependency_py_module.DependencyError, match="requirements.lock.*--resolve python"):
		need.prepare(need.read(), tmp_path)
	status, detail = need.check(need.read())
	assert status == "fail" and "--resolve python" in detail


# But the install was started by the very Python it would replace.
def test_a_rebuild_from_inside_the_environment_puts_it_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_ask(tmp_path, file="Press", packages={"croniter": ">=1,<2"})
	_keep(tmp_path, lock="# declared: croniter>=1,<2\ncroniter==1.0\n")
	running = tmp_path / ".venv/bin/running"
	running.touch()
	monkeypatch.setattr(py_py_module.sys, "prefix", str(tmp_path / ".venv"))
	folder = tmp_path / "ready"
	folder.mkdir()
	need = _need("venv", root=tmp_path)
	repair = need.prepare(need.read(), folder)
	assert repair.changes_packages
	with pytest.raises(dependency_py_module.DependencyError, match="from the interpreter inside it"):
		with ExitStack() as undo:
			repair.apply(undo)
	assert running.is_file()


# A timer starts the shop's tools through the launcher kept beside its Python.
def test_a_stale_launcher_in_the_environment_is_a_warning(tmp_path: Path, installed: dict[str, str]) -> None:
	local = _keep(tmp_path, lock="# declared:\n")
	working = tmp_path / "pycli_launcher.py"
	working.write_text("# draft\n")
	assert _check("venv", root=tmp_path)[0] == "ok"
	local.write_bytes(working.read_bytes())
	status, detail = _check("venv", root=tmp_path)
	assert status == "warn" and "differs" in detail
	local.unlink()
	status, detail = _check("venv", root=tmp_path)
	assert status == "warn" and str(local) in detail and "install_dependencies_py_script" in detail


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
	monkeypatch.setattr(py_py_module, "venv_python", lambda root: root)
	monkeypatch.setattr(py_py_module, "venv_usable", lambda root: True)
	monkeypatch.setattr(py_py_module, "_pip_problem", lambda root, **kwargs: None)
	monkeypatch.setattr(py_py_module, "_distribution_versions", lambda python: held)
	return held


def _need(name: str, *, root: Path) -> dependency_py_module.Need:
	need, = (need for need in py_py_module.needs(py_lib_py_module.CommittedFiles(root=root)) if need.name == name)
	return need


def _check(name: str, *, root: Path) -> tuple[str, str]:
	need = _need(name, root=root)
	return need.check(need.read())


def _version_files(root: Path, *, project: str | bytes) -> dict[str, str]:
	(root / "pyproject.toml").write_bytes(project if isinstance(project, bytes) else project.encode())
	version_control_repository_py_module.start_repository("dev", root=root)
	version_control_py_module.commit_paths(["pyproject.toml"], message="Keep the minimum", root=root)
	return _need("python version files", root=root).read()
