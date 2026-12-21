import os
import subprocess
from pathlib import Path

import pytest

import artifact_history_py_module
import plant_a_work_grove_py_module
import retire_a_work_grove_py_module
import work_grove_py_module


_KEPT = "Subconcepts/Cultivar/Instances/Kept"
_DEEP = "Subconcepts/Cultivar/Instances/Kept/Subconcepts/" + "/".join(f"Level {n}" for n in range(12))
_FRESH = "Subconcepts/Cultivar/Instances/Fresh"
_NOTE = f"{_KEPT}/Artifacts/Note"
_CARD = f"{_DEEP}/Artifacts/Card"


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
	_git("init", "-q", "--initial-branch=main", root=root)
	_write(root / ".gitignore", text="**/Artifacts/\n.cache/\n/.worktrees/\nnode_modules/\n")
	_write(root / f"{_KEPT}/Kept.mdai", text="# Kept\n")
	_write(root / f"{_DEEP}/Level 11.mdai", text="# Level 11\n")
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", "base", root=root)
	_git("branch", "staging", root=root)
	_git("switch", "-q", "-c", "dev", root=root)

	_write(root / f"{_NOTE}/Note.mdai", text="# Note\n")
	_write(root / f"{_NOTE}/Assets/inner.txt", text="inner")
	_write(root / f"{_CARD}/Card.mdai", text="# Card\n")
	artifact_history_py_module.commit_paths(work_grove_py_module.artifact_files(root), message="Save the notes", root=root)
	monkeypatch.setattr(
		plant_a_work_grove_py_module.install_what_arrived_py_module, "install_what_arrived",
		lambda *, root: {"ok": True, "install_dependencies": {}, "check": {}},
	)
	plant_a_work_grove_py_module.plant("alpha", root=root)
	return root


def _work_grove(grove: Path) -> Path:
	return grove / ".worktrees/alpha"


def _commit_in(work_grove: Path, *, path: str) -> None:
	_write(work_grove / path, text=f"# {Path(path).stem}\n")
	_git("add", path, root=work_grove)
	_git("commit", "-q", "-m", f"add {path}", root=work_grove)


def _merge(grove: Path) -> None:
	# As `@Make a Landing` does: a merge commit on the `@Staging Branch`, with the tree of the `@Staging Changeset` itself.
	merge = _git(
		"commit-tree", "work/alpha^{tree}", "-p", "staging", "-p", "work/alpha", "-m", "work/alpha", root=grove
	).strip()
	_git("update-ref", "refs/heads/staging", merge, root=grove)


def test_the_listing_names_each_artifact_that_differs(grove: Path) -> None:
	work_grove = _work_grove(grove)
	(work_grove / f"{_NOTE}/Assets/inner.txt").write_text("INNER", encoding="utf-8")
	_write(work_grove / f"{_KEPT}/Artifacts/Added/Added.mdai", text="# Added\n")
	_write(grove / f"{_FRESH}/Artifacts/Behind/Behind.mdai", text="# Behind\n")

	listing = retire_a_work_grove_py_module.artifact_differences("alpha", root=grove)

	assert listing["status"] == "listed"
	assert listing["differences"] == [
		{"artifact": f"{_FRESH}/Artifacts/Behind", "differs": "primary_grove_only"},
		{"artifact": f"{_KEPT}/Artifacts/Added", "differs": "work_grove_only"},
		{
			"artifact": _NOTE,
			"differs": "changed",
			"files": [{"path": f"{_NOTE}/Assets/inner.txt", "differs": "changed"}],
		},
	]
	assert listing["settled"]
	assert work_grove.is_dir()


