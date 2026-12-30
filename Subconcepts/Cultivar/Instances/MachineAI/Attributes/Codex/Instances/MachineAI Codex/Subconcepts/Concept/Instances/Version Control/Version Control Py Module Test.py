import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import heading_hook_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_remote_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Several writers keep their work in separate folders and exchange it
# through a local repository. No network service is needed.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_private_ignore_patterns_never_reach_shared_files(monkeypatch) -> None:
	def answers(hook):
		return [{"concept": "Secret", "path": "Subconcepts/Cultivar/Instances/Book/Artifacts/Secret/Secret.mdai",
			"mdai_heading": "Introduces MachineAI Dependencies", "answer": "### Version Control\n\n#### Ignores\n\n```\n*.secret\n```"}]

	monkeypatch.setattr(heading_hook_py_module, "collect", answers)
	with pytest.raises(ValueError, match="private"):
		version_control_py_module.ignore_files(py_bootstrap.GROVE_FOLDER_ROOT)


@pytest.mark.usefixtures("dependency_sections")
def test_prose_outside_the_gitignore_fence_is_not_an_ignore_line(
	tmp_path: Path,
) -> None:
	_exclude(
		tmp_path,
		concept="Alpha",
		ignore=["keep-me"],
	)
	path = tmp_path / "Alpha.mdai"
	path.write_text(
		path.read_text(encoding="utf-8") + "\nnot a pattern\n",
		encoding="utf-8",
	)
	assert version_control_py_module.ignore_files(tmp_path)[".gitignore"] == _with_header(
		".gitignore", groups="\n# Alpha\nkeep-me\n",
	)


@pytest.mark.usefixtures("dependency_sections")
def test_keep_searchable_is_read_from_its_own_fence_under_git_ignore(tmp_path: Path) -> None:
	_exclude(
		tmp_path,
		concept="Alpha",
		ignore=["**/Artifacts/", ".env"],
		keep_searchable=["**/Artifacts/"],
	)
	files = version_control_py_module.ignore_files(tmp_path)
	assert files[".gitignore"] == _with_header(".gitignore", groups="\n# Alpha\n**/Artifacts/\n.env\n")
	assert files[".ignore"] == _with_header(".ignore", groups="\n# Alpha\n!**/Artifacts/\n")


@pytest.mark.usefixtures("dependency_sections")
def test_each_concept_has_its_group_under_its_plain_name(tmp_path: Path) -> None:
	_exclude(
		tmp_path,
		concept="Beta",
		ignore=["beta-out/", "shared"],
	)
	_exclude(
		tmp_path,
		concept="Alpha",
		ignore=["/Tended Codebases/", "*.alpha", "shared"],
		keep_searchable=["/Tended Codebases/"],
	)
	(tmp_path / "Gamma.mdai").write_text("# Gamma\n")

	files = version_control_py_module.ignore_files(tmp_path)

	assert files[".gitignore"] == _with_header(
		".gitignore",
		groups="\n# Alpha\n/Tended Codebases/\n*.alpha\nshared\n\n# Beta\nbeta-out/\nshared\n",
	)
	assert files[".ignore"] == _with_header(".ignore", groups="\n# Alpha\n!/Tended Codebases/\n")


def test_two_shared_files_of_one_concept_keep_a_single_group(monkeypatch) -> None:
	def collect(hook):
		return [
			{"concept": "Book", "path": path, "mdai_heading": "Introduces MachineAI Dependencies",
				"answer": f"### Version Control\n\n#### Ignores\n\n```\n{line}\n```\n\n#### Keep Searchable\n\n```\n{line}\n```"}
			for path, line in [("Book.mdai", "shelf/"), ("Book Standard.mdai", "*.draft")]
		]

	monkeypatch.setattr(heading_hook_py_module, "collect", collect)
	generated = version_control_py_module.ignore_files(py_bootstrap.GROVE_FOLDER_ROOT)
	assert generated[".gitignore"] == _with_header(".gitignore", groups="\n# Book\nshelf/\n*.draft\n")
	assert generated[".ignore"] == _with_header(".ignore", groups="\n# Book\n!shelf/\n!*.draft\n")


