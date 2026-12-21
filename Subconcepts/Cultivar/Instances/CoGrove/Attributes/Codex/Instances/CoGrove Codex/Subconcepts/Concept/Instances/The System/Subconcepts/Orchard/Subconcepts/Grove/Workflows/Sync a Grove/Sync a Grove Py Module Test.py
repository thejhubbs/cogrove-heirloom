import json
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import orchard_py_module
import sync_a_grove_py_module
import sync_a_grove_py_script
import grove_version_control_py_module
import version_control_py_module
import version_control_remote_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The `@Orchard` of `@The User` holds an `@Heirloom` and a `@Grove` planted
# from it the way `@Create a Grove` plants one: a `@Version Control Repository` of its own that starts
# at the commit the `@Heirloom` held, with a `@Main Branch`, a `@Staging Branch`, a
# `@Dev Branch`, a `v0.0`, and no `@Remote Repository`. `@The User` has since changed their
# `@Grove` as they liked.
#
# Each `@Landing` then arrives in the `@Heirloom`, as one merge commit with its name,
# as `@Sync Heirloom` would bring it, and `@The User` asks for it in their
# `@Grove`. `@Sync Probe Caches`, which regenerates the generated file of
# the `@Grove`, is stood in for, and a test reads where it ran.
#
# A second kind of `@Grove` was planted before a plant kept its source's
# history: a copy of the files of the `@Heirloom` under one first commit, whose
# message names the commit it was copied from.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# `@The User` changed one file, and a `@Landing` that touches another has arrived.
def test_a_grove_takes_what_arrived_in_the_heirloom_and_keeps_its_own_work(
	orchard: _Orchard,
) -> None:
	_commit(orchard.grove, files={"mine.txt": "my own\n"}, message="A file of my own")
	was = _head(orchard.grove)
	arrived = orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (True, "brought_in")
	assert result["commit"] == arrived
	assert [landing["title"] for landing in result["landings"]] == ["a-new-page"]
	assert (orchard.grove / "page.txt").read_text(encoding="utf-8") == "new\n"
	assert (orchard.grove / "mine.txt").read_text(encoding="utf-8") == "my own\n"
	assert [step["step"] for step in result["steps"]] == ["dependencies", "check"]
	assert set(orchard.machine.arrived_in) == {orchard.grove}
	# One merge commit, whose parents are the commit the `@Dev Branch` held and that of
	# the `@Heirloom`.
	assert _parents(orchard.grove) == [was, arrived]
	assert _title(orchard.grove) == f"Merge Heirloom Grove at {arrived[:8]} into dev"
	assert _git("status", "--porcelain", root=orchard.grove) == ""


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# sync_a_grove
#
# Nothing has arrived since the `@Grove` last took the `@Heirloom` in.
def test_nothing_new_is_a_clean_result_and_changes_nothing(orchard: _Orchard) -> None:
	_commit(orchard.grove, files={"mine.txt": "my own\n"}, message="A file of my own")
	was = _refs(orchard.grove)
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (True, "current")
	assert result["commit"] == _head(orchard.heirloom)
	assert _refs(orchard.grove) == was
	assert orchard.machine.ran_in == []


# A `@Grove` that was synced once is asked again, and then a second `@Landing` arrives.
def test_a_second_sync_starts_from_where_the_first_one_reached(orchard: _Orchard) -> None:
	_commit(orchard.grove, files={"mine.txt": "my own\n"}, message="A file of my own")
	first = orchard.land("a-new-page", files={"page.txt": "new\n"})
	orchard.sync()
	assert orchard.sync()["status"] == "current"
	orchard.land("a-second-page", files={"second.txt": "more\n"})
	result = orchard.sync()
	assert result["status"] == "brought_in"
	# Git kept the point the first sync reached, and nothing else writes it down.
	assert result["since"] == first
	assert [landing["title"] for landing in result["landings"]] == ["a-second-page"]
	assert result["commits"] == 2


# A `@Grove` with no commit of its own since it was planted.
def test_a_grove_with_no_work_of_its_own_moves_forward_onto_the_heirlooms_commit(
	orchard: _Orchard,
) -> None:
	arrived = orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert (result["status"], result["fast_forward"]) == ("brought_in", True)
	assert _head(orchard.grove) == arrived
	assert orchard.machine.ran_in == []


# `@The User` and a `@Landing` each changed the same line of one file.
def test_a_conflict_is_named_and_nothing_is_opened_until_asked(orchard: _Orchard) -> None:
	_commit(orchard.grove, files={"README.md": "one\nMINE\nthree\n"}, message="My README")
	orchard.land("a-new-readme", files={"README.md": "one\nTHEIRS\nthree\n"})
	was = _refs(orchard.grove)

	result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "conflict")
	assert result["conflicts"] == ["README.md"]
	assert "README.md" in result["reason"]
	assert [landing["title"] for landing in result["landings"]] == ["a-new-readme"]
	assert not _merge_open(orchard.grove)
	assert _refs(orchard.grove) == was
	assert _git("status", "--porcelain", root=orchard.grove) == ""
	assert (orchard.grove / "README.md").read_text(encoding="utf-8") == "one\nMINE\nthree\n"

	opened = orchard.sync(open_merge=True)
	assert (opened["ok"], opened["status"]) == (True, "opened")
	assert opened["conflicts"] == ["README.md"]
	assert _merge_open(orchard.grove)
	# Each side and the common start are there to read.
	assert _git("show", ":1:README.md", root=orchard.grove) == "one\ntwo\nthree\n"
	assert _git("show", ":2:README.md", root=orchard.grove) == "one\nMINE\nthree\n"
	assert _git("show", ":3:README.md", root=orchard.grove) == "one\nTHEIRS\nthree\n"

	refused = orchard.conclude()
	assert (refused["status"], refused["conflicts"]) == ("unresolved", ["README.md"])
	assert _merge_open(orchard.grove)

	_write(orchard.grove / "README.md", text="one\nMINE and THEIRS\nthree\n")
	concluded = orchard.conclude()
	assert concluded["status"] == "brought_in"
	# The run that concludes says what arrived, as the run that opened it did.
	assert (concluded["commit"], concluded["since"]) == (opened["commit"], opened["since"])
	assert [landing["title"] for landing in concluded["landings"]] == ["a-new-readme"]
	assert not _merge_open(orchard.grove)
	assert _git("show", "HEAD:README.md", root=orchard.grove) == "one\nMINE and THEIRS\nthree\n"
	assert _parents(orchard.grove)[1] == _head(orchard.heirloom)
	# The message is the one the merge was opened with, and no list of what conflicted.
	arrived = _head(orchard.heirloom)
	assert _git("log", "-1", "--format=%B", root=orchard.grove).strip() == (
		f"Merge Heirloom Grove at {arrived[:8]} into dev"
	)


