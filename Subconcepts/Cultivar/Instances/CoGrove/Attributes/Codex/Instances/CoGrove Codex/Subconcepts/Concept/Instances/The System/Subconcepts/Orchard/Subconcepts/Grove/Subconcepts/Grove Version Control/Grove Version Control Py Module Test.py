import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import artifact_history_py_module
import grove_version_control_py_module
import py_lib_py_module
import version_control_branch_py_module


_SPEC = "Subconcepts/Cultivar/Instances/P/Thing/Thing.mdai"
_ARTIFACT = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/Note.mdai"
_INSTANCE = "Subconcepts/Cultivar/Instances/P/Thing/Instances/Note/Note.mdai"


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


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
	_git("init", "-q", root=tmp_path)
	(tmp_path / ".gitignore").write_text("**/Artifacts/\n", encoding="utf-8")
	_git("add", ".gitignore", root=tmp_path)
	_git("commit", "-q", "-m", "root", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	return tmp_path


def _diverge(root: Path) -> None:
	# The `@Version Control Branch` the `@Grove` is on and one named `theirs` each rewrite the same file.
	shared = _write(root, rel="shared.txt")
	_git("add", "shared.txt", root=root)
	_git("commit", "-q", "-m", "base", root=root)
	_git("branch", "theirs", root=root)
	shared.write_text("ours", encoding="utf-8")
	_git("commit", "-q", "-am", "ours", root=root)
	_git("switch", "-q", "theirs", root=root)
	shared.write_text("theirs", encoding="utf-8")
	_git("commit", "-q", "-am", "theirs", root=root)
	_git("switch", "-q", "-", root=root)


def _merge_theirs(root: Path) -> None:
	# The conflict leaves the merge open, and git exits 1 to say so.
	result = subprocess.run(
		["git", "-C", str(root), "merge", "theirs"], capture_output=True, text=True
	)
	assert result.returncode == 1, result.stderr


def test_a_commit_during_a_merge_is_refused_before_add(grove: Path) -> None:
	spec = _write(grove, rel=_SPEC)
	grove_version_control_py_module.commit_writeset([spec], message="thing")
	_diverge(grove)
	_merge_theirs(grove)
	spec.write_text("edited", encoding="utf-8")
	with pytest.raises(RuntimeError, match="merge is open"):
		grove_version_control_py_module.commit_writeset([spec], message="edit")
	assert _SPEC not in _git("diff", "--cached", "--name-only", root=grove)
	# The refusal left the edit outside the merge, so it outlives the abort.
	_git("merge", "--abort", root=grove)
	assert spec.read_text(encoding="utf-8") == "edited"


def test_a_writeset_matching_head_is_not_returned_as_committed_during_a_merge(
	grove: Path,
) -> None:
	spec = _write(grove, rel=_SPEC)
	grove_version_control_py_module.commit_writeset([spec], message="thing")
	_diverge(grove)
	_merge_theirs(grove)
	with pytest.raises(RuntimeError, match="merge is open"):
		grove_version_control_py_module.commit_writeset([spec], message="again")


# We submit the same wording twice, then keep it when the other branch comes in.
def test_only_the_merge_needs_a_new_commit_when_the_files_already_match(grove: Path) -> None:
	_diverge(grove)
	theirs = _git("rev-parse", "theirs", root=grove).strip()
	draft = _write(grove, rel="notes.txt", text="private notes")
	shared = _write(grove, rel="shared.txt", text="revised wording")

	ours = grove_version_control_py_module.commit_writeset([shared], message="revise wording")
	assert _git("show", "HEAD:shared.txt", root=grove) == "revised wording"
	assert grove_version_control_py_module.commit_writeset([shared], message="again") == ours

	with grove_version_control_py_module.merge_turn() as mine:
		assert mine
		opened = grove_version_control_py_module.merge_in(
			theirs, label="theirs", base={}, generated_paths=set, regenerate=list, open_merge=True
		)
		assert opened["status"] == "opened"
		shared.write_text("revised wording", encoding="utf-8")
		result = grove_version_control_py_module.conclude_merge_in(
			base={}, generated_paths=set, regenerate=list
		)

	assert result["status"] == "brought_in"
	assert _git("diff", "--name-only", ours, "HEAD", root=grove) == ""
	assert _git("show", "-s", "--format=%P", "HEAD", root=grove).split() == [ours, theirs]
	assert draft.read_text(encoding="utf-8") == "private notes"
	assert _git("status", "--porcelain", root=grove).splitlines() == ["?? notes.txt"]


def test_the_staging_branch_is_read_from_git(grove: Path) -> None:
	assert grove_version_control_py_module.staging_branch_commit() is None
	_git("branch", "staging", root=grove)
	assert grove_version_control_py_module.staging_branch_commit() == _git(
		"rev-parse", "HEAD", root=grove
	).strip()


def test_an_artifact_beside_a_tracked_file_is_left_out(grove: Path) -> None:
	spec = _write(grove, rel=_SPEC)
	note = _write(grove, rel=_ARTIFACT)
	sha = grove_version_control_py_module.commit_writeset([spec, note], message="both")
	committed = _git("show", "--name-only", "--format=", sha, root=grove).split()
	assert committed == [_SPEC]
	# The index holds no change, and the note is still on disk, ignored.
	assert _git("status", "--porcelain", root=grove) == ""
	assert note.is_file()


def test_an_artifact_alone_leaves_the_head_of_the_grove_where_it_was(grove: Path) -> None:
	head = _git("rev-parse", "HEAD", root=grove).strip()
	note = _write(grove, rel=_ARTIFACT)
	assert grove_version_control_py_module.commit_writeset([note], message="note") == head


def test_commit_says_where_an_artifact_went(grove: Path) -> None:
	head = _git("rev-parse", "HEAD", root=grove).strip()
	_write(grove, rel=_ARTIFACT)
	result = grove_version_control_py_module.commit(message="note", paths=[_ARTIFACT])
	kept = _artifact_history("rev-parse", "HEAD", root=grove).strip()
	assert result == {"committed": head, "artifact_history": {"paths": [_ARTIFACT], "committed": kept}}


def test_commit_without_an_artifact_says_nothing_of_artifact_history(grove: Path) -> None:
	_write(grove, rel=_SPEC)
	assert "artifact_history" not in grove_version_control_py_module.commit(message="thing", paths=[_SPEC])


@pytest.mark.parametrize("message", ["t" * 73, "t" * 73 + "\n\nwhy", "a title\nand no blank line"])
def test_commit_refuses_a_message_with_no_short_title(grove: Path, message: str) -> None:
	_write(grove, rel=_SPEC)
	head = _git("rev-parse", "HEAD", root=grove)
	with pytest.raises(ValueError, match="title"):
		grove_version_control_py_module.commit(message=message, paths=[_SPEC])
	assert _git("rev-parse", "HEAD", root=grove) == head


def test_commit_takes_a_title_and_a_longer_body(grove: Path) -> None:
	_write(grove, rel=_SPEC)
	message = "t" * 72 + "\n\n" + "why " * 40
	grove_version_control_py_module.commit(message=message, paths=[_SPEC])
	assert _git("log", "-1", "--format=%s", root=grove).strip() == "t" * 72


def test_commit_in_a_work_grove_says_the_artifact_is_not_kept(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	monkeypatch.setattr(py_lib_py_module, "is_work_grove", lambda **_kwargs: True)
	_write(grove, rel=_ARTIFACT)
	said = grove_version_control_py_module.commit(message="note", paths=[_ARTIFACT])["artifact_history"]
	assert said["paths"] == [_ARTIFACT] and "Retire a Work Grove" in said["not_kept"]
	assert not (grove / ".git" / "artifacts").exists()


def _artifact_history(*args: str, root: Path) -> str:
	return _git(f"--git-dir={root / '.git' / 'artifacts'}", f"--work-tree={root}", *args, root=root)


def test_a_writeset_commits_to_both_repositories(grove: Path) -> None:
	spec = _write(grove, rel=_SPEC)
	note = _write(grove, rel=_ARTIFACT)
	grove_version_control_py_module.commit_writeset([spec, note], message="both")
	assert _artifact_history("show", "--name-only", "--format=%s", "HEAD", root=grove).split() == ["both", _ARTIFACT]
	assert _git("status", "--porcelain", root=grove) == ""
	assert _ARTIFACT not in _git("log", "--name-only", "--format=", root=grove)


def test_a_failed_history_commit_leaves_the_writeset_committed(
	grove: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
	def refuse(*_args: object, **_kwargs: object) -> None:
		raise RuntimeError("index.lock exists")

	monkeypatch.setattr(artifact_history_py_module, "commit_paths", refuse)
	spec = _write(grove, rel=_SPEC)
	note = _write(grove, rel=_ARTIFACT)
	sha = grove_version_control_py_module.commit_writeset([spec, note], message="both")
	assert _git("show", "--name-only", "--format=", sha, root=grove).split() == [_SPEC]
	said = capsys.readouterr().err
	assert "index.lock exists" in said and _ARTIFACT in said
	_write(grove, rel=_ARTIFACT).write_text("again", encoding="utf-8")
	result = grove_version_control_py_module.commit(message="again", paths=[_ARTIFACT])
	assert "index.lock exists" in result["artifact_history"]["error"]


def test_a_record_moved_into_an_artifacts_collector_leaves_git(grove: Path) -> None:
	record = _write(grove, rel=_INSTANCE)
	grove_version_control_py_module.commit_writeset([record], message="instance")
	note = grove / _ARTIFACT
	note.parent.parent.mkdir(parents=True)
	grove_version_control_py_module.move(old_abs=record.parent, new_abs=note.parent)
	grove_version_control_py_module.commit_writeset(
		[note.parent, record.parent], message="move"
	)
	assert note.is_file()
	# Git holds neither side, and the index holds no change.
	assert _git("ls-files", root=grove).split() == [".gitignore"]
	assert _git("status", "--porcelain", root=grove) == ""


def test_a_collector_moved_to_artifacts_leaves_git(grove: Path) -> None:
	record = _write(grove, rel=_INSTANCE)
	grove_version_control_py_module.commit_writeset([record], message="instance")
	instances = record.parent.parent
	artifacts = (grove / _ARTIFACT).parent.parent
	grove_version_control_py_module.move(old_abs=instances, new_abs=artifacts)
	grove_version_control_py_module.commit_writeset([artifacts, instances], message="move")
	assert (grove / _ARTIFACT).is_file()
	# Git holds neither folder, and the index holds no change.
	assert _git("ls-files", root=grove).split() == [".gitignore"]
	assert _git("status", "--porcelain", root=grove) == ""


def test_move_refuses_a_destination_that_exists(grove: Path) -> None:
	source = _write(grove, rel=_SPEC)
	taken = _write(grove, rel="Subconcepts/Cultivar/Instances/P/Thing/Other.mdai")
	with pytest.raises(ValueError, match="already exists"):
		grove_version_control_py_module.move(old_abs=source, new_abs=taken)
	with pytest.raises(ValueError, match="already exists"):
		grove_version_control_py_module.move(old_abs=source, new_abs=taken.parent.parent)
	assert source.exists()


def _commit(root: Path, *, message: str) -> str:
	_git("commit", "-q", "--allow-empty", "-m", message, root=root)
	return _git("rev-parse", "HEAD", root=root).strip()


def test_a_landing_is_a_merge_commit_on_the_staging_branch_itself(grove: Path) -> None:
	version_control_branch = version_control_branch_py_module.current_version_control_branch()
	start = _git("rev-parse", "HEAD", root=grove).strip()
	# A `@Staging Changeset` that holds a merge of its own, which is not on the `@Staging Branch` itself.
	_git("switch", "-q", "-c", "piece", root=grove)
	_commit(grove, message="work")
	_git("switch", "-q", "-c", "inner", root=grove)
	_commit(grove, message="inner work")
	_git("switch", "-q", "piece", root=grove)
	_git("merge", "-q", "--no-ff", "-m", "inner-merge", "inner", root=grove)
	_git("switch", "-q", version_control_branch, root=grove)
	_git("merge", "-q", "--no-ff", "-m", "first", "piece", root=grove)
	first = _git("rev-parse", "HEAD", root=grove).strip()
	_git("switch", "-q", "-c", "later", root=grove)
	_commit(grove, message="later work")
	_git("switch", "-q", version_control_branch, root=grove)
	_git("merge", "-q", "--no-ff", "-m", "second", "later", root=grove)
	second = _git("rev-parse", "HEAD", root=grove).strip()
	newest_first = [
		{"commit": second, "title": "second"},
		{"commit": first, "title": "first"},
	]
	assert grove_version_control_py_module.landings(since=start, until="HEAD") == newest_first
	assert grove_version_control_py_module.landings(since=None, until="HEAD") == newest_first
	assert grove_version_control_py_module.landings(since=first, until="HEAD") == newest_first[:1]
	assert grove_version_control_py_module.landings(since=second, until="HEAD") == []


def test_a_release_is_a_tag_of_the_letter_and_a_major_and_a_minor_number(grove: Path) -> None:
	first = _git("rev-parse", "HEAD", root=grove).strip()
	_git("tag", "v0.0", root=grove)
	second = _commit(grove, message="released")
	_git("tag", "-a", "v0.1", "-m", "tagged", root=grove)
	for other in ("v2", "v1.2.3", "vnext", "v0.01", "book"):
		_git("tag", other, root=grove)
	tags = grove_version_control_py_module.release_tags()
	assert sorted(tags) == ["v0.0", "v0.01", "v0.1", "v1.2.3", "v2", "vnext"]
	numbered = grove_version_control_py_module.numbered_releases(tags)
	assert numbered == {(0, 0): first, (0, 1): second}
	assert [grove_version_control_py_module.release_tag(number) for number in sorted(numbered)] == ["v0.0", "v0.1"]
	# A tag whose object this `@Machine` does not hold is kept, with no commit.
	assert grove_version_control_py_module.numbered_releases({"v0.7": "0" * 39 + "1"}) == {(0, 7): None}


def test_the_last_release_is_the_highest_number_and_not_the_highest_text(grove: Path) -> None:
	for tag in ("v0.9", "v0.10"):
		_git("tag", tag, root=grove)
	numbered = grove_version_control_py_module.numbered_releases(grove_version_control_py_module.release_tags())
	assert grove_version_control_py_module.last_release(numbered, until="HEAD") == (0, 10)
	_git("tag", "v1.0", root=grove)
	numbered = grove_version_control_py_module.numbered_releases(grove_version_control_py_module.release_tags())
	assert grove_version_control_py_module.last_release(numbered, until="HEAD") == (1, 0)


# The front page of the `@Grove` names its `@Grove Maturity`, or names none.
@pytest.mark.parametrize(
	("front_page", "version"),
	[
		("`@Grove Maturity - Pre-Alpha`: an idea.", "v0.2.1-pre-alpha"),
		("`@Grove Maturity - Alpha`: it can be tried.", "v0.2.1-alpha"),
		("`@Grove Maturity - Beta`: people use it.", "v0.2.1-beta"),
		("`@Grove Maturity - Production`: people depend on it.", "v0.2.1"),
		("It names no level.", "v0.2.1-pre-alpha"),
	],
)
def test_a_version_ends_with_the_maturity_its_commit_names(grove: Path, front_page: str, version: str) -> None:
	_write(grove, rel="README.md", text=front_page)
	_git("add", "README.md", root=grove)
	commit = _commit(grove, message="front page")
	# An edit nobody has committed changes no version.
	_write(grove, rel="README.md", text="`@Grove Maturity - Gone`")
	assert grove_version_control_py_module.full_version((0, 2), landings=1, commit=commit) == version


def test_the_current_version_counts_each_landing_on_the_staging_branch(grove: Path) -> None:
	_git("branch", "-f", "staging", root=grove)
	assert grove_version_control_py_module.current_version() is None
	_git("tag", "v0.2", root=grove)
	assert grove_version_control_py_module.current_version() == "v0.2.0-pre-alpha"
	version_control_branch = _git("symbolic-ref", "--short", "HEAD", root=grove).strip()
	_git("switch", "-q", "-c", "work", root=grove)
	_commit(grove, message="work")
	_git("switch", "-q", version_control_branch, root=grove)
	_git("merge", "-q", "--no-ff", "-m", "landed", "work", root=grove)
	assert grove_version_control_py_module.current_version() == "v0.2.0-pre-alpha"
	_git("branch", "-f", "staging", root=grove)
	assert grove_version_control_py_module.current_version() == "v0.2.1-pre-alpha"


def test_an_artifacts_folder_at_a_path_a_move_emptied_is_stranded(grove: Path) -> None:
	old = "Subconcepts/Cultivar/Instances/P/Old"
	new = "Subconcepts/Cultivar/Instances/P/New"
	for rel in (f"{old}/Old.mdai", "Subconcepts/Cultivar/Instances/P/Kept/Kept.mdai"):
		_write(grove, rel=rel)
	_git("add", "-A", root=grove)
	before = _commit(grove, message="concepts")
	_write(grove, rel=f"{old}/Artifacts/Note/Note.mdai")
	_write(grove, rel="Subconcepts/Cultivar/Instances/P/Kept/Artifacts/Stays/Stays.mdai")
	# The tracked file alone moves, as it does when a rename arrives by a merge.
	(grove / new).mkdir()
	_git("mv", f"{old}/Old.mdai", f"{new}/New.mdai", root=grove)
	after = _commit(grove, message="rename")
	assert grove_version_control_py_module.stranded_artifacts(old_head=before, head=after) == [
		f"{old}/Artifacts"
	]
	assert (grove / old / "Artifacts/Note/Note.mdai").is_file()
	assert grove_version_control_py_module.stranded_artifacts(old_head=after, head=after) == []


def test_an_artifacts_folder_is_stranded_where_the_top_of_the_tree_was_renamed(grove: Path) -> None:
	_write(grove, rel="Meadow/Instances/P/Old/Old.mdai")
	_git("add", "-A", root=grove)
	before = _commit(grove, message="concepts")
	_write(grove, rel="Meadow/Instances/P/Old/Artifacts/Note/Note.mdai")
	(grove / "Subconcepts/Cultivar/Instances/P/Old").mkdir(parents=True)
	_git("mv", "Meadow/Instances/P/Old/Old.mdai", "Subconcepts/Cultivar/Instances/P/Old/Old.mdai", root=grove)
	after = _commit(grove, message="the top of the tree is renamed")
	assert grove_version_control_py_module.stranded_artifacts(old_head=before, head=after) == [
		"Meadow/Instances/P/Old/Artifacts"
	]
