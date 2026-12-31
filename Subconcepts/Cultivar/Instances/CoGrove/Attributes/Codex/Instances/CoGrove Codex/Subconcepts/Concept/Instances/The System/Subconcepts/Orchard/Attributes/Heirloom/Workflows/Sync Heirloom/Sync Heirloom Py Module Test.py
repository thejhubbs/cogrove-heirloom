import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from time import sleep
from collections.abc import Callable
from pathlib import Path

import pytest

import py_bootstrap
import dependency_py_module
import grove_version_control_py_module
import heading_hook_py_module
import install_what_arrived_py_module
import orchard_py_module
import py_cli_py_module
import py_py_module
import sync_heirloom_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# `@The System` is developed in one `@Grove`, here called the home, and what lands
# and is released there is pushed to the official remote, a bare `@Version Control Repository` on this
# `@Machine`. The remote holds the `@Main Branch` and the `@Staging Branch` at one commit,
# tagged `v0.0`.
#
# The `@Orchard` of `@The User` holds an `@Heirloom`, a clone of that remote on the
# `@Heirloom - Channel` they chose, with no other `@Grove` yet. They filled one `@Artifact` in it,
# which git ignores, and keep a note of their own at its root, which git does
# not track.
#
# Each `@Staging Changeset` then lands in the home as one merge commit named for it, and
# `@The User` asks what is new. Each `@Command - Line` the sync would run on the `@Machine`
# is stood in for, and a test reads which ones it took.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# One `@Staging Changeset` landed, and the `@Heirloom` of `@The User` follows the `@Staging Branch`.
def test_a_heirloom_takes_what_landed_and_says_so(orchard: _Orchard) -> None:
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (True, "brought_in")
	assert _head(orchard.heirloom) == orchard.remote_commit("staging")
	assert (orchard.heirloom / "page.txt").read_text(encoding="utf-8") == "new\n"
	assert [landing["title"] for landing in result["landings"]] == ["a-new-page"]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# sync_heirloom
#
# The same `@Staging Changeset` lands, and `@Make a Release` moves the `@Main Branch` onto it...


# ...so either `@Heirloom - Channel` moves forward onto what the remote holds for it,
# and no other `@Version Control Branch` of the `@Heirloom` moves.
@pytest.mark.parametrize("heirloom_channel", ["main", "staging"])
def test_a_heirloom_fast_forwards_its_heirloom_channel(
	orchard_on: Callable[[str], _Orchard], heirloom_channel: str
) -> None:
	orchard = orchard_on(heirloom_channel)
	was = _head(orchard.heirloom)
	# `@The User` followed the other one before, so the folder still holds it.
	_git("branch", "main" if heirloom_channel == "staging" else "staging", root=orchard.heirloom)
	others = _every_other_version_control_branch(orchard.heirloom, heirloom_channel=heirloom_channel)
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	orchard.release("v0.1")
	result = orchard.sync()
	assert (result["status"], result["version_control_branch"]) == ("brought_in", heirloom_channel)
	assert (result["was"], result["head"]) == (was, orchard.remote_commit(heirloom_channel))
	assert _head(orchard.heirloom) == orchard.remote_commit(heirloom_channel)
	assert _git("symbolic-ref", "--short", "HEAD", root=orchard.heirloom).strip() == heirloom_channel
	# A fast-forward makes no commit: the `@Heirloom` holds the remote's own.
	assert _git("status", "--porcelain", root=orchard.heirloom).strip() == "?? my-note.txt"
	assert _every_other_version_control_branch(orchard.heirloom, heirloom_channel=heirloom_channel) == others


# ...and the files `@The User` keeps are as they left them.
def test_an_artifact_and_an_untracked_file_are_never_touched(orchard: _Orchard) -> None:
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	orchard.sync()
	assert (orchard.heirloom / _FILLED).read_text(encoding="utf-8") == _FILLED_TEXT
	assert (orchard.heirloom / "my-note.txt").read_text(encoding="utf-8") == "mine\n"


