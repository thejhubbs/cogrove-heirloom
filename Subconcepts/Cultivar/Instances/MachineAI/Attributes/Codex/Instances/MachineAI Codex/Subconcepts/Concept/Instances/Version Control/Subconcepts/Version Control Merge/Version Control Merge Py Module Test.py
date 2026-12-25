import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import version_control_merge_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Several writers keep their work in separate folders and exchange it
# through a local repository. No network service is needed.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# Two writers changed one plan, and the folder holds a note nobody has committed.
def test_a_conflict_is_previewed_settled_and_concluded_without_taking_other_work(grove: Path) -> None:
	head, incoming = _conflict(grove)
	assert version_control_merge_py_module.merge_blockers(incoming, head=head) == []
	_, conflicts = version_control_merge_py_module.preview_merge(head=head, commit=incoming)
	assert conflicts == ["plan"]
	assert not version_control_py_module.merge_in_progress()
	assert (grove / "plan").read_text(encoding="utf-8") == "mine"
	version_control_merge_py_module.begin_merge(incoming, expected=head)
	assert version_control_py_module.merging_commit() == incoming
	assert version_control_merge_py_module.conflicting_paths() == ["plan"]
	assert version_control_merge_py_module.unresolved_paths() == ["plan"]
	(grove / "plan").write_text("both", encoding="utf-8")
	assert version_control_merge_py_module.unresolved_paths() == []
	version_control_merge_py_module.finish_merge()
	merged = version_control_py_module.current_commit()
	for side in (head, incoming):
		assert version_control_py_module.is_ancestor(ancestor=side, descendant=merged)
	assert version_control_py_module.text_at("plan", commit=merged) == "both"
	assert version_control_py_module.text_at("note", commit=merged) == "start"
	assert version_control_py_module.uncommitted_paths() == ["note"]


def test_an_aborted_merge_leaves_the_folder_as_it_was(grove: Path) -> None:
	head, incoming = _conflict(grove)
	version_control_merge_py_module.begin_merge(incoming, expected=head)
	version_control_merge_py_module.abort_merge()
	assert not version_control_py_module.merge_in_progress()
	assert version_control_py_module.current_commit() == head
	assert (grove / "plan").read_text(encoding="utf-8") == "mine"
	assert not (grove / "arrived").exists()
	assert (grove / "note").read_text(encoding="utf-8") == "unfinished"


# One author removed a file the other edited. Both decisions stay open.
def test_a_resolution_can_keep_a_deletion_alongside_a_text_edit(grove: Path) -> None:
	_save(grove, files={"index": "old", "plan": "draft"})
	head, incoming = _two_writers(
		grove, ours={"index": None, "plan": "mine"}, theirs={"index": "theirs", "plan": "theirs"},
	)
	version_control_merge_py_module.begin_merge(incoming, expected=head)
	assert version_control_merge_py_module.conflicting_paths() == ["index", "plan"]
	assert version_control_merge_py_module.unresolved_paths() == ["plan"]
	assert (grove / "index").read_text(encoding="utf-8") == "theirs"
	(grove / "index").unlink()
	(grove / "plan").write_text("chosen", encoding="utf-8")
	version_control_merge_py_module.finish_merge()
	merged = version_control_py_module.current_commit()
	assert version_control_py_module.text_at("index", commit=merged) is None
	assert version_control_py_module.text_at("plan", commit=merged) == "chosen"
	assert version_control_py_module.uncommitted_paths() == []


def test_unfinished_work_a_merge_would_take_in_or_lose_is_named_first(grove: Path) -> None:
	head, incoming = _conflict(grove)
	(grove / "plan").write_text("half done", encoding="utf-8")
	_write(grove, rel="prepared")
	_git("add", "prepared", root=grove)
	assert version_control_merge_py_module.merge_blockers(incoming, head=head) == ["plan", "prepared"]