# An opened merge is given up.
def test_an_opened_merge_is_aborted_and_the_grove_is_as_it_was(orchard: _Orchard) -> None:
	_commit(orchard.grove, files={"README.md": "one\nMINE\nthree\n"}, message="My README")
	orchard.land("a-new-readme", files={"README.md": "one\nTHEIRS\nthree\n"})
	was = _refs(orchard.grove)
	orchard.sync(open_merge=True)
	aborted = sync_a_grove_py_module.abort_sync(folder=orchard.grove)
	assert aborted["status"] == "aborted"
	assert not _merge_open(orchard.grove)
	assert _refs(orchard.grove) == was
	assert (orchard.grove / "README.md").read_text(encoding="utf-8") == "one\nMINE\nthree\n"


# `@The User` and a `@Landing` each added a `@Concept`, so the generated index, which
# lists every `@Concept`, changed on both sides.
def test_a_generated_file_is_regenerated_and_never_merged(orchard: _Orchard) -> None:
	_add_concept(orchard.grove, name="mine")
	orchard.land("a-new-concept", change=lambda folder: _add_concept(folder, name="theirs"))
	result = orchard.sync()
	assert (result["status"], result["regenerated"]) == ("brought_in", True)
	assert _git("show", f"HEAD:{_INDEX}", root=orchard.grove) == "mine.txt\ntheirs.txt\n"
	assert _git("status", "--porcelain", root=orchard.grove) == ""
	# Regenerated by the copy of `@Sync Probe Caches` the `@Grove` holds, run in
	# the `@Grove`.
	assert orchard.machine.ran_in == [orchard.grove]


# The copy of `@Sync Probe Caches` the `@Grove` holds cannot regenerate, as when
# the merged code needs a package the `@Grove` has not installed yet.
def test_a_grove_that_cannot_regenerate_keeps_its_own_generated_file_and_says_so(
	orchard: _Orchard,
) -> None:
	_add_concept(orchard.grove, name="mine")
	orchard.land("a-new-concept", change=lambda folder: _add_concept(folder, name="theirs"))
	orchard.machine.fails = "No module named 'seedlib'"
	result = orchard.sync()
	assert (result["status"], result["regenerated"]) == ("brought_in", False)
	assert "seedlib" in result["regenerate_error"]
	assert _git("show", f"HEAD:{_INDEX}", root=orchard.grove) == "mine.txt\n"
	assert not _merge_open(orchard.grove)


# A `@Landing` moved a file `@The User` had changed.
def test_a_file_the_heirloom_moved_carries_the_groves_change_to_its_new_place(
	orchard: _Orchard,
) -> None:
	_commit(
		orchard.grove,
		files={_GUIDE: _GUIDE_TEXT.replace("Water it.", "Water it at dawn.")},
		message="When to water",
	)

	def move(folder: Path) -> None:
		(folder / "handbook").mkdir()
		_git("mv", _GUIDE, "handbook/guide.md", root=folder)

	orchard.land("a-handbook", change=move)
	result = orchard.sync()
	assert result["status"] == "brought_in"
	assert not (orchard.grove / _GUIDE).exists()
	assert "Water it at dawn." in (orchard.grove / "handbook/guide.md").read_text(encoding="utf-8")


# `@The User` edited a file and has not committed it, and a `@Landing` changed it too.
def test_an_uncommitted_edit_the_heirloom_also_changed_blocks_the_sync(
	orchard: _Orchard,
) -> None:
	_commit(orchard.grove, files={"mine.txt": "my own\n"}, message="A file of my own")
	orchard.land("a-new-readme", files={"README.md": "one\nTHEIRS\nthree\n"})
	_write(orchard.grove / "README.md", text="one\nmid-edit\nthree\n")
	was = _refs(orchard.grove)
	result = orchard.sync()
	assert (result["status"], result["blocking"]) == ("blocked", ["README.md"])
	assert _refs(orchard.grove) == was
	assert (orchard.grove / "README.md").read_text(encoding="utf-8") == "one\nmid-edit\nthree\n"


# `@The User` keeps a file of their own, which git ignores, at a path where
# a `@Landing` now tracks a file.
def test_a_file_git_does_not_track_at_an_arriving_path_stops_the_sync(
	orchard: _Orchard,
) -> None:
	_commit(orchard.grove, files={"mine.txt": "my own\n"}, message="A file of my own")
	_write(orchard.grove / "local.cfg", text="mine alone\n")
	orchard.land("a-shared-config", files={"local.cfg": "shared\n"}, force=True)
	was = _refs(orchard.grove)
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "in_the_way")
	assert result["in_the_way"] == ["local.cfg"]
	assert _refs(orchard.grove) == was
	assert not _merge_open(orchard.grove)
	assert (orchard.grove / "local.cfg").read_text(encoding="utf-8") == "mine alone\n"


# A `@Landing` moved a `@Concept - Folder` that holds an `@Artifact`.
def test_an_artifacts_folder_left_at_an_emptied_path_is_named_and_not_moved(
	orchard: _Orchard,
) -> None:
	_commit(orchard.grove, files={"mine.txt": "my own\n"}, message="A file of my own")
	record = orchard.grove / _SEED / "Artifacts/Seed Artifact/Seed Artifact.mdai"
	_write(record, text="# Seed Artifact\n")

	def move(folder: Path) -> None:
		_git("mv", _SEED, f"{_CULTIVAR}/Sown Seed", root=folder)

	orchard.land("seed-is-sown-seed", change=move)
	result = orchard.sync()
	assert result["status"] == "brought_in"
	assert result["stranded_artifacts"] == [f"{_SEED}/Artifacts"]
	assert record.is_file()


