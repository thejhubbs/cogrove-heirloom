import json
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import artifact_history_py_module
import commit_a_writeset_py_script
import grove_version_control_py_module
import heading_hook_py_module
import py_lib_py_module
import version_control_branch_py_module


_PROMISE_FACET = "Subconcepts/Cultivar/Instances/P/Thing/Thing.mdai"
_ARTIFACT = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Note/Note.mdai"
_INSTANCE = "Subconcepts/Cultivar/Instances/P/Thing/Instances/Note/Note.mdai"
_OTHER = "Subconcepts/Cultivar/Instances/P/Thing/Artifacts/Other/Other.mdai"
_PROVIDER = "Subconcepts/Cultivar/Instances/P/Commit a Writeset/Commit a Writeset.mdai"
_CONSUMER = "Subconcepts/Cultivar/Instances/P/Artifact History/Artifact History.mdai"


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
	_write(tmp_path, rel=_PROVIDER, text=(
		"# Commit a Writeset\n\n---\n\n## Provides a `@Heading Hook`\n\n### Commits Files to a Separate History\n"
	))
	_write(tmp_path, rel=_CONSUMER, text=(
		"# Artifact History\n\n---\n\n## Commits Files to a Separate History\n\n"
		"`@Commit a Writeset - Provides a Heading Hook - Commits Files to a Separate History`\n"
	))
	_git("add", ".gitignore", _PROVIDER, _CONSUMER, root=tmp_path)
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
	promise_facet = _write(grove, rel=_PROMISE_FACET)
	grove_version_control_py_module.commit_writeset([promise_facet], message="thing")
	_diverge(grove)
	_merge_theirs(grove)
	promise_facet.write_text("edited", encoding="utf-8")
	with pytest.raises(RuntimeError, match="merge is open"):
		grove_version_control_py_module.commit_writeset([promise_facet], message="edit")
	assert _PROMISE_FACET not in _git("diff", "--cached", "--name-only", root=grove)
	# The refusal left the edit outside the merge, so it outlives the abort.
	_git("merge", "--abort", root=grove)
	assert promise_facet.read_text(encoding="utf-8") == "edited"


def test_a_writeset_matching_head_is_not_returned_as_committed_during_a_merge(
	grove: Path,
) -> None:
	promise_facet = _write(grove, rel=_PROMISE_FACET)
	grove_version_control_py_module.commit_writeset([promise_facet], message="thing")
	_diverge(grove)
	_merge_theirs(grove)
	with pytest.raises(RuntimeError, match="merge is open"):
		grove_version_control_py_module.commit_writeset([promise_facet], message="again")


# We submit the same wording twice, then keep it when the other branch comes in.
def test_only_the_merge_needs_a_new_commit_when_the_files_already_match(grove: Path) -> None:
	_diverge(grove)
	theirs = _git("rev-parse", "theirs", root=grove).strip()
	draft = _write(grove, rel="notes.txt", text="private notes")
	shared = _write(grove, rel="shared.txt", text="revised wording")

	ours = grove_version_control_py_module.commit_writeset([shared], message="revise wording")["committed"]
	assert _git("show", "HEAD:shared.txt", root=grove) == "revised wording"
	assert grove_version_control_py_module.commit_writeset([shared], message="again") == {"committed": ours}

	with grove_version_control_py_module.merge_turn() as mine:
		assert mine
		opened = grove_version_control_py_module.merge_in(
			theirs, label="theirs", base={}, open_merge=True
		)
		assert opened["status"] == "opened"
		shared.write_text("revised wording", encoding="utf-8")
		result = grove_version_control_py_module.conclude_merge_in(base={})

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
	promise_facet = _write(grove, rel=_PROMISE_FACET)
	note = _write(grove, rel=_ARTIFACT)
	sha = grove_version_control_py_module.commit_writeset([promise_facet, note], message="both")["committed"]
	committed = _git("show", "--name-only", "--format=", sha, root=grove).split()
	assert committed == [_PROMISE_FACET]
	# The index holds no change, and the note is still on disk, ignored.
	assert _git("status", "--porcelain", root=grove) == ""
	assert note.is_file()


def test_an_artifact_alone_leaves_the_head_of_the_grove_where_it_was(grove: Path) -> None:
	head = _git("rev-parse", "HEAD", root=grove).strip()
	note = _write(grove, rel=_ARTIFACT)
	assert grove_version_control_py_module.commit_writeset([note], message="note")["committed"] == head


# A file saved with the line endings of Windows is as its author left it.
def test_a_commit_leaves_the_line_endings_of_a_file(grove: Path) -> None:
	sample = grove / "sample.py"
	sample.write_bytes(b"x = 1\r\n")
	grove_version_control_py_module.commit_writeset([sample], message="sample")
	assert sample.read_bytes() == b"x = 1\r\n"