@pytest.mark.usefixtures("dependency_sections")
def test_writing_the_ignore_files_drops_each_line_no_declaration_holds(tmp_path: Path) -> None:
	_exclude(tmp_path, concept="Alpha", ignore=[".env", "/build/"])
	files = version_control_py_module.ignore_files(tmp_path)
	version_control_py_module.write_ignore_files(tmp_path, expected=files)
	gitignore = tmp_path / ".gitignore"
	gitignore.write_text(gitignore.read_text(encoding="utf-8") + "undeclared/\n", encoding="utf-8")
	(tmp_path / ".ignore").unlink()
	_exclude(tmp_path, concept="Alpha", ignore=[".env"])
	files = version_control_py_module.ignore_files(tmp_path)

	written = version_control_py_module.write_ignore_files(tmp_path, expected=files)

	assert written == [".gitignore", ".ignore"]
	assert gitignore.read_text(encoding="utf-8") == files[".gitignore"]
	assert (tmp_path / ".ignore").read_text(encoding="utf-8") == files[".ignore"]
	assert "/build/" not in files[".gitignore"].splitlines()


@pytest.mark.usefixtures("dependency_sections")
def test_ignore_files_that_hold_the_declared_lines_are_left_as_they_are(tmp_path: Path) -> None:
	_exclude(tmp_path, concept="Alpha", ignore=[".env"])
	files = version_control_py_module.ignore_files(tmp_path)
	version_control_py_module.write_ignore_files(tmp_path, expected=files)
	crlf = files[".gitignore"].replace("\n", "\r\n").encode("utf-8")
	(tmp_path / ".gitignore").write_bytes(crlf)
	assert version_control_py_module.write_ignore_files(tmp_path, expected=files) == []
	assert (tmp_path / ".gitignore").read_bytes() == crlf


@pytest.mark.usefixtures("dependency_sections")
def test_the_ignore_lines_of_the_grove_sit_under_its_own_name(tmp_path: Path) -> None:
	_exclude(tmp_path, concept="Alpha", ignore=[".env"])
	_exclude(tmp_path, concept="Grove", ignore=["/team-notes/"], keep_searchable=["/team-notes/"])

	files = version_control_py_module.ignore_files(tmp_path)

	assert files[".gitignore"] == _with_header(
		".gitignore",
		groups="\n# Alpha\n.env\n\n# Grove\n/team-notes/\n",
	)
	assert files[".ignore"] == _with_header(".ignore", groups="\n# Grove\n!/team-notes/\n")


@pytest.mark.usefixtures("dependency_sections")
def test_both_files_are_checked_before_writing_either(tmp_path: Path) -> None:
	files = version_control_py_module.ignore_files(tmp_path)
	target = tmp_path / "unrelated"
	target.write_text("draft\n")
	(tmp_path / ".ignore").symlink_to(target)
	with pytest.raises(ValueError, match=r"\.ignore must be a regular file"):
		version_control_py_module.write_ignore_files(tmp_path, expected=files)
	assert target.read_text() == "draft\n"
	assert not (tmp_path / ".gitignore").exists()


@pytest.mark.usefixtures("dependency_sections")
def test_the_same_comparison_verifies_the_repair(tmp_path: Path, monkeypatch) -> None:
	files = version_control_py_module.ignore_files(tmp_path)
	monkeypatch.setattr(Path, "write_text", lambda *args, **kwargs: 0)
	with pytest.raises(ValueError, match=r"After writing, \.gitignore, \.ignore"):
		version_control_py_module.write_ignore_files(tmp_path, expected=files)


def test_files_at_reads_one_committed_tree(grove: Path) -> None:
	name = "line\nbreak"
	(grove / name).write_bytes(b"\0one\xff")
	commit = version_control_py_module.commit_paths([name], message="first")
	(grove / name).unlink()
	_write(grove, rel="new")
	_git("add", "-A", root=grove)
	files = version_control_py_module.files_at(commit=commit)
	assert files[name] == b"\0one\xff"
	assert "new" not in files
	assert version_control_py_module.tracked_paths(commit=commit) == sorted(files)
	with pytest.raises(UnicodeDecodeError):
		version_control_py_module.text_at(name, commit=commit)
	with pytest.raises(RuntimeError):
		version_control_py_module.files_at(commit="f" * 40)


