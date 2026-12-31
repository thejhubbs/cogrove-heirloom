import json
import shutil
import subprocess
from pathlib import Path

import pytest

import py_bootstrap

import artifact_history_py_module
import plant_a_work_grove_py_module
import plant_a_work_grove_py_script
import py_cli_py_module
import version_control_branch_py_module
import version_control_py_module


_KEPT = "Subconcepts/Cultivar/Instances/Kept"
_DEEP = "Subconcepts/Cultivar/Instances/Kept/Subconcepts/" + "/".join(f"Level {n}" for n in range(12))
_FRESH = "Subconcepts/Cultivar/Instances/Fresh"


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args], check=True, capture_output=True, text=True
	).stdout.strip()


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root = tmp_path / "grove"
	root.mkdir()
	_git("init", "-q", "--initial-branch=master", root=root)
	_write(root / "py_entry.py", text="# Grove Python entry 1\n")
	_write(root / ".gitignore", text=".env\n.cache/\n**/Artifacts/\n/.worktrees/\n")
	_write(root / f"{_KEPT}/Kept.mdai", text="# Kept\n")
	_write(root / f"{_DEEP}/Level 11.mdai", text="# Level 11\n")
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", "base", root=root)
	_git("branch", "-m", "master", "main", root=root)
	_git("branch", "staging", root=root)
	_git("switch", "-q", "-c", "dev", root=root)
	_write(root / f"{_FRESH}/Fresh.mdai", text="# Fresh\n")
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", "direct work", root=root)

	_write(root / ".env", text="SECRET=1\n")
	_write(root / f"{_KEPT}/Artifacts/Note/Note.mdai", text="# Note\n")
	_write(root / f"{_KEPT}/Artifacts/Note/Assets/inner.txt", text="inner")
	_write(root / f"{_DEEP}/Artifacts/Card/Card.mdai", text="# Card\n")
	_write(root / f"{_FRESH}/Artifacts/New/New.mdai", text="# New\n")
	artifact_history_py_module.commit_paths(artifact_history_py_module.artifact_files(root), message="File the notes", root=root)
	return root


@pytest.fixture
def steps(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Path]]:
	seen: list[tuple[str, Path]] = []

	def fake_run_py_script(name: str, *, root: Path, args=()) -> dict:
		seen.append((name, root))
		assert name == "install_what_arrived_py_script" and args == ()
		return {
			"ok": True,
			"steps": [{"step": "oven", "state": "done", "command_line": "pycli heat"}],
			"findings": [{"name": "forge sign-in", "status": "warn", "detail": "sign-in failed"}],
		}

	monkeypatch.setattr(py_cli_py_module, "run_py_script", fake_run_py_script)
	return seen


def _install_fails(monkeypatch: pytest.MonkeyPatch) -> None:
	# The install in the `@Work Grove` fails, as one does when npm cannot reach its registry.
	stood_in = py_cli_py_module.run_py_script

	def run_py_script(name: str, **kwargs) -> dict:
		if name == "install_what_arrived_py_script":
			raise RuntimeError(f"{name} failed: npm install failed")
		return stood_in(name, **kwargs)

	monkeypatch.setattr(py_cli_py_module, "run_py_script", run_py_script)


def test_plant_makes_a_whole_work_grove_from_the_staging_branch(grove: Path, steps: list) -> None:
	planted = plant_a_work_grove_py_module.plant("alpha", root=grove)
	work_grove = grove.resolve() / ".worktrees/alpha"

	assert (planted["ok"], planted["status"], planted["work_grove"]) == (True, "planted", str(work_grove))
	assert planted["work_grove_branch"] == "work/alpha"
	assert planted["source"] == str(grove.resolve())
	assert planted["started_from"] == _git("rev-parse", "staging", root=grove)
	assert planted["resumed"] is False
	assert planted["dev_branch_ahead_of_staging_branch"] == 1
	assert _git("symbolic-ref", "--short", "HEAD", root=work_grove) == "work/alpha"
	assert not (work_grove / f"{_FRESH}/Fresh.mdai").exists()

	assert (work_grove / ".env").read_text(encoding="utf-8") == "SECRET=1\n"
	assert (work_grove / f"{_KEPT}/Artifacts/Note/Assets/inner.txt").read_text(encoding="utf-8") == "inner"
	assert (work_grove / f"{_DEEP}/Artifacts/Card/Card.mdai").is_file()
	assert not (work_grove / f"{_FRESH}/Artifacts").exists()
	assert planted["artifacts"] == {
		"copied": 2,
		"files": 3,
		"left_behind": [f"{_FRESH}/Artifacts/New"],
	}

	assert steps == [("install_what_arrived_py_script", work_grove)]
	assert planted["steps"] == [{"step": "oven", "state": "done", "command_line": "pycli heat"}]
	assert planted["findings"] == [{"name": "forge sign-in", "status": "warn", "detail": "sign-in failed"}]
	assert _git("status", "--porcelain", root=grove) == ""
	assert _git("status", "--porcelain", root=work_grove) == ""
	assert _git("symbolic-ref", "--short", "HEAD", root=grove) == "dev"