# Another run holds the folder's turn.
def test_a_second_run_in_the_folder_touches_nothing(orchard: _Orchard) -> None:
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	was = _refs(orchard.grove)
	with grove_version_control_py_module.merge_turn(root=orchard.grove) as mine:
		assert mine is True
		result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "busy")
	assert _refs(orchard.grove) == was


# The `@Heirloom` carries a remote and the tag of a `@Release`, and the `@Grove` has neither.
def test_no_tag_and_no_remote_is_taken_from_the_heirloom(orchard: _Orchard) -> None:
	_commit(orchard.grove, files={"mine.txt": "my own\n"}, message="A file of my own")
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	_git("tag", "v0.1", root=orchard.heirloom)
	_git("remote", "add", "origin", str(orchard.root / "official.git"), root=orchard.heirloom)
	was = set(_refs(orchard.grove))
	result = orchard.sync()
	assert result["status"] == "brought_in"
	assert _git("remote", root=orchard.grove) == ""
	assert _git("tag", root=orchard.grove).split() == ["v0.0"]
	# No ref of any kind was made: the `@Dev Branch` moved, and nothing else.
	assert {name for name, _ in _refs(orchard.grove)} == {name for name, _ in was}
	assert not (orchard.grove / ".git" / "FETCH_HEAD").exists()
	# Nothing was written into the `@Heirloom` either.
	assert _git("status", "--porcelain", root=orchard.heirloom) == ""


# The sync is made in a `@Work Grove`, so it lands as one `@Staging Changeset`.
def test_a_work_grove_takes_the_heirloom_in_and_the_primary_grove_stays_as_it_was(
	orchard: _Orchard, monkeypatch: pytest.MonkeyPatch
) -> None:
	work_grove = orchard.grove / ".worktrees" / "sync"
	_git("worktree", "add", "-q", "-b", "work/sync", str(work_grove), "staging", root=orchard.grove)
	_commit(work_grove, files={"mine.txt": "my own\n"}, message="A file of my own")
	arrived = orchard.land("a-new-page", files={"page.txt": "new\n"})
	grove_head = _head(orchard.grove)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)
	result = sync_a_grove_py_module.sync_a_grove(run_in_grove=orchard.machine.run_in_grove)
	assert (result["status"], result["version_control_branch"]) == ("brought_in", "work/sync")
	assert result["folder"] == str(work_grove)
	assert _parents(work_grove)[1] == arrived
	assert _head(orchard.grove) == grove_head
	assert not (orchard.grove / "page.txt").exists()


# `@Sync a Grove` is run from the copy of the code the `@Heirloom` holds, and is told
# which `@Grove` to sync.
def test_the_folder_to_sync_is_given_as_an_argument(
	orchard: _Orchard, monkeypatch: pytest.MonkeyPatch
) -> None:
	_add_concept(orchard.grove, name="mine")
	arrived = orchard.land("a-new-concept", change=lambda folder: _add_concept(folder, name="theirs"))
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", orchard.heirloom)
	heirloom_was = _refs(orchard.heirloom)
	result = sync_a_grove_py_module.sync_a_grove(
		folder=orchard.grove, run_in_grove=orchard.machine.run_in_grove
	)
	assert (result["status"], result["folder"]) == ("brought_in", str(orchard.grove))
	assert result["cache_commit"] == _head(orchard.grove)
	assert _parents(orchard.grove, ref="HEAD^")[1] == arrived
	# Each step was taken in the `@Grove`, its regenerating among them.
	assert orchard.machine.ran_in == [orchard.grove]
	assert _git("show", f"HEAD:{_INDEX}", root=orchard.grove) == "mine.txt\ntheirs.txt\n"
	assert _refs(orchard.heirloom) == heirloom_was
	assert _git("status", "--porcelain", root=orchard.heirloom) == ""


def test_a_folder_that_is_no_grove_is_turned_back(orchard: _Orchard) -> None:
	with pytest.raises(ValueError, match="is not the folder of a `@Grove`"):
		sync_a_grove_py_module.sync_a_grove(folder=orchard.grove / "concepts")


# The `@Grove` was renamed, and a `@Work Grove` planted from it still looks for the old folder.
def test_a_folder_whose_repository_cannot_be_read_is_not_called_no_grove(orchard: _Orchard, tmp_path: Path) -> None:
	apart = tmp_path / "apart"
	_git("worktree", "add", "-q", "-b", "work/apart", str(apart), root=orchard.grove)
	orchard.grove.rename(orchard.grove.with_name("Renamed"))
	with pytest.raises(RuntimeError, match="Could not read the repository"):
		sync_a_grove_py_module.sync_a_grove(folder=apart)