# Nothing has landed since `@The User` last asked.
def test_nothing_new_is_a_clean_result_and_runs_nothing(orchard: _Orchard) -> None:
	was = _head(orchard.heirloom)
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (True, "current")
	assert (result["head"], result["commit"]) == (was, was)
	assert _head(orchard.heirloom) == was
	assert orchard.machine.ran == []


# The last sync was cut off after the files of a `@Release` arrived. What arrived needs an oven,
# and nobody has heard of either yet, whether or not another page has landed since.
@pytest.mark.parametrize("since", [[], ["a-second-page"]])
def test_a_sync_finishes_what_one_that_was_cut_off_had_brought_in(orchard: _Orchard, since: list[str]) -> None:
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	was = orchard.sync()["head"]
	orchard.land("a-newer-package", files={"requirements.lock": "seedlib==2.0\n"})
	orchard.release("v0.1")
	oven = _finding("commands", detail="oven is not on PATH")
	orchard.machine.before = orchard.machine.after = [oven]
	orchard.machine.cut_off_at = _ARRIVED
	with pytest.raises(KeyboardInterrupt):
		orchard.sync()
	assert _head(orchard.heirloom) == orchard.remote_commit("staging")
	for name in since:
		orchard.land(name, files={f"{name}.txt": "new\n"})
	orchard.machine.cut_off_at = None
	orchard.machine.ran.clear()
	result = orchard.sync()
	assert (result["ok"], result["status"], result["was"]) == (True, "brought_in", was)
	assert [landing["title"] for landing in result["landings"]] == [*since, "a-newer-package"]
	assert _states(result) == {"dependencies": "done", "oven": "done", "check": "done"}
	assert (result["versions"], result["findings"]) == (["v0.1"], [oven])
	assert orchard.machine.ran == [*(_CHECK for _ in since), _ARRIVED, _INSTALL, _ARRIVED_STEPS, _CHECK]
	assert orchard.sync()["status"] == "current"


# `@The User` edited a file the `@Heirloom` tracks, and a `@Staging Changeset` has landed.
def test_a_changed_tracked_file_is_refused_by_name_and_nothing_moves(orchard: _Orchard) -> None:
	was = _head(orchard.heirloom)
	(orchard.heirloom / "README.md").write_text("edited here\n", encoding="utf-8")
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "not_as_cloned")
	assert result["changed"] == ["README.md"]
	assert result["commits"] == []
	assert "README.md" in result["reason"]
	assert _head(orchard.heirloom) == was
	assert (orchard.heirloom / "README.md").read_text(encoding="utf-8") == "edited here\n"
	assert orchard.machine.ran == []


# The same edit, with nothing landed: the `@Heirloom` is still not as cloned.
def test_a_changed_tracked_file_is_refused_with_nothing_new_as_well(orchard: _Orchard) -> None:
	(orchard.heirloom / "README.md").write_text("edited here\n", encoding="utf-8")
	result = orchard.sync()
	assert (result["status"], result["changed"]) == ("not_as_cloned", ["README.md"])


# Someone committed work in the `@Heirloom`, and a `@Staging Changeset` has landed.
def test_a_commit_the_remote_lacks_is_refused_by_commit_and_nothing_moves(
	orchard: _Orchard,
) -> None:
	(orchard.heirloom / "made-here.txt").write_text("work\n", encoding="utf-8")
	_git("add", "made-here.txt", root=orchard.heirloom)
	_git("commit", "-q", "-m", "Work made in the Heirloom", root=orchard.heirloom)
	made = _head(orchard.heirloom)
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "not_as_cloned")
	assert result["commits"] == [{"commit": made, "title": "Work made in the Heirloom"}]
	assert made[:8] in result["reason"] and "Work made in the Heirloom" in result["reason"]
	# Never merged, rebased or forced: the `@Heirloom - Channel` is where `@The User` left it.
	assert _head(orchard.heirloom) == made
	assert not (orchard.heirloom / "page.txt").exists()


