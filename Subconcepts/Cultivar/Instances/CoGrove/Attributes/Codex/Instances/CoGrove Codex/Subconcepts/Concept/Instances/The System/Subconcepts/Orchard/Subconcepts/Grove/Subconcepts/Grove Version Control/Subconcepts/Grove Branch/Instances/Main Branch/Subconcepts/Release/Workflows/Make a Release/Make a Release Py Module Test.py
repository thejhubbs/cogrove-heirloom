import base64
import json
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import forge_authentication_py_module
import forge_check_py_module
import forge_release_page_py_module
from version_control_forge_py_module import Refused, Remote, SignInRequired, UnsupportedHost
from version_control_remote_py_module import Access
import make_a_release_py_module
import make_a_release_py_script


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A `@Grove` on the `@Dev Branch`, whose first commit is tagged `v0.0`, with the
# `@Main Branch` and the `@Staging Branch` at that commit. A test makes each `@Landing`
# as `@Make a Landing` does, one merge commit that carries its title.
#
# The `@Grove` with a remote exchanges work with a bare repository on
# this `@Machine`. A stand-in reports the result of the `@Remote Quality Gate`
# and publishes the page once the release tag is there.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# A first, a second and a third `@Landing` were made since `v0.0`, and the `@Make a Release - Report` is read.
def test_the_report_names_each_landing_and_the_version_and_moves_nothing(
	remote_grove: Path, forge: _Forge
) -> None:
	for name in ("first", "second", "third"):
		_land(remote_grove, name=name)
	staging_branch = _push(remote_grove)
	main_branch = _head(remote_grove, ref="main")
	result = make_a_release_py_module.make_a_release()
	assert (result["ok"], result["status"]) == (True, "ready")
	assert result["remote"] is True
	assert (result["main_branch"], result["staging_branch"]) == (main_branch, staging_branch)
	assert [landing["title"] for landing in result["landings"]] == ["third", "second", "first"]
	assert result["landings"][0]["commit"] == staging_branch
	assert (result["last_release"], result["stands_at"], result["version"]) == ("v0.0", "v0.0.3-pre-alpha", "v0.1")
	assert (result["remote_quality_gate"], result["run"]) == ("green", "https://host.invalid/check/1")
	assert result["remarks"] == []
	# Nothing moved, on the remote or on the `@Machine`, and the forge was only read.
	assert _head(forge.bare, ref="main") == main_branch
	assert _head(remote_grove, ref="main") == main_branch
	assert _tags(forge.bare) == ["v0.0"]
	assert _tags(remote_grove) == ["v0.0"]
	assert len(forge.asked) == 1 and not forge.pages and not forge.release_moves


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# `@The User` said yes to the `@Make a Release - Report`, and `@Make a Release` is run for its commit.
def test_make_a_release_moves_the_main_branch_onto_the_commit_the_staging_branch_holds_and_tags_it(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	_land(remote_grove, name="second")
	staging_branch = _push(remote_grove)
	dev_branch = _head(remote_grove)
	result = _release(staging_branch)
	assert (result["ok"], result["status"]) == (True, "released")
	assert (result["main_branch"], result["staging_branch"]) == (staging_branch, staging_branch)
	assert (result["version"], result["last_release"], result["stands_at"]) == ("v0.1", "v0.1", "v0.1.0-pre-alpha")
	# The changelog is each `@Landing` between the two tags.
	assert [landing["title"] for landing in result["landings"]] == ["second", "first"]
	assert _head(forge.bare, ref="main") == staging_branch
	assert _head(forge.bare, ref="refs/tags/v0.1") == staging_branch
	# The `@Main Branch` took no commit of its own, and was not forced.
	assert forge.release_moves == ["refs/heads/main", "refs/tags/v0.1"]
	# The `@Main Branch` and the tag on this `@Machine` followed by a fetch, and the folder stayed as it was.
	assert result["fetched"] is True
	assert _head(remote_grove, ref="main") == staging_branch
	assert _head(remote_grove, ref="refs/tags/v0.1") == staging_branch
	assert _git("symbolic-ref", "--short", "HEAD", root=remote_grove).strip() == "dev"
	assert _head(remote_grove) == dev_branch


# The `@Release` is given its page, under its version and the title it was passed.
def test_a_remote_release_has_a_page_that_carries_its_title_and_notes(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	_land(remote_grove, name="second")
	result = _release(_push(remote_grove))
	assert result["page"] == "https://host.invalid/page/v0.1"
	assert forge.pages == [{"tag": "v0.1", "title": f"v0.1: {_TITLE}", "text": _NOTES}]
	assert [landing["version"] for landing in result["landings"]] == ["v0.0.2", "v0.0.1"]


# The yes is acted on with no title, or with no notes.
@pytest.mark.parametrize("missing", ["title", "notes"])
def test_a_remote_release_with_nothing_for_its_page_moves_nothing(
	remote_grove: Path, forge: _Forge, missing: str
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	result = make_a_release_py_module.make_a_release(
		release=staging_branch, **{"title": _TITLE, "notes": _NOTES, missing: " "}
	)
	assert (result["ok"], result["status"]) == (False, "no_page")
	assert missing in result["reason"]
	assert forge.release_moves == []
	assert _tags(forge.bare) == ["v0.0"]


# The forge refuses the page after the tag is made.
def test_a_page_forge_refuses_does_not_take_the_release_back(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	forge.refuse_page = True
	result = _release(staging_branch)
	assert (result["ok"], result["status"], result["page"]) == (True, "released", None)
	assert "Validation Failed" in result["page_error"]
	assert result["fetched"] is True
	assert _head(forge.bare, ref="refs/tags/v0.1") == staging_branch


# The commit is given as the `@Make a Release - Report` prints it, or by its first characters.
def test_make_a_release_takes_the_commit_by_its_first_characters(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	assert _release(staging_branch[:8])["status"] == "released"
	assert _head(forge.bare, ref="main") == staging_branch


def test_a_release_keeps_the_spelling_of_a_reviewed_id_for_version_control(
	remote_grove: Path, forge: _Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	system = make_a_release_py_module.version_control_py_module
	resolve = system.commit_of
	asked = "ReviewedVersion"

	def commit_of(name: str, *, id_only: bool = False, root: Path | None = None) -> str | None:
		if id_only and name in (asked, staging_branch):
			return staging_branch
		return resolve(name, id_only=id_only, root=root)

	monkeypatch.setattr(system, "valid_commit_id", lambda name: name == asked)
	monkeypatch.setattr(system, "commit_of", commit_of)
	assert _release(asked)["status"] == "released"
	assert _head(forge.bare, ref="main") == staging_branch


# Another `@Landing` is made after the `@Make a Release - Report` was read, and before the yes.
def test_make_a_release_asked_for_another_commit_than_the_staging_branch_holds_moves_nothing(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	reported = _push(remote_grove)
	_land(remote_grove, name="landed-meanwhile")
	staging_branch = _push(remote_grove)
	main_branch = _head(forge.bare, ref="main")
	result = _release(reported)
	assert (result["ok"], result["status"]) == (False, "staging_branch_moved")
	assert reported in result["reason"] and staging_branch in result["reason"]
	assert _head(forge.bare, ref="main") == main_branch
	assert _tags(forge.bare) == ["v0.0"]
	assert forge.release_moves == []


def test_a_release_needs_one_identifiable_commit(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	_push(remote_grove)
	main = _head(forge.bare, ref="main")
	result = _release("0" * 40)
	assert result["status"] == "refused"
	assert "full commit id" in result["reason"]
	assert _head(forge.bare, ref="main") == main
	assert _tags(forge.bare) == ["v0.0"]
	assert forge.release_moves == []


# The flag is given something that is no commit id.
@pytest.mark.parametrize("asked_for", ["", "yes", "v0.1", "abc", "staging"])
def test_make_a_release_that_names_no_commit_is_refused_before_anything_is_read(
	remote_grove: Path, forge: _Forge, asked_for: str
) -> None:
	_land(remote_grove, name="first")
	_push(remote_grove)
	with pytest.raises(ValueError):
		_release(asked_for)
	assert forge.asked == []


# Nothing has landed since the last `@Release`.
def test_nothing_landed_since_the_last_release_is_refused(
	remote_grove: Path, forge: _Forge
) -> None:
	staging_branch = _push(remote_grove)
	result = _release(staging_branch)
	assert (result["ok"], result["status"]) == (False, "refused")
	assert "since `v0.0`" in result["reason"]
	assert (result["stands_at"], result["version"], result["landings"]) == ("v0.0.0-pre-alpha", None, [])
	assert _tags(forge.bare) == ["v0.0"]
	assert forge.release_moves == []


# The `@Remote Quality Gate` for the commit the `@Staging Branch` holds ended red, is running, or never ran.
@pytest.mark.parametrize(
	("remote_quality_gate", "status"),
	[("failure", "remote_quality_gate_red"), ("cancelled", "remote_quality_gate_red"), ("running", "remote_quality_gate_running"), (None, "refused")],
)
def test_a_remote_quality_gate_that_is_not_green_stops_make_a_release(
	remote_grove: Path, forge: _Forge, remote_quality_gate: str | None, status: str
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	main_branch = _head(forge.bare, ref="main")
	forge.remote_quality_gate = remote_quality_gate
	for asked_for in (None, staging_branch):
		result = _release(asked_for)
		assert (result["ok"], result["status"]) == (False, status)
		# The `@Make a Release - Report` is still whole.
		assert (result["version"], result["stands_at"]) == ("v0.1", "v0.0.1-pre-alpha")
	assert _head(forge.bare, ref="main") == main_branch
	assert _tags(forge.bare) == ["v0.0"]
	assert forge.release_moves == []
	if remote_quality_gate is None:
		assert "no run of the `@Remote Quality Gate`" in result["reason"]
	if status == "remote_quality_gate_red":
		assert result["conclusion"] == remote_quality_gate
		assert result["failed_steps"] == [
			{"job": "gate", "step": "Quality Gate", "lines": ["file-title-mismatch in Broken.mdai"]}
		]
		assert "gate, Quality Gate" in result["reason"]


# The `@Remote Quality Gate` is read from the run the push to the `@Staging Branch` started.
def test_the_remote_quality_gate_read_is_the_one_the_push_of_the_staging_branch_started(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	make_a_release_py_module.make_a_release()
	assert forge.asked == [{"name": "quality-gate", "commit": staging_branch, "pull_request": False}]


# Nobody is signed in on this `@Machine`.
def test_a_grove_with_a_remote_and_no_token_is_refused_and_forge_is_not_asked(
	remote_grove: Path, forge: _Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)

	def no_access(address: str) -> Remote:
		raise SignInRequired("Sign in on this machine")

	monkeypatch.setattr(forge_authentication_py_module, "open_remote", no_access)
	for asked_for in (None, staging_branch):
		result = _release(asked_for)
		assert (result["ok"], result["status"]) == (False, "refused")
		assert "Sign in on this machine" in result["reason"]
	assert forge.asked == []
	assert _head(remote_grove, ref="main") != staging_branch


# The remote is on a host nothing here answers for.
def test_a_remote_on_another_host_is_refused(remote_grove: Path, forge: _Forge) -> None:
	_git("remote", "set-url", "origin", "https://other.invalid/t/grove.git", root=remote_grove)
	result = make_a_release_py_module.make_a_release()
	assert result["status"] == "refused"
	assert "takes no `@Release` from here" in result["reason"]
	assert forge.asked == []


# The `@Main Branch` was given a commit of its own, which the `@Staging Branch` lacks.
def test_a_main_branch_that_holds_a_commit_the_staging_branch_lacks_is_reported_and_not_repaired(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	parted = _git(
		"commit-tree", "main^{tree}", "-p", "main", "-m", "made on main", root=forge.bare
	).strip()
	_git("update-ref", "refs/heads/main", parted, root=forge.bare)
	for asked_for in (None, staging_branch):
		result = _release(asked_for)
		assert (result["ok"], result["status"]) == (False, "refused")
		assert "should never happen" in result["reason"]
		# What landed is still named.
		assert [landing["title"] for landing in result["landings"]] == ["first"]
	assert _head(forge.bare, ref="main") == parted
	assert _tags(forge.bare) == ["v0.0"]
	assert forge.release_moves == []


# Another `@Machine` made a `@Landing`, and this one has not run `@Bring Staging In`.
def test_a_staging_branch_this_machine_does_not_hold_is_brought_in_first(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(forge.bare, name="landed-elsewhere")
	result = make_a_release_py_module.make_a_release()
	assert (result["ok"], result["status"]) == (False, "staging_branch_not_here")
	assert "Run `@Bring Staging In`" in result["reason"]
	assert result["staging_branch"] == _head(forge.bare, ref="staging")


# The `@Staging Branch` on this `@Machine` is behind the `@Staging Branch` of the
# `@Remote Repository`, whose commit was fetched some other way.
def test_the_landings_are_read_from_the_staging_branch_of_the_remote_and_not_the_local_one(
	remote_grove: Path, forge: _Forge
) -> None:
	landed = _land(forge.bare, name="landed-elsewhere")
	_git("fetch", "-q", str(forge.bare), "staging", root=remote_grove)
	assert _head(remote_grove, ref="staging") != landed
	result = make_a_release_py_module.make_a_release()
	assert result["status"] == "ready"
	assert result["staging_branch"] == landed
	assert [landing["title"] for landing in result["landings"]] == ["landed-elsewhere"]


# The remote was known at the report and can no longer be identified at approval.
def test_a_failed_remote_lookup_cannot_turn_an_approved_release_into_a_local_one(
	remote_grove: Path, forge: _Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
	_land(remote_grove, name="first")
	_push(remote_grove)
	before = _head(remote_grove, ref="main")
	report = _release(None)
	assert report["remote"] and report["status"] == "ready"
	forge.asked.clear()

	def unreadable() -> bool:
		raise RuntimeError("cannot read remotes")

	monkeypatch.setattr(make_a_release_py_module.version_control_remote_py_module, "has_remote", unreadable)
	result = _release(report["staging_branch"])
	assert result["status"] == "refused"
	assert "cannot read remotes" in result["reason"]
	assert result["remote"] is None
	assert _head(remote_grove, ref="main") == _head(forge.bare, ref="main") == before
	assert _tags(remote_grove) == _tags(forge.bare) == ["v0.0"]
	assert not forge.asked


# A `@Release` was made from another `@Machine`, and neither the `@Main Branch` nor the tag on this one followed it.
def test_a_release_made_elsewhere_is_read_from_the_remote(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	_git("update-ref", "refs/heads/main", staging_branch, root=forge.bare)
	_git("tag", "v0.1", staging_branch, root=forge.bare)
	result = make_a_release_py_module.make_a_release()
	assert result["status"] == "refused"
	assert "nothing to release" in result["reason"]
	assert (result["last_release"], result["stands_at"]) == ("v0.1", "v0.1.0-pre-alpha")
	assert _tags(remote_grove) == ["v0.0"]


# The remote refuses the tag after the `@Main Branch` has moved.
def test_a_release_whose_tag_is_refused_is_finished_by_running_make_a_release_again(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	forge.refuse("refs/tags/v0.1")
	result = _release(staging_branch)
	assert (result["ok"], result["status"]) == (False, "tag_refused")
	assert "refused refs/tags/v0.1" in result["reason"]
	assert result["main_branch"] == staging_branch
	assert _head(forge.bare, ref="main") == staging_branch
	assert _tags(forge.bare) == ["v0.0"]
	# The `@Make a Release - Report` says the `@Release` is half made, and still names what it holds.
	forge.refuse(None)
	report = make_a_release_py_module.make_a_release()
	assert report["status"] == "ready"
	assert "half made" in report["remarks"][0]
	assert (report["version"], report["stands_at"]) == ("v0.1", "v0.0.1-pre-alpha")
	again = _release(staging_branch)
	assert again["status"] == "released"
	assert _head(forge.bare, ref="refs/tags/v0.1") == staging_branch
	assert _head(remote_grove, ref="refs/tags/v0.1") == staging_branch


# The forge refuses to move the `@Main Branch`.
def test_a_move_forge_refuses_makes_no_tag_and_gives_what_forge_said(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	main_branch = _head(forge.bare, ref="main")
	forge.refuse("refs/heads/main")
	result = _release(staging_branch)
	assert (result["ok"], result["status"]) == (False, "refused")
	assert "refused refs/heads/main" in result["reason"]
	assert result["main_branch"] == main_branch
	assert _head(forge.bare, ref="main") == main_branch
	assert _tags(forge.bare) == ["v0.0"]


# The number the `@Release` would take is on a tag made by a raw `git tag`, at a commit the `@Staging Branch` does not hold.
def test_a_number_already_taken_by_a_tag_at_a_commit_the_staging_branch_does_not_hold_is_reported(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	elsewhere = _git(
		"commit-tree", "main^{tree}", "-p", "main", "-m", "elsewhere", root=forge.bare
	).strip()
	_git("tag", "v0.1", elsewhere, root=forge.bare)
	result = _release(staging_branch)
	assert (result["ok"], result["status"]) == (False, "refused")
	assert "`v0.1`" in result["reason"]
	assert forge.release_moves == []


# The forge cannot be read.
def test_a_forge_that_refuses_a_read_stops_the_report_with_what_it_said(
	remote_grove: Path, forge: _Forge
) -> None:
	_land(remote_grove, name="first")
	_push(remote_grove)
	_git("update-ref", "-d", "refs/heads/main", root=forge.bare)
	result = make_a_release_py_module.make_a_release()
	assert (result["ok"], result["status"]) == (False, "refused")
	assert "no branch named `main`" in result["reason"]


# The `@Release` is made, and a folder on this `@Machine` has the `@Main Branch` open.
def test_a_local_main_branch_that_cannot_follow_does_not_take_the_release_back(
	remote_grove: Path, forge: _Forge, tmp_path: Path
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	main_branch = _head(remote_grove, ref="main")
	# Git moves no `@Version Control Branch` that a folder has open.
	_git("worktree", "add", "-q", str(tmp_path / "holds-main"), "main", root=remote_grove)
	result = _release(staging_branch)
	assert (result["ok"], result["status"]) == (True, "released")
	assert result["fetched"] is False
	assert "did not follow" in result["fetch_error"]
	assert _head(forge.bare, ref="main") == staging_branch
	assert _head(remote_grove, ref="main") == main_branch


# Each ending of `@Make a Release` is printed.
@pytest.mark.parametrize("ending", ["report", "released", "red", "refused_move", "refused_read"])
def test_the_token_appears_in_nothing_the_py_script_prints(
	remote_grove: Path, forge: _Forge, capsys: pytest.CaptureFixture[str], ending: str
) -> None:
	_land(remote_grove, name="first")
	staging_branch = _push(remote_grove)
	if ending == "red":
		forge.remote_quality_gate = "failure"
	if ending == "refused_move":
		forge.refuse("refs/heads/main")
	if ending == "refused_read":
		forge.remote_quality_gate = "refused"
	code = make_a_release_py_script.main([] if ending == "report" else ["--release", staging_branch, "--title", _TITLE, "--notes", _NOTES])
	printed = capsys.readouterr()
	payload = json.loads(printed.out)
	assert (code, payload["status"]) == {
		"report": (0, "ready"),
		"released": (0, "released"),
		"red": (1, "remote_quality_gate_red"),
		"refused_move": (1, "refused"),
		"refused_read": (1, "refused"),
	}[ending]
	# A refusal carries its reason as the error.
	assert (payload.get("error") == payload.get("reason")) and (("error" in payload) == (code == 1))
	for text in (printed.out, printed.err):
		assert _TOKEN not in text
		assert _BASIC not in text


# The version, read in a `@Grove` with no remote.

# A `@Grove` with no tag of a `@Release` is refused, since its count has nowhere to start.
def test_a_grove_with_no_release_tag_is_refused(grove: Path) -> None:
	_git("tag", "-d", "v0.0", root=grove)
	_land(grove, name="first")
	result = make_a_release_py_module.make_a_release()
	assert (result["ok"], result["status"]) == (False, "refused")
	assert "`v0.0`" in result["reason"]
	assert _tags(grove) == []


# A first, a second and a third `@Landing` were made since `v0.0`.
def test_three_landings_since_v0_0_stand_at_v0_0_3_and_release_as_v0_1(grove: Path) -> None:
	for name in ("first", "second", "third"):
		_land(grove, name=name)
	result = make_a_release_py_module.make_a_release()
	assert (result["last_release"], result["stands_at"], result["version"]) == ("v0.0", "v0.0.3-pre-alpha", "v0.1")


# The `@Grove` is released, and a `@Staging Changeset` lands after it.
def test_after_a_release_the_grove_stands_at_v0_1_0_and_counts_from_there(grove: Path) -> None:
	_land(grove, name="first")
	_land(grove, name="second")
	released = _release(_head(grove, ref="staging"))
	assert (released["version"], released["stands_at"]) == ("v0.1", "v0.1.0-pre-alpha")
	after = make_a_release_py_module.make_a_release()
	assert after["status"] == "refused"
	assert "nothing to release" in after["reason"]
	assert (after["last_release"], after["stands_at"], after["version"]) == ("v0.1", "v0.1.0-pre-alpha", None)
	_land(grove, name="third")
	later = make_a_release_py_module.make_a_release()
	assert later["status"] == "ready"
	assert (later["last_release"], later["stands_at"], later["version"]) == ("v0.1", "v0.1.1-pre-alpha", "v0.2")
	assert [landing["title"] for landing in later["landings"]] == ["third"]


# `@The User` asks for a major `@Release`, and the next one after it is minor again.
def test_a_major_release_raises_the_major_number_and_starts_the_minor_over(grove: Path) -> None:
	_land(grove, name="first")
	assert make_a_release_py_module.make_a_release()["version"] == "v0.1"
	assert make_a_release_py_module.make_a_release(major=True)["version"] == "v1.0"
	staging_branch = _head(grove, ref="staging")
	released = make_a_release_py_module.make_a_release(release=staging_branch, major=True)
	assert (released["version"], released["stands_at"]) == ("v1.0", "v1.0.0-pre-alpha")
	assert _head(grove, ref="refs/tags/v1.0") == staging_branch
	_land(grove, name="second")
	later = make_a_release_py_module.make_a_release()
	assert (later["last_release"], later["stands_at"], later["version"]) == ("v1.0", "v1.0.1-pre-alpha", "v1.1")


# A `@Staging Changeset` holds a merge of its own, as one `@Bring Staging In` made.
def test_a_merge_inside_a_staging_changeset_is_not_counted_as_a_landing(grove: Path) -> None:
	staging_branch = _head(grove, ref="staging")
	one = _git("commit-tree", "staging^{tree}", "-p", staging_branch, "-m", "one", root=grove).strip()
	two = _git("commit-tree", "staging^{tree}", "-p", staging_branch, "-m", "two", root=grove).strip()
	inside = _git(
		"commit-tree", "staging^{tree}", "-p", one, "-p", two, "-m", "Merge inside", root=grove
	).strip()
	landing = _git(
		"commit-tree", "staging^{tree}", "-p", staging_branch, "-p", inside, "-m", "one-changeset", root=grove
	).strip()
	_git("update-ref", "refs/heads/staging", landing, root=grove)
	result = make_a_release_py_module.make_a_release()
	assert result["stands_at"] == "v0.0.1-pre-alpha"
	assert [landing["title"] for landing in result["landings"]] == ["one-changeset"]


# A tag of no `@Release`, and one made by a raw `git tag` with a message of its own.
def test_only_a_tag_of_a_number_is_a_release_and_one_with_a_message_still_counts(
	grove: Path,
) -> None:
	_land(grove, name="first")
	_git("tag", "v0.1-book", "staging", root=grove)
	_git("tag", "version-two", "staging", root=grove)
	assert make_a_release_py_module.make_a_release()["last_release"] == "v0.0"
	_git("tag", "-a", "v0.1", "-m", "its own message", "staging", root=grove)
	result = make_a_release_py_module.make_a_release()
	assert (result["last_release"], result["stands_at"]) == ("v0.1", "v0.1.0-pre-alpha")


# `@Make a Release`, in a `@Grove` with no remote.

# The `@Make a Release - Report` is read in a `@Grove` that never had a remote.
def test_without_a_remote_the_report_moves_nothing_and_asks_nobody(grove: Path) -> None:
	_land(grove, name="first")
	main_branch = _head(grove, ref="main")
	result = make_a_release_py_module.make_a_release()
	assert (result["ok"], result["status"], result["remote"]) == (True, "ready", False)
	assert "remote_quality_gate" not in result
	assert _head(grove, ref="main") == main_branch
	assert _tags(grove) == ["v0.0"]


# A `@Release - Local Release` is made.
def test_without_a_remote_the_main_branch_moves_on_the_machine_and_is_tagged_there(grove: Path) -> None:
	_land(grove, name="first")
	staging_branch = _land(grove, name="second")
	dev_branch = _head(grove)
	result = make_a_release_py_module.make_a_release(release=staging_branch)
	assert (result["ok"], result["status"]) == (True, "released")
	assert "fetched" not in result
	assert _head(grove, ref="main") == staging_branch
	assert _head(grove, ref="refs/tags/v0.1") == staging_branch
	# The tag is the commit itself, and the folder stayed as it was.
	assert _git("cat-file", "-t", "refs/tags/v0.1", root=grove).strip() == "commit"
	assert _git("symbolic-ref", "--short", "HEAD", root=grove).strip() == "dev"
	assert _head(grove) == dev_branch
	assert _git("status", "--porcelain", root=grove) == ""


# ...and the git of the `@Machine` signs each tag.
def test_without_a_remote_the_tag_is_a_plain_one_where_git_signs_each_tag(grove: Path) -> None:
	staging_branch = _land(grove, name="first")
	_git("config", "tag.gpgsign", "true", root=grove)
	result = make_a_release_py_module.make_a_release(release=staging_branch)
	assert (result["ok"], result["status"]) == (True, "released")
	assert _git("cat-file", "-t", "refs/tags/v0.1", root=grove).strip() == "commit"


# The `@Main Branch` was given a commit of its own on the `@Machine`.
def test_without_a_remote_a_main_branch_that_parted_is_not_moved(grove: Path) -> None:
	staging_branch = _land(grove, name="first")
	parted = _git("commit-tree", "main^{tree}", "-p", "main", "-m", "made on main", root=grove).strip()
	_git("update-ref", "refs/heads/main", parted, root=grove)
	result = make_a_release_py_module.make_a_release(release=staging_branch)
	assert (result["ok"], result["status"]) == (False, "refused")
	assert "lacks" in result["reason"]
	assert _head(grove, ref="main") == parted
	assert _tags(grove) == ["v0.0"]


# The `@Main Branch` is open here, as it should be in neither the `@Grove` nor a
# `@Work Grove` of a `@Grove` where work is done.
def test_without_a_remote_a_main_branch_open_in_a_folder_is_not_moved_under_it(
	grove: Path, tmp_path: Path
) -> None:
	staging_branch = _land(grove, name="first")
	main_branch = _head(grove, ref="main")
	_git("worktree", "add", "-q", str(tmp_path / "holds-main"), "main", root=grove)
	result = make_a_release_py_module.make_a_release(release=staging_branch)
	assert (result["ok"], result["status"]) == (False, "refused")
	assert "`@Main Branch` did not move" in result["reason"]
	assert _head(grove, ref="main") == main_branch
	assert _tags(grove) == ["v0.0"]


# The `@Grove` was never given a `@Staging Branch`.
def test_a_grove_with_no_staging_branch_or_no_main_branch_is_an_error(grove: Path) -> None:
	_git("branch", "-D", "staging", root=grove)
	with pytest.raises(RuntimeError, match="no `@Staging Branch`"):
		make_a_release_py_module.make_a_release()


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None: each private `@Function` is reached through `@Make a Release` above.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The local and remote cases above use the same `@Version Control` features.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_TOKEN = "private-test-token"
_BASIC = base64.b64encode(f"author:{_TOKEN}".encode()).decode()
_ADDRESS = "https://host.invalid/t/grove.git"


def _open(address: str) -> Remote:
	if address != _ADDRESS:
		raise UnsupportedHost("Unsupported repository address")
	return Remote(owner="t", repo="grove", access=Access(address=address, username="author", password=_TOKEN))


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(forge_authentication_py_module, "open_remote", _open)
	monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")


@pytest.fixture
def grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")
	root = tmp_path / "grove"
	root.mkdir()
	_git("init", "-q", "-b", "main", root=root)
	(root / ".gitignore").write_text(".env\n", encoding="utf-8")
	_git("add", ".gitignore", root=root)
	_git("commit", "-q", "-m", "root", root=root)
	_git("tag", "v0.0", root=root)
	_git("branch", "staging", root=root)
	_git("switch", "-q", "-c", "dev", root=root)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	return root


@pytest.fixture
def remote_grove(grove: Path) -> Path:
	bare = grove.parent / "remote.git"
	_git("clone", "-q", "--bare", str(grove), str(bare), root=grove)
	_git("remote", "add", "origin", _ADDRESS, root=grove)
	_git("config", f"url.{grove.parent / 'remote.git'}.insteadOf", _ADDRESS, root=grove)
	return grove


@pytest.fixture
def forge(remote_grove: Path, monkeypatch: pytest.MonkeyPatch) -> _Forge:
	stand_in = _Forge(remote_grove.parent / "remote.git")
	monkeypatch.setattr(forge_check_py_module, "read", stand_in.read)
	monkeypatch.setattr(forge_release_page_py_module, "make_release_page", stand_in.publish)
	return stand_in


class _Forge:
	def __init__(self, bare: Path) -> None:
		self.bare = bare
		self.asked: list[dict] = []
		record = bare / "hooks" / "post-receive"
		record.parent.mkdir(exist_ok=True)
		record.write_text('#!/bin/sh\nwhile read old new ref; do echo "$ref" >> moves; done\n', encoding="utf-8")
		record.chmod(0o755)
		self.remote_quality_gate: str | None = "success"
		self.refuse_page = False
		self.pages: list[dict] = []

	@property
	def release_moves(self) -> list[str]:
		record = self.bare / "moves"
		changes = record.read_text(encoding="utf-8").splitlines() if record.is_file() else []
		return [name for name in changes if name != "refs/heads/staging"]

	def refuse(self, ref: str | None) -> None:
		hook = self.bare / "hooks" / "pre-receive"
		if ref is None:
			hook.unlink()
			return
		hook.write_text(
			'#!/bin/sh\nwhile read old new ref; do\n'
			f'  if test "$ref" = "{ref}"; then echo "refused $ref $GIT_CONFIG_VALUE_0" >&2; exit 1; fi\ndone\n',
			encoding="utf-8",
		)
		hook.chmod(0o755)

	def read(self, remote: Remote, *, name: str, commit: str, pull_request: bool) -> dict:
		assert remote.address == _ADDRESS
		self.asked.append({"name": name, "commit": commit, "pull_request": pull_request})
		if self.remote_quality_gate == "refused":
			raise Refused("Access denied")
		state = {None: "missing", "running": "running", "success": "green"}.get(self.remote_quality_gate, "red")
		failure = {"job": "gate", "step": "Quality Gate", "lines": ["file-title-mismatch in Broken.mdai"]}
		return {
			"state": state,
			"run": None if state == "missing" else "https://host.invalid/check/1",
			"conclusion": self.remote_quality_gate if state in ("red", "green") else None,
			"failed_steps": [failure] if state == "red" else [],
		}

	def publish(self, remote: Remote, *, tag: str, title: str, text: str) -> str:
		assert remote.address == _ADDRESS
		assert _head(self.bare, ref=f"refs/tags/{tag}") == _head(self.bare, ref="main")
		if self.refuse_page:
			raise Refused("Validation Failed")
		self.pages.append({"tag": tag, "title": title, "text": text})
		return f"https://host.invalid/page/{tag}"


_TITLE = "A first checkpoint"
_NOTES = "What is new."


def _release(commit: str | None) -> dict:
	return make_a_release_py_module.make_a_release(release=commit, title=_TITLE, notes=_NOTES)


def _land(root: Path, *, name: str) -> str:
	# A `@Landing` as `@Make a Landing` leaves one: a `@Staging Changeset` of one commit, and
	# a merge commit whose title is `name`.
	staging_branch = _head(root, ref="staging")
	staging_changeset = _git(
		"commit-tree", "staging^{tree}", "-p", staging_branch, "-m", f"work of {name}", root=root
	).strip()
	merge = _git(
		"commit-tree", "staging^{tree}", "-p", staging_branch, "-p", staging_changeset, "-m", name, root=root
	).strip()
	_git("update-ref", "refs/heads/staging", merge, root=root)
	return merge


def _push(grove: Path) -> str:
	# What landed here is on the remote, as it is after a `@Landing - Remote Landing`.
	_git("push", "-q", str(grove.parent / "remote.git"), "staging:staging", root=grove)
	return _head(grove, ref="staging")


def _tags(root: Path) -> list[str]:
	return _git("tag", "--list", root=root).split()


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _git("rev-parse", ref, root=root).strip()
