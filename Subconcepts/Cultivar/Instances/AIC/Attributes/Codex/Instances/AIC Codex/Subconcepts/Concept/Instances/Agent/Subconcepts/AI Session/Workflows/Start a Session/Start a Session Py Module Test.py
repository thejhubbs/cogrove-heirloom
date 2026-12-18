import json
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

import coding_agent_harness_py_module as harnesses
import py_bootstrap
import orchard_py_module
import make_a_landing_py_module
import start_a_session_py_module
import version_control_py_module


_IN_HARNESS = {"IN_THE_HARNESS": "1"}

def test_write_bundle_round_trip(tmp_path, monkeypatch) -> None:
	target = tmp_path / "start-a-session.json"
	monkeypatch.setattr(
		start_a_session_py_module,
		"bundle_path",
		lambda: target,
	)
	payload = {"files": {"Hello": "# Hello\n"}}
	written = start_a_session_py_module._write_bundle(payload)
	assert written == target
	loaded = json.loads(target.read_text(encoding="utf-8"))
	assert loaded == payload


def _start_a_session(
	*,
	monkeypatch,
	tmp_path,
	environ,
	codebases=None,
	raised_problems=None,
	profile="notes",
	tend_folder=None,
	platform="win32",
	release=None,
	kernel="",
):
	profile_path = tmp_path / "User Profile Artifact.mdai"
	if profile is not None:
		profile_path.write_text(profile, encoding="utf-8")
	monkeypatch.setattr(
		start_a_session_py_module.user_profile_py_module,
		"profile_path",
		lambda: profile_path,
	)
	monkeypatch.setattr(
		start_a_session_py_module,
		"_raised_problems",
		lambda: raised_problems or [],
	)
	monkeypatch.setattr(
		start_a_session_py_module,
		"bundle_path",
		lambda: tmp_path / "start-a-session.json",
	)
	monkeypatch.setattr(
		start_a_session_py_module,
		"_tended_codebases_root",
		lambda: codebases or tmp_path / "no-tended-codebases",
	)
	# The real one would run `@Bring Staging In` in this `@Grove`.
	monkeypatch.setattr(
		start_a_session_py_module,
		"_tend_folder",
		tend_folder or (lambda payload, *, warnings: None),
	)
	monkeypatch.setattr(
		start_a_session_py_module.harness_detection,
		"detected_instance",
		lambda environ: next(iter(harnesses.supported_instances().values())) if environ == _IN_HARNESS else None,
	)
	# The `@Machine` running the test is not the one under test.
	return start_a_session_py_module.start_a_session(
		environ=environ,
		platform=platform,
		release=release or {},
		kernel=kernel,
	)


def test_match(monkeypatch, tmp_path) -> None:
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
	)
	# Only the running harness contributes instructions, even when several are supported.
	harness, *others = harnesses.supported_instances().values()
	parts = _parts_of(harness, payload=payload)
	assert list(parts) == [f"{harness.stem} - At Startup"]
	part = next(iter(parts.values()))
	assert part.startswith("## At Startup\n")
	assert part in harness.read_text(encoding="utf-8")
	assert harness.stem not in payload["files"]
	assert all(not _parts_of(other, payload=payload) for other in others)
	assert payload["files"]["User Profile Artifact"] == "notes"
	assert payload["files"]["Grove Version Control Digest"]
	assert "warnings" not in payload


def test_an_ai_session_under_wsl_is_told_its_system_and_each_base(monkeypatch, tmp_path) -> None:
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
		platform="linux",
		release={"ID": "ubuntu"},
		kernel="6.18.58.1-microsoft-standard-WSL2",
	)
	assert sorted(payload["operating_systems"]) == ["Ubuntu OS", "Unix OS", "WSL OS"]
	assert "WSL OS" not in payload["files"]
	assert "warnings" not in payload


