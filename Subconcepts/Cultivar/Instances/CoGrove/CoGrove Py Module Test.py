import subprocess
from pathlib import Path

import orchard_py_module
import pytest

import py_bootstrap
import cogrove_py_module
import dependency_py_module
import heading_hook_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The mill supplies a bakery. Its owner can check the relationship before
# the bakery has installed any tools.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_a_cultivar_declares_its_peer(bakery):
	with heading_hook_py_module.one_scan(shared_files=bakery, include_artifacts=False):
		peers, problems = cogrove_py_module.declared_peers()
	assert not problems
	assert peers["Bakery"] == {"Mill"}


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("listing", [
	"#### Mill", "#### `@Bakery`", "#### `@Mill`\n\n#### `@Mill`", "##### `@Mill`",
	"#### `@Mill`\n\nwords", "#### `@Mill - Floor`", "### `@Mill`", "",
])
def test_a_broken_list_names_the_bakery(bakery, listing):
	bakery[_SHOP] = bakery[_SHOP].replace(b"#### `@Mill`", listing.encode())
	with heading_hook_py_module.one_scan(shared_files=bakery, include_artifacts=False):
		_, problems = cogrove_py_module.declared_peers()
	assert problems and problems[0][0] == _SHOP


def test_an_unmoved_declaration_gives_its_owner_the_next_step(bakery):
	bakery[_SHOP] = b"# Bakery\n\n---\n\n## Uses\n\n### `@Mill`\n"
	with heading_hook_py_module.one_scan(shared_files=bakery, include_artifacts=False):
		_, problems = cogrove_py_module.declared_peers()
	assert problems[0][:2] == (_SHOP, 5)
	assert "Move Uses" in problems[0][2]


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The reader above exercises the syntax of the list.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_the_absent_mill_reaches_the_inspection_through_both_hooks(bakery):
	del bakery[_MILL]
	request = dependency_py_module.Inspection(root=py_bootstrap.GROVE_FOLDER_ROOT, environ={})
	with heading_hook_py_module.one_scan(shared_files=bakery, include_artifacts=False):
		dependency_py_module.manage(request)
	check, = [item for item in request.checks if item["name"] == "cultivars"]
	assert (check["name"], check["status"]) == ("cultivars", "fail")
	assert _SHOP in check["detail"] and "Mill" in check["detail"]


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_SHOP = "Subconcepts/Cultivar/Instances/Bakery/Bakery.mdai"
_MILL = "Subconcepts/Cultivar/Instances/Mill/Mill.mdai"


@pytest.fixture
def bakery():
	return {
		_SHOP: (
			"# Bakery\n\n---\n\n## Introduces `@CoGrove` Dependencies\n\n"
			"`@CoGrove - Provides a Heading Hook - Introduces CoGrove Dependencies`\n\n"
			"### `@Cultivar`s\n\n#### `@Mill`\n"
		).encode(),
		_MILL: b"# Mill\n",
		"Subconcepts/Cultivar/Instances/CoGrove/CoGrove.mdai": (
			b"# CoGrove\n\n---\n\n## Manages Dependencies\n\n"
			b"`@Dependency - Provides a Heading Hook - Manages Dependencies`\n\n---\n\n"
			b"## Provides a `@Heading Hook`\n\n### Introduces `@CoGrove` Dependencies\n"
		),
		"Subconcepts/Cultivar/Instances/CoGrove/Attributes/Codex/Instances/CoGrove Codex/Subconcepts/Concept/Instances/Dependency/Dependency.mdai":
			b"# Dependency\n\n---\n\n## Provides a `@Heading Hook`\n\n### Manages Dependencies\n",
	}


def _git(*args: str, root: Path) -> None:
	subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	)


def test_git_identity_fails_on_either_key_unset(tmp_path: Path, monkeypatch) -> None:
	# The identity of the `@Machine` itself is kept out of the test.
	for scope in ("GLOBAL", "SYSTEM"):
		monkeypatch.setenv(f"GIT_CONFIG_{scope}", str(tmp_path / "absent"))
	_git("init", "-q", root=tmp_path)
	result = cogrove_py_module._check_commit_identity(tmp_path)
	assert result[0] == "fail"
	assert "user.name and user.email unset" in result[1]
	_git("config", "user.name", "t", root=tmp_path)
	result = cogrove_py_module._check_commit_identity(tmp_path)
	assert result[0] == "fail"
	assert "user.email unset" in result[1]
	_git("config", "user.email", "t@t", root=tmp_path)
	assert cogrove_py_module._check_commit_identity(tmp_path)[0] == "ok"


def test_git_needs_a_repository_and_a_head(tmp_path: Path) -> None:
	assert cogrove_py_module._check_repository(tmp_path)[0] == "fail"
	_git("init", "-q", "--initial-branch=main", root=tmp_path)
	assert "no commit" in cogrove_py_module._check_repository(tmp_path)[1]
	_commit(tmp_path)
	_git("branch", "staging", root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=tmp_path)
	result = cogrove_py_module._check_repository(tmp_path)
	assert result[0] == "ok"
	assert result[1].endswith(" on dev")


def _commit(root: Path) -> None:
	(root / "file").write_text("", encoding="utf-8")
	_git("add", "file", root=root)
	_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "root", root=root)


# A `@Work Grove` whose `@Grove - Primary` was moved has a repository it cannot reach,
# and planting another `@Grove` would not bring it back.
def test_git_says_why_a_repository_cannot_be_read(tmp_path: Path) -> None:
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
	result = cogrove_py_module._check_repository(work_grove)
	assert result[0] == "fail"
	assert reason in result[1]
	assert "planted by" not in result[1]
	assert "\n" not in result[1]


