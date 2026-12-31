import json
import shutil
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import artifact_history_py_module
import artifact_history_py_script
import py_lib_py_module
import system_probe_py_module


_NOTE = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/Note.mdai"
_OTHER = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Other/Other.mdai"
_PROMISE_FACET = "Subconcepts/Cultivar/Instances/P/Thing/Thing.mdai"
_HOUSE = "Artifacts/House Copy/House Copy.mdai"
# For work that no commit holds yet.
_AHEAD = "Subconcepts/Cultivar/Instances/Q/Artifacts/Plan"


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args], check=True, capture_output=True, text=True
	).stdout


def _history(*args: str, root: Path) -> str:
	return _git(f"--git-dir={root / '.git' / 'artifacts'}", f"--work-tree={root}", *args, root=root)


def _write(root: Path, *, rel: str, text: str = "x") -> Path:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	return path


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	_git("init", "-q", "--initial-branch=dev", root=tmp_path)
	(tmp_path / ".gitignore").write_text("**/Artifacts/\n", encoding="utf-8")
	_write(tmp_path, rel=_PROMISE_FACET)
	_git("add", ".", root=tmp_path)
	_git("commit", "-q", "-m", "root", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	return tmp_path


# An assistant gets a folder of their own, with the settings the shop has committed.
@pytest.fixture
def work(grove: Path) -> Path:
	settings = dict.fromkeys((_HOUSE, _NOTE, _OTHER, f"{_AHEAD}/Plan.mdai"), b"one")
	artifact_history_py_module.save_changes(settings, message="Settings of the shop")
	folder = grove / ".worktrees/assistant"
	_open(folder, source=grove)
	return folder


def _open(folder: Path, *, source: Path) -> dict:
	start = _git("rev-parse", "HEAD", root=source).strip()
	if not folder.exists():
		_git("worktree", "add", "-q", "--detach", str(folder), start, root=source)
	return artifact_history_py_module.take_snapshot(folder, source=source, commit=start)


def test_the_first_commit_creates_the_history_inside_the_git_folder(grove: Path) -> None:
	_write(grove, rel=_NOTE)
	head = artifact_history_py_module.commit_paths([_NOTE], message="note")
	assert head is not None
	assert artifact_history_py_module.history_folder() == (grove / ".git" / "artifacts").resolve()
	assert _history("ls-files", root=grove).split() == [_NOTE]
	assert _history("log", "--format=%s", root=grove).strip() == "note"
	# The `@Grove` itself is left as it was.
	assert _git("status", "--porcelain", root=grove) == ""
	assert _NOTE not in _git("log", "--name-only", "--format=", root=grove)


def test_a_clone_can_take_the_artifacts_separately_and_edit_its_own_copy(
	grove: Path, tmp_path_factory: pytest.TempPathFactory,
) -> None:
	shared = _git("rev-parse", "HEAD", root=grove)
	first = artifact_history_py_module.save_changes({_NOTE: b"one"}, message="first")
	second = artifact_history_py_module.save_changes({_NOTE: b"two"}, message="second")
	copy = tmp_path_factory.mktemp("another-grove")
	_git("clone", "--no-local", "--", str(grove), str(copy), root=grove)
	assert artifact_history_py_module.snapshot(root=copy).paths() == []
	assert not (copy / _NOTE).exists()

	# `@Git - From a Terminal - Bring a Separate History`. The bare copy
	# supplies the committed view before a writer can use the working files.
	source = artifact_history_py_module.history_folder()
	_git("clone", "--bare", "--no-local", "--", str(source), ".git/artifacts", root=copy)
	view = artifact_history_py_module.snapshot(root=copy)
	assert view.commit == second and view.read_bytes(_NOTE) == b"two"
	assert artifact_history_py_module.snapshot(root=copy, commit=first).read_bytes(_NOTE) == b"one"
	_history("read-tree", "HEAD", root=copy)
	with pytest.raises(RuntimeError, match=_NOTE):
		artifact_history_py_module.check_clean([_NOTE], root=copy)
	_history("checkout-index", "--all", "--index", root=copy)
	artifact_history_py_module.check_clean([_NOTE], root=copy)

	changed = artifact_history_py_module.save_changes({_NOTE: b"three"}, message="edit", root=copy)
	assert changed and changed != second
	assert _git("rev-parse", "HEAD", root=copy) == shared
	assert artifact_history_py_module.snapshot(root=copy).read_bytes(_NOTE) == b"three"
	assert artifact_history_py_module.snapshot().commit == second
	assert (grove / _NOTE).read_bytes() == b"two"


def test_a_path_that_is_not_an_artifact_is_left_out(grove: Path) -> None:
	_write(grove, rel=_NOTE)
	artifact_history_py_module.commit_paths([_PROMISE_FACET, _NOTE], message="both")
	assert _history("ls-files", root=grove).split() == [_NOTE]


def test_an_unchanged_artifact_makes_no_commit(grove: Path) -> None:
	_write(grove, rel=_NOTE)
	first = artifact_history_py_module.commit_paths([_NOTE], message="note")
	assert artifact_history_py_module.commit_paths([_NOTE], message="again") == first


def test_a_deleted_artifact_commits_its_removal(grove: Path) -> None:
	note = _write(grove, rel=_NOTE)
	artifact_history_py_module.commit_paths([_NOTE], message="note")
	note.unlink()
	artifact_history_py_module.commit_paths([_NOTE], message="gone")
	assert _history("ls-files", root=grove) == ""
	assert _history("log", "-1", "--format=%s", root=grove).strip() == "gone"


@pytest.mark.parametrize("rename", [False, True])
def test_an_explicit_submission_keeps_a_staged_removal_or_rename(grove: Path, rename: bool) -> None:
	note = _write(grove, rel=_NOTE, text="original")
	first = artifact_history_py_module.commit_paths([_NOTE], message="note")
	paths = [_NOTE]
	if rename:
		(grove / _OTHER).parent.mkdir()
		note.rename(grove / _OTHER)
		paths.append(_OTHER)
	else:
		note.unlink()
	_history("add", "-f", "-A", "--", *paths, root=grove)
	report = artifact_history_py_module.after_writeset(paths, message="remove or rename")
	view = artifact_history_py_module.snapshot()
	assert report == {"paths": paths, "committed": view.commit}
	assert view.commit != first
	assert view.read_bytes(_NOTE) is None
	assert view.read_bytes(_OTHER) == (b"original" if rename else None)
	assert not _history("diff", "--cached", "--name-only", root=grove)


def test_a_gone_path_never_tracked_is_skipped(grove: Path) -> None:
	assert artifact_history_py_module.commit_paths([_NOTE], message="nothing") is None


def test_a_folder_commits_every_file_under_it(grove: Path) -> None:
	_write(grove, rel=_NOTE)
	_write(grove, rel="Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/part.txt")
	artifact_history_py_module.commit_paths(["Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note"], message="folder")
	assert sorted(_history("ls-files", root=grove).split()) == sorted(
		[_NOTE, "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/part.txt"]
	)


def test_a_commit_takes_only_its_own_paths(grove: Path) -> None:
	_write(grove, rel=_NOTE)
	_write(grove, rel=_OTHER)
	artifact_history_py_module.commit_paths([_NOTE], message="note")
	# Another run's path waiting in the index stays out of this commit.
	_history("add", "--force", _OTHER, root=grove)
	_write(grove, rel=_NOTE, text="edited")
	artifact_history_py_module.commit_paths([_NOTE], message="edit")
	assert _history("show", "--name-only", "--format=", "HEAD", root=grove).split() == [_NOTE]


def test_snapshot_uses_one_commit_for_names_and_contents(grove: Path, capsys) -> None:
	first = artifact_history_py_module.save_changes({_NOTE: b"one"}, message="first")
	with artifact_history_py_module.one_snapshot():
		view = artifact_history_py_module.snapshot()
		next_commit = artifact_history_py_module.save_changes(
			{_NOTE: None, _OTHER: b"two"}, message="rename", expected=view
		)
		with artifact_history_py_module.one_snapshot():
			assert artifact_history_py_module.snapshot() is view
			assert view.paths() == [_NOTE]
			assert view.read_text(_NOTE) == "one"
			assert view.read_bytes(_OTHER) is None
	assert artifact_history_py_module.snapshot().paths() == [_OTHER]
	assert artifact_history_py_script.main(["--list"]) == 0
	assert json.loads(capsys.readouterr().out) == {"paths": [_OTHER], "committed": next_commit}
	assert artifact_history_py_script.main(["--path", _NOTE, "--read", "--commit", first]) == 0
	assert json.loads(capsys.readouterr().out) == {"path": _NOTE, "text": "one", "committed": first}
	assert not (grove / _NOTE).exists()


def test_no_history_leaves_the_draft_unserved_and_unmodified(grove: Path, capsys) -> None:
	_write(grove, rel=_NOTE, text="draft")
	assert artifact_history_py_script.main(["--path", _NOTE, "--read"]) == 0
	assert json.loads(capsys.readouterr().out) == {"path": _NOTE, "text": None, "committed": None}
	assert artifact_history_py_script.main(["--path", _NOTE, "--check"]) == 1
	assert _NOTE in json.loads(capsys.readouterr().out)["error"]
	assert not artifact_history_py_module.history_folder().exists()
	artifact_history_py_module.history_folder().mkdir()
	assert artifact_history_py_script.main(["--path", _NOTE, "--read"]) == 1
	assert "error" in json.loads(capsys.readouterr().out)
	assert (grove / _NOTE).read_text() == "draft"


def test_a_writer_waits_for_an_edit_or_deletion_and_leaves_other_files_alone(grove: Path) -> None:
	first = artifact_history_py_module.save_changes({_NOTE: b"base"}, message="open")
	note = _write(grove, rel=_NOTE, text="draft")
	for action in ("edit", "delete"):
		if action == "delete":
			note.unlink()
		with pytest.raises(RuntimeError, match=_NOTE):
			artifact_history_py_module.save_changes({_OTHER: b"new", _NOTE: b"late"}, message="replace")
		assert not (grove / _OTHER).exists()
		assert artifact_history_py_module.snapshot().commit == first
	after = artifact_history_py_module.save_changes({_OTHER: b"two"}, message="separate")
	assert after != first and artifact_history_py_module.snapshot().read_bytes(_NOTE) == b"base"
	assert not note.exists()


def test_a_folder_with_a_trailing_slash_still_checks_a_draft_deletion(grove: Path) -> None:
	artifact_history_py_module.save_changes({_NOTE: b"original"}, message="note")
	(grove / _NOTE).unlink()
	with pytest.raises(RuntimeError, match=_NOTE):
		artifact_history_py_module.check_clean([Path(_NOTE).parent.as_posix() + "/"])
	assert not (grove / _NOTE).exists()


def test_a_later_save_cannot_be_committed_by_the_writer(grove: Path, monkeypatch) -> None:
	artifact_history_py_module.save_changes({_NOTE: b"original"}, message="original")
	commit = artifact_history_py_module.commit_paths

	def late(paths, **kwargs):
		_write(grove, rel=_NOTE, text="late")
		return commit(paths, **kwargs)

	monkeypatch.setattr(artifact_history_py_module, "commit_paths", late)
	with pytest.raises(RuntimeError, match=_NOTE):
		artifact_history_py_module.save_changes({_NOTE: b"proposed"}, message="try")
	assert (grove / _NOTE).read_text() == "late"
	assert artifact_history_py_module.snapshot().read_text(_NOTE) == "original"


def test_saving_against_a_stale_version_names_the_file(grove: Path) -> None:
	empty = artifact_history_py_module.snapshot()
	artifact_history_py_module.save_changes({_NOTE: b"original"}, message="first", expected=empty)
	with pytest.raises(RuntimeError, match=_NOTE):
		artifact_history_py_module.save_changes({_NOTE: b"proposed"}, message="try", expected=empty)
	assert (grove / _NOTE).read_text() == "original"


def test_the_response_reports_failure_without_promising_a_retry(grove: Path, monkeypatch) -> None:
	_write(grove, rel=_NOTE)
	assert artifact_history_py_module.after_writeset([_PROMISE_FACET], message="shared") is None
	monkeypatch.setattr(artifact_history_py_module, "commit_paths", lambda *args, **kwargs: None)
	result = artifact_history_py_module.after_writeset([_NOTE, _PROMISE_FACET], message="both")
	assert result["paths"] == [_NOTE]
	assert _NOTE in result["error"] and "Start a Session" not in result["error"]


@pytest.mark.parametrize("folder", [False, True])
def test_history_and_restore_reach_the_packages_before_the_move(grove: Path, folder: bool) -> None:
	artifact_history_py_module.commit_paths([_NOTE, _OTHER], message="open")
	earlier = "Cultivar/Instances/P/Thing/Artifacts/Note/Note.mdai"
	old = _write(grove, rel=earlier, text="before")
	_history("add", "--force", "--", earlier, root=grove)
	_history("commit", "-q", "-m", "before", root=grove)
	first = _history("rev-parse", "HEAD", root=grove).strip()
	old.unlink()
	note = _write(grove, rel=_NOTE, text="after")
	extra = _write(grove, rel="Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/later.txt")
	other = _write(grove, rel=_OTHER, text="untouched")
	after = artifact_history_py_module.commit_paths([_NOTE, extra.relative_to(grove).as_posix(), _OTHER], message="after")
	path = Path(_NOTE).parent.as_posix() if folder else _NOTE
	assert [entry["commit"] for entry in artifact_history_py_module.log(path)] == [after, first]
	artifact_history_py_module.restore(path, commit="HEAD^")
	assert artifact_history_py_module.log(path)[0]["title"] == f"Restore {path} from {first[:12]}"
	assert note.read_text(encoding="utf-8") == "before"
	assert not old.exists()
	assert extra.exists() == (not folder)
	assert other.read_text(encoding="utf-8") == "untouched"
	assert _history("show", f"HEAD:{_NOTE}", root=grove) == "before"
	assert _history("show", f"{first}:{earlier}", root=grove) == "before"


def test_a_restore_touches_one_artifact_and_can_be_undone(grove: Path) -> None:
	note = _write(grove, rel=_NOTE, text="good")
	other = _write(grove, rel=_OTHER, text="kept")
	first = artifact_history_py_module.commit_paths([_NOTE, _OTHER], message="first")
	note.write_text("bad", encoding="utf-8")
	other.write_text("newer", encoding="utf-8")
	artifact_history_py_module.commit_paths([_NOTE, _OTHER], message="second")

	restored = artifact_history_py_module.restore(_NOTE, commit=first)
	assert note.read_text(encoding="utf-8") == "good"
	assert other.read_text(encoding="utf-8") == "newer"
	assert _history("log", "-1", "--format=%H", root=grove).strip() == restored

	artifact_history_py_module.restore(_NOTE, commit=f"{restored}~1")
	assert note.read_text(encoding="utf-8") == "bad"


def test_a_restore_brings_back_a_deleted_artifact(grove: Path) -> None:
	note = _write(grove, rel=_NOTE, text="kept")
	first = artifact_history_py_module.commit_paths([_NOTE, _OTHER], message="first")
	note.unlink()
	artifact_history_py_module.commit_paths([_NOTE, _OTHER], message="gone")
	artifact_history_py_module.restore("Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note", commit=first)
	assert note.read_text(encoding="utf-8") == "kept"


def test_a_restore_from_a_commit_without_the_path_is_refused(grove: Path) -> None:
	_write(grove, rel=_NOTE)
	first = artifact_history_py_module.commit_paths([_NOTE, _OTHER], message="first")
	with pytest.raises(ValueError, match="is not in commit"):
		artifact_history_py_module.restore(_OTHER, commit=first)
	with pytest.raises(ValueError, match="holds no commit"):
		artifact_history_py_module.restore(_NOTE, commit="0" * 40)


def test_log_lists_the_commits_of_one_path(grove: Path) -> None:
	note = _write(grove, rel=_NOTE)
	_write(grove, rel=_OTHER)
	artifact_history_py_module.commit_paths([_NOTE, _OTHER], message="first")
	note.write_text("edited", encoding="utf-8")
	artifact_history_py_module.commit_paths([_NOTE], message="edit")
	assert [entry["title"] for entry in artifact_history_py_module.log(_NOTE)] == ["edit", "first"]
	assert [entry["title"] for entry in artifact_history_py_module.log(_OTHER)] == ["first"]


def test_a_work_grove_is_left_alone(grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	work = grove / ".worktrees" / "w"
	_git("worktree", "add", "-q", "-b", "work/w", str(work), root=grove)
	_write(work, rel=_NOTE)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work)
	assert artifact_history_py_module.commit_paths([_NOTE], message="note") is None
	with pytest.raises(artifact_history_py_module.NoSnapshot, match="no `@Artifact` snapshot"):
		artifact_history_py_module.snapshot()
	assert not (grove / ".git" / "artifacts").exists()
	with pytest.raises(ValueError, match="in the `@Grove - Primary` alone"):
		artifact_history_py_module.log(_NOTE)


def test_artifact_files_lists_each_artifact_file_at_any_depth(tmp_path: Path) -> None:
	folder = tmp_path / "grove"
	folder.mkdir()
	_git("init", "-q", root=folder)
	deep = "Subconcepts/Cultivar/Instances/A/Subconcepts/" + "/".join(f"Level {n}" for n in range(12))
	_write(folder, rel=".gitignore", text="**/Artifacts/\n/ignored.txt\nnode_modules/\n")
	_write(folder, rel="Subconcepts/Cultivar/Instances/A/A.mdai", text="# A\n")
	_write(folder, rel="ignored.txt", text="not an artifact")
	_write(folder, rel="Artifacts/House Copy/House Copy.mdai", text="# House Copy\n")
	_write(folder, rel=".cache/artifact-snapshot/Artifacts/House Copy/House Copy.mdai", text="snapshot")
	_write(folder, rel=".worktrees/pocket/Artifacts/House Copy/House Copy.mdai", text="another copy")
	_write(folder, rel="node_modules/library/Artifacts/Build.txt", text="output")
	_write(folder, rel="Subconcepts/Cultivar/Instances/A/node_modules/x.js", text="not an artifact")
	_write(folder, rel="Subconcepts/Cultivar/Instances/A/Artifacts/Note/Note.mdai", text="# Note\n")
	_write(folder, rel="Subconcepts/Cultivar/Instances/A/Artifacts/Note/Assets/inner.txt", text="inner")
	_write(folder, rel=f"{deep}/Artifacts/Card/Card.mdai", text="# Card\n")

	files = artifact_history_py_module.artifact_files(folder)

	assert files == sorted([
		"Artifacts/House Copy/House Copy.mdai",
		"Subconcepts/Cultivar/Instances/A/Artifacts/Note/Assets/inner.txt",
		"Subconcepts/Cultivar/Instances/A/Artifacts/Note/Note.mdai",
		f"{deep}/Artifacts/Card/Card.mdai",
	])
	assert artifact_history_py_module.artifact_of("Artifacts/House Copy/House Copy.mdai") == (".", "Artifacts/House Copy")
	assert artifact_history_py_module.artifact_of(f"{deep}/Artifacts/Card/Card.mdai") == (deep, f"{deep}/Artifacts/Card")
	assert artifact_history_py_module.artifact_of("Subconcepts/Cultivar/Instances/A/Artifacts/Note/Assets/inner.txt") == (
		"Subconcepts/Cultivar/Instances/A",
		"Subconcepts/Cultivar/Instances/A/Artifacts/Note",
	)


# The assistant rewords the note and loses the house copy, and the shop commits more
# settings. The folder is opened again and gets back what it started with.
def test_a_work_grove_is_filled_again_from_its_first_snapshot(grove: Path, work: Path) -> None:
	first = artifact_history_py_module.snapshot(root=work)
	assert first.paths() == sorted([_HOUSE, _NOTE, _OTHER])
	_write(work, rel=_NOTE, text="reworded")
	(work / _HOUSE).unlink()
	later = _AHEAD.replace("Plan", "Later") + "/Later.mdai"
	artifact_history_py_module.save_changes({_HOUSE: b"two", later: b"two"}, message="More settings")
	assert _open(work, source=grove) == {"copied": 3, "files": 1, "left_behind": [_AHEAD]}
	assert ((work / _NOTE).read_text(), (work / _HOUSE).read_text()) == ("reworded", "one")
	assert artifact_history_py_module.snapshot(root=work) == first


# The disk is full before the folder has every setting. Opened again, it gets them all.
def test_a_snapshot_that_was_cut_off_is_taken_by_the_next_run(grove: Path, work: Path, monkeypatch) -> None:
	shutil.rmtree(artifact_history_py_module.snapshot_folder(root=work))
	write = py_lib_py_module.write_closed

	def full(path: Path, *, content: bytes) -> None:
		if path.name == "Other.mdai":
			raise OSError("No space left")
		write(path, content=content)

	with monkeypatch.context() as patch, pytest.raises(OSError, match="No space left"):
		patch.setattr(py_lib_py_module, "write_closed", full)
		_open(work, source=grove)
	assert _open(work, source=grove)["copied"] == 3


# A second folder is opened from the first. Neither change made since is in it.
def test_a_folder_opened_from_a_work_grove_starts_with_its_snapshot(grove: Path, work: Path) -> None:
	_write(work, rel=_NOTE, text="reworded")
	artifact_history_py_module.save_changes({_NOTE: b"two"}, message="Reword the note")
	trial = grove / ".worktrees/trial"
	assert _open(trial, source=work) == {"copied": 3, "files": 3, "left_behind": []}
	first = artifact_history_py_module.snapshot(root=trial)
	assert first == artifact_history_py_module.snapshot(root=work)
	assert (trial / _NOTE).read_text() == "one"
	# The first folder may move on before the second is opened again.
	artifact_history_py_module.refresh_snapshot(work, source=grove)
	assert _open(trial, source=work) == {"copied": 3, "files": 0, "left_behind": []}
	assert artifact_history_py_module.snapshot(root=trial) == first


def test_a_work_grove_without_a_snapshot_says_so_until_it_takes_one(grove: Path, work: Path) -> None:
	_write(work, rel=_NOTE, text="reworded")
	shutil.rmtree(artifact_history_py_module.snapshot_folder(root=work))
	with pytest.raises(artifact_history_py_module.NoSnapshot, match="no `@Artifact` snapshot"):
		artifact_history_py_module.snapshot(root=work)
	with pytest.raises(artifact_history_py_module.NoSnapshot, match="no `@Artifact` snapshot"):
		artifact_history_py_module.refresh_snapshot(work, source=grove)
	head = artifact_history_py_module.save_changes({_NOTE: b"two"}, message="Reword the note")
	_open(work, source=grove)
	assert artifact_history_py_module.snapshot(root=work).commit == head
	assert (work / _NOTE).read_text() == "reworded"


# The shop changes, adds and drops settings while the assistant is at work on some of them.
def test_a_refresh_takes_what_was_committed_and_leaves_each_edit(grove: Path, work: Path) -> None:
	added, both = _NOTE.replace("Note", "Added"), _NOTE.replace("Note", "Both")
	_write(work, rel=_NOTE, text="reworded")
	_write(work, rel=both, text="written by the assistant")
	head = artifact_history_py_module.save_changes(
		{_HOUSE: b"two", _NOTE: b"two", _OTHER: None, added: b"two", both: b"two"}, message="Update the settings"
	)
	_write(grove, rel=_HOUSE, text="a draft")
	refreshed = artifact_history_py_module.refresh_snapshot(work, source=grove)
	assert refreshed == {"commit": head, "refreshed": sorted([_HOUSE, _OTHER, added]), "kept": sorted([_NOTE, both])}
	assert [(work / rel).read_text() for rel in (_HOUSE, added)] == ["two", "two"] and not (work / _OTHER).exists()
	assert [(work / rel).read_text() for rel in (_NOTE, both)] == ["reworded", "written by the assistant"]
	assert artifact_history_py_module.snapshot(root=work).read_text(_NOTE) == "two"


# The shop drops the note that the assistant has reworded.
def test_a_refresh_leaves_an_edited_copy_of_what_was_dropped(grove: Path, work: Path) -> None:
	_write(work, rel=_NOTE, text="reworded")
	artifact_history_py_module.save_changes({_NOTE: None}, message="Drop the note")
	assert artifact_history_py_module.refresh_snapshot(work, source=grove)["kept"] == [_NOTE]
	assert (work / _NOTE).read_text() == "reworded"


# The disk fills up halfway, and the assistant writes on before the next attempt.
def test_a_refresh_that_failed_finishes_only_the_copies_nobody_edited(grove: Path, work: Path, monkeypatch) -> None:
	before = artifact_history_py_module.snapshot(root=work)
	added = _NOTE.replace("Note", "Added")
	head = artifact_history_py_module.save_changes(
		{_HOUSE: None, added: b"two", _NOTE: b"two", _OTHER: b"full"}, message="Update the settings"
	)
	write = py_lib_py_module.write_closed

	def full(path: Path, *, content: bytes) -> None:
		if path.name == "copy" and content == b"full":
			raise OSError("No space left")
		write(path, content=content)

	with monkeypatch.context() as patch, pytest.raises(OSError, match="No space left"):
		patch.setattr(py_lib_py_module, "write_closed", full)
		artifact_history_py_module.refresh_snapshot(work, source=grove)
	assert artifact_history_py_module.snapshot(root=work) == before
	assert [(work / rel).read_text() for rel in (added, _NOTE, _OTHER)] == ["two", "two", "one"]
	assert not (work / _HOUSE).exists()
	_write(work, rel=_NOTE, text="reworded")
	refreshed = artifact_history_py_module.refresh_snapshot(work, source=grove)
	assert refreshed == {"commit": head, "refreshed": [_OTHER], "kept": [_NOTE]}
	assert ((work / _NOTE).read_text(), (work / _OTHER).read_text()) == ("reworded", "full")
	assert artifact_history_py_module.snapshot(root=work).commit == head


# The new snapshot is half in place when the disk gives up. Whoever reads
# meanwhile is told to retry, and an edit made in that moment is kept.
def test_a_refresh_that_cannot_be_published_puts_the_first_snapshot_back(grove: Path, work: Path, monkeypatch) -> None:
	before = artifact_history_py_module.snapshot(root=work)
	artifact_history_py_module.save_changes({_NOTE: b"two", _OTHER: b"two"}, message="Update the settings")
	rename = Path.rename

	def give_up(path: Path, target: Path) -> Path:
		if path.name == ".commit" and path.parent.name == "snapshot":
			_write(work, rel=_OTHER, text="reworded")
			with pytest.raises(RuntimeError):
				artifact_history_py_module.snapshot(root=work)
			raise OSError("The disk is gone")
		return rename(path, target)

	monkeypatch.setattr(Path, "rename", give_up)
	with pytest.raises(OSError, match="The disk is gone"):
		artifact_history_py_module.refresh_snapshot(work, source=grove)
	assert artifact_history_py_module.snapshot(root=work) == before
	assert ((work / _NOTE).read_text(), (work / _OTHER).read_text()) == ("one", "reworded")


# Both the application and a package have a setting. Either the old pair
# or the new pair must go with the commit a reader sees.
@pytest.mark.parametrize("step", range(6))
def test_a_stop_at_any_step_of_publishing_keeps_the_first_snapshot(grove: Path, work: Path, monkeypatch, step: int) -> None:
	before = artifact_history_py_module.snapshot(root=work)
	head = artifact_history_py_module.save_changes({_HOUSE: b"two", _NOTE: b"two"}, message="Update the settings")
	publish = artifact_history_py_module._publish_refresh
	rename = Path.rename
	renames = []

	def stop_after(path: Path, target: Path) -> Path:
		# Ctrl-C can land just after a rename, before the next line runs.
		moved = rename(path, target)
		renames.append(path)
		if len(renames) == step + 1:
			raise KeyboardInterrupt
		return moved

	def publishing(stage: Path, *, cache: Path) -> None:
		with monkeypatch.context() as patch:
			patch.setattr(Path, "rename", stop_after)
			publish(stage, cache=cache)

	with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
		patch.setattr(artifact_history_py_module, "_publish_refresh", publishing)
		artifact_history_py_module.refresh_snapshot(work, source=grove)
	assert artifact_history_py_module.snapshot(root=work) == before
	assert ((work / _HOUSE).read_text(), (work / _NOTE).read_text()) == ("one", "one")
	refreshed = artifact_history_py_module.refresh_snapshot(work, source=grove)
	assert refreshed == {"commit": head, "refreshed": [_HOUSE, _NOTE], "kept": []}
	assert artifact_history_py_module.snapshot(root=work).read_text(_HOUSE) == (work / _HOUSE).read_text() == "two"


def test_an_unattended_writer_leaves_a_staged_edit_alone(grove: Path) -> None:
	path = _write(grove, rel=_NOTE, text="original")
	artifact_history_py_module.commit_paths([_NOTE], message="note")
	path.write_text("staged", encoding="utf-8")
	_history("add", "-f", "--", _NOTE, root=grove)
	path.write_text("original", encoding="utf-8")
	with pytest.raises(RuntimeError, match="Note.mdai has a staged change"):
		artifact_history_py_module.save_changes({_NOTE: b"new"}, message="update")
	assert _history("show", f":{_NOTE}", root=grove) == "staged"
	assert path.read_bytes() == b"original"
	assert artifact_history_py_module.snapshot().read_bytes(_NOTE) == b"original"


@pytest.mark.parametrize("proposed", [b"new", None])
def test_a_late_staged_edit_blocks_a_guarded_private_save(grove: Path, monkeypatch, proposed: bytes | None) -> None:
	first = artifact_history_py_module.save_changes({_NOTE: b"original"}, message="note")
	commit = artifact_history_py_module.commit_paths

	def stage_first(paths, **kwargs):
		note = _write(grove, rel=_NOTE, text="staged")
		_history("add", "-f", "--", _NOTE, root=grove)
		if proposed is None:
			note.unlink()
		else:
			note.write_bytes(proposed)
		return commit(paths, **kwargs)

	monkeypatch.setattr(artifact_history_py_module, "commit_paths", stage_first)
	with pytest.raises(RuntimeError, match="Note.mdai has a staged change"):
		artifact_history_py_module.save_changes({_NOTE: proposed}, message="change")
	assert _history("show", f":{_NOTE}", root=grove) == "staged"
	assert artifact_history_py_module.snapshot().commit == first


def test_discovery_takes_the_name_and_definition_from_the_same_commit(test_grove: Path) -> None:
	profile = next(test_grove.rglob("User Profile.mdai")).parent / "Artifacts/User Profile Artifact/User Profile Artifact.mdai"
	rel = profile.relative_to(test_grove).as_posix()
	artifact_history_py_module.save_changes({rel: b"# User Profile Artifact\n\nOriginal.\n"}, message="Profile")
	draft = profile.rename(profile.with_name("Draft.mdai"))
	draft.write_text("# Draft\n\nNew.\n", encoding="utf-8")
	moved = draft.relative_to(test_grove).as_posix()
	private = {r["path"]: r["definition"] for r in system_probe_py_module.scan_system_probe_records()}
	edit = {r["path"]: r["definition"] for r in system_probe_py_module.scan_system_probe_records(on_disk=True)}
	assert private[rel] == "Original." and moved not in private
	assert edit[moved] == "New." and rel not in edit


def test_preflight_stops_if_a_file_disappeared_since_the_selected_version(grove: Path) -> None:
	artifact_history_py_module.save_changes({_NOTE: b"one"}, message="first")
	with artifact_history_py_module.one_snapshot():
		artifact_history_py_module.snapshot()
		(grove / _NOTE).unlink()
		artifact_history_py_module.commit_paths([_NOTE], message="remove")
		for path in (_NOTE, Path(_NOTE).parent.as_posix()):
			with pytest.raises(RuntimeError, match="changed since it was read"):
				artifact_history_py_module.check_clean([path])
		artifact_history_py_module.check_clean([_OTHER])


def test_an_unreadable_committed_setting_is_reported_even_beside_a_readable_draft(test_grove: Path) -> None:
	profile = next(test_grove.rglob("User Profile.mdai")).parent / "Artifacts/User Profile Artifact/User Profile Artifact.mdai"
	rel = profile.relative_to(test_grove).as_posix()
	artifact_history_py_module.save_changes({rel: b"\xff"}, message="Broken profile")
	profile.write_text("# User Profile Artifact\n", encoding="utf-8")
	entry = next(item for item in system_probe_py_module.scan_system_probe_records() if item["path"] == rel)
	assert entry["concept"] == "User Profile Artifact" and entry["mdai_file_title"] is None
	assert rel in entry["structural_error"]
	with pytest.raises(ValueError, match="User Profile Artifact.mdai"):
		artifact_history_py_module.snapshot().read_text(rel)


def _break_identity(monkeypatch: pytest.MonkeyPatch) -> None:
	# A real failure of the private commit, as on a new install with no name set.
	monkeypatch.setenv("GIT_AUTHOR_NAME", "")


@pytest.mark.parametrize("kind", ["edit", "new", "remove"])
def test_a_failed_save_leaves_the_file_as_the_writer_found_it(grove: Path, monkeypatch, kind: str) -> None:
	path = grove / _NOTE
	if kind != "new":
		_write(grove, rel=_NOTE, text="committed")
		artifact_history_py_module.commit_paths([_NOTE], message="note")
	head = artifact_history_py_module.snapshot().commit
	change = None if kind == "remove" else b"written"
	with monkeypatch.context() as patch:
		_break_identity(patch)
		with pytest.raises(RuntimeError, match="as it was before this save, so run the operation again") as failed:
			artifact_history_py_module.save_changes({_NOTE: change}, message="writer change")
	assert "Commit a Writeset" not in str(failed.value)
	assert (path.read_text() if path.is_file() else None) == (None if kind == "new" else "committed")
	assert artifact_history_py_module.staged_paths() == []
	assert artifact_history_py_module.snapshot().commit == head

	committed = artifact_history_py_module.save_changes({_NOTE: change}, message="writer change")
	assert committed != head
	assert artifact_history_py_module.snapshot().read_bytes(_NOTE) == change


def test_a_failed_save_leaves_a_later_edit_with_its_author(grove: Path, monkeypatch) -> None:
	path = _write(grove, rel=_NOTE, text="committed")
	artifact_history_py_module.commit_paths([_NOTE], message="note")

	def edit_then_fail(*args, **kwargs):
		path.write_text("the author's edit", encoding="utf-8")
		raise RuntimeError("private commit failed")

	monkeypatch.setattr(artifact_history_py_module, "commit_paths", edit_then_fail)
	with pytest.raises(RuntimeError, match="private commit failed") as failed:
		artifact_history_py_module.save_changes({_NOTE: b"written"}, message="writer change")
	assert path.read_text() == "the author's edit"
	assert "changed after this save began, and that change stays with whoever made it" in str(failed.value)
	assert "as it was before this save" not in str(failed.value)


def test_a_file_that_cannot_be_put_back_is_named_for_a_commit(grove: Path, monkeypatch) -> None:
	_write(grove, rel=_NOTE, text="committed")
	artifact_history_py_module.commit_paths([_NOTE], message="note")
	monkeypatch.setattr(artifact_history_py_module, "_put_back", lambda changed, **kwargs: (list(changed), []))
	with monkeypatch.context() as patch:
		_break_identity(patch)
		with pytest.raises(RuntimeError, match=r"Note.mdai still holds this change\. Commit it with `@Commit a Writeset`"):
			artifact_history_py_module.save_changes({_NOTE: b"written"}, message="writer change")
	assert (grove / _NOTE).read_text() == "written"


def test_a_failed_writeset_commit_leaves_the_draft_and_stages_nothing(grove: Path, monkeypatch) -> None:
	_write(grove, rel=_NOTE, text="committed")
	_write(grove, rel=_OTHER, text="kept")
	artifact_history_py_module.commit_paths([_NOTE, _OTHER], message="notes")
	(grove / _OTHER).write_text("staged before", encoding="utf-8")
	_history("add", "-f", "--", _OTHER, root=grove)
	(grove / _NOTE).write_text("the author's draft", encoding="utf-8")
	with monkeypatch.context() as patch:
		_break_identity(patch)
		result = artifact_history_py_module.after_writeset([_NOTE], message="Keep the note")
	assert _NOTE in result["error"] and "Retry these paths with `@Commit a Writeset`" in result["error"]
	assert (grove / _NOTE).read_text() == "the author's draft"
	assert artifact_history_py_module.staged_paths() == [_OTHER]
	assert artifact_history_py_module.after_writeset([_NOTE], message="Keep the note")["committed"]
	assert artifact_history_py_module.snapshot().read_text(_NOTE) == "the author's draft"


def test_a_restore_leaves_a_draft_of_another_file_open(grove: Path) -> None:
	note = _write(grove, rel=_NOTE, text="good")
	other = _write(grove, rel=_OTHER, text="kept")
	first = artifact_history_py_module.commit_paths([_NOTE, _OTHER], message="first")
	note.write_text("bad", encoding="utf-8")
	artifact_history_py_module.commit_paths([_NOTE], message="second")
	other.write_text("a draft in progress", encoding="utf-8")

	restored = artifact_history_py_module.restore(_NOTE, commit=first)
	assert note.read_text() == "good"
	assert other.read_text() == "a draft in progress"
	assert _history("show", "--name-only", "--format=", restored, root=grove).split() == [_NOTE]
	assert artifact_history_py_module.snapshot().read_text(_OTHER) == "kept"