def test_an_ai_session_on_ubuntu_alone_is_told_it_and_no_wsl(monkeypatch, tmp_path) -> None:
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
		platform="linux",
		release={"ID": "ubuntu"},
	)
	assert payload["operating_systems"] == ["Ubuntu OS", "Unix OS"]
	assert "warnings" not in payload


def test_an_ai_session_on_windows_is_told_windows_with_no_warning(monkeypatch, tmp_path) -> None:
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
	)
	assert payload["operating_systems"] == ["Windows OS"]
	assert "warnings" not in payload


@pytest.mark.parametrize("release", [{"ID": "debian"}, {"ID": "fedora"}, {}])
def test_a_session_on_linux_with_no_more_specific_match_is_told_unix(monkeypatch, tmp_path, release) -> None:
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
		platform="linux",
		release=release,
	)
	assert payload["operating_systems"] == ["Unix OS"]
	assert "warnings" not in payload


def test_a_system_with_no_instance_is_a_warning(monkeypatch, tmp_path) -> None:
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
		platform="unknown",
	)
	assert payload["operating_systems"] == []
	assert payload["warnings"] == ["no `@Operating System` `@Instance` matches this `@Machine`"]


def test_no_match(monkeypatch, tmp_path) -> None:
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ={},
	)
	assert all(not _parts_of(path, payload=payload) for path in harnesses.supported_instances().values())
	assert payload["files"]["Grove Version Control Digest"]
	assert payload["warnings"] == [start_a_session_py_module.harness_detection.not_detected_warning()]


def test_no_profile(monkeypatch, tmp_path) -> None:
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
		profile=None,
	)
	assert _parts_of(next(iter(harnesses.supported_instances().values())), payload=payload)
	assert "User Profile Artifact" not in payload["files"]
	assert any(
		"`@User Profile Artifact` is unfilled" in warning
		for warning in payload["warnings"]
	)


def _parts_of(path: Path, *, payload: dict) -> dict[str, str]:
	return {name: text for name, text in payload["files"].items() if name.startswith(path.stem + " - ")}


def _git_init(folder) -> None:
	folder.mkdir(parents=True)
	subprocess.run(
		["git", "init", "-q", "-b", "main", str(folder)],
		check=True,
	)


def test_tended_codebases(monkeypatch, tmp_path) -> None:
	root = tmp_path / "Tended Codebases"
	_git_init(root / "clean api")
	_git_init(root / "dirty web")
	(root / "dirty web/draft.ts").write_text("", encoding="utf-8")
	(root / "loose notes").mkdir()
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
		codebases=root,
	)
	assert payload["tended_codebases"] == [
		{"name": "clean api", "version_control_branch": "main", "dirty": False},
		{"name": "dirty web", "version_control_branch": "main", "dirty": True},
	]
	assert payload["warnings"] == [
		"Tended Codebases/loose notes is not a git repository",
	]


def test_no_tended_codebases(monkeypatch, tmp_path) -> None:
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
	)
	assert "tended_codebases" not in payload
	assert "warnings" not in payload


def test_the_bundle_reads_the_named_application_and_only_its_own_charter(test_grove: Path, monkeypatch, tmp_path) -> None:
	name = "Corner Bakery"
	declaration = next(test_grove.rglob("Grove.mdai"))
	before = declaration.read_text(encoding="utf-8")
	old = start_a_session_py_module.readme_py_module.application_path().stem
	declaration.write_text(before.replace(f"/{old}.mdai", f"/{name}.mdai"), encoding="utf-8")
	spec = _write(test_grove, rel=f"{name}.mdai", text=f"# {name}\n\nBread for the whole street.\n")
	_write(test_grove, rel="README.md", text="Old promises.\n")
	payload = _start_a_session(monkeypatch=monkeypatch, tmp_path=tmp_path, environ=_IN_HARNESS)
	assert payload["application"] == name
	assert payload["files"][name] == spec.read_text(encoding="utf-8")
	assert "README.md" not in payload["files"]
	assert f"{old} Charter" not in payload["files"]
	assert f"{name} Charter" not in payload["files"]

	charter = _write(test_grove, rel=f"{name} Charter.mdai", text=f"# {name} Charter\n\n---\n\n## Dream\n\nBread.\n")
	payload = _start_a_session(monkeypatch=monkeypatch, tmp_path=tmp_path, environ=_IN_HARNESS)
	assert payload["files"][charter.stem] == charter.read_text(encoding="utf-8")