def test_contents_decide_and_timestamps_do_not(grove: Path) -> None:
	work_grove = _work_grove(grove)
	card = work_grove / f"{_CARD}/Card.mdai"
	stat = (grove / f"{_CARD}/Card.mdai").stat()
	card.write_text("# Kard\n", encoding="utf-8")
	os.utime(card, ns=(stat.st_atime_ns, stat.st_mtime_ns))
	assert [each["artifact"] for each in retire_a_work_grove_py_module.artifact_differences("alpha", root=grove)["differences"]] == [_CARD]

	card.write_text("# Card\n", encoding="utf-8")
	assert retire_a_work_grove_py_module.artifact_differences("alpha", root=grove)["differences"] == []
	assert retire_a_work_grove_py_module.artifact_differences("alpha", root=grove)["settled"] is None


def test_a_landed_clean_work_grove_is_retired_and_gone(grove: Path) -> None:
	_commit_in(_work_grove(grove), path=f"{_KEPT}/Done.mdai")
	_merge(grove)
	head = _git("rev-parse", "HEAD", root=grove)

	result = retire_a_work_grove_py_module.retire("alpha", root=grove)

	assert result["status"] == "retired"
	assert result["removed"] is True
	assert result["work_grove_branch_deleted"] == _git("rev-parse", "staging^2", root=grove)
	assert not _work_grove(grove).exists()
	assert ".worktrees/alpha" not in _git("worktree", "list", root=grove)
	assert _git("branch", "--list", "work/*", root=grove) == ""
	assert _git("rev-parse", "HEAD", root=grove) == head
	assert _git("status", "--porcelain", root=grove) == ""
	assert (grove / f"{_NOTE}/Assets/inner.txt").read_text(encoding="utf-8") == "inner"


def test_a_commit_the_staging_branch_lacks_is_refused(grove: Path) -> None:
	_commit_in(_work_grove(grove), path=f"{_KEPT}/Book.mdai")

	result = retire_a_work_grove_py_module.retire("alpha", root=grove)

	assert result["status"] == "not_landed"
	assert [commit["subject"] for commit in result["commits"]] == [f"add {_KEPT}/Book.mdai"]
	assert _work_grove(grove).is_dir()
	assert _git("branch", "--list", "work/alpha", root=grove)


def test_uncommitted_work_is_refused(grove: Path) -> None:
	_write(_work_grove(grove) / f"{_KEPT}/Loose.mdai", text="# Loose\n")

	result = retire_a_work_grove_py_module.retire("alpha", root=grove)

	assert result["status"] == "uncommitted"
	assert result["uncommitted"] == [f"{_KEPT}/Loose.mdai"]
	assert _work_grove(grove).is_dir()


def test_an_unsettled_artifact_stops_a_retire_until_passed_as_settled(grove: Path) -> None:
	work_grove = _work_grove(grove)
	_write(work_grove / f"{_CARD}/Card.mdai", text="# Card\n\nLeft out of the sync.\n")

	refused = retire_a_work_grove_py_module.retire("alpha", root=grove)
	assert refused["status"] == "unsettled"
	assert [each["artifact"] for each in refused["differences"]] == [_CARD]
	assert work_grove.is_dir()

	assert retire_a_work_grove_py_module.retire("alpha", settled="0" * 16, root=grove)["status"] == "unsettled"

	_write(work_grove / f"{_CARD}/Card.mdai", text="# Card\n\nEdited after the reading.\n")
	stale = retire_a_work_grove_py_module.retire("alpha", settled=refused["settled"], root=grove)
	assert stale["status"] == "unsettled"
	assert stale["reason"].startswith("The token passed is not this listing's")
	assert work_grove.is_dir()

	result = retire_a_work_grove_py_module.retire("alpha", settled=stale["settled"], root=grove)
	assert result["status"] == "retired"
	assert not work_grove.exists()
	assert "Left out" not in (grove / f"{_CARD}/Card.mdai").read_text(encoding="utf-8")


