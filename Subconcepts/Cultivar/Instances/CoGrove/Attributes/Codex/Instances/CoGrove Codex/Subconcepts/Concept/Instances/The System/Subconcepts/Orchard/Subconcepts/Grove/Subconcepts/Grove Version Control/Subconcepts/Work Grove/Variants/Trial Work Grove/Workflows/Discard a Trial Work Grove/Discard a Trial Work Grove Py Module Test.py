import subprocess
from pathlib import Path

import pytest

import discard_a_trial_work_grove_py_module
import plant_a_work_grove_py_module
import retire_a_work_grove_py_module


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_KEPT = "Subconcepts/Cultivar/Instances/Kept"
_NOTE = f"{_KEPT}/Artifacts/Note"


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args], check=True, capture_output=True, text=True
	).stdout.strip()


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")


# A `@Grove` on the `@Dev Branch`, one commit ahead of the `@Staging Branch`, with an
# `@Artifact`, the `@Trial Work Grove` `alpha`, planted from the `@Dev Branch`, and the
# `@Work Grove` `beta`, for one piece of work.
@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root = tmp_path / "grove"
	root.mkdir()
	_git("init", "-q", "--initial-branch=main", root=root)
	_write(root / ".gitignore", text="**/Artifacts/\n/.worktrees/\nnode_modules/\n")
	_write(root / f"{_KEPT}/Kept.mdai", text="# Kept\n")
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", "base", root=root)
	_git("branch", "staging", root=root)
	_git("switch", "-q", "-c", "dev", root=root)
	_write(root / f"{_KEPT}/Direct.mdai", text="# Direct\n")
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", "direct work", root=root)

	_write(root / f"{_NOTE}/Note.mdai", text="# Note\n")
	_git("worktree", "add", "-q", "-b", "trial/alpha", ".worktrees/alpha", "dev", root=root)
	_write(root / f".worktrees/alpha/{_NOTE}/Note.mdai", text="# Note\n")
	_git("worktree", "add", "-q", "-b", "work/beta", ".worktrees/beta", "staging", root=root)
	return root


def _trial(grove: Path) -> Path:
	return grove / ".worktrees/alpha"


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# We can discard a trial.
def test_a_trial_is_discarded(grove: Path) -> None:
	assert discard_a_trial_work_grove_py_module.discard("alpha", root=grove)["status"] == "discarded"


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# discard
#
# An `@Agent` discards its trial...


# ...and the folder and the `@Trial Work Grove - Branch` are gone, with the `@Grove - Primary` as it was.
def test_a_discard_removes_the_folder_and_the_trial_work_grove_branch(grove: Path) -> None:
	head = _git("rev-parse", "HEAD", root=grove)
	held = _git("rev-parse", "trial/alpha", root=grove)

	result = discard_a_trial_work_grove_py_module.discard("alpha", root=grove)

	assert result == {
		"name": "alpha",
		"trial_work_grove_branch": "trial/alpha",
		"work_grove": str(_trial(grove).resolve()),
		"primary_grove_folder": str(grove.resolve()),
		"ok": True,
		"status": "discarded",
		"removed": True,
		"trial_work_grove_branch_deleted": held,
	}
	assert not _trial(grove).exists()
	assert ".worktrees/alpha" not in _git("worktree", "list", root=grove)
	assert _git("branch", "--list", "trial/*", root=grove) == ""
	assert _git("rev-parse", "HEAD", root=grove) == head
	assert _git("status", "--porcelain", root=grove) == ""


#     ...Though it broke the trial: a tracked file deleted, a commit made,
#     a file left uncommitted, and an Artifact edited.
def test_a_broken_trial_is_discarded_whole(grove: Path) -> None:
	trial = _trial(grove)
	(trial / f"{_KEPT}/Kept.mdai").unlink()
	_write(trial / f"{_KEPT}/Tried.mdai", text="# Tried\n")
	_git("add", f"{_KEPT}/Tried.mdai", root=trial)
	_git("commit", "-q", "-m", "tried", root=trial)
	_write(trial / f"{_KEPT}/Loose.mdai", text="# Loose\n")
	_write(trial / f"{_NOTE}/Note.mdai", text="# Note\n\nBroken on purpose.\n")
	tried = _git("rev-parse", "trial/alpha", root=grove)

	result = discard_a_trial_work_grove_py_module.discard("alpha", root=grove)

	assert result["status"] == "discarded"
	assert result["trial_work_grove_branch_deleted"] == tried
	assert not trial.exists()
	assert _git("branch", "--list", "trial/*", root=grove) == ""
	assert _git("status", "--porcelain", root=grove) == ""
	assert (grove / f"{_NOTE}/Note.mdai").read_text(encoding="utf-8") == "# Note\n"
	assert (grove / f"{_KEPT}/Kept.mdai").is_file()