# `@Sync Heirloom` is run in another `@Grove` of the same `@Orchard`, and in a `@Folder`
# that sits in no `@Orchard`.
def test_a_grove_inside_groves_is_refused_and_told_where_the_heirloom_is(
	orchard: _Orchard, monkeypatch: pytest.MonkeyPatch
) -> None:
	grove = orchard_py_module.groves_folder(orchard.root) / "Bakery"
	_git("clone", "-q", "-b", "staging", str(orchard.official), str(grove), root=orchard.official)
	was = _head(grove)
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", grove)
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "not_a_heirloom")
	assert f'pycli -C "{orchard.heirloom}" sync_heirloom_py_script' in result["reason"]
	assert _head(grove) == was
	# The remote was not asked: the ref that tracks it in the `@Grove` is as the clone left it.
	assert _head(grove, ref="refs/remotes/origin/staging") == was


def test_a_folder_in_no_orchard_is_refused(orchard: _Orchard, monkeypatch: pytest.MonkeyPatch) -> None:
	alone = orchard.root.parent / "Alone"
	_git("clone", "-q", "-b", "staging", str(orchard.official), str(alone), root=orchard.official)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", alone)
	result = orchard.sync()
	assert result["status"] == "not_a_heirloom"
	assert "sits in no `@Orchard`" in result["reason"]


# An `@Heirloom` with no `@Heirloom - Channel`, still on a `@Dev Branch` of its own.
def test_a_heirloom_on_no_heirloom_channel_is_refused(orchard: _Orchard) -> None:
	_git("switch", "-q", "-c", "dev", root=orchard.heirloom)
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert (result["status"], result["version_control_branch"]) == ("no_heirloom_channel", "dev")
	assert "the `@Main Branch` or the `@Staging Branch`" in result["reason"]
	assert not (orchard.heirloom / "page.txt").exists()


# The `@Machine` is offline: the remote's address leads nowhere.
def test_a_remote_out_of_reach_is_said_and_changes_nothing(orchard: _Orchard) -> None:
	was = _head(orchard.heirloom)
	_git("remote", "set-url", "origin", str(orchard.official.parent / "nowhere.git"), root=orchard.heirloom)
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "unreachable")
	# Git's own reason, in one line.
	assert "does not appear to be a git repository" in result["reason"]
	assert "\n" not in result["reason"]
	assert _head(orchard.heirloom) == was
	assert orchard.machine.ran == []


# Another run holds the folder's turn.
def test_a_second_run_in_the_folder_touches_nothing(orchard: _Orchard) -> None:
	was = _head(orchard.heirloom)
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	with grove_version_control_py_module.merge_turn(root=orchard.heirloom) as mine:
		assert mine is True
		result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "busy")
	assert _head(orchard.heirloom) == was
	assert orchard.machine.ran == []


# The newer `@Heirloom` tracks a file at a path where `@The User` keeps one of
# their own, one git ignores and one it does not.
def test_a_file_git_does_not_track_at_an_arriving_path_stops_the_sync(orchard: _Orchard) -> None:
	was = _head(orchard.heirloom)
	(orchard.heirloom / "local.cfg").write_text("mine\n", encoding="utf-8")
	orchard.land(
		"takes-two-paths", files={"local.cfg": "theirs\n", "my-note.txt": "theirs\n"}, force=True
	)
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "in_the_way")
	assert result["in_the_way"] == ["local.cfg", "my-note.txt"]
	assert _head(orchard.heirloom) == was
	assert (orchard.heirloom / "local.cfg").read_text(encoding="utf-8") == "mine\n"
	assert (orchard.heirloom / "my-note.txt").read_text(encoding="utf-8") == "mine\n"


# What is `@Grove Version Control Standard - Left Undone by a Merge`
#
# A `@Staging Changeset` lands that changes no lock file...