# `@Sync a Grove` is run in the `@Heirloom` itself.
def test_a_heirloom_is_refused(orchard: _Orchard, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", orchard.heirloom)
	was = _refs(orchard.heirloom)
	result = orchard.sync(folder=None)
	assert (result["ok"], result["status"]) == (False, "heirloom")
	assert "`@Sync Heirloom`" in result["reason"]
	assert _refs(orchard.heirloom) == was


# A `@Grove` that sits in no `@Orchard` has no `@Heirloom` beside it.
def test_a_grove_in_no_orchard_is_refused(orchard: _Orchard) -> None:
	alone = orchard.root.parent / "Alone"
	_plant(alone, source=orchard.heirloom)
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	was = _refs(alone)
	result = orchard.sync(folder=alone)
	assert (result["ok"], result["status"]) == (False, "no_orchard")
	assert "sits in no `@Orchard`" in result["reason"]
	assert _refs(alone) == was


# A `@Grove` cloned from the remote the
# `@Heirloom` is a clone of.
def test_a_grove_cloned_from_the_heirlooms_own_remote_is_refused(orchard: _Orchard) -> None:
	official = orchard.root / "official.git"
	_git("clone", "-q", "--bare", str(orchard.heirloom), str(official), root=orchard.root)
	_git("remote", "add", "origin", f"{official}/", root=orchard.heirloom)
	home = orchard_py_module.groves_folder(orchard.root) / "Cloned"
	_git("clone", "-q", "-b", "staging", str(official), str(home), root=orchard.root)
	_git("switch", "-q", "-c", "dev", root=home)
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	was = _refs(home)
	result = orchard.sync(folder=home)
	assert (result["ok"], result["status"]) == (False, "cloned")
	assert "`@Bring Staging In`" in result["reason"]
	assert _refs(home) == was


# A friend planted their `@Grove` from that of a writer, who has since landed
# something new there, as a `@Landing` has in the `@Heirloom`.
@pytest.mark.parametrize("as_link", [False, True])
def test_a_grove_planted_from_another_takes_from_there_and_from_the_heirloom_when_told(
	orchard: _Orchard, as_link: bool
) -> None:
	writer = orchard.root.parent / "Writer"
	_plant(writer, source=orchard.heirloom)
	_commit(writer, files={"tropes.txt": "a map\n"}, message="How to draw a map")
	friend = orchard_py_module.groves_folder(orchard.root) / "Friend"
	_plant(friend, source=writer)
	_git("remote", "add", "upstream", writer.as_uri() if as_link else str(writer), root=friend)
	_commit(friend, files={"mine.txt": "my own\n"}, message="A file of my own")
	arrived = _commit(writer, files={"tropes.txt": "a map\na harbor\n"}, message="A harbor")
	orchard.land("a-new-page", files={"page.txt": "new\n"})

	result = orchard.sync(folder=friend)
	assert (result["status"], result["commit"]) == ("brought_in", arrived)
	assert _title(friend) == f"Merge Writer at {arrived[:8]} into dev"
	assert (friend / "tropes.txt").read_text(encoding="utf-8") == "a map\na harbor\n"
	assert not (friend / "page.txt").exists()

	assert orchard.sync(folder=friend, source=str(orchard.heirloom))["status"] == "brought_in"
	assert (friend / "page.txt").is_file()
	assert (friend / "mine.txt").read_text(encoding="utf-8") == "my own\n"


# A planted `@Grove` that was since given a remote of its own is still a plant.
def test_a_planted_grove_with_a_remote_of_its_own_is_synced(orchard: _Orchard) -> None:
	_git("remote", "add", "origin", str(orchard.root / "official.git"), root=orchard.heirloom)
	_git("remote", "add", "origin", str(orchard.root / "mine.git"), root=orchard.grove)
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	assert orchard.sync()["status"] == "brought_in"


@pytest.mark.parametrize(
	("left", "right", "same"),
	[
		("https://github.com/someone/heirloom.git", "https://github.com/someone/heirloom", True),
		("https://me:secret@github.com/someone/heirloom/", "git@GitHub.com:someone/heirloom.git", True),
		("ssh://git@github.com/someone/heirloom.git", "https://github.com/someone/heirloom", True),
		("https://github.com/someone/heirloom.git", "https://github.com/someone/bakery.git", False),
		("https://github.com/someone/heirloom.git", "https://github.com/another/heirloom.git", False),
	],
)
def test_one_repository_is_known_by_each_spelling_of_its_address(left: str, right: str, same: bool) -> None:
	assert version_control_remote_py_module.same_repository(left, right=right) is same


# preview_sync
#
# `@The User` asks what a sync would bring before anything is opened.
def test_a_preview_says_what_would_arrive_and_changes_nothing(orchard: _Orchard) -> None:
	_commit(orchard.grove, files={"README.md": "one\nMINE\nthree\n"}, message="My README")
	_add_concept(orchard.grove, name="mine")
	first = orchard.land("a-new-readme", files={"README.md": "one\nTHEIRS\nthree\n"})
	orchard.land("a-new-concept", change=lambda folder: _add_concept(folder, name="theirs"))
	was = _refs(orchard.grove)
	result = sync_a_grove_py_module.preview_sync(folder=orchard.grove)
	assert (result["ok"], result["status"]) == (True, "behind")
	# Newest first, each by the name it landed under.
	assert [landing["title"] for landing in result["landings"]] == ["a-new-concept", "a-new-readme"]
	assert result["landings"][1]["commit"] == first
	assert (result["commits"], result["fast_forward"]) == (4, False)
	# The generated file conflicts as well, and is no one's to judge.
	assert result["conflicts"] == ["README.md"]
	assert result["deleted_cultivars"] == []
	assert _refs(orchard.grove) == was
	assert not _merge_open(orchard.grove)
	assert _git("status", "--porcelain", root=orchard.grove) == ""


def test_a_source_sign_in_stays_out_of_the_preview_and_refusals(
	orchard: _Orchard, monkeypatch: pytest.MonkeyPatch
) -> None:
	address = "https://someone:private@host.invalid/other.git"
	arrived = orchard.land("a-page", files={"page.txt": "reviewed"})
	monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
	monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{orchard.heirloom.as_uri()}.insteadOf")
	monkeypatch.setenv("GIT_CONFIG_VALUE_0", address)
	preview = sync_a_grove_py_module.preview_sync(source=address)
	assert preview["commit"] == arrived
	assert preview["source"] == "https://host.invalid/other.git"
	assert "private" not in json.dumps(preview)
	with grove_version_control_py_module.merge_turn(root=orchard.grove) as mine:
		assert mine
		busy = orchard.sync(source=address)
	assert busy["status"] == "busy"
	assert "private" not in json.dumps(busy)


@pytest.mark.parametrize("moved", ["source", "local"])
def test_a_reviewed_sync_stops_when_either_commit_changes(
	orchard: _Orchard, capsys: pytest.CaptureFixture[str], moved: str
) -> None:
	orchard.land("reviewed", files={"page.txt": "reviewed"})
	assert sync_a_grove_py_script.main(["--preview"]) == 0
	preview = json.loads(capsys.readouterr().out)
	if moved == "source":
		orchard.land("later", files={"page.txt": "later"})
	else:
		_commit(orchard.grove, files={"mine": "later"}, message="a later local commit")
	before = (_refs(orchard.grove), _files(orchard.grove))
	code = sync_a_grove_py_script.main([
		"--reviewed-head", preview["head"], "--reviewed-commit", preview["commit"], "--open"
	])
	result = json.loads(capsys.readouterr().out)
	assert (code, result["status"]) == (1, "preview_changed")
	assert (result["head"], result["commit"]) == (_head(orchard.grove), _head(orchard.heirloom))
	assert (_refs(orchard.grove), _files(orchard.grove)) == before
	assert not _merge_open(orchard.grove)
	# A new review can authorize exactly that pair.
	preview = sync_a_grove_py_module.preview_sync()
	result = sync_a_grove_py_module.sync_a_grove(
		reviewed=(preview["head"], preview["commit"]), run_in_grove=orchard.machine.run_in_grove
	)
	assert result["status"] == "brought_in"
	assert (orchard.grove / "page.txt").read_text(encoding="utf-8") == ("later" if moved == "source" else "reviewed")


def test_a_partial_review_never_turns_into_a_request_for_the_latest_version(
	orchard: _Orchard, capsys: pytest.CaptureFixture[str]
) -> None:
	source = orchard.land("one", files={"page.txt": "one"})
	before = _head(orchard.grove)
	for args in (
		["--reviewed-head", before],
		["--reviewed-commit", source],
		["--reviewed-head", before, "--reviewed-commit", source, "--preview"],
	):
		assert sync_a_grove_py_script.main(args) == 1
		assert "together for a merge" in json.loads(capsys.readouterr().out)["error"]
	assert _head(orchard.grove) == before
	assert not (orchard.grove / "page.txt").exists()


def test_a_local_commit_during_the_source_read_stops_the_reviewed_merge(
	orchard: _Orchard, monkeypatch: pytest.MonkeyPatch
) -> None:
	source = orchard.land("one", files={"page.txt": "one"})
	before = _head(orchard.grove)
	read = version_control_remote_py_module.source_commit

	def meanwhile(address: str, *, root: Path) -> str:
		commit = read(address, root=root)
		_commit(root, files={"mine": "later"}, message="another writer")
		return commit

	monkeypatch.setattr(version_control_remote_py_module, "source_commit", meanwhile)
	with pytest.raises(RuntimeError, match="open folder moved"):
		sync_a_grove_py_module.sync_a_grove(
			reviewed=(before, source), run_in_grove=orchard.machine.run_in_grove
		)
	assert not _merge_open(orchard.grove)
	assert not (orchard.grove / "page.txt").exists()
	assert (orchard.grove / "mine").read_text(encoding="utf-8") == "later"


def test_a_preview_of_a_grove_that_holds_the_heirlooms_commit_says_so(orchard: _Orchard) -> None:
	result = sync_a_grove_py_module.preview_sync(folder=orchard.grove)
	assert (result["ok"], result["status"]) == (True, "current")


# `@The User` deleted a `@Cultivar` they did not want, and a `@Landing` changed it.
def test_a_cultivar_the_grove_deleted_and_the_heirloom_changed_is_named(orchard: _Orchard) -> None:
	_git("rm", "-r", "-q", f"{_CULTIVAR}", root=orchard.grove)
	_git("commit", "-q", "-m", "Seed Shop is not for me", root=orchard.grove)
	orchard.land("a-better-seed", files={f"{_SEED}/Seed.mdai": "# Seed\n\nBetter.\n"})
	preview = sync_a_grove_py_module.preview_sync(folder=orchard.grove)
	assert preview["deleted_cultivars"] == ["Seed Shop"]
	assert preview["conflicts"] == [f"{_SEED}/Seed.mdai"]
	# Nothing of it comes back unasked.
	result = orchard.sync()
	assert result["status"] == "conflict"
	assert not (orchard.grove / _CULTIVAR).exists()


def test_preview_recognizes_deleted_packages_across_the_move(orchard: _Orchard) -> None:
	# Both start with packages directly at the root. The application keeps
	# one, drops another, and the incoming commit moves the collection.
	def before(folder: Path) -> None:
		(folder / "Subconcepts/Cultivar").rename(folder / "Cultivar")
		_write(folder / "Cultivar/Instances/Kept/Kept.mdai", text="# Kept\n")

	orchard.land("earlier-layout", change=before)
	assert orchard.sync()["ok"]
	_git("rm", "-r", "-q", "Cultivar/Instances/Seed Shop", root=orchard.grove)
	_git("commit", "-q", "-m", "Drop Seed Shop", root=orchard.grove)

	def move(folder: Path) -> None:
		(folder / "Subconcepts").mkdir(exist_ok=True)
		(folder / "Cultivar").rename(folder / "Subconcepts/Cultivar")

	orchard.land("move-packages", change=move)
	preview = sync_a_grove_py_module.preview_sync(folder=orchard.grove)
	assert preview["deleted_cultivars"] == ["Seed Shop"]


# The same `@Cultivar`, and the `@Landing` also added a file to it, which conflicts
# with nothing. `@The User` is asked once, and answers for the whole `@Cultivar`.
def _a_deleted_cultivar_the_heirloom_went_on_with(orchard: _Orchard) -> str:
	_git("rm", "-r", "-q", f"{_CULTIVAR}", root=orchard.grove)
	_git("commit", "-q", "-m", "Seed Shop is not for me", root=orchard.grove)
	arrived = orchard.land(
		"a-better-seed",
		files={f"{_SEED}/Seed.mdai": "# Seed\n\nBetter.\n", f"{_CULTIVAR}/Pot/Pot.mdai": "# Pot\n"},
	)
	assert orchard.sync(open_merge=True)["conflicts"] == [f"{_SEED}/Seed.mdai"]
	return arrived


def test_a_deleted_cultivar_is_kept_deleted_on_the_word_of_the_user(orchard: _Orchard) -> None:
	_a_deleted_cultivar_the_heirloom_went_on_with(orchard)
	record = orchard.grove / _SEED / "Artifacts/Seed Artifact/Seed Artifact.mdai"
	_write(record, text="# Seed Artifact\n")
	# The file that arrived without a conflict is there, and goes with the rest.
	assert (orchard.grove / _CULTIVAR / "Pot/Pot.mdai").is_file()
	# Forced, since git holds a file the merge added to be a change not yet
	# committed. Every tracked file under the path came from the merge.
	_git("rm", "-r", "-q", "-f", "--", _CULTIVAR, root=orchard.grove)
	concluded = orchard.conclude()
	assert concluded["status"] == "brought_in"
	assert _git("ls-tree", "-r", "--name-only", "HEAD", "--", _CULTIVAR, root=orchard.grove) == ""
	assert record.is_file()
	assert _git("status", "--porcelain", root=orchard.grove) == ""


def test_a_deleted_cultivar_is_taken_back_whole_on_the_word_of_the_user(orchard: _Orchard) -> None:
	arrived = _a_deleted_cultivar_the_heirloom_went_on_with(orchard)
	_git(
		"restore", "--source", arrived, "--staged", "--worktree", "--", _CULTIVAR, root=orchard.grove
	)
	concluded = orchard.conclude()
	assert concluded["status"] == "brought_in"
	# Each file of it is that of the `@Heirloom`, the ones no `@Landing` had changed among them.
	assert _git("diff", "--name-only", arrived, "HEAD", "--", _CULTIVAR, root=orchard.grove) == ""
	assert (orchard.grove / _SEED / "Seed.mdai").read_text(encoding="utf-8") == "# Seed\n\nBetter.\n"
	assert _git("status", "--porcelain", root=orchard.grove) == ""


# join_histories
#
# The `@Grove` was planted before a plant kept its source's history.
def test_a_grove_with_no_shared_history_is_refused_and_offered_the_commit_it_names(
	old_orchard: _Orchard,
) -> None:
	orchard = old_orchard
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	was = _refs(orchard.grove)
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "no_shared_history")
	# Read from the message of the first commit of the `@Grove`.
	assert result["planted_from"] == orchard.planted_from
	assert f"--planted-from {orchard.planted_from}" in result["reason"]
	assert result["first_commits"] == [
		{
			"commit": _git("rev-list", "--max-parents=0", "HEAD", root=orchard.grove).strip(),
			"name": f"Plant Bakery from Heirloom Grove at {orchard.planted_from}",
		}
	]
	assert _refs(orchard.grove) == was
	assert not _merge_open(orchard.grove)
	assert sync_a_grove_py_module.preview_sync(folder=orchard.grove)["status"] == "no_shared_history"