def test_a_folder_keeps_the_links_and_file_bytes_of_one_commit(grove: Path) -> None:
	folder = grove / "Web[*]"
	(folder / "pages").mkdir(parents=True)
	page = folder / "pages" / "one\tline\nbreak"
	page.write_bytes(b"one\0\xff")
	link = folder / "latest"
	link.symlink_to(page.relative_to(folder))
	(grove / "Web*").mkdir()
	(grove / "Web*/elsewhere").touch()
	first = version_control_py_module.commit_paths(["Web[*]", "Web*"], message="pages")
	page.write_bytes(b"two")
	link.unlink()
	link.write_bytes(b"regular")
	second = version_control_py_module.commit_paths(["Web[*]"], message="changed")
	path = page.relative_to(folder).as_posix()
	assert version_control_py_module.folder_at("Web[*]", commit=first) == {path: None, "latest": path}
	assert version_control_py_module.folder_at("Web[*]", commit=second)["latest"] is None
	assert version_control_py_module.file_bytes_at(f"Web[*]/{path}", commit=first) == b"one\0\xff"
	assert version_control_py_module.file_bytes_at(f"Web[*]/{path}", commit=second) == b"two"
	assert version_control_py_module.folder_at("missing", commit=first) == {}
	with pytest.raises(RuntimeError):
		version_control_py_module.file_bytes_at("missing", commit=first)
	with pytest.raises(ValueError):
		version_control_py_module.folder_at("Web[*]", commit="HEAD")
	with pytest.raises(ValueError):
		version_control_py_module.folder_at("../Web", commit=first)


def test_a_listed_name_is_kept_whole_whatever_it_holds(grove: Path) -> None:
	_write(grove, rel="a name.txt")
	_write(grove, rel="line\nbreak.txt")
	listed = version_control_py_module.uncommitted_paths()
	assert sorted(listed) == ["a name.txt", "line\nbreak.txt"]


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


def test_a_search_can_include_the_same_ignored_folder_at_the_root(grove: Path) -> None:
	book = "books/Recipes/ignored/Order.mdai"
	shop = "ignored/Order.mdai"
	for path in (book, shop, "ignored/draft.txt", "books/ignored/draft.txt", "cache/ignored/Order.mdai"):
		_write(grove, rel=path)
	assert version_control_py_module.ignored_paths(under="books", folder="ignored", name="*.mdai") == [book]
	assert version_control_py_module.ignored_paths(
		under="books", folder="ignored", include_root=True, name="*.mdai"
	) == [book, shop]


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
		version_control_remote_py_module.has_remote()
	with pytest.raises(RuntimeError, match="Could not run"):
		version_control_py_module.uncommitted_paths()


def test_a_filename_keeps_its_own_line_breaks_through_a_commit(grove: Path) -> None:
	name = "first\rsecond\r\nthird"
	_write(grove, rel=name)
	assert version_control_py_module.uncommitted_paths() == [name]
	commit = version_control_py_module.commit_paths([name], message="new file")
	assert version_control_py_module.text_at(name, commit=commit) == "x"
	assert version_control_py_module.uncommitted_paths() == []


def test_a_name_git_does_not_hold_resolves_to_no_commit(grove: Path) -> None:
	head = _git("rev-parse", "HEAD", root=grove).strip()
	assert version_control_py_module.commit_of("HEAD") == head
	assert version_control_py_module.commit_of("refs/heads/nowhere") is None
	# A tag with a message of its own holds an object, which is followed.
	_git("tag", "-a", "v0", "-m", "the first", root=grove)
	assert _git("rev-parse", "refs/tags/v0", root=grove).strip() != head
	assert version_control_py_module.commit_of("refs/tags/v0") == head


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
	version_control_branch_py_module.create_branch(short, commit=later)
	version_control_py_module.make_tag(short, commit=later)
	assert version_control_py_module.commit_of(short, id_only=True) == reviewed
	assert version_control_py_module.commit_of(short.upper(), id_only=True) == reviewed
	assert version_control_py_module.commit_of(reviewed.upper(), id_only=True) == reviewed
	assert version_control_branch_py_module.branch_commit(short) == later
	assert version_control_py_module.commit_of("HEAD", id_only=True) is None
	assert version_control_py_module.commit_of(reviewed[:6], id_only=True) is None
	tree = _git("rev-parse", "HEAD^{tree}", root=grove).strip()
	assert version_control_py_module.commit_of(tree, id_only=True) is None


