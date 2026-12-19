import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Several writers keep their work in separate folders and exchange it
# through a local repository. No network service is needed.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_a_listed_name_is_kept_whole_whatever_it_holds(grove: Path) -> None:
	_write(grove, rel="a name.txt")
	_write(grove, rel="line\nbreak.txt")
	listed = version_control_py_module.uncommitted_paths()
	assert sorted(listed) == ["a name.txt", "line\nbreak.txt"]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A transport and embedded credentials change how the same project is reached.
def test_the_same_repository_can_have_several_addresses() -> None:
	assert version_control_py_module.same_repository(
		"writer@host:owner/work.git", right="https://writer:token@HOST/owner/work"
	)
	assert not version_control_py_module.same_repository(
		"writer@host:owner/work.git", right="https://host/other/work"
	)
	assert version_control_py_module.repository_name("writer@host:owner/work.git") == "work"


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

def test_git_that_exits_non_zero_is_raised_only_by_the_form_that_raises(grove: Path) -> None:
	assert version_control_py_module._run("rev-parse", "nowhere").returncode != 0
	with pytest.raises(RuntimeError, match="git rev-parse failed"):
		version_control_py_module._git("rev-parse", "nowhere")


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_a_merge_open_in_a_worktree_is_seen_from_that_folder_alone(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_diverge(grove)
	worktree = grove / "worktree"
	_git("worktree", "add", "-q", str(worktree), "-b", "work", root=grove)
	_merge_theirs(worktree)
	# In a `@Version Control Worktree` `.git` is a file, and its MERGE_HEAD sits elsewhere.
	assert (worktree / ".git").is_file()
	assert not version_control_py_module.merge_in_progress()
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", worktree)
	assert version_control_py_module.merge_in_progress()


# Two writers changed one plan, and the folder holds a note nobody has committed.
def test_a_conflict_is_previewed_settled_and_concluded_without_taking_other_work(grove: Path) -> None:
	head, incoming = _conflict(grove)
	assert version_control_py_module.merge_blockers(incoming, head=head) == []
	_, conflicts = version_control_py_module.preview_merge(head=head, commit=incoming)
	assert conflicts == ["plan"]
	assert not version_control_py_module.merge_in_progress()
	assert (grove / "plan").read_text(encoding="utf-8") == "mine"
	version_control_py_module.begin_merge(incoming, expected=head)
	assert version_control_py_module.merging_commit() == incoming
	assert version_control_py_module.conflicting_paths() == ["plan"]
	assert version_control_py_module.unresolved_paths(excluding=set()) == ["plan"]
	(grove / "plan").write_text("both", encoding="utf-8")
	assert version_control_py_module.unresolved_paths(excluding=set()) == []
	version_control_py_module.finish_merge(include=set())
	merged = version_control_py_module.current_commit()
	for side in (head, incoming):
		assert version_control_py_module.is_ancestor(ancestor=side, descendant=merged)
	assert version_control_py_module.text_at("plan", commit=merged) == "both"
	assert version_control_py_module.text_at("note", commit=merged) == "start"
	assert version_control_py_module.uncommitted_paths() == ["note"]


def test_an_aborted_merge_leaves_the_folder_as_it_was(grove: Path) -> None:
	head, incoming = _conflict(grove)
	version_control_py_module.begin_merge(incoming, expected=head)
	version_control_py_module.abort_merge()
	assert not version_control_py_module.merge_in_progress()
	assert version_control_py_module.current_commit() == head
	assert (grove / "plan").read_text(encoding="utf-8") == "mine"
	assert not (grove / "arrived").exists()
	assert (grove / "note").read_text(encoding="utf-8") == "unfinished"


# A generated file is made again after a merge, so neither side of it needs judging.
def test_the_local_side_of_a_conflict_can_be_kept_even_where_it_was_deleted(grove: Path) -> None:
	_save(grove, files={"index": "old", "retired index": "old", "plan": "draft"})
	head, incoming = _two_writers(
		grove,
		ours={"index": "mine", "retired index": None, "plan": "mine"},
		theirs={"index": "theirs", "retired index": "theirs", "plan": "theirs"},
	)
	version_control_py_module.begin_merge(incoming, expected=head)
	generated = {"index", "retired index"}
	version_control_py_module.keep_local_files(generated)
	assert (grove / "index").read_text(encoding="utf-8") == "mine"
	assert not (grove / "retired index").exists()
	assert version_control_py_module.unresolved_paths(excluding=generated) == ["plan"]


def test_unfinished_work_a_merge_would_take_in_or_lose_is_named_first(grove: Path) -> None:
	head, incoming = _conflict(grove)
	(grove / "plan").write_text("half done", encoding="utf-8")
	_write(grove, rel="prepared")
	_git("add", "prepared", root=grove)
	assert version_control_py_module.merge_blockers(incoming, head=head) == ["plan", "prepared"]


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
		version_control_py_module.begin_merge(incoming, expected=head)
	assert not version_control_py_module.merge_in_progress()
	assert version_control_py_module.current_commit() == head
	assert work.read_text(encoding="utf-8") == "x"


# A file this side stopped tracking and now ignores stays where it is, since the
# merge has nothing to write there.
def test_an_ignored_file_out_of_the_way_holds_no_merge_back(grove: Path) -> None:
	_save(grove, files={"ignored/key": "shared"})
	head, incoming = _two_writers(grove, ours={"ignored/key": None}, theirs={"theirs": "theirs"})
	kept = _write(grove, rel="ignored/key")
	version_control_py_module.begin_merge(incoming, expected=head)
	assert version_control_py_module.merging_commit() == incoming
	assert kept.read_text(encoding="utf-8") == "x"


# A reviewer can read an id out in short. A name can move after the review.
def test_a_merge_opens_from_a_short_id_and_never_from_a_name(grove: Path) -> None:
	head, incoming = _two_writers(grove, ours={"mine": "mine"}, theirs={"theirs": "theirs"})
	with pytest.raises(ValueError):
		version_control_py_module.begin_merge("theirs", expected=head)
	assert not version_control_py_module.merge_in_progress()
	version_control_py_module.begin_merge(incoming[:10].upper(), expected=head)
	assert version_control_py_module.merging_commit() == incoming


def test_a_merge_reviewed_before_another_commit_is_refused(grove: Path) -> None:
	head, incoming = _two_writers(grove, ours={"mine": "mine"}, theirs={"theirs": "theirs"})
	_commit(grove, message="another writer's")
	with pytest.raises(RuntimeError, match="moved"):
		version_control_py_module.begin_merge(incoming, expected=head)
	assert not version_control_py_module.merge_in_progress()


def test_the_version_control_branch_that_is_open_is_read_from_git(grove: Path) -> None:
	_git("switch", "-q", "-c", "book", root=grove)
	assert version_control_py_module.current_version_control_branch() == "book"
	_git("switch", "-q", "--detach", root=grove)
	assert version_control_py_module.current_version_control_branch() is None


def test_uncommitted_paths_lists_what_git_status_lists(grove: Path) -> None:
	tracked = _write(grove, rel="tracked.txt")
	_git("add", "tracked.txt", root=grove)
	_commit(grove, message="tracked")
	tracked.write_text("edited", encoding="utf-8")
	_write(grove, rel="added.txt")
	_git("add", "added.txt", root=grove)
	_write(grove, rel="new.txt")
	_write(grove, rel="ignored/note.txt")
	assert version_control_py_module.uncommitted_paths(tracked_only=True) == ["added.txt", "tracked.txt"]
	# The ignored file is not listed, as `git status` does not list it.
	assert version_control_py_module.uncommitted_paths() == ["added.txt", "new.txt", "tracked.txt"]


def test_a_commit_holds_itself_and_each_commit_behind_it(grove: Path) -> None:
	first = _git("rev-parse", "HEAD", root=grove).strip()
	second = _git("commit-tree", "HEAD^{tree}", "-p", first, "-m", "second", root=grove).strip()
	side = _git("commit-tree", "HEAD^{tree}", "-p", first, "-m", "side", root=grove).strip()
	assert version_control_py_module.is_ancestor(ancestor=first, descendant=second)
	assert version_control_py_module.is_ancestor(ancestor=second, descendant=second)
	assert not version_control_py_module.is_ancestor(ancestor=second, descendant=first)
	assert not version_control_py_module.is_ancestor(ancestor=side, descendant=second)
	with pytest.raises(RuntimeError):
		version_control_py_module.is_ancestor(ancestor="0" * 39 + "1", descendant=second)


def test_an_unavailable_system_cannot_report_an_empty_repository(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	monkeypatch.setenv("PATH", str(grove / "nowhere"))
	with pytest.raises(RuntimeError, match="Could not run"):
		version_control_py_module.has_remote()
	with pytest.raises(RuntimeError, match="Could not run"):
		version_control_py_module.uncommitted_paths()


def test_a_filename_keeps_its_own_line_breaks_through_a_commit(grove: Path) -> None:
	name = "first\rsecond\r\nthird"
	_write(grove, rel=name)
	assert version_control_py_module.uncommitted_paths() == [name]
	commit = version_control_py_module.commit_paths([name], message="new file")
	assert version_control_py_module.text_at(name, commit=commit) == "x"
	assert version_control_py_module.uncommitted_paths() == []


def test_a_branch_name_cannot_ask_for_an_earlier_commit(grove: Path) -> None:
	current = _commit(grove, message="another")
	version_control_py_module.create_branch("ready", commit=current)
	with pytest.raises(ValueError):
		version_control_py_module.branch_commit("ready^")
	assert version_control_py_module.branch_commit("ready") == current


def test_a_request_to_advance_to_an_older_version_fails(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	current = _commit(grove, message="another")
	with pytest.raises(RuntimeError):
		version_control_py_module.fast_forward(first, expected=current)
	assert version_control_py_module.current_commit() == current


def test_existing_repository_data_cannot_become_a_private_history(grove: Path) -> None:
	for name in ("objects", "refs", "config", "worktrees"):
		with pytest.raises(ValueError):
			version_control_py_module.private_history(name)
	assert not (grove / ".git" / "objects" / "HEAD").exists()
	name = "private"
	folder = version_control_py_module.private_history_folder(name)
	folder.mkdir()
	(folder / "mine").write_text("leave here", encoding="utf-8")
	with pytest.raises(RuntimeError):
		version_control_py_module.private_history(name)
	assert list(folder.iterdir()) == [folder / "mine"]


# Listing remotes in a folder without a repository is a failed read.
def test_a_failed_remote_lookup_is_distinct_from_a_repository_with_no_remote(tmp_path: Path) -> None:
	with pytest.raises(RuntimeError, match="remote"):
		version_control_py_module.has_remote(root=tmp_path)


# A `@Version Control Worktree` points at its primary folder, so moving that
# folder leaves it pointing at nothing.
def test_a_repository_that_cannot_be_read_is_distinct_from_a_folder_with_none(tmp_path: Path) -> None:
	assert version_control_py_module.worktree_root(root=tmp_path) is None
	primary = tmp_path / "primary"
	primary.mkdir()
	_git("init", "-q", root=primary)
	apart = tmp_path / "apart"
	version_control_py_module.open_worktree(apart, name="apart", commit=_commit(primary, message="start"), root=primary)
	assert version_control_py_module.worktree_root(root=apart) == apart.resolve()
	primary.rename(tmp_path / "moved")
	with pytest.raises(RuntimeError, match="Could not read the repository"):
		version_control_py_module.worktree_root(root=apart)


def test_a_remote_is_one_named_origin(grove: Path) -> None:
	assert not version_control_py_module.has_remote()
	_git("remote", "add", "upstream", str(grove), root=grove)
	assert not version_control_py_module.has_remote()
	_git("remote", "add", "origin", str(grove), root=grove)
	assert version_control_py_module.has_remote()


def test_reading_the_remote_brings_its_commit_and_tags_without_moving_the_open_branch(grove: Path) -> None:
	remote = _remote(grove)
	version_control_branch = version_control_py_module.current_version_control_branch()
	other = grove.with_name(f"{grove.name}-other")
	_git("clone", "-q", str(remote), str(other), root=grove)
	pushed = _commit(other, message="made elsewhere")
	_git("tag", "v1", root=other)
	_git("push", "-q", "origin", version_control_branch, "v1", root=other)
	assert version_control_py_module.remote_branch_commit(version_control_branch) == pushed
	assert version_control_py_module.commit_of("refs/tags/v1") == pushed
	# The `@Version Control Branch` the folder is on is where it was: the caller only asked to read.
	assert version_control_py_module.commit_of("HEAD") != pushed


# The version of a `@Grove` is counted from the tags on its history. A `@Release`
# made on one `@Machine` tags work another already has.
def test_following_a_branch_brings_each_tag_on_its_history(grove: Path) -> None:
	remote = _remote(grove)
	shared = version_control_py_module.current_version_control_branch()
	released = version_control_py_module.current_commit()
	_git("switch", "-q", "-c", "mine", root=grove)
	version_control_py_module.follow_branch(shared)
	assert version_control_py_module.tags() == {}
	_git("tag", "v0.1", shared, root=remote)
	version_control_py_module.follow_branch(shared)
	assert version_control_py_module.tags() == {"v0.1": released}


def test_following_an_unreachable_remote_explains_why_in_one_line(grove: Path) -> None:
	_git("remote", "add", "origin", str(grove.with_name("nowhere.git")), root=grove)
	with pytest.raises(RuntimeError, match="does not appear to be a git repository") as refused:
		version_control_py_module.follow_branch("book")
	assert "\n" not in str(refused.value)


def test_a_name_git_does_not_hold_resolves_to_no_commit(grove: Path) -> None:
	head = _git("rev-parse", "HEAD", root=grove).strip()
	assert version_control_py_module.commit_of("HEAD") == head
	assert version_control_py_module.commit_of("refs/heads/nowhere") is None
	# A tag with a message of its own holds an object, which is followed.
	_git("tag", "-a", "v0", "-m", "the first", root=grove)
	assert _git("rev-parse", "refs/tags/v0", root=grove).strip() != head
	assert version_control_py_module.commit_of("refs/tags/v0") == head


def test_each_worktree_is_named_with_its_version_control_branch_and_whether_it_is_bare_or_gone(grove: Path) -> None:
	_git("branch", "-m", "book", root=grove)
	_git("worktree", "add", "-q", "-b", "alpha", ".worktrees/alpha", root=grove)
	_git("worktree", "add", "-q", "--detach", ".worktrees/loose", root=grove)
	_git("worktree", "add", "-q", "-b", "lost", ".worktrees/lost", root=grove)
	(grove / ".worktrees/lost").rename(grove.with_name(f"{grove.name}-lost"))

	registered = version_control_py_module.registered_worktrees(root=grove / ".worktrees/alpha")

	def worktree(version_control_branch: str | None, *, gone: bool = False) -> version_control_py_module.Worktree:
		return version_control_py_module.Worktree(version_control_branch=version_control_branch, bare=False, gone=gone)

	assert registered == {
		grove.resolve(): worktree("book"),
		(grove / ".worktrees/alpha").resolve(): worktree("alpha"),
		(grove / ".worktrees/loose").resolve(): worktree(None),
		(grove / ".worktrees/lost").resolve(): worktree("lost", gone=True),
	}


def test_a_worktree_of_a_bare_repository_is_named_beside_the_bare_one(grove: Path) -> None:
	bare = _remote(grove)
	_git("worktree", "add", "-q", "--detach", str(grove / "beside"), root=bare)
	registered = version_control_py_module.registered_worktrees(root=grove / "beside")
	assert registered[bare.resolve()].bare
	assert not registered[(grove / "beside").resolve()].bare


def test_a_repository_with_longer_commit_ids_can_resolve_an_approval(grove: Path) -> None:
	folder = grove.with_name("longer-ids")
	folder.mkdir()
	_git("init", "-q", "--object-format=sha256", root=folder)
	_write(folder, rel="work")
	commit = version_control_py_module.commit_paths(["work"], message="start", root=folder)
	assert len(commit) == 64
	for name in (commit[:8], commit[:-1], commit):
		assert version_control_py_module.valid_commit_id(name)
		assert version_control_py_module.commit_of(name, id_only=True, root=folder) == commit


def test_an_approved_id_cannot_be_redirected_by_a_branch_or_tag_of_that_name(grove: Path) -> None:
	reviewed = version_control_py_module.current_commit()
	later = _commit(grove, message="later")
	short = reviewed[:8]
	version_control_py_module.create_branch(short, commit=later)
	version_control_py_module.make_tag(short, commit=later)
	assert version_control_py_module.commit_of(short, id_only=True) == reviewed
	assert version_control_py_module.commit_of(short.upper(), id_only=True) == reviewed
	assert version_control_py_module.commit_of(reviewed.upper(), id_only=True) == reviewed
	assert version_control_py_module.branch_commit(short) == later
	assert version_control_py_module.commit_of("HEAD", id_only=True) is None
	assert version_control_py_module.commit_of(reviewed[:6], id_only=True) is None
	tree = _git("rev-parse", "HEAD^{tree}", root=grove).strip()
	assert version_control_py_module.commit_of(tree, id_only=True) is None


def test_a_branch_and_tag_can_name_different_commits_with_the_same_name(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	_git("branch", "ready", root=grove)
	second = _commit(grove, message="next")
	version_control_py_module.make_tag("ready", commit=second)
	assert version_control_py_module.branch_commit("ready") == first
	assert version_control_py_module.tags(prefix="rea") == {"ready": second}
	assert version_control_py_module.commits(since=first, until=second) == [(second, "next")]
	assert version_control_py_module.commits(since=second, until=second) == []
	assert version_control_py_module.common_commit(left=second, right=first) == first
	assert version_control_py_module.same_files(left=first, right=second)
	assert version_control_py_module.first_commits(second) == [(first, "root")]
	assert version_control_py_module.text_at("missing", commit=first) is None
	with pytest.raises(RuntimeError):
		version_control_py_module.make_tag("ready", commit=first)
	assert version_control_py_module.tags()["ready"] == second


def test_history_distinguishes_a_missing_path_from_an_unreadable_commit(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	_write(grove, rel="[old]/sub/note")
	_git("add", "-A", root=grove)
	last = _commit(grove, message="folder")
	assert version_control_py_module.folders_at("[old]", commit=first) is None
	assert version_control_py_module.folders_at("[old]", commit=last) == ["sub"]
	assert version_control_py_module.text_at("[old]/sub/note", commit=last) == "x"
	assert version_control_py_module.changed_paths(old=last, new=first, removed_only=True) == ["[old]/sub/note"]
	with pytest.raises(RuntimeError):
		version_control_py_module.holds_path("[old]", commit="nowhere")
	with pytest.raises(RuntimeError):
		version_control_py_module.common_commit(left=first, right="nowhere")


def test_a_local_move_cannot_discard_work_or_pass_another_writers_update(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	_git("branch", "ready", root=grove)
	next_commit = _commit(grove, message="one")
	last = _commit(grove, message="two")
	version_control_py_module.advance_branch("ready", expected=first, commit=next_commit)
	with pytest.raises(RuntimeError):
		version_control_py_module.advance_branch("ready", expected=first, commit=last)
	with pytest.raises(RuntimeError):
		version_control_py_module.advance_branch("ready", expected=next_commit, commit=first)
	with pytest.raises(RuntimeError):
		version_control_py_module.integrate_branch(
			"ready", expected=next_commit, commit=first, title="too early", summary="missing one"
		)
	assert version_control_py_module.branch_commit("ready") == next_commit
	assert version_control_py_module.current_commit() == last


def test_prepared_work_is_visible_even_if_the_file_on_disk_matches_the_commit(grove: Path) -> None:
	path = grove / ".gitignore"
	original = path.read_bytes()
	path.write_bytes(b"later/")
	_git("add", ".gitignore", root=grove)
	path.write_bytes(original)
	assert version_control_py_module.uncommitted_paths(tracked_only=True) == [".gitignore"]


def test_commit_covers_only_the_named_paths_and_preserves_a_neighbors_prepared_edit(grove: Path) -> None:
	wanted = "word[1].txt"
	neighbor = "word1.txt"
	_write(grove, rel=wanted)
	elsewhere = _write(grove, rel=neighbor)
	_git("add", neighbor, root=grove)
	elsewhere.write_text("a second edit", encoding="utf-8")
	odd = "line\nbreak*"
	_write(grove, rel=odd)
	_write(grove, rel="line\nbreak-two")
	before = version_control_py_module.current_commit()
	paths = [wanted, odd, wanted, "never here"]
	after = version_control_py_module.commit_paths(paths, message="just mine")
	assert version_control_py_module.changed_paths(old=before, new=after) == [odd, wanted]
	assert version_control_py_module.commit_paths(paths, message="again") == after
	assert _git("show", f":{neighbor}", root=grove) == "x"
	assert elsewhere.read_text(encoding="utf-8") == "a second edit"
	assert _git("diff", "--cached", "--name-only", root=grove).splitlines() == [neighbor]
	(grove / wanted).unlink()
	last = version_control_py_module.commit_paths([wanted], message="remove")
	assert version_control_py_module.changed_paths(old=after, new=last) == [wanted]
	assert _git("show", f":{neighbor}", root=grove) == "x"


def test_commit_rejects_a_list_that_could_name_another_file(grove: Path) -> None:
	_write(grove, rel="mine")
	for unsafe in ("", "../neighbor", "/elsewhere", "mine\0theirs"):
		with pytest.raises(ValueError):
			version_control_py_module.commit_paths(["mine", unsafe], message="invalid")
	assert _git("diff", "--cached", "--name-only", root=grove) == ""


# A path typed by hand or completed by a shell can close a folder with a slash
# or start from the current folder.
def test_a_path_is_committed_however_its_author_spells_it(grove: Path) -> None:
	for rel, spelled in (("notes/one", "notes/"), ("two", "./two"), ("notes/three", "notes//three")):
		_write(grove, rel=rel)
		before = version_control_py_module.current_commit()
		after = version_control_py_module.commit_paths([spelled], message=f"add {rel}")
		assert version_control_py_module.changed_paths(old=before, new=after) == [rel]
	assert version_control_py_module.uncommitted_paths() == []


def test_commit_and_move_a_folder_from_the_first_commit_onward(grove: Path) -> None:
	other = grove.parent / "new"
	other.mkdir()
	_git("init", "-q", root=other)
	_write(other, rel="old/a")
	_write(other, rel="old/b")
	first = version_control_py_module.commit_paths(["old"], message="first", root=other)
	version_control_py_module.move_path("old", destination="new", root=other)
	assert version_control_py_module.tracked_paths(root=other) == ["new/a", "new/b"]
	second = version_control_py_module.commit_paths(["old", "new"], message="move", root=other)
	assert version_control_py_module.changed_paths(old=first, new=second, root=other) == [
		"new/a", "new/b", "old/a", "old/b",
	]
	assert version_control_py_module.uncommitted_paths(root=other) == []


def test_two_open_folders_keep_their_edits_and_names_separate(grove: Path) -> None:
	before = version_control_py_module.current_commit()
	side = grove.parent / "work\napart"
	version_control_py_module.open_worktree(side, name="side", commit=before)
	assert version_control_py_module.is_linked_worktree(root=side)
	assert version_control_py_module.primary_worktree(root=side) == grove.resolve()
	assert version_control_py_module.worktree_state_folder(root=side) != version_control_py_module.worktree_state_folder()
	_write(side, rel="local")
	assert not version_control_py_module.uncommitted_paths()
	assert version_control_py_module.uncommitted_paths(root=side) == ["local"]
	with pytest.raises(RuntimeError):
		version_control_py_module.remove_worktree(side, name="side")
	with pytest.raises(RuntimeError):
		version_control_py_module.remove_worktree(side, name="another", discard=True)
	with pytest.raises(RuntimeError):
		version_control_py_module.delete_branch("side", expected=before)
	assert (side / "local").read_text(encoding="utf-8") == "x"
	held = version_control_py_module.commit_paths(["local"], message="separate", root=side)
	version_control_py_module.remove_worktree(side, name="side")
	with pytest.raises(RuntimeError):
		version_control_py_module.delete_branch("side", expected=before)
	assert version_control_py_module.branch_commit("side") == held
	assert version_control_py_module.current_commit() == before


def test_a_new_repository_can_take_a_source_without_importing_its_names(grove: Path) -> None:
	commit = version_control_py_module.current_commit()
	version_control_py_module.make_tag("source-tag", commit=commit)
	folder = grove.parent / "fresh"
	folder.mkdir()
	assert version_control_py_module.start_repository("new", source=str(grove), root=folder) == commit
	assert version_control_py_module.current_version_control_branch(root=folder) == "new"
	assert not version_control_py_module.has_remote(root=folder)
	assert version_control_py_module.tags(root=folder) == {}
	version_control_py_module.create_branch("extra", commit=commit, root=folder)
	assert version_control_py_module.branch_commit("extra", root=folder) == commit
	assert version_control_py_module.first_commits(commit, root=folder) == [(commit, "root")]
	with pytest.raises(RuntimeError):
		version_control_py_module.start_repository("again", source=str(grove), root=folder)


def test_a_push_preserves_the_other_writers_work_and_uses_only_the_requested_names(grove: Path) -> None:
	_remote(grove)
	first = version_control_py_module.current_commit()
	_git("branch", "local-only", root=grove)
	_git("branch", "ready", root=grove)
	_git("tag", "one", root=grove)
	_git("tag", "-a", "local-only-tag", "-m", "keep here", root=grove)
	_git("config", "push.followTags", "true", root=grove)
	version_control_py_module.push(branches={"ready": None}, tags=["one"])
	second = _commit(grove, message="next")
	version_control_py_module.push(branches={"review": second}, tags=[])
	held = version_control_py_module.remote_names()
	assert "local-only" not in held.branches
	assert held.branches["ready"] == first
	assert held.branches["review"] == second
	assert held.tags == {"one": first}
	with pytest.raises(RuntimeError):
		version_control_py_module.push(branches={"review": first}, tags=[])
	with pytest.raises(ValueError):
		version_control_py_module.push(branches={"review": "0" * 40}, tags=[])
	with pytest.raises(ValueError):
		version_control_py_module.push(branches={"review:other": second}, tags=[])
	version_control_py_module.push(branches={}, tags=[])
	assert version_control_py_module.remote_names() == held
	version_control_py_module.follow_branch("review", tag="one")
	assert version_control_py_module.branch_commit("review") == second


def test_remote_setup_resumes_locally_and_clears_only_its_own_address(grove: Path) -> None:
	address = "https://example.invalid/account/book.git"
	assert version_control_py_module.pending_remote() is None
	version_control_py_module.remember_pending_remote(address)
	assert version_control_py_module.pending_remote() == address
	assert not version_control_py_module.has_remote()
	version_control_py_module.add_remote("origin", address=address)
	version_control_py_module.remember_pending_remote(None)
	assert version_control_py_module.pending_remote() is None
	assert version_control_py_module.remote_address("origin") == address
	assert version_control_py_module.display_address("https://who:private@example.invalid/book.git") == "https://example.invalid/book"


def test_reversing_an_integration_leaves_its_original_and_the_next_commit_to_the_caller(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	version_control_py_module.create_branch("ready", commit=first)
	file = _write(grove, rel="work[1]")
	file.write_bytes(b"\x00\xfe")
	next_commit = version_control_py_module.commit_paths(["work[1]"], message="binary")
	merged = version_control_py_module.integrate_branch(
		"ready", expected=first, commit=next_commit, title="one", summary="include the work"
	)
	version_control_py_module.fast_forward(merged, expected=next_commit)
	file.write_bytes(b"unfinished")
	with pytest.raises(RuntimeError, match="unfinished"):
		version_control_py_module.revert(merged)
	assert file.read_bytes() == b"unfinished"
	file.write_bytes(b"\x00\xfe")
	_write(grove, rel="someone else")
	paths = version_control_py_module.revert(merged)
	assert paths == ["work[1]"]
	assert not file.exists()
	assert version_control_py_module.current_commit() == merged
	assert version_control_py_module.uncommitted_paths() == ["someone else", "work[1]"]
	reversed_commit = version_control_py_module.commit_paths(paths, message="reverse")
	assert version_control_py_module.is_ancestor(ancestor=merged, descendant=reversed_commit)
	assert version_control_py_module.revert(reversed_commit) == paths
	assert file.read_bytes() == b"\x00\xfe"
	assert (grove / "someone else").read_bytes() == b"x"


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


def _diverge(root: Path) -> None:
	# A `@Version Control Branch` named `theirs` that rewrites the one file the current one rewrites.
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


def _remote(grove: Path) -> Path:
	# A bare `@Version Control Repository` `grove` calls `origin`, holding what `grove` holds now.
	remote = grove.with_name(f"{grove.name}-remote.git")
	_git("clone", "-q", "--bare", str(grove), str(remote), root=grove)
	_git("remote", "add", "origin", str(remote), root=grove)
	return remote