def test_raised_problems_become_warnings(monkeypatch, tmp_path) -> None:
	problem = "A loan of The Long Way Home is three weeks overdue."
	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
		raised_problems=[problem],
	)
	assert payload["warnings"] == [problem]


# A library: its loans raise problems here, and so does the count of its shelves.
_LIBRARY = "Subconcepts/Cultivar/Instances/AIC/Attributes/Codex/Instances/AIC Codex/Subconcepts/Concept/Instances"
_RAISES = "## Raises Problems\n\n`@Start a Session - Provides a Heading Hook - Raises Problems`"
_LIBRARY_SPECS = {
	"Loan Ledger": f"# Loan Ledger\n\nWho holds each book.\n\n---\n\n{_RAISES}\n\nA loan past its due date.\n",
	"Shelf Count": f"# Shelf Count\n\nHow many books each shelf holds.\n\n---\n\n{_RAISES}\n\nA shelf that cannot be counted.\n",
	# The text mentions the `@Heading Hook` in a sentence.
	"Reading Room": (
		"# Reading Room\n\nWhere a book is read without a loan.\n\n---\n\n## Body\n\n"
		"The Reading Room lends nothing and has no reason to use `@Start a Session - Provides a Heading Hook - Raises Problems`.\n"
	),
}


def test_each_concept_that_uses_the_hook_raises_problems(test_grove: Path) -> None:
	for concept, text in _LIBRARY_SPECS.items():
		path = test_grove / _LIBRARY / concept / f"{concept}.mdai"
		path.parent.mkdir(parents=True)
		path.write_text(text, encoding="utf-8")
	version_control_py_module.run_git("add", "-A", root=test_grove)
	version_control_py_module.run_git("commit", "-q", "-m", "The library opens", root=test_grove)
	raisers = start_a_session_py_module._raisers_of_problems()
	assert {"Loan Ledger", "Shelf Count"} <= set(raisers)
	assert "Reading Room" not in raisers


def test_a_broken_reading_is_a_warning_and_the_next_is_still_read(monkeypatch) -> None:
	def broken():
		raise RuntimeError("the shelf is locked")

	# Only a `@Concept` of the library, so the name is built and never written as a reference.
	shelf_count = "Shelf Count"
	overdue = "A loan of The Long Way Home is three weeks overdue."
	monkeypatch.setattr(
		start_a_session_py_module, "_raisers_of_problems", lambda: [shelf_count, "Loan Ledger"]
	)
	monkeypatch.setitem(sys.modules, "shelf_count_py_module", types.SimpleNamespace(problems=broken))
	monkeypatch.setitem(sys.modules, "loan_ledger_py_module", types.SimpleNamespace(problems=lambda: [overdue]))
	assert start_a_session_py_module._raised_problems() == [
		f"`@{shelf_count}` failed: the shelf is locked",
		overdue,
	]


def test_a_failed_search_is_one_warning(monkeypatch) -> None:
	def broken():
		raise OSError("the catalogue is gone")

	monkeypatch.setattr(start_a_session_py_module, "_raisers_of_problems", broken)
	assert start_a_session_py_module._raised_problems() == [
		"Finding each `@Concept` that raises problems failed: the catalogue is gone"
	]