def test_a_branch_and_tag_can_name_different_commits_with_the_same_name(grove: Path) -> None:
	first = version_control_py_module.current_commit()
	_git("branch", "ready", root=grove)
	second = _commit(grove, message="next")
	version_control_py_module.make_tag("ready", commit=second)
	assert version_control_branch_py_module.branch_commit("ready") == first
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


def test_a_search_reads_the_requested_commit_alone(grove: Path) -> None:
	note = "notes/one/line\nbreak.txt"
	_write(grove, rel=note).write_text("Find [me].")
	_write(grove, rel="notes/two.txt").write_text("Find me.")
	_write(grove, rel="other/one.txt").write_text("Find [me].")
	first = version_control_py_module.commit_paths(["."], message="notes")
	(grove / note).unlink()
	last = version_control_py_module.commit_paths([note], message="remove a note")
	search = version_control_py_module.paths_containing
	assert search("[me]", commit=first, pattern="notes/*.txt") == [note]
	assert search("[me]", commit=last, pattern="notes/*.txt") == []
	with pytest.raises(RuntimeError):
		search("[me]", commit="0" * 40, pattern="notes/*.txt")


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


# A writer prepares a new file and an edit, and the commit is refused. The
# writer takes both back. A neighbor's prepared edit stays prepared, and
# every file on disk stays as it was written.
def test_unstaging_takes_back_the_named_paths_and_leaves_files_and_neighbors_alone(grove: Path) -> None:
	added = _write(grove, rel="line\nbreak*")
	edited = grove / ".gitignore"
	edited.write_bytes(b"later/")
	_write(grove, rel="neighbor.txt")
	_git("add", "-A", root=grove)
	version_control_py_module.unstage_paths([added.name, ".gitignore", "never here"])
	assert _git("diff", "--cached", "--name-only", root=grove).splitlines() == ["neighbor.txt"]
	assert added.read_text(encoding="utf-8") == "x"
	assert edited.read_bytes() == b"later/"
	version_control_py_module.unstage_paths([])
	assert _git("diff", "--cached", "--name-only", root=grove).splitlines() == ["neighbor.txt"]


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
	assert version_control_py_module.tracked_paths(commit=first, root=other) == ["old/a", "old/b"]
	second = version_control_py_module.commit_paths(["old", "new"], message="move", root=other)
	assert version_control_py_module.changed_paths(old=first, new=second, root=other) == [
		"new/a", "new/b", "old/a", "old/b",
	]
	assert version_control_py_module.uncommitted_paths(root=other) == []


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


def _exclude(root: Path, *, concept: str, ignore: list[str], keep_searchable: list[str] | None = None) -> None:
	lines = [f"# {concept}", "", "---", "", "## Introduces MachineAI Dependencies", "", "### Version Control", "", "#### Ignores", "", "```", *ignore, "```", ""]
	if keep_searchable is not None:
		lines.extend(["#### Keep Searchable", "", "```", *keep_searchable, "```", ""])
	(root / f"{concept}.mdai").write_text("\n".join(lines), encoding="utf-8")


# The text of an ignore file: the lines it opens on, then `groups`.
def _with_header(name: str, *, groups: str) -> str:
	headers = {
		".gitignore": (
			"# pycli install_dependencies_py_script writes this file whole from Version Control / Ignores on shared files.",
			"# An ignore line of your own goes in .git/info/exclude.",
		),
		".ignore": (
			"# pycli install_dependencies_py_script writes this file whole from Keep Searchable on shared files.",
			"# ripgrep and the search of the IDE leave out what .gitignore lists, and each line here brings a path back into both.",
		),
	}
	return "\n".join(headers[name]) + "\n" + groups