# ...and the install runs in the `@Heirloom` all the same, between one ask of what
# the folder lacks before the `@Heirloom - Channel` moves and one after.
def test_the_install_runs_each_time_the_heirloom_channel_moves(orchard: _Orchard) -> None:
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert orchard.machine.ran == [_CHECK, _ARRIVED, _INSTALL, _ARRIVED_STEPS, _CHECK]
	assert orchard.machine.ran_in == [orchard.heirloom] * 5
	assert _states(result) == {
		"dependencies": "done",
		"oven": "done",
		"check": "done",
	}


# A `@Landing` pins a newer Python package and a newer Node package.
def test_one_install_takes_what_both_lock_files_changed(orchard: _Orchard) -> None:
	orchard.land(
		"newer-packages",
		files={"requirements.lock": "seedlib==2.0\n", "package-lock.json": '{"lockfileVersion": 4}\n'},
	)
	result = orchard.sync()
	assert orchard.machine.ran == [_CHECK, _ARRIVED, _INSTALL, _ARRIVED_STEPS, _CHECK]
	assert _states(result)["dependencies"] == "done"


# The last request holds its installation while the remote changes just one lock.
@pytest.mark.parametrize("lock", ["requirements.lock", "package-lock.json", "package.json"])
def test_the_serving_copy_waits_before_advancing(orchard: _Orchard, lock: str) -> None:
	old = _head(orchard.heirloom)
	orchard.land("change-one-package-file", files={lock: "new\n"})
	packages = replace(py_py_module.PACKAGES, problem=lambda root: None)
	with ThreadPoolExecutor(max_workers=1) as pool:
		with packages.using(orchard.heirloom) as changing:
			job = pool.submit(orchard.sync)
			for _ in range(300):
				if changing() or job.done():
					break
				sleep(0.01)
			assert changing()
			assert _head(orchard.heirloom) == old
			assert orchard.machine.ran == [_CHECK]
		assert job.result()["status"] == "brought_in"
	assert _head(orchard.heirloom) == orchard.remote_commit("staging")


# Waiting too long leaves both the serving copy and the request as they were.
def test_a_busy_installation_can_hold_only_a_package_change(orchard: _Orchard, monkeypatch) -> None:
	monkeypatch.setattr(dependency_py_module, "_CHANGE_SECONDS", 0)
	packages = replace(py_py_module.PACKAGES, problem=lambda root: None)
	with packages.using(orchard.heirloom) as changing:
		orchard.land("a-page", files={"page.txt": "hello\n", "editor/package.json": "{}\n"})
		assert orchard.sync()["status"] == "brought_in"
		before = _head(orchard.heirloom)
		orchard.land("newer-packages", files={"requirements.lock": "seedlib==2.0\n"})
		refused = orchard.sync()
		assert refused["status"] == "packages_busy" and not refused["ok"]
		assert "still in use" in refused["reason"]
		assert _head(orchard.heirloom) == before and not changing()
	assert orchard.sync()["status"] == "brought_in"


# Py no longer loads in the serving copy, so nobody can say which files choose its
# packages. What arrives may be the repair, and the sync takes it once the request ends.
def test_the_sync_waits_when_a_provider_cannot_name_its_files(orchard: _Orchard, monkeypatch) -> None:
	def broken(source: object) -> list:
		raise ImportError("Py does not load")

	monkeypatch.setattr(dependency_py_module, "_CHANGE_SECONDS", 0)
	monkeypatch.setattr(py_py_module, "needs", broken)
	packages = replace(py_py_module.PACKAGES, problem=lambda root: None)
	orchard.land("newer-packages", files={"requirements.lock": "seedlib==2.0\n"})
	with packages.using(orchard.heirloom):
		assert orchard.sync()["status"] == "packages_busy"
	assert orchard.sync()["status"] == "brought_in"