def test_the_folder_report_reaches_the_bundle(monkeypatch, tmp_path) -> None:
	def tend_folder(payload, *, warnings):
		payload["folder"] = {"kind": "primary_grove", "dev_branch": "dev", "path": "here"}
		warnings.append("The `@Staging Branch` was not brought in: boom")

	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
		tend_folder=tend_folder,
	)
	assert payload["folder"]["kind"] == "primary_grove"
	assert payload["warnings"] == ["The `@Staging Branch` was not brought in: boom"]
	written = json.loads((tmp_path / "start-a-session.json").read_text(encoding="utf-8"))
	assert written["folder"] == payload["folder"]


def test_what_is_acted_on_is_written_before_the_files(monkeypatch, tmp_path) -> None:
	def tend_folder(payload, *, warnings):
		payload["folder"] = {"kind": "primary_grove", "dev_branch": "dev", "path": "here"}
		warnings.append("The `@Staging Branch` was not brought in: boom")

	payload = _start_a_session(
		monkeypatch=monkeypatch,
		tmp_path=tmp_path,
		environ=_IN_HARNESS,
		tend_folder=tend_folder,
	)
	written = json.loads((tmp_path / "start-a-session.json").read_text(encoding="utf-8"))
	assert list(written) == list(payload)
	assert list(written)[0] == "warnings"
	assert list(written)[-1] == "files"
	assert list(written).index("folder") < list(written).index("files")


# Each test below runs in a throwaway `@Version Control Repository` with a `@Main Branch`, a `@Staging Branch`
# and a `@Dev Branch`, so no test runs `@Bring Staging In` in this `@Grove`.