@pytest.mark.parametrize("kind", ["new", "edit", "remove"])
def test_a_failed_private_save_stops_retirement_even_when_the_copies_match(grove: Path, monkeypatch, kind) -> None:
	work = _work_grove(grove)
	path = f"{_NOTE}/Added.mdai" if kind == "new" else f"{_CARD}/Card.mdai"
	if kind == "remove":
		(work / path).unlink()
	else:
		_write(work / path, text="agreed change")
	before = artifact_history_py_module.snapshot(root=grove)
	changes = {path: None if kind == "remove" else (work / path).read_bytes()}

	def fail(*args, **kwargs):
		raise RuntimeError("private commit failed")

	with monkeypatch.context() as patch:
		patch.setattr(artifact_history_py_module, "commit_paths", fail)
		with pytest.raises(RuntimeError, match="private commit failed"):
			artifact_history_py_module.save_changes(changes, message="Take in the agreed change", root=grove)
	assert not retire_a_work_grove_py_module.artifact_differences("alpha", root=grove)["differences"]
	result = retire_a_work_grove_py_module.retire("alpha", root=grove)
	assert result["status"] == "private_changes"
	assert path in result["reason"] and work.is_dir()
	assert artifact_history_py_module.snapshot(root=grove) == before

	artifact_history_py_module.commit_paths([path], message="Take in the agreed change", root=grove)
	assert retire_a_work_grove_py_module.retire("alpha", root=grove)["status"] == "retired"
	assert artifact_history_py_module.snapshot(root=grove).read_bytes(path) == changes[path]


def test_a_primary_draft_outside_the_work_does_not_hold_it_back(grove: Path) -> None:
	card = grove / f"{_CARD}/Card.mdai"
	_write(card, text="an unrelated draft")
	listing = retire_a_work_grove_py_module.artifact_differences("alpha", root=grove)
	retired = retire_a_work_grove_py_module.retire("alpha", root=grove, settled=listing["settled"])
	assert retired["status"] == "retired"
	assert card.read_text() == "an unrelated draft"


def test_a_run_inside_the_work_grove_is_refused(grove: Path) -> None:
	result = retire_a_work_grove_py_module.retire("alpha", root=_work_grove(grove) / _KEPT)

	assert result["status"] == "inside"
	assert "pycli -C" in result["reason"]
	assert _work_grove(grove).is_dir()


def test_a_link_out_of_the_work_grove_holds_the_removal_back(grove: Path, tmp_path: Path) -> None:
	outside = tmp_path / "outside"
	outside.mkdir()
	(outside / "precious.txt").write_text("keep", encoding="utf-8")
	link = _work_grove(grove) / "node_modules/linked"
	link.parent.mkdir(parents=True)
	link.symlink_to(outside, target_is_directory=True)

	result = retire_a_work_grove_py_module.retire("alpha", root=grove)

	assert result["status"] == "linked"
	assert result["links"][0]["path"] == "node_modules/linked"
	assert (outside / "precious.txt").is_file()
	assert _work_grove(grove).is_dir()
	# The temp folder's cleanup must not follow the link either.
	link.unlink()


def test_a_link_to_a_file_outside_does_not_hold_the_removal_back(grove: Path, tmp_path: Path) -> None:
	outside = tmp_path / "python"
	outside.write_text("keep", encoding="utf-8")
	link = _work_grove(grove) / "node_modules/.bin/python"
	link.parent.mkdir(parents=True)
	link.symlink_to(outside)

	result = retire_a_work_grove_py_module.retire("alpha", root=grove)

	assert result["status"] == "retired"
	assert outside.read_text(encoding="utf-8") == "keep"
	assert not _work_grove(grove).exists()


def test_a_rerun_finishes_a_half_retire(grove: Path) -> None:
	_git("worktree", "remove", ".worktrees/alpha", root=grove)

	result = retire_a_work_grove_py_module.retire("alpha", root=grove)

	assert result["status"] == "retired"
	assert result["removed"] is False
	assert _git("branch", "--list", "work/*", root=grove) == ""


