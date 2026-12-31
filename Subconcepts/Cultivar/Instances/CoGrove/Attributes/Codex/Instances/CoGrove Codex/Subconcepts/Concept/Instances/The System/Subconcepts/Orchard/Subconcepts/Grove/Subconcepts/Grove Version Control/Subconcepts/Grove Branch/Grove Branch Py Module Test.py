import subprocess
from pathlib import Path

import pytest

import grove_branch_py_module
import orchard_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A bakery keeps its recipes in a Grove. One cook writes new ones there, a second
# cloned it, and a third took a side folder for a single cake.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The first cook opens the recipes where new ones are written.
def test_a_grove_on_the_dev_branch_has_what_it_needs(tmp_path: Path) -> None:
	_git("init", "-q", "--initial-branch=main", root=tmp_path)
	_commit(tmp_path)
	_git("branch", "staging", root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=tmp_path)
	result = grove_branch_py_module.check_repository(tmp_path)
	assert result[0] == "ok"
	assert result[1].endswith(" on dev")


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# But the folder on the counter has kept no recipe yet.
def test_a_folder_needs_a_repository_with_a_commit(tmp_path: Path) -> None:
	assert grove_branch_py_module.check_repository(tmp_path)[0] == "fail"
	_git("init", "-q", root=tmp_path)
	status, detail = grove_branch_py_module.check_repository(tmp_path)
	assert status == "fail" and "no commit" in detail


# But the folder lies on somebody else's shelf, and the history found there is not the bakery's.
def test_a_folder_inside_another_repository_is_no_grove(tmp_path: Path) -> None:
	_git("init", "-q", "--initial-branch=main", root=tmp_path)
	_commit(tmp_path)
	recipes = tmp_path / "recipes"
	recipes.mkdir()
	status, detail = grove_branch_py_module.check_repository(recipes)
	assert status == "fail" and "No `@Version Control Repository` here" in detail


# But the bakery's folder was renamed, so the side folder points at nothing, and
# planting another Grove would not bring it back.
def test_a_repository_out_of_reach_gives_the_reason(tmp_path: Path) -> None:
	grove = tmp_path / "Grove"
	grove.mkdir()
	_git("init", "-q", "--initial-branch=staging", root=grove)
	_commit(grove)
	work_grove = tmp_path / "alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), root=grove)
	grove.rename(tmp_path / "Renamed")
	# Git can name either the missing folder or the file that points to it.
	with pytest.raises(subprocess.CalledProcessError) as failure:
		_git("rev-parse", "--show-toplevel", root=work_grove)
	reason = " ".join(failure.value.stderr.split())
	assert reason
	result = grove_branch_py_module.check_repository(work_grove)
	assert result[0] == "fail"
	assert reason in result[1]
	assert "planted by" not in result[1]
	assert "\n" not in result[1]


# But the recipes came from an older shelf, on a branch of another name.
def test_a_primary_grove_hears_of_each_branch_it_lacks_and_of_being_off_the_dev_branch(tmp_path: Path) -> None:
	_git("init", "-q", "--initial-branch=master", root=tmp_path)
	_commit(tmp_path)
	result = grove_branch_py_module.check_repository(tmp_path)
	assert result[0] == "warn"
	assert "no `@Main Branch`" in result[1]
	assert "git branch -m <first branch> main" in result[1]
	assert "no `@Staging Branch`" in result[1]
	assert "git branch staging main" in result[1]
	assert "`@Grove` is on master, not on the `@Dev Branch`" in result[1]
	assert "git switch -c dev staging" in result[1]
	_git("branch", "-m", "master", "main", root=tmp_path)
	result = grove_branch_py_module.check_repository(tmp_path)
	assert result[0] == "warn"
	assert "no `@Main Branch`" not in result[1]
	assert "no `@Staging Branch`" in result[1]
	assert "`@Grove` is on main, not on the `@Dev Branch`" in result[1]
	_git("branch", "staging", root=tmp_path)
	_git("branch", "dev", root=tmp_path)
	result = grove_branch_py_module.check_repository(tmp_path)
	assert "no `@Staging Branch`" not in result[1]
	assert "(git switch dev)" in result[1]
	_git("switch", "-q", "--detach", root=tmp_path)
	assert "`@Grove` is on no `@Version Control Branch`" in grove_branch_py_module.check_repository(tmp_path)[1]