def test_a_plant_message_can_identify_the_source_by_an_abbreviation(
	old_orchard: _Orchard,
) -> None:
	orchard = old_orchard
	grove = orchard.grove.with_name("Another")
	_old_plant(grove, source=orchard.heirloom, named=orchard.planted_from[:8].upper(), files_of=orchard.planted_from)
	result = sync_a_grove_py_module.preview_sync(folder=grove)
	assert result["status"] == "no_shared_history"
	assert result["planted_from"] == orchard.planted_from


def test_the_join_changes_no_file_and_names_the_commit_the_grove_was_planted_from(
	old_orchard: _Orchard,
) -> None:
	orchard = old_orchard
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	_write(orchard.grove / "notes.txt", text="mid-thought\n")
	was = _head(orchard.grove)
	files = _files(orchard.grove)
	result = sync_a_grove_py_module.join_histories(orchard.planted_from, folder=orchard.grove)
	assert (result["ok"], result["status"]) == (True, "joined")
	assert (result["was"], result["head"]) == (was, _head(orchard.grove))
	assert result["changed"] == []
	assert _parents(orchard.grove) == [was, orchard.planted_from]
	# Every file is exactly as it was, in the commit and on disk.
	assert _git("rev-parse", "HEAD^{tree}", root=orchard.grove) == _git(
		"rev-parse", f"{was}^{{tree}}", root=orchard.grove
	)
	assert _files(orchard.grove) == files
	assert _git("status", "--porcelain", root=orchard.grove) == "?? notes.txt\n"
	assert _git("symbolic-ref", "--short", "HEAD", root=orchard.grove).strip() == "dev"
	# Only the `@Dev Branch` moved, and nothing came from the `@Heirloom` but commits.
	assert _head(orchard.grove, ref="main") != _head(orchard.grove)
	assert _git("tag", root=orchard.grove) == ""
	assert _git("remote", root=orchard.grove) == ""