def test_plant_from_inside_a_work_grove_plants_beside_it(grove: Path, steps: list) -> None:
	plant_a_work_grove_py_module.plant("alpha", root=grove)
	planted = plant_a_work_grove_py_module.plant("beta", root=grove / ".worktrees/alpha" / _KEPT)

	assert planted["work_grove"] == str(grove.resolve() / ".worktrees/beta")
	assert planted["primary_grove_folder"] == str(grove.resolve())
	assert planted["artifacts"]["copied"] == 2


# The copies are made and the install cannot reach npm, which is said as after an update.
def test_a_rerun_finishes_a_half_plant_and_keeps_each_edit(
	grove: Path, steps: list, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
	with monkeypatch.context() as patch:
		_install_fails(patch)
		patch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", grove)
		assert plant_a_work_grove_py_script.main(["alpha"]) == 1
	left = json.loads(capsys.readouterr().out)
	assert (left["status"], left["work_grove"]) == ("unfinished", str(grove.resolve() / ".worktrees/alpha"))
	assert "npm install failed" in left["error"]

	work_grove = grove / ".worktrees/alpha"
	_write(work_grove / ".env", text="EDITED=1\n")
	(work_grove / f"{_KEPT}/Artifacts/Note/Note.mdai").write_text("# Note\n\nEdited.\n", encoding="utf-8")
	card = f"{_DEEP}/Artifacts/Card/Card.mdai"
	(work_grove / card).unlink()
	_write(grove / card, text="newer private version")
	artifact_history_py_module.commit_paths([card], message="Update the card", root=grove)

	planted = plant_a_work_grove_py_module.plant("alpha", root=grove)
	assert planted["resumed"] is True
	assert planted["started_from"] == _git("rev-parse", "staging", root=grove)
	assert planted["artifacts"]["files"] == 1
	assert (work_grove / ".env").read_text(encoding="utf-8") == "EDITED=1\n"
	assert "Edited." in (work_grove / f"{_KEPT}/Artifacts/Note/Note.mdai").read_text(encoding="utf-8")
	assert (work_grove / card).read_text() == "# Card\n"


def test_a_grove_with_no_staging_branch_is_refused_before_anything_is_written(grove: Path, steps: list) -> None:
	_git("branch", "-m", "staging", "trunk", root=grove)
	with pytest.raises(RuntimeError, match="no `@Staging Branch`"):
		plant_a_work_grove_py_module.plant("alpha", root=grove)
	assert not (grove / ".worktrees").exists()
	assert _git("branch", "--list", "work/*", root=grove) == ""
	assert steps == []


def test_an_older_staging_entry_stops_before_opening_a_work_grove(test_grove: Path, steps: list) -> None:
	entry = test_grove / "py_entry.py"
	current = entry.read_bytes()
	entry.write_text("# old entry\n", encoding="utf-8")
	older = version_control_py_module.commit_paths([entry.name], message="Start with an older entry")
	version_control_branch_py_module.create_branch("staging", commit=older)
	entry.write_bytes(current)
	version_control_py_module.commit_paths([entry.name], message="Update dev alone")
	with pytest.raises(RuntimeError, match="staging.*py_entry.py") as stopped:
		plant_a_work_grove_py_module.plant("alpha", root=test_grove)
	assert str(test_grove) in str(stopped.value)
	assert not (test_grove / ".worktrees").exists()
	assert _git("branch", "--list", "work/*", root=test_grove) == ""
	assert steps == []


def test_what_is_in_the_way_is_refused(grove: Path, steps: list) -> None:
	with pytest.raises(ValueError, match="not a `@Work Grove` name"):
		plant_a_work_grove_py_module.plant("Not A Slug", root=grove)
	_git("branch", "work/taken", "staging", root=grove)
	with pytest.raises(RuntimeError, match="already exists"):
		plant_a_work_grove_py_module.plant("taken", root=grove)
	(grove / ".worktrees/busy").mkdir(parents=True)
	with pytest.raises(RuntimeError, match="in the way"):
		plant_a_work_grove_py_module.plant("busy", root=grove)
	assert steps == []


def test_a_trial_starts_from_the_folder_it_is_planted_in(grove: Path, steps: list) -> None:
	planted = plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)
	work_grove = grove.resolve() / ".worktrees/alpha"

	assert planted["work_grove_branch"] == "trial/alpha"
	assert planted["source"] == str(grove.resolve())
	assert planted["started_from"] == _git("rev-parse", "dev", root=grove)
	assert planted["resumed"] is False
	assert _git("symbolic-ref", "--short", "HEAD", root=work_grove) == "trial/alpha"
	assert (work_grove / f"{_FRESH}/Fresh.mdai").is_file()

	assert (work_grove / ".env").read_text(encoding="utf-8") == "SECRET=1\n"
	assert (work_grove / f"{_FRESH}/Artifacts/New/New.mdai").is_file()
	assert planted["artifacts"] == {"copied": 3, "files": 4, "left_behind": []}

	assert steps == [("install_what_arrived_py_script", work_grove)]
	assert _git("branch", "--list", "work/*", root=grove) == ""
	assert _git("status", "--porcelain", root=grove) == ""
	assert _git("status", "--porcelain", root=work_grove) == ""
	assert _git("symbolic-ref", "--short", "HEAD", root=grove) == "dev"