# But the second cook's clone brought only the branch it was made from.
def test_a_clone_is_given_the_fetch_for_each_branch_it_lacks(tmp_path: Path) -> None:
	remote = tmp_path / "remote"
	remote.mkdir()
	_git("init", "-q", "--initial-branch=main", root=remote)
	_commit(remote)
	_git("branch", "staging", root=remote)
	clone = tmp_path / "clone"
	_git("clone", "-q", "-b", "staging", str(remote), str(clone), root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=clone)
	result = grove_branch_py_module.check_repository(clone)
	assert result[0] == "warn"
	assert "no `@Main Branch`" in result[1]
	assert "(git fetch origin main:main)" in result[1]
	assert "no `@Staging Branch`" not in result[1]
	_git("fetch", "-q", "origin", "main:main", root=clone)
	assert grove_branch_py_module.check_repository(clone)[0] == "ok"
	# A clone onto the `@Main Branch` lacks the `@Staging Branch`, and is told the same way.
	other = tmp_path / "other"
	_git("clone", "-q", str(remote), str(other), root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=other)
	assert "(git fetch origin staging:staging)" in grove_branch_py_module.check_repository(other)[1]


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The public check gives every instruction for a branch that is missing.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The book the bakery was planted from stays as it was published.
def test_an_heirloom_belongs_on_the_main_branch_or_the_staging_branch(tmp_path: Path) -> None:
	heirloom = orchard_py_module.heirloom_folder(tmp_path / "Orchard")
	planted = orchard_py_module.groves_folder(tmp_path / "Orchard") / "Sandbox"
	for folder in (heirloom, planted):
		folder.mkdir(parents=True)
		_git("init", "-q", "--initial-branch=main", root=folder)
		_commit(folder)
	# An `@Heirloom` left as cloned has the `@Heirloom - Channel`, and needs no other `@Version Control Branch`.
	result = grove_branch_py_module.check_repository(heirloom)
	assert result[0] == "ok"
	assert result[1].endswith(" on main")
	assert "`@Grove` is on main, not on the `@Dev Branch`" in grove_branch_py_module.check_repository(planted)[1]
	_git("switch", "-q", "-c", "staging", root=heirloom)
	result = grove_branch_py_module.check_repository(heirloom)
	assert result[0] == "ok"
	assert result[1].endswith(" on staging")
	_git("switch", "-q", "-c", "dev", root=heirloom)
	result = grove_branch_py_module.check_repository(heirloom)
	assert result[0] == "warn"
	assert "`@Heirloom` is on dev, not on the `@Main Branch` or the `@Staging Branch`" in result[1]
	_git("switch", "-q", "--detach", root=heirloom)
	assert "`@Heirloom` is on no `@Version Control Branch`" in grove_branch_py_module.check_repository(heirloom)[1]
	# A `@Work Grove` of the `@Heirloom` is asked for the `@Staging Branch` like any other.
	_git("worktree", "add", "-q", "-b", "work/alpha", str(heirloom / ".worktrees/alpha"), root=heirloom)
	assert grove_branch_py_module.check_repository(heirloom / ".worktrees/alpha")[0] == "ok"


# The third cook's side folder starts from the shared recipes and asks for nothing else.
def test_a_work_grove_needs_the_staging_branch_alone(tmp_path: Path) -> None:
	grove = tmp_path / "Grove"
	grove.mkdir()
	_git("init", "-q", "--initial-branch=main", root=grove)
	_commit(grove)
	_git("branch", "staging", root=grove)
	_git("switch", "-q", "-c", "dev", root=grove)
	work_grove = grove / ".worktrees/alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	result = grove_branch_py_module.check_repository(work_grove)
	assert result[0] == "ok"
	assert result[1].endswith(" on work/alpha")
	# Neither the `@Main Branch` nor the `@Dev Branch` is asked of it.
	_git("branch", "-m", "main", "trunk", root=grove)
	assert grove_branch_py_module.check_repository(work_grove)[0] == "ok"
	_git("branch", "-m", "staging", "book", root=grove)
	result = grove_branch_py_module.check_repository(work_grove)
	assert result[0] == "warn"
	assert result[1].startswith("no `@Staging Branch`")
	assert "no `@Main Branch`" not in result[1]
	assert "not on the `@Dev Branch`" not in result[1]


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _git(*args: str, root: Path) -> None:
	subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	)


def _commit(root: Path) -> None:
	(root / "file").write_text("", encoding="utf-8")
	_git("add", "file", root=root)
	_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "root", root=root)