def test_commit_says_where_an_artifact_went(grove: Path) -> None:
	head = _git("rev-parse", "HEAD", root=grove).strip()
	_write(grove, rel=_ARTIFACT)
	result = grove_version_control_py_module.commit(message="note", paths=[_ARTIFACT])
	kept = _artifact_history("rev-parse", "HEAD", root=grove).strip()
	assert result == {"committed": head, "artifact_history": {"paths": [_ARTIFACT], "committed": kept}}


def test_commit_without_an_artifact_says_nothing_of_artifact_history(grove: Path) -> None:
	_write(grove, rel=_PROMISE_FACET)
	assert "artifact_history" not in grove_version_control_py_module.commit(message="thing", paths=[_PROMISE_FACET])


@pytest.mark.parametrize("message", ["t" * 73, "t" * 73 + "\n\nwhy", "a title\nand no blank line"])
def test_commit_refuses_a_message_with_no_short_title(grove: Path, message: str) -> None:
	_write(grove, rel=_PROMISE_FACET)
	head = _git("rev-parse", "HEAD", root=grove)
	with pytest.raises(ValueError, match="title"):
		grove_version_control_py_module.commit(message=message, paths=[_PROMISE_FACET])
	assert _git("rev-parse", "HEAD", root=grove) == head


def test_commit_takes_a_title_and_a_longer_body(grove: Path) -> None:
	_write(grove, rel=_PROMISE_FACET)
	message = "t" * 72 + "\n\n" + "why " * 40
	grove_version_control_py_module.commit(message=message, paths=[_PROMISE_FACET])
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


@pytest.mark.parametrize("caller", ["commit", "commit_writeset"])
@pytest.mark.parametrize("paths", [[_ARTIFACT], [_PROMISE_FACET], [_PROMISE_FACET, _ARTIFACT]])
def test_each_acceptance_reaches_the_consumer_once_even_when_nothing_changes(
	grove: Path, monkeypatch: pytest.MonkeyPatch, caller: str, paths: list[str]
) -> None:
	files = [_write(grove, rel=path) for path in paths]
	_write(grove, rel=_OTHER, text="a draft")
	before = _git("rev-parse", "HEAD", root=grove).strip()
	calls = []
	respond = artifact_history_py_module.after_writeset

	def record(original, *, message):
		calls.append((original, message))
		return respond(original, message=message)

	monkeypatch.setattr(artifact_history_py_module, "after_writeset", record)
	heads = []
	for message in ("submit", "again"):
		if caller == "commit":
			result = grove_version_control_py_module.commit(message=message, paths=paths)
		else:
			result = grove_version_control_py_module.commit_writeset(files, message=message)
		heads.append(result["committed"])
		assert ("artifact_history" in result) == (_ARTIFACT in paths)
	assert calls == [(paths, "submit"), (paths, "again")]
	assert heads[0] == heads[1] and (before != heads[0]) == (_PROMISE_FACET in paths)
	if _PROMISE_FACET in paths:
		assert _git("show", "--name-only", "--format=%s", "HEAD", root=grove).split() == ["submit", _PROMISE_FACET]
	if _ARTIFACT in paths:
		assert _artifact_history("log", "--name-only", "--format=%s", root=grove).split() == ["submit", _ARTIFACT]
	else:
		assert not (grove / ".git/artifacts").exists()