# An ignored file, a new one, an edit and a file prepared for a commit: no commit
# holds any of them, so a merge that wrote over one would lose it for good.
@pytest.mark.parametrize(
	("rel", "prepared"), [("ignored/key", False), ("new", False), ("plan", False), ("apart", True)]
)
def test_a_merge_never_opens_over_work_no_commit_holds(grove: Path, rel: str, prepared: bool) -> None:
	_save(grove, files={"plan": "draft"})
	head, incoming = _two_writers(
		grove, ours={"mine": "mine"}, theirs={"ignored/key": "theirs", "new": "theirs", "plan": "theirs"}
	)
	work = _write(grove, rel=rel)
	if prepared:
		_git("add", rel, root=grove)
	with pytest.raises(RuntimeError):
		version_control_merge_py_module.begin_merge(incoming, expected=head)
	assert not version_control_py_module.merge_in_progress()
	assert version_control_py_module.current_commit() == head
	assert work.read_text(encoding="utf-8") == "x"


# A file this side stopped tracking and now ignores stays where it is, since the
# merge has nothing to write there.
def test_an_ignored_file_out_of_the_way_holds_no_merge_back(grove: Path) -> None:
	_save(grove, files={"ignored/key": "shared"})
	head, incoming = _two_writers(grove, ours={"ignored/key": None}, theirs={"theirs": "theirs"})
	kept = _write(grove, rel="ignored/key")
	version_control_merge_py_module.begin_merge(incoming, expected=head)
	assert version_control_py_module.merging_commit() == incoming
	assert kept.read_text(encoding="utf-8") == "x"


# A reviewer can read an id out in short. A name can move after the review.
def test_a_merge_opens_from_a_short_id_and_never_from_a_name(grove: Path) -> None:
	head, incoming = _two_writers(grove, ours={"mine": "mine"}, theirs={"theirs": "theirs"})
	with pytest.raises(ValueError):
		version_control_merge_py_module.begin_merge("theirs", expected=head)
	assert not version_control_py_module.merge_in_progress()
	version_control_merge_py_module.begin_merge(incoming[:10].upper(), expected=head)
	assert version_control_py_module.merging_commit() == incoming


def test_a_merge_reviewed_before_another_commit_is_refused(grove: Path) -> None:
	head, incoming = _two_writers(grove, ours={"mine": "mine"}, theirs={"theirs": "theirs"})
	_commit(grove, message="another writer's")
	with pytest.raises(RuntimeError, match="moved"):
		version_control_merge_py_module.begin_merge(incoming, expected=head)
	assert not version_control_py_module.merge_in_progress()


def test_a_request_to_advance_to_an_older_version_fails(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	current = _commit(grove, message="another")
	with pytest.raises(RuntimeError):
		version_control_merge_py_module.fast_forward(first, expected=current)
	assert version_control_py_module.current_commit() == current


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _write(root: Path, *, rel: str) -> Path:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text("x", encoding="utf-8")
	return path


def _commit(root: Path, *, message: str) -> str:
	_git("commit", "-q", "--allow-empty", "-m", message, root=root)
	return _git("rev-parse", "HEAD", root=root).strip()


def _save(root: Path, *, files: dict[str, str | None]) -> str:
	# Each file as its writer leaves it, with `None` for one they delete.
	for rel, text in files.items():
		path = root / rel
		if text is None:
			path.unlink()
		else:
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_text(text, encoding="utf-8")
	_git("add", "--all", "--force", "--", *files, root=root)
	return _commit(root, message="saved")


def _two_writers(
	root: Path, *, ours: dict[str, str | None], theirs: dict[str, str | None]
) -> tuple[str, str]:
	# Two lines of work from one commit, with the folder open on the first. The
	# other is named `theirs`.
	_git("switch", "-q", "-c", "theirs", root=root)
	incoming = _save(root, files=theirs)
	_git("switch", "-q", "-", root=root)
	return _save(root, files=ours), incoming


def _conflict(root: Path) -> tuple[str, str]:
	_save(root, files={"plan": "draft", "note": "start"})
	commits = _two_writers(root, ours={"plan": "mine"}, theirs={"plan": "theirs", "arrived": "new"})
	(root / "note").write_text("unfinished", encoding="utf-8")
	return commits


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	_git("init", "-q", root=tmp_path)
	(tmp_path / ".gitignore").write_text("ignored/\n", encoding="utf-8")
	_git("add", ".gitignore", root=tmp_path)
	_git("commit", "-q", "-m", "root", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	return tmp_path