def test_a_folder_left_over_is_named_and_left_alone(grove: Path) -> None:
	_git("worktree", "remove", ".worktrees/alpha", root=grove)
	_write(_work_grove(grove) / "z/held.txt", text="held open")

	result = retire_a_work_grove_py_module.retire("alpha", root=grove)

	assert result["status"] == "leftover"
	assert result["leftover"] == ["z/held.txt"]
	assert (_work_grove(grove) / "z/held.txt").is_file()
	assert _git("branch", "--list", "work/*", root=grove) == ""


def test_what_is_not_a_work_grove_is_refused(grove: Path) -> None:
	with pytest.raises(retire_a_work_grove_py_module.RetireAWorkGroveError, match="not a `@Work Grove` name"):
		retire_a_work_grove_py_module.retire("Not A Slug", root=grove)
	with pytest.raises(retire_a_work_grove_py_module.RetireAWorkGroveError, match="no `@Work Grove` named beta"):
		retire_a_work_grove_py_module.retire("beta", root=grove)
	with pytest.raises(retire_a_work_grove_py_module.RetireAWorkGroveError, match="no `@Work Grove` at"):
		retire_a_work_grove_py_module.artifact_differences("beta", root=grove)


def _drop_snapshot(work: Path) -> None:
	# As a `@Work Grove` planted before it kept a snapshot.
	cache = artifact_history_py_module.snapshot_folder(root=work)
	for path in sorted(cache.rglob("*"), reverse=True):
		path.rmdir() if path.is_dir() else path.unlink()
	cache.rmdir()


def test_a_work_grove_without_a_snapshot_sends_each_difference_to_the_user(grove: Path) -> None:
	work = _work_grove(grove)
	_drop_snapshot(work)
	# A stale copy and a local edit look alike without a snapshot.
	_write(grove / f"{_CARD}/Card.mdai", text="committed since planting")
	artifact_history_py_module.commit_paths([f"{_CARD}/Card.mdai"], message="Update the card", root=grove)
	_write(work / f"{_NOTE}/Note.mdai", text="edited here")
	# A primary draft the copies do not match stays its author's.
	_write(grove / f"{_NOTE}/Assets/inner.txt", text="an unrelated draft")

	listing = retire_a_work_grove_py_module.artifact_differences("alpha", root=grove)
	assert "no private snapshot" in listing["no_snapshot"] and "`@The User`" in listing["no_snapshot"]
	unsettled = retire_a_work_grove_py_module.retire("alpha", root=grove)
	assert unsettled["status"] == "unsettled" and unsettled["no_snapshot"] == listing["no_snapshot"]

	retired = retire_a_work_grove_py_module.retire("alpha", root=grove, settled=listing["settled"])
	assert retired["status"] == "retired"
	assert (grove / f"{_CARD}/Card.mdai").read_text() == "committed since planting"
	assert (grove / f"{_NOTE}/Assets/inner.txt").read_text() == "an unrelated draft"


def test_without_a_snapshot_a_failed_save_still_stops_retirement(grove: Path) -> None:
	work = _work_grove(grove)
	_drop_snapshot(work)
	path = f"{_CARD}/Card.mdai"
	_write(work / path, text="agreed change")
	_write(grove / path, text="agreed change")
	result = retire_a_work_grove_py_module.retire("alpha", root=grove)
	assert result["status"] == "private_changes" and path in result["reason"]
	artifact_history_py_module.commit_paths([path], message="Take in the agreed change", root=grove)
	assert retire_a_work_grove_py_module.retire("alpha", root=grove)["status"] == "retired"


def test_the_private_changes_reason_names_every_path(grove: Path) -> None:
	work = _work_grove(grove)
	paths = [f"{_CARD}/Card.mdai", f"{_NOTE}/Note.mdai"]
	for path in paths:
		_write(work / path, text="agreed change")
		_write(grove / path, text="agreed change")
	result = retire_a_work_grove_py_module.retire("alpha", root=grove)
	assert result["status"] == "private_changes"
	assert all(path in result["reason"] for path in paths)
	assert "no_snapshot" not in retire_a_work_grove_py_module.artifact_differences("alpha", root=grove)