def _run(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _run("rev-parse", ref, root=root).strip()


def _write(root: Path, *, rel: str, text: str) -> Path:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	return path


def _commit_all(root: Path, *, message: str) -> None:
	_run("add", "-A", root=root)
	_run("commit", "-q", "-m", message, root=root)


def _on_staging_branch(root: Path, *, rel: str, text: str) -> None:
	# Commits to the `@Staging Branch` through a second folder, since it is open in none.
	side = root.parent / f"{root.name}-staging"
	_run("worktree", "add", "-q", str(side), "staging", root=root)
	_write(side, rel=rel, text=text)
	_commit_all(side, message=f"staging writes {rel}")
	_run("worktree", "remove", "--force", str(side), root=root)


def _merge_open(root: Path) -> bool:
	return subprocess.run(
		["git", "-C", str(root), "rev-parse", "-q", "--verify", "MERGE_HEAD"],
		capture_output=True,
	).returncode == 0


def _grove(root: Path, *, monkeypatch: pytest.MonkeyPatch, first: str) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root.mkdir(parents=True)
	_run("init", "-q", "-b", first, root=root)
	_write(root, rel="README.md", text="one\ntwo\nthree\n")
	_write(root, rel=".gitignore", text="Artifacts/\n.worktrees/\n")
	_commit_all(root, message="root")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	bring_staging_in = start_a_session_py_module.bring_staging_in_py_module
	sync = bring_staging_in.sync_probe_caches_py_module
	monkeypatch.setattr(sync, "output_paths", lambda: [])
	monkeypatch.setattr(sync, "generate_all", lambda: {"output_paths": [], "committed": False})
	# The install that follows each merge, which would install into the folder's own `.venv`.
	monkeypatch.setattr(
		bring_staging_in.install_what_arrived_py_module.create_a_grove_py_module, "run_py_script", lambda name, *, root, args=(), python=None: {}
	)
	return root


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	root = _grove(tmp_path / "grove", monkeypatch=monkeypatch, first="main")
	_run("branch", "staging", root=root)
	_run("switch", "-q", "-c", "dev", root=root)
	return root


def _tend() -> tuple[dict, list[str]]:
	payload: dict = {"files": {}}
	warnings: list[str] = []
	start_a_session_py_module._tend_folder(payload, warnings=warnings)
	return payload, warnings


_NO_ORCHARD = {"place": "no_orchard", "path": None}


def test_off_the_dev_branch_start_a_session_names_the_place_and_no_more(tmp_path, monkeypatch) -> None:
	_grove(tmp_path / "grove", monkeypatch=monkeypatch, first="master")
	assert _tend() == ({"files": {}, "orchard": _NO_ORCHARD}, [])


def test_a_heirloom_left_on_the_main_branch_is_named(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Orchard"
	orchard_py_module.groves_folder(orchard).mkdir(parents=True)
	_grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	payload, warnings = _tend()
	assert payload["orchard"] == {"place": "heirloom_grove", "path": str(orchard.resolve()), "name": orchard.name}
	assert "folder" not in payload
	assert payload["files"] == {}
	assert warnings == []


def test_the_heirloom_and_another_grove_read_the_same_machine_purpose(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Bakery Orchard"
	heirloom = _grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	sandbox = _grove(orchard_py_module.groves_folder(orchard) / "Sandbox", monkeypatch=monkeypatch, first="main")
	work = sandbox / ".worktrees" / "alpha"
	_run("worktree", "add", "-q", "-b", "work/alpha", str(work), "main", root=sandbox)
	spec = "# Bakery Orchard\n\nThe bakery can try a new recipe without changing the menu.\n"
	purpose = "# Bakery Orchard Charter\n\n---\n\n## Framing\n\nWe test new recipes here.\n"
	(orchard / "Bakery Orchard.mdai").write_text(spec, encoding="utf-8")
	(orchard / "Bakery Orchard Charter.mdai").write_text(purpose, encoding="utf-8")
	(orchard / "Other Charter.mdai").write_text("Another purpose", encoding="utf-8")
	for root, place in ((sandbox, "inside_groves"), (work, "inside_groves"), (heirloom, "heirloom_grove")):
		monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
		payload, warnings = _tend()
		assert payload["orchard"]["place"] == place
		assert payload["orchard"]["name"] == "Bakery Orchard"
		assert payload["files"] == {"Bakery Orchard": spec, "Bakery Orchard Charter": purpose}
		assert warnings == []


def test_an_empty_orchard_charter_is_optional_and_an_unreadable_one_gives_a_warning(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Workshop"
	orchard_py_module.groves_folder(orchard).mkdir(parents=True)
	_grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	spec = "# Workshop\n\nEach project has its own tools.\n"
	orchard_py_module.spec_path(orchard).write_text(spec, encoding="utf-8")
	charter = orchard_py_module.charter_path(orchard)
	payload, warnings = _tend()
	assert payload["files"] == {"Workshop": spec}
	assert warnings == []
	charter.write_text("  \n", encoding="utf-8")
	payload, warnings = _tend()
	assert payload["files"] == {"Workshop": spec}
	assert warnings == []

	charter.write_bytes(b"\xff")
	payload, warnings = _tend()
	assert payload["files"] == {"Workshop": spec}
	assert len(warnings) == 1
	assert str(charter) in warnings[0]


def test_the_named_charter_survives_a_missing_or_unreadable_spec(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Workshop"
	orchard_py_module.groves_folder(orchard).mkdir(parents=True)
	_grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	orchard_py_module.charter_path(orchard).write_text("Try new tools here.", encoding="utf-8")
	payload, warnings = _tend()
	assert payload["files"] == {"Workshop Charter": "Try new tools here."}
	assert warnings == []
	spec = orchard_py_module.spec_path(orchard)
	spec.write_bytes(b"\xff")
	payload, warnings = _tend()
	assert payload["files"] == {"Workshop Charter": "Try new tools here."}
	assert len(warnings) == 1
	assert str(spec) in warnings[0]


def test_the_orchard_spec_cannot_replace_another_bundled_file(tmp_path: Path) -> None:
	spec = _write(tmp_path, rel="Workshop.mdai", text="Machine")
	files = {"Workshop": "Application"}
	warnings = []
	start_a_session_py_module._bundle_named_file(spec, files=files, warnings=warnings)
	assert files == {"Workshop": "Application"}
	assert len(warnings) == 1
	assert str(spec) in warnings[0]


def test_a_grove_inside_groves_is_named_on_the_dev_branch(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Orchard"
	orchard_py_module.heirloom_folder(orchard).mkdir(parents=True)
	root = _grove(orchard_py_module.groves_folder(orchard) / "Sandbox", monkeypatch=monkeypatch, first="main")
	_run("switch", "-q", "-c", "dev", root=root)
	payload, _ = _tend()
	assert payload["orchard"] == {"place": "inside_groves", "path": str(orchard.resolve()), "name": orchard.name}
	assert payload["folder"]["kind"] == "primary_grove"


def test_on_the_dev_branch_with_the_staging_branch_current(grove: Path) -> None:
	payload, warnings = _tend()
	assert payload["folder"] == {"kind": "primary_grove", "dev_branch": "dev", "path": str(grove)}
	assert payload["bring_staging_in"]["status"] == "current"
	assert payload["work_groves"] == []
	assert payload["version"] is None
	assert warnings == []


def test_on_the_dev_branch_the_version_is_named(grove: Path) -> None:
	_run("tag", "v0.2", "staging", root=grove)
	payload, warnings = _tend()
	assert payload["version"] == "v0.2.0-pre-alpha"
	assert warnings == []


_SWEPT = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/Note.mdai"


def test_on_the_dev_branch_each_artifact_is_swept_into_artifact_history(grove: Path) -> None:
	_write(grove, rel=_SWEPT, text="noted")
	_, warnings = _tend()
	assert warnings == []
	shown = _run(
		f"--git-dir={grove / '.git' / 'artifacts'}", f"--work-tree={grove}", "show", f"HEAD:{_SWEPT}", root=grove
	)
	assert shown == "noted"


def test_a_heirloom_on_the_main_branch_has_each_artifact_swept_too(tmp_path, monkeypatch) -> None:
	orchard = tmp_path / "Orchard"
	orchard_py_module.groves_folder(orchard).mkdir(parents=True)
	heirloom = _grove(orchard_py_module.heirloom_folder(orchard), monkeypatch=monkeypatch, first="main")
	_write(heirloom, rel=_SWEPT, text="noted")
	payload, warnings = _tend()
	assert (warnings, "folder" in payload) == ([], False)
	shown = _run(
		f"--git-dir={heirloom / '.git' / 'artifacts'}", f"--work-tree={heirloom}", "show", f"HEAD:{_SWEPT}", root=heirloom
	)
	assert shown == "noted"


def test_a_sweep_that_fails_is_a_warning_and_the_session_goes_on(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	def fails(**_kwargs: object) -> None:
		raise RuntimeError("index.lock exists")

	monkeypatch.setattr(start_a_session_py_module.artifact_history_py_module, "sweep", fails)
	payload, warnings = _tend()
	assert warnings == ["`@Artifact History` was not swept: index.lock exists"]
	assert payload["bring_staging_in"]["status"] == "current"


def test_on_the_dev_branch_bring_staging_in_is_run(grove: Path) -> None:
	_on_staging_branch(grove, rel="m.txt", text="m")
	payload, warnings = _tend()
	result = payload["bring_staging_in"]
	assert result["status"] == "brought_in"
	assert result["changed"] == ["m.txt"]
	assert _head(grove) == _head(grove, ref="staging")
	assert warnings == []


def test_a_landing_from_the_dev_branch_is_brought_in_by_the_next_start(grove: Path, monkeypatch) -> None:
	monkeypatch.setattr(make_a_landing_py_module.readme_py_module, "write", lambda: False)
	# The edges of an `@AI Session` on the `@Dev Branch`: the start runs `@Bring Staging In`,
	# the end makes a `@Landing`, and the next start takes it in. The verdict of the
	# `@Quality Gate` is stood in for; it takes minutes.
	monkeypatch.setattr(
		make_a_landing_py_module.quality_gate_py_module, "run", lambda: {"ok": True, "tier": "full", "checks": [], "findings": []}
	)
	_on_staging_branch(grove, rel="m.txt", text="m")
	_write(grove, rel="d.txt", text="d")
	_commit_all(grove, message="dev")
	payload, _ = _tend()
	assert payload["bring_staging_in"]["status"] == "brought_in"
	dev_branch = _head(grove)
	result = make_a_landing_py_module.make_a_landing(name="d-file", title="Add d", summary="Adds d.")
	assert result["status"] == "landed"
	assert _head(grove) == dev_branch
	assert _head(grove, ref="staging^2") == dev_branch
	payload, _ = _tend()
	assert payload["bring_staging_in"]["status"] == "brought_in"
	assert payload["bring_staging_in"]["fast_forward"] is True
	assert payload["bring_staging_in"]["changed"] == []
	assert _head(grove, ref="staging") == _head(grove, ref="dev")


def test_a_blocked_start_says_why(grove: Path) -> None:
	_on_staging_branch(grove, rel="README.md", text="one\nSTAGING\nthree\n")
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	head = _head(grove)
	payload, warnings = _tend()
	result = payload["bring_staging_in"]
	assert result["status"] == "blocked"
	assert result["blocking"] == ["README.md"]
	assert "README.md" in result["reason"]
	assert not _merge_open(grove)
	assert _head(grove) == head
	assert (grove / "README.md").read_text(encoding="utf-8") == "one\nDEV\nthree\n"
	assert warnings == []


def test_an_authored_conflict_opens_nothing(grove: Path) -> None:
	_on_staging_branch(grove, rel="README.md", text="one\nSTAGING\nthree\n")
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_commit_all(grove, message="dev")
	payload, _ = _tend()
	assert payload["bring_staging_in"]["status"] == "conflict"
	assert payload["bring_staging_in"]["conflicts"] == ["README.md"]
	assert not _merge_open(grove)


def test_a_merge_left_open_is_a_warning(grove: Path) -> None:
	_on_staging_branch(grove, rel="README.md", text="one\nSTAGING\nthree\n")
	_write(grove, rel="README.md", text="one\nDEV\nthree\n")
	_commit_all(grove, message="dev")
	subprocess.run(
		["git", "-C", str(grove), "merge", "--no-commit", "staging"],
		capture_output=True,
	)
	assert _merge_open(grove)
	payload, warnings = _tend()
	assert payload["bring_staging_in"]["status"] == "merge_open"
	assert warnings == [payload["bring_staging_in"]["reason"]]
	assert _merge_open(grove), "a merge someone else opened is theirs to close"


def test_a_grove_with_no_staging_branch_is_a_warning(tmp_path, monkeypatch) -> None:
	_grove(tmp_path / "grove", monkeypatch=monkeypatch, first="dev")
	payload, warnings = _tend()
	assert payload["bring_staging_in"]["status"] == "failed"
	assert warnings == [payload["bring_staging_in"]["reason"]]
	assert "no `@Staging Branch`" in warnings[0]


def test_a_failed_bring_in_leaves_no_merge_open(grove: Path, monkeypatch) -> None:
	_on_staging_branch(grove, rel="m.txt", text="m")
	_write(grove, rel="d.txt", text="d")
	_commit_all(grove, message="dev")

	head = _head(grove)

	def fails(base: dict, **_: object) -> dict:
		raise RuntimeError("git commit failed: boom")

	monkeypatch.setattr(start_a_session_py_module.grove_version_control_py_module, "_conclude", fails)
	payload, warnings = _tend()
	assert payload["bring_staging_in"]["status"] == "failed"
	assert warnings == [payload["bring_staging_in"]["reason"]]
	assert "boom. The merge it had opened was aborted" in warnings[0]
	assert not _merge_open(grove)
	assert _head(grove) == head


def test_an_ai_session_opened_beside_another_waits_its_turn(grove: Path) -> None:
	# An `@Agent - Orchestrator` opens two side by side. The first holds the folder's turn for
	# a moment, and the second brings the `@Staging Branch` in once it lets go.
	_on_staging_branch(grove, rel="m.txt", text="m")
	held = threading.Event()

	def the_first() -> None:
		with start_a_session_py_module.grove_version_control_py_module.merge_turn() as mine:
			assert mine is True
			held.set()
			time.sleep(0.5)

	beside = threading.Thread(target=the_first)
	beside.start()
	held.wait()
	payload, warnings = _tend()
	beside.join()
	assert payload["bring_staging_in"]["status"] == "brought_in"
	assert _head(grove) == _head(grove, ref="staging")
	assert warnings == []


def test_a_bring_in_at_work_elsewhere_leaves_the_staging_branch_to_it(grove: Path, monkeypatch) -> None:
	# A run that holds the folder's turn for longer than `@Start a Session` waits, as one of
	# `@Sync a Grove` can.
	monkeypatch.setattr(start_a_session_py_module, "_TURN_WAIT_SECONDS", 0.0)
	_on_staging_branch(grove, rel="m.txt", text="m")
	head = _head(grove)
	with start_a_session_py_module.grove_version_control_py_module.merge_turn() as mine:
		assert mine is True
		payload, warnings = _tend()
	assert payload["bring_staging_in"]["status"] == "busy"
	assert _head(grove) == head
	assert warnings == []


def test_each_open_work_grove_is_named(grove: Path) -> None:
	work_grove = grove / ".worktrees" / "alpha"
	_run("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	payload, warnings = _tend()
	assert payload["work_groves"] == [
		{"name": "alpha", "kind": "work_grove", "work_grove_branch": "work/alpha", "path": str(work_grove.resolve())},
	]
	assert warnings == []


def test_an_open_trial_is_named_as_a_trial(grove: Path) -> None:
	trial = grove / ".worktrees" / "alpha"
	_run("worktree", "add", "-q", "-b", "trial/alpha", str(trial), "dev", root=grove)
	payload, warnings = _tend()
	assert payload["work_groves"] == [
		{"name": "alpha", "kind": "trial_work_grove", "work_grove_branch": "trial/alpha", "path": str(trial.resolve())},
	]
	assert warnings == []


def test_a_trial_and_a_work_grove_open_side_by_side_are_told_apart(grove: Path) -> None:
	_run("worktree", "add", "-q", "-b", "trial/alpha", str(grove / ".worktrees" / "alpha"), "dev", root=grove)
	_run("worktree", "add", "-q", "-b", "work/beta", str(grove / ".worktrees" / "beta"), "staging", root=grove)
	payload, _ = _tend()
	assert [each["kind"] for each in payload["work_groves"]] == ["trial_work_grove", "work_grove"]


def test_an_ai_session_in_a_work_grove_is_told_where_it_is(grove: Path, monkeypatch) -> None:
	work_grove = grove / ".worktrees" / "alpha"
	_run("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	_on_staging_branch(grove, rel="m.txt", text="m")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)
	head = _head(work_grove)
	payload, warnings = _tend()
	assert payload == {
		"files": {},
		"orchard": _NO_ORCHARD,
		"folder": {
			"kind": "work_grove",
			"name": "alpha",
			"work_grove_branch": "work/alpha",
			"path": str(work_grove),
			"primary_grove_folder": str(grove.resolve()),
		},
	}
	assert warnings == []
	assert _head(work_grove) == head


def test_an_ai_session_in_a_trial_is_told_its_kind(grove: Path, monkeypatch) -> None:
	trial = grove / ".worktrees" / "alpha"
	_run("worktree", "add", "-q", "-b", "trial/alpha", str(trial), "dev", root=grove)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", trial)
	payload, warnings = _tend()
	assert payload["folder"] == {
		"kind": "trial_work_grove",
		"name": "alpha",
		"work_grove_branch": "trial/alpha",
		"path": str(trial),
		"primary_grove_folder": str(grove.resolve()),
	}
	assert warnings == []