#     ...After an earlier discard stopped once the folder was gone.
def test_a_rerun_finishes_a_half_discard(grove: Path) -> None:
	_git("worktree", "remove", "--force", ".worktrees/alpha", root=grove)

	result = discard_a_trial_work_grove_py_module.discard("alpha", root=grove)

	assert result["status"] == "discarded"
	assert result["removed"] is False
	assert _git("branch", "--list", "trial/*", root=grove) == ""


#     ...And a link to a file outside the trial does not hold it back.
def test_a_link_to_a_file_outside_does_not_hold_the_discard_back(grove: Path, tmp_path: Path) -> None:
	outside = tmp_path / "python"
	outside.write_text("keep", encoding="utf-8")
	link = _trial(grove) / "node_modules/.bin/python"
	link.parent.mkdir(parents=True)
	link.symlink_to(outside)

	assert discard_a_trial_work_grove_py_module.discard("alpha", root=grove)["status"] == "discarded"
	assert outside.read_text(encoding="utf-8") == "keep"
	assert not _trial(grove).exists()


#     ...But the trial holds a link to a folder outside it.
def test_a_link_out_of_the_trial_holds_the_discard_back(grove: Path, tmp_path: Path) -> None:
	outside = tmp_path / "outside"
	outside.mkdir()
	(outside / "precious.txt").write_text("keep", encoding="utf-8")
	link = _trial(grove) / "node_modules/linked"
	link.parent.mkdir(parents=True)
	link.symlink_to(outside, target_is_directory=True)

	result = discard_a_trial_work_grove_py_module.discard("alpha", root=grove)

	assert result["status"] == "linked"
	assert result["links"][0]["path"] == "node_modules/linked"
	assert (outside / "precious.txt").is_file()
	assert _trial(grove).is_dir()
	# The temp folder's cleanup must not follow the link either.
	link.unlink()


#     ...But the run is inside the trial.
def test_a_run_inside_the_trial_is_refused(grove: Path) -> None:
	result = discard_a_trial_work_grove_py_module.discard("alpha", root=_trial(grove) / _KEPT)

	assert result["status"] == "inside"
	assert "pycli -C" in result["reason"]
	assert _trial(grove).is_dir()


#     ...But a process kept a file open, and git left it behind.
def test_a_folder_left_over_is_named_and_left_alone(grove: Path) -> None:
	_git("worktree", "remove", "--force", ".worktrees/alpha", root=grove)
	_write(_trial(grove) / "z/held.txt", text="held open")

	result = discard_a_trial_work_grove_py_module.discard("alpha", root=grove)

	assert result["status"] == "leftover"
	assert result["leftover"] == ["z/held.txt"]
	assert (_trial(grove) / "z/held.txt").is_file()
	assert _git("branch", "--list", "trial/*", root=grove) == ""


#     ...But the name is that of a `@Work Grove` for one piece of work.
def test_a_work_grove_that_is_no_trial_is_left_alone(grove: Path) -> None:
	with pytest.raises(discard_a_trial_work_grove_py_module.DiscardATrialWorkGroveError, match="work/beta, which is no trial"):
		discard_a_trial_work_grove_py_module.discard("beta", root=grove)

	assert (grove / ".worktrees/beta").is_dir()
	assert _git("branch", "--list", "work/beta", root=grove)


#     ...But the name is none a `@Work Grove` can take, or names nothing.
def test_what_is_not_a_trial_is_refused(grove: Path) -> None:
	with pytest.raises(discard_a_trial_work_grove_py_module.DiscardATrialWorkGroveError, match="not a `@Work Grove` name"):
		discard_a_trial_work_grove_py_module.discard("Not A Slug", root=grove)
	with pytest.raises(discard_a_trial_work_grove_py_module.DiscardATrialWorkGroveError, match="no `@Trial Work Grove` named gamma"):
		discard_a_trial_work_grove_py_module.discard("gamma", root=grove)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None. Each internal is reached through `discard` above.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# A trial moves through each `@Workflow` of `@Work Grove`...


# ...Planted by `@Plant a Work Grove`, it is the trial a discard removes.
def test_a_planted_trial_is_discarded(grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(plant_a_work_grove_py_module.install_what_arrived_py_module.create_a_grove_py_module, "run_py_script", lambda name, *, root, args=(), python=None: {})
	planted = plant_a_work_grove_py_module.plant("gamma", trial=True, root=grove)

	result = discard_a_trial_work_grove_py_module.discard("gamma", root=grove)

	assert result["status"] == "discarded"
	assert result["trial_work_grove_branch"] == planted["work_grove_branch"]
	assert result["trial_work_grove_branch_deleted"] == planted["started_from"]
	assert not Path(planted["work_grove"]).exists()


# ...Passed to `@Retire a Work Grove`, it is left alone.
def test_a_retire_leaves_a_trial_alone(grove: Path) -> None:
	with pytest.raises(retire_a_work_grove_py_module.RetireAWorkGroveError, match="another `@Version Control Branch` than work/alpha"):
		retire_a_work_grove_py_module.retire("alpha", root=grove)

	assert _trial(grove).is_dir()
	assert _git("branch", "--list", "trial/alpha", root=grove)