def test_the_sync_follows_the_join_as_a_second_merge(old_orchard: _Orchard) -> None:
	orchard = old_orchard
	arrived = orchard.land("a-new-page", files={"page.txt": "new\n", "README.md": "one\ntwo\nTHEIRS\n"})
	sync_a_grove_py_module.join_histories(orchard.planted_from, folder=orchard.grove)
	joined = _head(orchard.grove)
	result = orchard.sync()
	assert result["status"] == "brought_in"
	assert result["since"] == orchard.planted_from
	assert [landing["title"] for landing in result["landings"]] == ["a-new-page"]
	assert _parents(orchard.grove) == [joined, arrived]
	# The change `@The User` made and the change of the `@Heirloom` are both there.
	assert (orchard.grove / "README.md").read_text(encoding="utf-8") == "MINE\ntwo\nTHEIRS\n"
	assert (orchard.grove / "page.txt").is_file()


def test_a_commit_the_grove_was_not_planted_from_is_not_joined(old_orchard: _Orchard) -> None:
	orchard = old_orchard
	later = orchard.land("a-new-page", files={"page.txt": "new\n"})
	was = _refs(orchard.grove)
	# A commit of the `@Heirloom` that holds other files than the plant started with.
	wrong = sync_a_grove_py_module.join_histories(later, folder=orchard.grove)
	assert (wrong["ok"], wrong["status"]) == (False, "not_planted_from")
	assert "same files" in wrong["reason"]
	# A commit the history of the `@Heirloom` does not hold.
	unknown = sync_a_grove_py_module.join_histories(_head(orchard.grove), folder=orchard.grove)
	assert (unknown["ok"], unknown["status"]) == (False, "not_planted_from")
	assert _refs(orchard.grove) == was


