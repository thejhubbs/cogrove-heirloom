import json
import shutil
import subprocess
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from functools import partial
from pathlib import Path

import pytest

import py_bootstrap

import concept_py_module
import create_a_grove_py_module
import orchard_py_module
import version_control_py_module
import version_control_repository_py_module


@pytest.fixture
def stage_orchard() -> Callable[[Path, tuple[str, ...]], Path]:
	# Just enough for discovery. Each scenario supplies its own repositories and content.
	def stage(orchard: Path, names: tuple[str, ...]) -> Path:
		groves = orchard_py_module.groves_folder(orchard)
		groves.mkdir(parents=True)
		for grove in (orchard_py_module.heirloom_folder(orchard), *(groves / name for name in names)):
			grove.mkdir(parents=True)
			for marker in orchard_py_module.GROVE_MARKERS:
				(grove / marker).touch()
		return orchard

	return stage


@pytest.fixture
def stage_committed_orchard(stage_orchard) -> Callable[[Path, tuple[str, ...]], Path]:
	def stage(orchard: Path, names: tuple[str, ...]) -> Path:
		stage_orchard(orchard, names)
		for grove in orchard_py_module.orchard_groves(orchard):
			version_control_repository_py_module.start_repository("dev", root=grove)
			version_control_py_module.commit_paths(["."], message="root", root=grove)
		return orchard

	return stage


# A copy of the tracked files of this `@Grove` under `folder`, with a
# `@Version Control Repository` of its own, which each `@Py Module` reads as the `@Grove` until the
# block ends. Only the files are a copy: the code that runs is still the code
# of this `@Grove`.
@contextmanager
def _test_grove(folder: Path, *, template: Path | None = None) -> Iterator[Path]:
	copy = folder / "Grove"
	with pytest.MonkeyPatch.context() as patch:
		for role in ("AUTHOR", "COMMITTER"):
			patch.setenv(f"GIT_{role}_NAME", "t")
			patch.setenv(f"GIT_{role}_EMAIL", "t@t")
		if template is None:
			create_a_grove_py_module.copy_tracked(source=py_bootstrap.GROVE_FOLDER_ROOT, destination=copy)
			version_control_repository_py_module.start_repository("dev", root=copy)
			version_control_py_module.commit_paths(["."], message="root", root=copy)
		else:
			shutil.copytree(template, copy)
		patch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", copy)
		# Each `@Facet` of the `@Cultivar - Ecosystem` is read once per process, so what was read is forgotten
		# on the way in, and again on the way out.
		concept_py_module.forget_ecosystem()
		try:
			yield copy
		finally:
			concept_py_module.forget_ecosystem()


# A test that changes the `@Grove` asks for `test_grove` by name and changes
# the copy, which lasts for that one test.
@pytest.fixture
def test_grove(tmp_path: Path, open_test_grove) -> Iterator[Path]:
	with open_test_grove(tmp_path) as copy:
		yield copy


_OpenGrove = Callable[[Path], AbstractContextManager[Path]]


# Commit the starting files once. Pack the objects so each copy has a
# history of its own without copying thousands of loose files.
@pytest.fixture(scope="session")
def prepare_grove_copies(tmp_path_factory: pytest.TempPathFactory) -> Callable[[], _OpenGrove]:
	def prepare() -> _OpenGrove:
		with _test_grove(tmp_path_factory.mktemp("template")) as template:
			subprocess.run(["git", "repack", "-adq", "--window=0"], cwd=template, check=True)
		return partial(_test_grove, template=template)

	return prepare


# Cases that share one copy open it themselves, from a fixture of wider
# scope: `with open_test_grove(folder) as grove:`. The copy is the `@Grove`
# only inside that block.
@pytest.fixture(scope="session")
def open_test_grove(prepare_grove_copies) -> _OpenGrove:
	source = py_bootstrap.GROVE_FOLDER_ROOT
	open_original = prepare_grove_copies()

	def open_copy(folder: Path) -> AbstractContextManager[Path]:
		if py_bootstrap.GROVE_FOLDER_ROOT == source:
			return open_original(folder)
		# A nested copy starts from the scenario as it stands, including drafts.
		return _test_grove(folder)

	return open_copy


@pytest.fixture
def stage_lint_grove(test_grove: Path) -> Callable[..., Path]:
	# Leave the other sources on disk as drafts. The tools still read the
	# real settings and the files the scenario commits, through the usual gate.
	def stage(*keep: str) -> Path:
		exceptions = [f":(exclude)*/{name}" for name in keep]
		subprocess.run(
			["git", "rm", "--cached", "-qr", "--", py_bootstrap.CULTIVAR_INSTANCES, *exceptions],
			cwd=test_grove, check=True,
		)
		subprocess.run(["git", "commit", "-qm", "Leave the other sources as drafts"], cwd=test_grove, check=True)
		return test_grove

	return stage