def test_git_warns_of_each_version_control_branch_a_primary_grove_lacks_and_of_one_off_the_dev_branch(tmp_path: Path) -> None:
	_git("init", "-q", "--initial-branch=master", root=tmp_path)
	_commit(tmp_path)
	result = cogrove_py_module._check_repository(tmp_path)
	assert result[0] == "warn"
	assert "no `@Main Branch`" in result[1]
	assert "git branch -m <first branch> main" in result[1]
	assert "no `@Staging Branch`" in result[1]
	assert "git branch staging main" in result[1]
	assert "`@Grove` is on master, not on the `@Dev Branch`" in result[1]
	assert "git switch -c dev staging" in result[1]
	_git("branch", "-m", "master", "main", root=tmp_path)
	result = cogrove_py_module._check_repository(tmp_path)
	assert result[0] == "warn"
	assert "no `@Main Branch`" not in result[1]
	assert "no `@Staging Branch`" in result[1]
	assert "`@Grove` is on main, not on the `@Dev Branch`" in result[1]
	_git("branch", "staging", root=tmp_path)
	_git("branch", "dev", root=tmp_path)
	result = cogrove_py_module._check_repository(tmp_path)
	assert "no `@Staging Branch`" not in result[1]
	assert "(git switch dev)" in result[1]
	_git("switch", "-q", "--detach", root=tmp_path)
	assert "`@Grove` is on no `@Version Control Branch`" in cogrove_py_module._check_repository(tmp_path)[1]


def test_git_gives_a_clone_the_fetch_that_makes_each_version_control_branch_it_lacks(tmp_path: Path) -> None:
	remote = tmp_path / "remote"
	remote.mkdir()
	_git("init", "-q", "--initial-branch=main", root=remote)
	_commit(remote)
	_git("branch", "staging", root=remote)
	clone = tmp_path / "clone"
	_git("clone", "-q", "-b", "staging", str(remote), str(clone), root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=clone)
	result = cogrove_py_module._check_repository(clone)
	assert result[0] == "warn"
	assert "no `@Main Branch`" in result[1]
	assert "(git fetch origin main:main)" in result[1]
	assert "no `@Staging Branch`" not in result[1]
	_git("fetch", "-q", "origin", "main:main", root=clone)
	assert cogrove_py_module._check_repository(clone)[0] == "ok"
	# A clone onto the `@Main Branch` lacks the `@Staging Branch`, and is told the same way.
	other = tmp_path / "other"
	_git("clone", "-q", str(remote), str(other), root=tmp_path)
	_git("switch", "-q", "-c", "dev", root=other)
	assert "(git fetch origin staging:staging)" in cogrove_py_module._check_repository(other)[1]


def test_git_passes_a_heirloom_on_the_main_branch_or_the_staging_branch_and_never_on_the_dev_branch(tmp_path: Path) -> None:
	heirloom = orchard_py_module.heirloom_folder(tmp_path / "Orchard")
	planted = orchard_py_module.groves_folder(tmp_path / "Orchard") / "Sandbox"
	for folder in (heirloom, planted):
		folder.mkdir(parents=True)
		_git("init", "-q", "--initial-branch=main", root=folder)
		_commit(folder)
	# An `@Heirloom` left as cloned has the `@Heirloom - Channel`, and needs no other `@Version Control Branch`.
	result = cogrove_py_module._check_repository(heirloom)
	assert result[0] == "ok"
	assert result[1].endswith(" on main")
	assert "`@Grove` is on main, not on the `@Dev Branch`" in cogrove_py_module._check_repository(planted)[1]
	_git("switch", "-q", "-c", "staging", root=heirloom)
	result = cogrove_py_module._check_repository(heirloom)
	assert result[0] == "ok"
	assert result[1].endswith(" on staging")
	_git("switch", "-q", "-c", "dev", root=heirloom)
	result = cogrove_py_module._check_repository(heirloom)
	assert result[0] == "warn"
	assert "`@Heirloom` is on dev, not on the `@Main Branch` or the `@Staging Branch`" in result[1]
	_git("switch", "-q", "--detach", root=heirloom)
	assert "`@Heirloom` is on no `@Version Control Branch`" in cogrove_py_module._check_repository(heirloom)[1]


def test_git_holds_a_work_grove_to_the_staging_branch_alone(tmp_path: Path) -> None:
	grove = tmp_path / "Grove"
	grove.mkdir()
	_git("init", "-q", "--initial-branch=main", root=grove)
	_commit(grove)
	_git("branch", "staging", root=grove)
	_git("switch", "-q", "-c", "dev", root=grove)
	work_grove = grove / ".worktrees/alpha"
	_git("worktree", "add", "-q", "-b", "work/alpha", str(work_grove), "staging", root=grove)
	result = cogrove_py_module._check_repository(work_grove)
	assert result[0] == "ok"
	assert result[1].endswith(" on work/alpha")
	# Neither the `@Main Branch` nor the `@Dev Branch` is asked of it.
	_git("branch", "-m", "main", "trunk", root=grove)
	assert cogrove_py_module._check_repository(work_grove)[0] == "ok"
	_git("branch", "-m", "staging", "book", root=grove)
	result = cogrove_py_module._check_repository(work_grove)
	assert result[0] == "warn"
	assert result[1].startswith("no `@Staging Branch`")
	assert "no `@Main Branch`" not in result[1]
	assert "not on the `@Dev Branch`" not in result[1]