def test_a_grove_that_shares_its_history_is_not_joined_again(old_orchard: _Orchard) -> None:
	orchard = old_orchard
	sync_a_grove_py_module.join_histories(orchard.planted_from, folder=orchard.grove)
	was = _refs(orchard.grove)
	again = sync_a_grove_py_module.join_histories(orchard.planted_from, folder=orchard.grove)
	assert (again["ok"], again["status"]) == (False, "shares_history")
	assert again["since"] == orchard.planted_from
	assert _refs(orchard.grove) == was


# The first commit names a commit, and the files it holds are not that commit's.
def test_no_commit_is_offered_where_the_first_commit_holds_other_files(
	old_orchard: _Orchard,
) -> None:
	orchard = old_orchard
	later = orchard.land("a-new-page", files={"page.txt": "new\n"})
	rewritten = orchard_py_module.groves_folder(orchard.root) / "Old Shed"
	_old_plant(rewritten, source=orchard.heirloom, named=later, files_of=orchard.planted_from)
	result = orchard.sync(folder=rewritten)
	assert result["status"] == "no_shared_history"
	assert result["planted_from"] is None
	assert "--planted-from <commit>" in result["reason"]


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None: each internal is reached by a case above, but for the one that reads
# a remote's address, which no temporary `@Version Control Repository` spells more than one way.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None: the merge itself belongs to `@Grove Version Control Py Module`, and is held
# true by the tests of `@Bring Staging In`, which runs the same one.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_INDEX = "index.txt"
_CULTIVAR = "Subconcepts/Cultivar/Instances/Seed Shop"
_SEED = f"{_CULTIVAR}/Seed"
_GUIDE = "docs/guide.md"
_GUIDE_TEXT = "".join(
	f"{line}\n"
	for line in (
		"# Growing a Seed",
		"",
		"Choose a pot.",
		"Fill it with soil.",
		"Set the seed a finger deep.",
		"Water it.",
		"Keep it in the light.",
		"Wait for the first leaf.",
	)
)

# Each file the `@Heirloom` holds when the `@Grove` is planted from it.
_TRACKED: dict[str, str] = {
	".gitignore": "**/Artifacts/\nlocal.cfg\n.worktrees/\n",
	"README.md": "one\ntwo\nthree\n",
	"Subconcepts/Cultivar/Instances/P/Grove Version Control/Grove Version Control.mdai": (
		"# Grove Version Control\n\n---\n\n## Provides a `@Heading Hook`\n\n### Regenerates After a Commit\n"
	),
	"Subconcepts/Cultivar/Instances/P/Sync Probe Caches/Sync Probe Caches.mdai": (
		"# Sync Probe Caches\n\n---\n\n## Regenerates After a Commit\n\n"
		"`@Grove Version Control - Provides a Heading Hook - Regenerates After a Commit`\n"
	),
	_INDEX: "",
	_GUIDE: _GUIDE_TEXT,
	f"{_SEED}/Seed.mdai": "# Seed\n",
}


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _git("rev-parse", ref, root=root).strip()


def _parents(root: Path, *, ref: str = "HEAD") -> list[str]:
	return _git("rev-list", "--parents", "-n", "1", ref, root=root).split()[1:]


def _title(root: Path) -> str:
	return _git("log", "-1", "--format=%s", root=root).strip()


# Every ref the `@Version Control Repository` holds, with the commit it points at.
def _refs(root: Path) -> list[tuple[str, str]]:
	listed = _git("for-each-ref", "--format=%(refname) %(objectname)", root=root).splitlines()
	return sorted(tuple(line.split(" ", 1)) for line in listed)


def _merge_open(root: Path) -> bool:
	return version_control_py_module.merge_in_progress(root=root)


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")


# Each file on disk outside git's own folder, with what it holds.
def _files(root: Path) -> dict[str, bytes]:
	return {
		path.relative_to(root).as_posix(): path.read_bytes()
		for path in sorted(root.rglob("*"))
		if path.is_file() and ".git" not in path.relative_to(root).parts
	}


def _commit(root: Path, *, files: dict[str, str], message: str) -> str:
	for rel, text in files.items():
		_write(root / rel, text=text)
	_git("add", "-A", root=root)
	_git("commit", "-q", "-m", message, root=root)
	return _head(root)


# The stand-in generator's output: one line for each file of a `@Concept`, so two
# folders that each add a `@Concept` conflict in it, as the probe caches do.
def _render_index(root: Path) -> str:
	return "".join(f"{path.name}\n" for path in sorted((root / "concepts").glob("*.txt")))


def _add_concept(root: Path, *, name: str) -> None:
	_write(root / "concepts" / f"{name}.txt", text=name)
	_commit(root, files={_INDEX: _render_index(root)}, message=f"Add {name}")


# A `@Grove` as `Create a Grove` plants one: a `@Version Control Repository` of its own that starts at the
# commit its source's folder holds, fetched by path, with no remote and no tag
# but its own `v0.0`.
def _plant(destination: Path, *, source: Path) -> None:
	destination.mkdir(parents=True)
	_git("init", "-q", "--initial-branch=dev", root=destination)
	_git(
		"fetch", "-q", "--no-tags", "--no-write-fetch-head", str(source), "HEAD:refs/heads/main",
		root=destination,
	)
	_git("branch", "staging", "main", root=destination)
	_git("tag", "v0.0", "main", root=destination)
	_git("switch", "-q", "-C", "dev", "main", root=destination)