# Some tests plant a `@Work Grove` to exercise its files and history. Their
# tiny repositories may have no commands or packages of their own.
@pytest.fixture
def stand_in_for_work_grove_install(monkeypatch: pytest.MonkeyPatch) -> None:
	import install_what_arrived_py_module

	def installed(*, root: Path) -> dict:
		checks = [{"name": "git", "status": "ok", "detail": "ready"}]
		return {
			"ok": True, "steps": [], "findings": [], "install_dependencies": {"changed": []},
			"check": {"root": str(root), "ok": True, "checks": checks},
		}

	monkeypatch.setattr(install_what_arrived_py_module, "install_in_updated_grove", installed)


@pytest.fixture
def installed_packages(monkeypatch: pytest.MonkeyPatch) -> None:
	# The test process already has the Python packages. A calendar or schedule
	# staged with no environment of its own can use them too.
	import install_dependencies_py_module as deps

	def verify(root: Path, *, packages) -> None:
		assert packages.name == "python"

	monkeypatch.setattr(deps, "_verify", verify)


# Give the rules for joining requirements just the sections in a test folder.
# The collector itself runs in a copy of the `@Grove` with test_grove.
@pytest.fixture
def dependency_sections(monkeypatch: pytest.MonkeyPatch) -> None:
	import dependency_py_module
	import heading_hook_py_module
	from mdai_file_py_module import MdaiFile

	read = dependency_py_module.read_group

	def staged(root: Path, **kwargs):
		if root.resolve() == py_bootstrap.GROVE_FOLDER_ROOT.resolve():
			return read(root, **kwargs)

		def collect(hook: str) -> list[dict]:
			name = hook.rsplit(" - ", 1)[1].rstrip("`")
			found = []
			for file in sorted(root.glob("*.mdai")):
				section = MdaiFile.from_path(file).get_mdai_heading(name, required=False)
				if section is not None:
					found.append({
						"concept": file.stem, "path": file.name,
						"mdai_heading": name, "answer": section.mdai_heading_body,
					})
			return found

		with monkeypatch.context() as patch:
			patch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
			patch.setattr(heading_hook_py_module, "collect", collect)
			return read(root, **kwargs)

	monkeypatch.setattr(dependency_py_module, "read_group", staged)


# Each test runs git as a `@Machine` with no settings of its own would, so
# what the git of whoever runs the tests is set to, such as signing each tag,
# changes no result. The identity is the one a commit needs where a test names none.
@pytest.fixture(scope="session", autouse=True)
def _git_reads_no_setting_of_the_machine(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
	config = tmp_path_factory.mktemp("git") / "config"
	config.write_text("[user]\n\tname = t\n\temail = t@t\n", encoding="utf-8")
	with pytest.MonkeyPatch.context() as patch:
		patch.setenv("GIT_CONFIG_GLOBAL", str(config))
		patch.setenv("GIT_CONFIG_NOSYSTEM", "1")
		yield


# `@Py Gate` reads each failure of a run from the file `--failures-file` names, one
# JSON object a line, since what pytest prints is written for people.
def pytest_addoption(parser: pytest.Parser) -> None:
	parser.addoption("--failures-file", default=None, help="write each failure as a line of JSON to this file")


def pytest_configure(config: pytest.Config) -> None:
	failures_file = config.getoption("failures_file")
	# Workers forward each report to the controller. Only it opens the file.
	if failures_file and not hasattr(config, "workerinput"):
		config.pluginmanager.register(_FailureRecorder(Path(failures_file)), "failure-recorder")


class _FailureRecorder:
	def __init__(self, path: Path) -> None:
		self.path = path
		path.write_text("", encoding="utf-8")

	def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
		self._record(report)

	def pytest_collectreport(self, report: pytest.CollectReport) -> None:
		self._record(report)

	def _record(self, report: pytest.TestReport | pytest.CollectReport) -> None:
		if not report.failed:
			return
		crash = getattr(report.longrepr, "reprcrash", None)
		location = getattr(report, "location", None)
		# A failure with no crash, such as an error of collection, ends its report with
		# what went wrong, after the `E` that marks an error line.
		said = [line.removeprefix("E").strip() for line in str(report.longrepr or "").strip().splitlines()]
		failure = {
			"nodeid": report.nodeid,
			"when": getattr(report, "when", "collect"),
			# pytest counts the line of a location from 0.
			"path": location[0] if location else report.nodeid.split("::")[0],
			"line": location[1] + 1 if location and location[1] is not None else None,
			"crash_path": str(crash.path) if crash else None,
			"crash_line": crash.lineno if crash else None,
			"message": crash.message if crash else (said[-1] if said else ""),
		}
		with self.path.open("a", encoding="utf-8") as out:
			out.write(json.dumps(failure) + "\n")
