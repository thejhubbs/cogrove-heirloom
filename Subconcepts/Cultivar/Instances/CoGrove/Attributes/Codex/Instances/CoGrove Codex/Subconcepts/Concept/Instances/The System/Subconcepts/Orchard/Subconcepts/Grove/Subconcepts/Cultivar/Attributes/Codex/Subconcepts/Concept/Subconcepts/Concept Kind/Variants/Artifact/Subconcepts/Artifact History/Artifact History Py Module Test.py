import json
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import artifact_history_py_module
import artifact_history_py_script


_NOTE = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/Note.mdai"
_OTHER = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Other/Other.mdai"
_SPEC = "Subconcepts/Cultivar/Instances/P/Thing/Thing.mdai"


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
	_write(tmp_path, rel=_SPEC)
	_git("add", ".", root=tmp_path)
	_git("commit", "-q", "-m", "root", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	return tmp_path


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


def test_a_path_that_is_not_an_artifact_is_left_out(grove: Path) -> None:
	_write(grove, rel=_NOTE)
	artifact_history_py_module.commit_paths([_SPEC, _NOTE], message="both")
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


def test_an_unattended_edit_keeps_just_the_earlier_edit_to_that_file(grove: Path, capsys) -> None:
	note = _write(grove, rel=_NOTE, text="manual edit")
	other = _write(grove, rel=_OTHER, text="another manual edit")
	assert artifact_history_py_script.main(["--path", _NOTE, "--preserve"]) == 0
	preserved = json.loads(capsys.readouterr().out)
	assert preserved["preserved"] == _NOTE
	assert artifact_history_py_module.preserve(_NOTE) == preserved["committed"]

	note.write_text("scheduled edit", encoding="utf-8")
	artifact_history_py_module.commit_paths([_NOTE], message="Scheduled edit")
	assert artifact_history_py_script.main(["--path", _NOTE, "--restore", preserved["committed"]]) == 0
	assert note.read_text(encoding="utf-8") == "manual edit"
	assert other.read_text(encoding="utf-8") == "another manual edit"
	assert artifact_history_py_module.log(_OTHER) == []


def test_preserve_accepts_only_one_file_of_an_artifact(grove: Path, capsys) -> None:
	_write(grove, rel=_NOTE)
	for args in (
		["--path", _SPEC],
		["--path", str(Path(_NOTE).parent)],
		["--path", _NOTE, "--restore", "HEAD"],
	):
		assert artifact_history_py_script.main(["--preserve", *args]) == 1
		assert json.loads(capsys.readouterr().out)["error"]
	assert not artifact_history_py_module.history_folder().exists()


def test_a_sweep_records_edits_and_deletions_made_outside_commit_a_writeset(grove: Path) -> None:
	note = _write(grove, rel=_NOTE)
	_write(grove, rel=_OTHER)
	artifact_history_py_module.sweep(message="first")
	assert sorted(_history("ls-files", root=grove).split()) == sorted([_NOTE, _OTHER])
	note.write_text("changed", encoding="utf-8")
	(grove / _OTHER).unlink()
	artifact_history_py_module.sweep(message="second")
	assert _history("ls-files", root=grove).split() == [_NOTE]
	assert _history("show", f"HEAD:{_NOTE}", root=grove) == "changed"


def test_a_sweep_follows_a_moved_concept_folder(grove: Path) -> None:
	_write(grove, rel=_NOTE)
	artifact_history_py_module.sweep(message="first")
	(grove / "Subconcepts/Cultivar/Instances/P/Thing").rename(grove / "Subconcepts/Cultivar/Instances/P/Moved")
	artifact_history_py_module.sweep(message="moved")
	assert _history("ls-files", root=grove).split() == ["Subconcepts/Cultivar/Instances/P/Moved/Artifacts/Note/Note.mdai"]


@pytest.mark.parametrize("folder", [False, True])
def test_history_and_restore_reach_the_packages_before_the_move(grove: Path, folder: bool) -> None:
	artifact_history_py_module.sweep(message="open")
	earlier = "Cultivar/Instances/P/Thing/Artifacts/Note/Note.mdai"
	old = _write(grove, rel=earlier, text="before")
	_history("add", "--force", "--", earlier, root=grove)
	_history("commit", "-q", "-m", "before", root=grove)
	first = _history("rev-parse", "HEAD", root=grove).strip()
	old.unlink()
	note = _write(grove, rel=_NOTE, text="after")
	extra = _write(grove, rel="Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/later.txt")
	other = _write(grove, rel=_OTHER, text="untouched")
	after = artifact_history_py_module.sweep(message="after")
	path = Path(_NOTE).parent.as_posix() if folder else _NOTE
	assert [entry["commit"] for entry in artifact_history_py_module.log(path)] == [after, first]
	artifact_history_py_module.restore(path, commit="HEAD^")
	assert artifact_history_py_module.log(path)[0]["message"] == f"Restore {path} from {first[:12]}"
	assert note.read_text(encoding="utf-8") == "before"
	assert not old.exists()
	assert extra.exists() == (not folder)
	assert other.read_text(encoding="utf-8") == "untouched"
	assert _history("show", f"HEAD:{_NOTE}", root=grove) == "before"
	assert _history("show", f"{first}:{earlier}", root=grove) == "before"


def test_a_restore_touches_one_artifact_and_can_be_undone(grove: Path) -> None:
	note = _write(grove, rel=_NOTE, text="good")
	other = _write(grove, rel=_OTHER, text="kept")
	first = artifact_history_py_module.sweep(message="first")
	note.write_text("bad", encoding="utf-8")
	other.write_text("newer", encoding="utf-8")
	artifact_history_py_module.sweep(message="second")

	restored = artifact_history_py_module.restore(_NOTE, commit=first)
	assert note.read_text(encoding="utf-8") == "good"
	assert other.read_text(encoding="utf-8") == "newer"
	assert _history("log", "-1", "--format=%H", root=grove).strip() == restored

	artifact_history_py_module.restore(_NOTE, commit=f"{restored}~1")
	assert note.read_text(encoding="utf-8") == "bad"


def test_a_restore_brings_back_a_deleted_artifact(grove: Path) -> None:
	note = _write(grove, rel=_NOTE, text="kept")
	first = artifact_history_py_module.sweep(message="first")
	note.unlink()
	artifact_history_py_module.sweep(message="gone")
	artifact_history_py_module.restore("Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note", commit=first)
	assert note.read_text(encoding="utf-8") == "kept"


def test_a_restore_from_a_commit_without_the_path_is_refused(grove: Path) -> None:
	_write(grove, rel=_NOTE)
	first = artifact_history_py_module.sweep(message="first")
	with pytest.raises(ValueError, match="is not in commit"):
		artifact_history_py_module.restore(_OTHER, commit=first)
	with pytest.raises(ValueError, match="holds no commit"):
		artifact_history_py_module.restore(_NOTE, commit="0" * 40)


def test_log_lists_the_commits_of_one_path(grove: Path) -> None:
	note = _write(grove, rel=_NOTE)
	_write(grove, rel=_OTHER)
	artifact_history_py_module.sweep(message="first")
	note.write_text("edited", encoding="utf-8")
	artifact_history_py_module.commit_paths([_NOTE], message="edit")
	assert [entry["message"] for entry in artifact_history_py_module.log(_NOTE)] == ["edit", "first"]
	assert [entry["message"] for entry in artifact_history_py_module.log(_OTHER)] == ["first"]


def test_a_work_grove_is_left_alone(grove: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	work = grove / ".worktrees" / "w"
	_git("worktree", "add", "-q", "-b", "work/w", str(work), root=grove)
	_write(work, rel=_NOTE)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work)
	assert artifact_history_py_module.commit_paths([_NOTE], message="note") is None
	assert artifact_history_py_module.sweep(message="sweep") is None
	with pytest.raises(artifact_history_py_module.NotHere):
		artifact_history_py_module.preserve(_NOTE)
	assert not (grove / ".git" / "artifacts").exists()
	with pytest.raises(artifact_history_py_module.NotHere):
		artifact_history_py_module.log(_NOTE)