# A `@Grove` as `Create a Grove` planted one before a plant kept its source's
# history: the source's tracked files under one first commit of the `@Grove`'s
# own, whose message names the source's commit, with a `@Main Branch` and a `@Dev Branch`.
def _old_plant(destination: Path, *, source: Path, named: str, files_of: str | None = None) -> None:
	destination.mkdir(parents=True)
	_git("init", "-q", "--initial-branch=main", root=destination)
	archive = subprocess.run(
		["git", "-C", str(source), "archive", "--format=tar", files_of or named],
		check=True,
		capture_output=True,
	).stdout
	subprocess.run(["tar", "-x", "-C", str(destination)], input=archive, check=True)
	_git("add", "-A", root=destination)
	_git("commit", "-q", "-m", f"Plant {destination.name} from {source.name} at {named}", root=destination)
	_git("switch", "-q", "-c", "dev", root=destination)


# The `@Grove` side of a sync: `@Sync Probe Caches`, the one `@Py Script` it runs in
# the folder it syncs, which regenerates the index there.
class _Machine:
	def __init__(self) -> None:
		self.ran_in: list[Path] = []
		self.arrived_in: list[Path] = []
		self.fails: str | None = None

	def run_in_grove(self, name: str, *, root: Path, args: tuple[str, ...] = ()) -> dict:
		if name != "sync_probe_caches_py_script":
			# What `@Install What Arrived` runs once the merge has concluded.
			self.arrived_in.append(root)
			return {}
		self.ran_in.append(root)
		if self.fails is not None:
			raise RuntimeError(f"{name} failed in {root}: {self.fails}")
		assert "<<<<<<<" not in (root / _INDEX).read_text(encoding="utf-8"), (
			"the generator read a conflict marker"
		)
		_write(root / _INDEX, text=_render_index(root))
		assert not _merge_open(root)
		before = _head(root)
		head = version_control_py_module.commit_paths([_INDEX], message="Cache", root=root)
		return {"head": head, "committed": head != before}


# The `@Orchard`, its `@Heirloom`, and the `@Grove` of `@The User`.
class _Orchard:
	def __init__(self, *, root: Path, grove: Path, machine: _Machine, planted_from: str) -> None:
		self.root = root
		self.heirloom = orchard_py_module.heirloom_folder(root)
		self.grove = grove
		self.machine = machine
		self.planted_from = planted_from

	def sync(self, *, folder: Path | None = ..., source: str | None = None, open_merge: bool = False) -> dict:
		return sync_a_grove_py_module.sync_a_grove(
			folder=self.grove if folder is ... else folder,
			source=source,
			open_merge=open_merge,
			run_in_grove=self.machine.run_in_grove,
		)

	def conclude(self) -> dict:
		return sync_a_grove_py_module.conclude_sync(
			folder=self.grove, run_in_grove=self.machine.run_in_grove
		)

	# A `@Landing` that arrives in the `@Heirloom`, named for its `@Staging Changeset`, which
	# was made on a `@Version Control Branch` of its own. `@Make a Landing` makes one in
	# a `@Grove` cloned from its remote, and `@Sync Heirloom` brings it.
	def land(
		self,
		name: str,
		*,
		files: dict[str, str] | None = None,
		change=None,
		force: bool = False,
	) -> str:
		_git("switch", "-q", "-c", f"work/{name}", "staging", root=self.heirloom)
		for rel, text in (files or {}).items():
			_write(self.heirloom / rel, text=text)
		if change is not None:
			change(self.heirloom)
		# Forced where a `@Staging Changeset` means to track a path the ignore rules name.
		_git("add", "-A", *(["-f", "."] if force else []), root=self.heirloom)
		if _git("status", "--porcelain", root=self.heirloom):
			_git("commit", "-q", "-m", f"Work for {name}", root=self.heirloom)
		_git("switch", "-q", "staging", root=self.heirloom)
		_git("merge", "-q", "--no-ff", "-m", name, f"work/{name}", root=self.heirloom)
		_git("branch", "-q", "-D", f"work/{name}", root=self.heirloom)
		return _head(self.heirloom)


def _orchard_root(tmp_path: Path, *, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root = tmp_path / "Orchard"
	heirloom = orchard_py_module.heirloom_folder(root)
	orchard_py_module.groves_folder(root).mkdir(parents=True)
	heirloom.mkdir(parents=True)
	_git("init", "-q", "--initial-branch=main", root=heirloom)
	_commit(heirloom, files=_TRACKED, message="root")
	_git("switch", "-q", "-c", "staging", root=heirloom)
	sync = sync_a_grove_py_module.sync_probe_caches_py_module
	monkeypatch.setattr(sync, "output_paths", lambda *, root: [root / _INDEX])
	return root


def _generator(monkeypatch: pytest.MonkeyPatch) -> _Machine:
	machine = _Machine()
	monkeypatch.setattr(
		sync_a_grove_py_module.sync_probe_caches_py_module, "generate_all",
		lambda *, root: machine.run_in_grove("sync_probe_caches_py_script", root=root),
	)
	return machine


# An `@Orchard` whose `@Grove` was planted with its source's history.
@pytest.fixture
def orchard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Orchard:
	root = _orchard_root(tmp_path, monkeypatch=monkeypatch)
	grove = orchard_py_module.groves_folder(root) / "Bakery"
	_plant(grove, source=orchard_py_module.heirloom_folder(root))
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", grove)
	return _Orchard(root=root, grove=grove, machine=_generator(monkeypatch), planted_from=_head(grove))


# An `@Orchard` whose `@Grove` was planted before a plant kept its history, and in
# which `@The User` has since changed one file.
@pytest.fixture
def old_orchard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Orchard:
	root = _orchard_root(tmp_path, monkeypatch=monkeypatch)
	grove = orchard_py_module.groves_folder(root) / "Bakery"
	planted_from = _head(orchard_py_module.heirloom_folder(root))
	_old_plant(grove, source=orchard_py_module.heirloom_folder(root), named=planted_from)
	_commit(grove, files={"README.md": "MINE\ntwo\nthree\n"}, message="My README")
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", grove)
	return _Orchard(root=root, grove=grove, machine=_generator(monkeypatch), planted_from=planted_from)