def test_a_trial_planted_in_a_work_grove_takes_what_that_work_grove_holds(grove: Path, steps: list) -> None:
	plant_a_work_grove_py_module.plant("alpha", root=grove)
	piece = grove / ".worktrees/alpha"
	_write(piece / f"{_KEPT}/Piece.mdai", text="# Piece\n")
	_git("add", "-A", root=piece)
	_git("commit", "-q", "-m", "piece work", root=piece)
	_write(piece / f"{_KEPT}/Loose.mdai", text="# Loose\n")
	_write(piece / f"{_KEPT}/Artifacts/Note/Note.mdai", text="# Note\n\nChanged by the piece of work.\n")
	_write(piece / ".env", text="SECRET=2\n")

	planted = plant_a_work_grove_py_module.plant("beta", trial=True, root=piece / _KEPT)
	trial = grove.resolve() / ".worktrees/beta"

	assert planted["work_grove"] == str(trial)
	assert planted["source"] == str(piece.resolve())
	assert planted["started_from"] == _git("rev-parse", "work/alpha", root=grove)
	assert (trial / f"{_KEPT}/Piece.mdai").is_file()
	assert not (trial / f"{_KEPT}/Loose.mdai").exists()
	assert not (trial / f"{_FRESH}/Fresh.mdai").exists()
	assert (trial / f"{_KEPT}/Artifacts/Note/Note.mdai").read_text(encoding="utf-8") == "# Note\n"
	assert (trial / ".env").read_text(encoding="utf-8") == "SECRET=2\n"
	assert planted["artifacts"]["left_behind"] == []


# The disk was full before each setting had its copy.
def test_a_rerun_finishes_a_half_planted_trial_where_it_started(
	grove: Path, steps: list, monkeypatch: pytest.MonkeyPatch
) -> None:
	def full(source: Path, target: Path) -> None:
		raise OSError("No space left on device")

	started = _git("rev-parse", "dev", root=grove)
	with monkeypatch.context() as patch:
		patch.setattr(shutil, "copy2", full)
		with pytest.raises(RuntimeError, match="(?s)No space left.*half planted.*alpha --trial again finishes it"):
			plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)
	assert steps == []

	_write(grove / f"{_KEPT}/Later.mdai", text="# Later\n")
	_git("add", f"{_KEPT}/Later.mdai", root=grove)
	_git("commit", "-q", "-m", "later direct work", root=grove)

	planted = plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)
	assert planted["resumed"] is True
	assert planted["started_from"] == started
	assert not (grove / f".worktrees/alpha/{_KEPT}/Later.mdai").exists()


def test_a_trial_needs_no_staging_branch(grove: Path, steps: list) -> None:
	_git("branch", "-m", "staging", "trunk", root=grove)

	planted = plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)

	assert planted["started_from"] == _git("rev-parse", "dev", root=grove)
	assert planted["dev_branch_ahead_of_staging_branch"] is None


def test_a_name_holds_one_kind_of_work_grove(grove: Path, steps: list) -> None:
	plant_a_work_grove_py_module.plant("alpha", root=grove)
	plant_a_work_grove_py_module.plant("beta", trial=True, root=grove)
	steps.clear()

	with pytest.raises(RuntimeError, match="another `@Version Control Branch` than trial/alpha"):
		plant_a_work_grove_py_module.plant("alpha", trial=True, root=grove)
	with pytest.raises(RuntimeError, match="another `@Version Control Branch` than work/beta"):
		plant_a_work_grove_py_module.plant("beta", root=grove)
	assert steps == []


# A refresh changes the folder it runs in, so the name of any other folder stops it.
def test_a_refresh_runs_inside_the_work_grove_it_names(grove: Path, steps: list) -> None:
	work = Path(plant_a_work_grove_py_module.plant("alpha", root=grove)["work_grove"])
	note = f"{_KEPT}/Artifacts/Note/Note.mdai"
	_write(grove / note, text="updated")
	head = artifact_history_py_module.commit_paths([note], message="Update the note", root=grove)
	for name, root in (("alpha", grove), ("beta", work)):
		with pytest.raises(RuntimeError, match=f"inside the `@Work Grove` named {name}"):
			plant_a_work_grove_py_module.refresh_artifacts(name, root=root)
	refreshed = plant_a_work_grove_py_module.refresh_artifacts("alpha", root=work)
	assert refreshed == {"commit": head, "refreshed": [note], "kept": []}
	assert (work / note).read_text() == "updated"