@pytest.mark.parametrize("refusal", ["merge", "before"])
def test_a_refusal_never_hands_off_the_artifacts(
	grove: Path, monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
	if refusal == "merge":
		_diverge(grove)
		_merge_theirs(grove)
	else:
		run = heading_hook_py_module.run
		required = heading_hook_py_module.Hook(
			reference="Missing - Provides a Heading Hook - Required", respond=lambda *_: pytest.fail(), on_error="fail"
		)
		monkeypatch.setattr(heading_hook_py_module, "run", lambda **kwargs: run(before=[required], **kwargs))
	monkeypatch.setattr(artifact_history_py_module, "after_writeset", lambda *a, **kw: pytest.fail("commit to Artifact History"))
	before = _git("rev-parse", "HEAD", root=grove)
	_write(grove, rel=_ARTIFACT)
	with pytest.raises(RuntimeError):
		grove_version_control_py_module.commit(message="note", paths=[_ARTIFACT])
	assert _git("rev-parse", "HEAD", root=grove) == before
	assert not (grove / ".git/artifacts").exists()


@pytest.mark.parametrize("removed", [_PROVIDER, _CONSUMER])
def test_the_accepted_commit_selects_the_response(grove: Path, removed: str, capsys) -> None:
	(grove / removed).unlink()
	_write(grove, rel=_ARTIFACT, text="kept")
	result = grove_version_control_py_module.commit(message="first", paths=[_ARTIFACT])
	kept = result["artifact_history"]["committed"]
	_write(grove, rel=_ARTIFACT, text="still a draft")
	result = grove_version_control_py_module.commit(message="remove", paths=[removed, _ARTIFACT])
	assert result["committed"] == _git("rev-parse", "HEAD", root=grove).strip()
	assert _ARTIFACT in result["artifact_history"]["error"] and _ARTIFACT in capsys.readouterr().err
	assert _artifact_history("rev-parse", "HEAD", root=grove).strip() == kept
	assert _artifact_history("show", f"HEAD:{_ARTIFACT}", root=grove) == "kept"


@pytest.mark.parametrize("failed", ["collection", "write"])
def test_the_script_reports_the_paths_to_retry_without_repeating_the_shared_commit(
	grove: Path, monkeypatch: pytest.MonkeyPatch, capsys, failed: str
) -> None:
	def refuse(*args, **kwargs):
		raise RuntimeError(f"{failed} failed")

	for path in (_PROMISE_FACET, _ARTIFACT, _OTHER):
		_write(grove, rel=path)
	with monkeypatch.context() as patch:
		if failed == "collection":
			patch.setattr(heading_hook_py_module, "collect", refuse)
		else:
			patch.setattr(artifact_history_py_module, "commit_paths", refuse)
		assert commit_a_writeset_py_script.main([
			"--message", "submit", "--paths", json.dumps([_PROMISE_FACET, _ARTIFACT, _OTHER])
		]) == 0
	printed = capsys.readouterr()
	result = json.loads(printed.out)
	assert _git("show", "--name-only", "--format=", result["committed"], root=grove).split() == [_PROMISE_FACET]
	assert not (grove / ".git/artifacts").exists()
	report = result["artifact_history"]
	assert report["paths"] == [_ARTIFACT, _OTHER]
	for detail in (f"{failed} failed", _ARTIFACT, _OTHER):
		assert detail in printed.err and detail in report["error"]
	retry = grove_version_control_py_module.commit_writeset(
		[grove / path for path in report["paths"]], message="save the notes"
	)
	assert retry["committed"] == result["committed"]
	assert retry["artifact_history"]["committed"] == _artifact_history("rev-parse", "HEAD", root=grove).strip()
	assert _artifact_history("ls-files", root=grove).splitlines() == sorted([_ARTIFACT, _OTHER])


def test_a_partial_response_names_the_missing_path(grove: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
	def first_only(paths, *, message):
		kept = artifact_history_py_module.commit_paths(paths[:1], message=message)
		return {"paths": paths[:1], "committed": kept}

	monkeypatch.setattr(artifact_history_py_module, "after_writeset", first_only)
	_write(grove, rel=_ARTIFACT)
	_write(grove, rel=_OTHER)
	result = grove_version_control_py_module.commit(message="notes", paths=[_ARTIFACT, _OTHER])
	assert result["artifact_history"]["paths"] == [_OTHER]
	assert _OTHER in result["artifact_history"]["error"] and _OTHER in capsys.readouterr().err
	assert _artifact_history("ls-files", root=grove).splitlines() == [_ARTIFACT]


def test_a_writeset_commits_to_both_repositories(grove: Path) -> None:
	promise_facet = _write(grove, rel=_PROMISE_FACET)
	note = _write(grove, rel=_ARTIFACT)
	grove_version_control_py_module.commit_writeset([promise_facet, note], message="both")
	assert _artifact_history("show", "--name-only", "--format=%s", "HEAD", root=grove).split() == ["both", _ARTIFACT]
	assert _git("status", "--porcelain", root=grove) == ""
	assert _ARTIFACT not in _git("log", "--name-only", "--format=", root=grove)


def test_a_failed_history_commit_leaves_the_writeset_committed(
	grove: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
	def refuse(*_args: object, **_kwargs: object) -> None:
		raise RuntimeError("index.lock exists")

	monkeypatch.setattr(artifact_history_py_module, "commit_paths", refuse)
	promise_facet = _write(grove, rel=_PROMISE_FACET)
	note = _write(grove, rel=_ARTIFACT)
	sha = grove_version_control_py_module.commit_writeset([promise_facet, note], message="both")["committed"]
	assert _git("show", "--name-only", "--format=", sha, root=grove).split() == [_PROMISE_FACET]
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
	assert _git("ls-files", "--", "Subconcepts/Cultivar/Instances/P/Thing", root=grove) == ""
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
	assert _git("ls-files", "--", "Subconcepts/Cultivar/Instances/P/Thing", root=grove) == ""
	assert _git("status", "--porcelain", root=grove) == ""


def test_move_refuses_a_destination_that_exists(grove: Path) -> None:
	source = _write(grove, rel=_PROMISE_FACET)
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