# The machine already lacked venv. Only the launcher changed in the newer `@Heirloom`.
def test_only_what_the_folder_newly_lacks_is_reported(orchard: _Orchard) -> None:
	standing = _finding("python venv", detail="Python lacks venv")
	launcher = _finding("launcher", detail="installed launcher differs; pip install --user .")
	orchard.machine.before = [standing]
	orchard.machine.after = [standing, launcher]
	orchard.land("a-new-launcher", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert result["findings"] == [launcher]
	assert result["status"] == "brought_in"


# Without the earlier check we cannot tell how long the machine has lacked venv.
def test_each_finding_is_listed_where_the_check_did_not_run_before_the_move(
	orchard: _Orchard,
) -> None:
	lacking = _finding("python venv", detail="Python lacks venv")
	orchard.machine.before = None
	orchard.machine.after = [lacking]
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert result["findings"] == [lacking]


# The install of the newer packages fails.
def test_a_step_that_fails_is_reported_with_its_command_line_and_holds_what_rests_on_it(
	orchard: _Orchard,
) -> None:
	orchard.machine.fails[_INSTALL] = "pip refused seedlib==2.0"
	orchard.land("a-newer-package", files={"requirements.lock": "seedlib==2.0\n"})
	result = orchard.sync()
	assert (result["ok"], result["status"]) == (False, "unfinished")
	# The `@Heirloom - Channel` moved all the same, and the report of what arrived stands.
	assert _head(orchard.heirloom) == orchard.remote_commit("staging")
	assert [landing["title"] for landing in result["landings"]] == ["a-newer-package"]
	failed = _step(result, name="dependencies")
	assert (failed["state"], failed["command_line"]) == ("failed", f"pycli {_INSTALL}")
	assert "pip refused seedlib==2.0" in failed["reason"]
	assert _states(result)["concepts"] == "held"
	assert _ARRIVED_STEPS not in orchard.machine.ran
	for command_line in (f"pycli {_INSTALL}", f"pycli {_ARRIVED_STEPS}"):
		assert f"`{command_line}`" in result["reason"]


def test_an_installer_that_cannot_start_leaves_the_new_head_and_a_retry(orchard: _Orchard) -> None:
	orchard.machine.fails[_ARRIVED] = "cannot run the installer"
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert not result["ok"] and result["status"] == "unfinished"
	assert result["head"] == _head(orchard.heirloom) == orchard.remote_commit("staging")
	assert _states(result) == {"installation": "failed"}
	assert f"`pycli {_ARRIVED}`" in result["reason"]


# The folder's check does not run on the newer code.
def test_a_check_that_does_not_run_is_left_for_its_reader(orchard: _Orchard) -> None:
	orchard.machine.fails[_CHECK] = "no .venv in this `@Grove`"
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	result = orchard.sync()
	assert result["status"] == "unfinished"
	assert _states(result)["check"] == "failed"
	assert result["findings"] == []


# A step left a file the `@Heirloom` tracks changed, which no step is meant to do.
def test_a_tracked_file_a_step_left_changed_is_named(orchard: _Orchard) -> None:
	orchard.machine.writes[_INSTALL] = {"requirements.lock": "seedlib==2.0\nwheel==1.0\n"}
	orchard.land("a-newer-package", files={"requirements.lock": "seedlib==2.0\n"})
	result = orchard.sync()
	assert result["status"] == "brought_in"
	assert result["left_changed"] == ["requirements.lock"]


# What arrived
#
# A first, a second and a third `@Landing` were made, and the second was released as `v0.1`...


# ...so an `@Heirloom` that follows the `@Staging Branch` is told each `@Landing` by its
# name, newest first, and the version it passed.
def test_each_landing_is_named_and_each_version_passed(orchard: _Orchard) -> None:
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	orchard.land("a-second-page", files={"second.txt": "new\n", "page.txt": "newer\n"})
	orchard.release("v0.1")
	orchard.land("a-third-page", files={"third.txt": "new\n"})
	result = orchard.sync()
	assert [landing["title"] for landing in result["landings"]] == [
		"a-third-page",
		"a-second-page",
		"a-new-page",
	]
	assert result["landings"][0]["commit"] == orchard.remote_commit("staging")
	assert result["versions"] == ["v0.1"]
	# Each `@Landing` is a merge commit over one commit of its own.
	assert (result["commits"], result["files"]) == (6, 3)


# ...and an `@Heirloom` that follows each `@Release` is told the first and the second
# `@Landing`, which the `@Release` holds, and nothing of the third.
def test_a_heirloom_on_the_main_branch_is_told_what_the_release_holds(
	orchard_on: Callable[[str], _Orchard],
) -> None:
	orchard = orchard_on("main")
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	orchard.land("a-second-page", files={"second.txt": "new\n"})
	orchard.release("v0.1")
	orchard.land("a-third-page", files={"third.txt": "new\n"})
	result = orchard.sync()
	assert [landing["title"] for landing in result["landings"]] == ["a-second-page", "a-new-page"]
	assert result["versions"] == ["v0.1"]
	assert not (orchard.heirloom / "third.txt").exists()


# A `@Staging Changeset` lands with no `@Release` since the last sync.
def test_no_version_is_named_where_no_tag_was_crossed(orchard: _Orchard) -> None:
	orchard.land("a-new-page", files={"page.txt": "new\n"})
	assert orchard.sync()["versions"] == []


# A `@Landing` renames the Seed `@Concept`, where `@The User` filled an `@Artifact`.
def test_an_artifacts_folder_left_at_an_emptied_path_is_named_and_not_moved(
	orchard: _Orchard,
) -> None:
	orchard.land("seed-is-renamed", moves={_SEED: _SOWN})
	result = orchard.sync()
	assert result["status"] == "brought_in"
	assert result["stranded_artifacts"] == [f"{_SEED}/Artifacts"]
	assert (orchard.heirloom / _FILLED).read_text(encoding="utf-8") == _FILLED_TEXT
	assert not (orchard.heirloom / _SOWN / "Artifacts").exists()


# A `@Landing` adds a `@Concept` whose File Template names one `@Artifact`.
def test_an_artifact_the_newer_heirloom_names_and_the_folder_lacks_is_reported(
	orchard: _Orchard, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(py_bootstrap, "CALL_COMMIT", _head(orchard.heirloom))
	orchard.land(
		"a-plot-plan",
		files={f"{_PLOT}/Plot Plan File Template.mdai": _template("Plot Plan", mdai_file_title="Plot Plan Artifact")},
	)
	result = orchard.sync()
	assert result["artifacts_wanted"] == [
		f"{_PLOT}/Artifacts/Plot Plan Artifact/Plot Plan Artifact.mdai"
	]
	# The one `@The User` filled is not asked for again.
	assert "artifacts_error" not in result


def test_an_artifact_filed_on_arrival_is_not_requested_again(orchard: _Orchard) -> None:
	orchard.land(
		"a-plot-plan",
		files={f"{_PLOT}/Plot Plan File Template.mdai": _template("Plot Plan", mdai_file_title="Plot Plan Artifact")},
	)
	orchard.machine.writes[_ARRIVED] = {
		f"{_PLOT}/Artifacts/Plot Plan Artifact/Plot Plan Artifact.mdai": "# Plot Plan Artifact\n\n---\n",
	}
	result = orchard.sync()
	assert result["artifacts_wanted"] == []
	assert result["left_changed"] == []


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None: each internal is reached by a case above.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None: what each step does is stood in for, and is held true by its own tests.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_INSTALL = "install_dependencies_py_script"
_CHECK = f"{_INSTALL} --check"
_ARRIVED = "install_what_arrived_py_script"
_ARRIVED_STEPS = f"{_ARRIVED} --concepts"

_CONCEPTS = "Subconcepts/Cultivar/Instances/Seed Shop"
_SEED = f"{_CONCEPTS}/Seed"
_SOWN = f"{_CONCEPTS}/Sown Seed"
_PLOT = f"{_CONCEPTS}/Plot Plan"

# The one `@Artifact` that `@The User` filled in their `@Heirloom`.
_FILLED = f"{_SEED}/Artifacts/Seed Artifact/Seed Artifact.mdai"
_FILLED_TEXT = "# Seed Artifact\n\n---\n\n## Entries\n\nPeas.\n"


# A File Template as its `@Concept` carries it, with the H1 its Format block
# gives the `@Artifact`.
def _template(concept: str, *, mdai_file_title: str) -> str:
	return (
		f"# {concept} File Template\n\n---\n\n## Instructions\n\n---\n\n## Format\n\n"
		f"```mdai\n# {mdai_file_title}\n\n---\n\n## Entries\n```\n"
	)


# Each file the remote holds at `v0.0`, with what it says.
_TRACKED: dict[str, str] = {
	".gitignore": "**/Artifacts/\nlocal.cfg\n/.cache/\n",
	"README.md": "An Heirloom.\n",
	"requirements.lock": "seedlib==1.0\n",
	"package-lock.json": '{"lockfileVersion": 3}\n',
	f"{_SEED}/Seed.mdai": "# Seed\n",
	f"{_SEED}/Seed File Template.mdai": _template("Seed", mdai_file_title="Seed Artifact"),
}


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


# Each `@Version Control Branch` a folder holds but its `@Heirloom - Channel`, with the commit it holds.
def _every_other_version_control_branch(root: Path, *, heirloom_channel: str) -> list[str]:
	held = _git("for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", root=root)
	return [line for line in held.splitlines() if line.split()[0] != f"refs/heads/{heirloom_channel}"]


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _git("rev-parse", ref, root=root).strip()


def _write(path: Path, *, text: str) -> None:
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")


# One finding of the folder's own check, as it reports one.
def _finding(name: str, *, detail: str) -> dict:
	return {"name": name, "status": "warn", "detail": detail}


def _step(result: dict, *, name: str) -> dict:
	return next(step for step in result["steps"] if step["step"] == name)


def _states(result: dict) -> dict[str, str]:
	return {step["step"]: step["state"] for step in result["steps"]}


# The `@Machine` in a sync: each `@Command - Line` it would run, taken down in
# order and answered as the real one answers.
class _Machine:
	def __init__(self) -> None:
		self.ran: list[str] = []
		self.ran_in: list[Path] = []
		self.fails: dict[str, str] = {}
		self.cut_off_at: str | None = None
		# What a `@Py Script` writes into the folder it runs in.
		self.writes: dict[str, dict[str, str]] = {}
		# What the folder's check finds before the `@Heirloom - Channel` moves, and after.
		# With no list for before, the check does not run then.
		self.before: list[dict] | None = []
		self.after: list[dict] = []

	def run_py_script(self, name: str, *, root: Path, args: tuple[str, ...] = ()) -> dict:
		self.ran.append(" ".join([name, *args]))
		self.ran_in.append(root)
		if self.ran[-1] == self.cut_off_at:
			raise KeyboardInterrupt
		if self.ran[-1] == _CHECK:
			name = _CHECK
		if name in self.fails:
			raise RuntimeError(f"{name} failed in {root}: {self.fails[name]}")
		if name == _ARRIVED and not args:
			with pytest.MonkeyPatch.context() as patch:
				patch.setattr(py_bootstrap, "CALL_COMMIT", _head(root))
				return install_what_arrived_py_module.install_what_arrived(root=root)
		for rel, text in self.writes.get(name, {}).items():
			_write(root / rel, text=text)
		if name == _CHECK:
			found = self.before if self.ran.count(_CHECK) == 1 else self.after
			if found is None:
				raise RuntimeError(f"{name} failed in {root}: no .venv in this `@Grove`")
			return {"ok": True, "root": str(root), "checks": [*found, _ok("git")]}
		if name == _INSTALL:
			return {"changed": []}
		if name == _ARRIVED:
			assert args == ("--concepts",)
			return {"ok": True, "steps": [{"step": "oven", "state": "done", "command_line": "pycli heat"}]}
		return {}


def _ok(name: str) -> dict:
	return {"name": name, "status": "ok", "detail": "fine"}


# The remote, the home that pushes to it, and the `@Heirloom` of `@The User`.
class _Orchard:
	def __init__(self, *, official: Path, home: Path, root: Path, machine: _Machine) -> None:
		self.official = official
		self.home = home
		self.root = root
		self.heirloom = orchard_py_module.heirloom_folder(root)
		self.machine = machine

	def sync(self) -> dict:
		return sync_heirloom_py_module.sync_heirloom()

	def remote_commit(self, version_control_branch: str) -> str:
		return _head(self.official, ref=f"refs/heads/{version_control_branch}")

	# A `@Staging Changeset` made in the home on a `@Version Control Branch` of its own,
	# and its `@Landing`, named for it and pushed.
	def land(
		self,
		name: str,
		*,
		files: dict[str, str] | None = None,
		moves: dict[str, str] | None = None,
		force: bool = False,
	) -> None:
		_git("switch", "-q", "-c", f"work/{name}", "staging", root=self.home)
		for rel, text in (files or {}).items():
			_write(self.home / rel, text=text)
		for old, new in (moves or {}).items():
			_git("mv", old, new, root=self.home)
		# Forced where a `@Staging Changeset` means to track a path the ignore rules name.
		_git("add", "-A", *(["-f", "."] if force else []), root=self.home)
		_git("commit", "-q", "-m", f"Work for {name}", root=self.home)
		_git("switch", "-q", "staging", root=self.home)
		_git("merge", "-q", "--no-ff", "-m", name, f"work/{name}", root=self.home)
		_git("push", "-q", "origin", "staging", root=self.home)

	# As `@Make a Release` does: the `@Main Branch` moves forward onto what the
	# `@Staging Branch` holds, and is tagged.
	def release(self, tag: str) -> None:
		_git("branch", "-f", "main", "staging", root=self.home)
		_git("tag", tag, "staging", root=self.home)
		_git("push", "-q", "origin", "main", tag, root=self.home)


@pytest.fixture
def orchard_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], _Orchard]:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")

	def build(heirloom_channel: str) -> _Orchard:
		home = tmp_path / "home"
		home.mkdir()
		_git("init", "-q", "-b", "main", root=home)
		for rel, text in _TRACKED.items():
			_write(home / rel, text=text)
		_git("add", "-A", root=home)
		_git("commit", "-q", "-m", "root", root=home)
		_git("tag", "v0.0", root=home)
		_git("switch", "-q", "-c", "staging", root=home)
		official = tmp_path / "official.git"
		_git("clone", "-q", "--bare", str(home), str(official), root=home)
		_git("remote", "add", "origin", str(official), root=home)

		root = tmp_path / "Orchard"
		heirloom = orchard_py_module.heirloom_folder(root)
		orchard_py_module.groves_folder(root).mkdir(parents=True)
		_git("clone", "-q", "-b", heirloom_channel, str(official), str(heirloom), root=tmp_path)
		_write(heirloom / _FILLED, text=_FILLED_TEXT)
		_write(heirloom / "my-note.txt", text="mine\n")

		machine = _Machine()
		monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", heirloom)
		monkeypatch.setattr(py_cli_py_module, "run_py_script", machine.run_py_script)
		# This small `@Heirloom` holds no `@Cultivar` that manages packages, so Py and Ts answer for it.
		monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [
			{"concept": concept, "path": f"{concept}.mdai"} for concept in ("Py", "Ts")
		])
		return _Orchard(official=official, home=home, root=root, machine=machine)

	return build


# The `@Orchard` of `@The User`, who follows the `@Staging Branch`.
@pytest.fixture
def orchard(orchard_on: Callable[[str], _Orchard]) -> _Orchard:
	return orchard_on("staging")
