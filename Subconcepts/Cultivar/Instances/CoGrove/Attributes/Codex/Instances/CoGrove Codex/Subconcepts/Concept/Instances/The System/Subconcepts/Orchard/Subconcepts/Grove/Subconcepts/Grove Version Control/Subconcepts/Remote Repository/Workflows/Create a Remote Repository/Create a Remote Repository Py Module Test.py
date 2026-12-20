import base64
import json
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import orchard_py_module
import create_a_remote_repository_py_module
import create_a_remote_repository_py_script
import forge_authentication_py_module
import forge_check_py_module
import forge_repository_py_module
import remote_repository_py_module
from version_control_forge_py_module import NameTaken, Refused, Remote, SignInRequired, UnsupportedHost
from version_control_remote_py_module import Access
import version_control_repository_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A `@Grove` named `Tea Shop` was planted a while ago. It is on the `@Dev Branch`, it
# has a `@Main Branch` and a `@Staging Branch` and the tag `v0.0`, and it has no `@Remote Repository`. One
# commit on the `@Dev Branch` has yet to land. A stand-in for the forge
# makes private repositories on this `@Machine`, where the tests can read
# exactly what each push carried.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# `@The User` said yes to a remote, and `@Create a Remote Repository` is run.
def test_a_planted_grove_is_given_a_private_remote_with_its_main_branch_its_staging_branch_and_its_tag(
	grove: Path, forge: _Forge
) -> None:
	result = _create()
	assert (result["ok"], result["status"]) == (True, "created")
	assert result["grove"] == "Tea Shop"
	assert (result["name"], result["repository"]) == ("tea-shop", "someone/tea-shop")
	assert result["address"] == "https://host.invalid/someone/tea-shop"
	assert result["private"] is True
	assert forge.asked[0] == "create tea-shop"
	assert _git("config", "--get", "remote.origin.url", root=grove).strip() == _ADDRESS
	bare = forge.bare()
	for ref in ("refs/heads/main", "refs/heads/staging", "refs/tags/v0.0"):
		assert _head(bare, ref=ref) == _head(grove, ref=ref)
	assert result["pushed"] == {
		"main_branch": _head(grove, ref="main"),
		"staging_branch": _head(grove, ref="staging"),
		"tags": ["v0.0"],
	}
	assert [step["state"] for step in result["steps"]] == ["done"] * 8


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# The `@Dev Branch` holds a commit that has not landed.
def test_the_dev_branch_is_never_pushed_and_no_version_control_branch_on_the_machine_moves(
	grove: Path, forge: _Forge
) -> None:
	before = _git("for-each-ref", "refs/heads", "refs/tags", root=grove)
	_create()
	assert _git("for-each-ref", "refs/heads", root=forge.bare()).count("\n") == 2
	assert _git("branch", "--list", "dev", root=forge.bare()) == ""
	# A push can leave a ref that tracks what the `@Remote Repository` holds, which is no `@Version Control Branch` of the `@Machine`.
	assert _git("for-each-ref", "refs/heads", "refs/tags", root=grove) == before
	assert _git("symbolic-ref", "--short", "HEAD", root=grove).strip() == "dev"
	assert _git("status", "--porcelain", root=grove) == ""


# Each push of the run is read in the order git was given it.
def test_the_main_branch_is_pushed_first_and_alone_and_nothing_is_forced(
	grove: Path, forge: _Forge, pushes: list[dict]
) -> None:
	_create()
	assert pushes == [
		{"branches": {"main": _head(grove, ref="main")}, "tags": {}},
		{"branches": {"staging": _head(grove, ref="staging")}, "tags": {}},
		{"branches": {}, "tags": {"v0.0": None}},
	]


# The new repository needs its merge settings.
def test_the_new_repository_is_configured_to_keep_lineage_and_free_the_name(
	grove: Path, forge: _Forge
) -> None:
	_create()
	assert forge.configured == {"tea-shop"}


# `@The User` wants the `@Remote Repository` under another name than the `@Grove` has.
def test_a_name_given_is_the_repositorys_name(grove: Path, forge: _Forge) -> None:
	result = _create(name="field-notes")
	assert (result["status"], result["repository"]) == ("created", "someone/field-notes")
	assert _head(forge.bare("field-notes"), ref="refs/heads/staging") == _head(grove, ref="staging")
	assert not forge.bare().exists()


# The `@Grove` was cloned, or was given a remote before.
def test_a_grove_that_has_a_remote_is_refused_and_nothing_is_made(
	grove: Path, forge: _Forge
) -> None:
	_git("remote", "add", "origin", "https://x:secret@host.invalid/else/where.git", root=grove)
	result = _create()
	assert (result["ok"], result["status"]) == (False, "has_remote")
	assert "already has a remote" in result["reason"]
	# The address can carry a sign-in, so it is not repeated.
	assert "secret" not in json.dumps(result)
	assert forge.asked == []


# Nobody has signed in.
def test_a_grove_with_no_token_is_refused_before_any_call(grove: Path, forge: _Forge) -> None:
	forge.signed_in = False
	result = _create()
	assert result["status"] == "no_token"
	assert "Sign in on this machine" in result["reason"]
	assert forge.asked == []
	assert _git("remote", root=grove) == ""


# The folder lacks the `@Main Branch` or the `@Staging Branch`, and a `@Remote Repository` is given both.
@pytest.mark.parametrize("lacking", ["main", "staging"])
def test_a_folder_without_the_main_branch_or_the_staging_branch_is_refused_and_told_which(
	grove: Path, forge: _Forge, lacking: str
) -> None:
	_git("branch", "-D", lacking, root=grove)
	result = _create()
	assert result["status"] == "version_control_branch_missing"
	assert result["missing"] == [lacking]
	assert f"no `@{lacking.capitalize()} Branch`" in result["reason"]
	assert forge.asked == []


# The forge would change the name.
def test_a_name_the_host_would_change_stops_creation(grove: Path, forge: _Forge) -> None:
	result = _create(name="two words")
	assert "Choose a single word" in result["reason"]
	assert result["status"] == "bad_name"
	assert forge.asked == []


# The account already holds a `@Version Control Repository` named for the `@Grove`.
def test_a_name_the_account_holds_is_refused_in_forges_own_words(
	grove: Path, forge: _Forge
) -> None:
	forge.taken.add("tea-shop")
	result = _create()
	assert (result["ok"], result["status"]) == (False, "name_taken")
	assert "name already exists on this account" in result["reason"]
	assert "--name" in result["reason"]
	# No other name is tried, and the `@Grove` is left with no remote.
	assert len(forge.asked) == 1
	assert _git("remote", root=grove) == ""
	assert _made(grove) is None


# The token may not make a `@Version Control Repository`.
def test_a_refusal_to_make_the_repository_names_the_permission_forge_asked_for(
	grove: Path, forge: _Forge
) -> None:
	forge.lacks.add("create")
	result = _create()
	assert result["status"] == "forge_refused"
	assert result["permission"] == "repository access"
	assert "repository access" in result["reason"]
	assert "Resource not accessible" in result["reason"]
	assert _git("remote", root=grove) == ""


# The `@Machine` is offline.
def test_a_forge_that_cannot_be_reached_makes_nothing(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	def offline(*, name: str) -> Remote:
		raise Refused("The forge could not be reached")

	monkeypatch.setattr(forge_repository_py_module, "create_repository", offline)
	result = _create()
	assert result["status"] == "forge_refused"
	assert "could not be reached" in result["reason"]
	assert _git("remote", root=grove) == ""


# The forge takes the `@Main Branch` and refuses the `@Staging Branch`.
def test_a_run_that_stops_halfway_leaves_the_repository_and_says_what_is_done_and_what_is_not(
	grove: Path, forge: _Forge
) -> None:
	forge.refuse_ref = "refs/heads/staging"
	result = _create()
	assert (result["ok"], result["status"]) == (False, "unfinished")
	assert _states(result) == {
		"repository": "done",
		"origin": "done",
		"main_branch": "done",
		"staging_branch": "failed",
		"tags": "waiting",
		"settings": "waiting",
		"token": "waiting",
		"branch_protection": "waiting",
	}
	failed = next(step for step in result["steps"] if step["state"] == "failed")
	assert "no room" in failed["reason"]
	assert "Done: the repository is made; `origin` names it; the `@Main Branch` is pushed." in result["reason"]
	assert "Not done: the `@Staging Branch` is not pushed; the tags are not pushed;" in result["reason"]
	assert "https://host.invalid/someone/tea-shop" in result["reason"]
	# The `@Remote Repository` is left as it is, with what reached it.
	bare = forge.bare()
	assert _head(bare, ref="refs/heads/main") == _head(grove, ref="main")
	assert _git("for-each-ref", "refs/heads/staging", "refs/tags", root=bare) == ""
	assert _git("config", "--get", "remote.origin.url", root=grove).strip() == _ADDRESS
	assert result["pushed"] == {"main_branch": _head(grove, ref="main")}


# The run is made again, once the forge takes the `@Staging Branch`.
def test_a_run_made_again_finishes_what_is_left_and_repeats_nothing(
	grove: Path, forge: _Forge, pushes: list[dict]
) -> None:
	forge.refuse_ref = "refs/heads/staging"
	_create()
	forge.accept_pushes()
	pushes.clear()
	result = _create()
	assert (result["ok"], result["status"]) == (True, "finished")
	assert _states(result) == {
		"repository": "already",
		"origin": "already",
		"main_branch": "already",
		"staging_branch": "done",
		"tags": "done",
		"settings": "done",
		"token": "done",
		"branch_protection": "done",
	}
	# One `@Remote Repository` was made in all, and the `@Main Branch` was not pushed a second time.
	assert forge.asked.count("create tea-shop") == 1
	assert pushes == [
		{"branches": {"staging": _head(grove, ref="staging")}, "tags": {}},
		{"branches": {}, "tags": {"v0.0": None}},
	]
	bare = forge.bare()
	for ref in ("refs/heads/main", "refs/heads/staging", "refs/tags/v0.0"):
		assert _head(bare, ref=ref) == _head(grove, ref=ref)
	assert "private" not in result


# The run finished, and `@Create a Remote Repository` is run once more.
def test_a_grove_whose_remote_is_finished_is_a_grove_with_a_remote(
	grove: Path, forge: _Forge, pushes: list[dict]
) -> None:
	_create()
	assert _made(grove) is None
	asked = len(forge.asked)
	pushes.clear()
	again = _create()
	assert again["status"] == "has_remote"
	assert (len(forge.asked), pushes) == (asked, [])


# The forge refuses the change to the settings of the `@Remote Repository`, then allows it.
def test_a_step_forge_refuses_names_the_permission_and_a_run_made_again_sets_it(
	grove: Path, forge: _Forge, pushes: list[dict]
) -> None:
	forge.lacks.add("settings")
	result = _create()
	assert result["status"] == "unfinished"
	failed = next(step for step in result["steps"] if step["state"] == "failed")
	assert (failed["step"], failed["permission"]) == ("settings", "repository access")
	assert "repository access" in result["reason"]
	assert _made(grove) == _ADDRESS
	forge.lacks.clear()
	pushes.clear()
	again = _create()
	assert again["status"] == "finished"
	assert _states(again)["settings"] == "done"
	assert pushes == []
	assert forge.configured == {"tea-shop"}


# The settings were made, and a later step stopped the run.
def test_settings_that_are_made_are_not_sent_again(grove: Path, forge: _Forge) -> None:
	forge.lacks.add("runs")
	_create()
	forge.lacks.clear()
	again = _create()
	assert _states(again)["settings"] == "already"
	assert forge.asked.count("configure") == 1


# The token may not read the runs of the `@Remote Quality Gate`, which `@Make a Landing` waits on.
def test_a_token_that_cannot_read_what_make_a_landing_reads_stops_the_run_and_is_told_why(
	grove: Path, forge: _Forge
) -> None:
	forge.lacks.add("runs")
	result = _create()
	assert result["status"] == "unfinished"
	failed = next(step for step in result["steps"] if step["state"] == "failed")
	assert (failed["step"], failed["permission"]) == ("token", "read checks")
	assert "could not read the runs of the `@Remote Quality Gate`, which `@Make a Landing` does" in failed["reason"]
	assert _states(result)["branch_protection"] == "waiting"


# The account is a free one, and the `@Remote Repository` is private.
def test_the_report_says_in_forges_words_that_it_offers_no_branch_protection(
	grove: Path, forge: _Forge
) -> None:
	result = _create()
	assert result["branch_protection"] == {"offered": False, "said": _UPGRADE}
	(note,) = [note for note in result["notes"] if "Branch Protection" in note]
	assert "The forge offers no `@Forge Repository - Branch Protection`" in note
	assert _UPGRADE in note
	# It was asked, and nothing was set by asking.
	assert forge.asked.count("protection for staging") == 1


# The account is on a plan that offers `@Forge Repository - Branch Protection` for a private `@Version Control Repository`.
def test_the_report_says_so_where_forge_offers_branch_protection(
	grove: Path, forge: _Forge
) -> None:
	forge.protects = True
	result = _create()
	assert result["branch_protection"] == {"offered": True, "said": None}
	assert any("The forge offers `@Forge Repository - Branch Protection`" in note for note in result["notes"])


# `@The User` is told what the `@Remote Quality Gate` will cost them.
def test_the_report_gives_the_cost_of_each_run(
	grove: Path, forge: _Forge
) -> None:
	result = _create()
	assert any(forge_check_py_module.USAGE in note for note in result["notes"])
	assert any("shows only at the first `@Landing`" in note for note in result["notes"])


# After a run stopped, `origin` is pointed at another `@Version Control Repository` by a raw `git remote set-url`.
def test_an_origin_that_is_no_longer_the_repository_it_made_is_left_alone(
	grove: Path, forge: _Forge, pushes: list[dict]
) -> None:
	forge.refuse_ref = "refs/heads/staging"
	_create()
	forge.accept_pushes()
	_git("remote", "set-url", "origin", "https://host.invalid/else/where.git", root=grove)
	asked = len(forge.asked)
	pushes.clear()
	result = _create()
	assert result["status"] == "has_remote"
	assert "names another place" in result["reason"]
	assert (len(forge.asked), pushes) == (asked, [])


# After a run stopped, `origin` is removed by a raw `git remote remove`.
def test_a_run_made_again_adds_the_origin_a_stopped_run_lost(
	grove: Path, forge: _Forge
) -> None:
	forge.refuse_ref = "refs/heads/staging"
	_create()
	forge.accept_pushes()
	_git("remote", "remove", "origin", root=grove)
	result = _create()
	assert result["status"] == "finished"
	assert _states(result)["origin"] == "done"
	assert _git("config", "--get", "remote.origin.url", root=grove).strip() == _ADDRESS
	assert forge.asked.count("create tea-shop") == 1


# A run that finishes a `@Remote Repository` is given another name than it has.
def test_a_run_that_finishes_a_repository_takes_no_other_name(grove: Path, forge: _Forge) -> None:
	forge.refuse_ref = "refs/heads/staging"
	_create()
	forge.accept_pushes()
	result = _create(name="another")
	assert result["status"] == "bad_name"
	assert not forge.bare("another").exists()
	assert _create(name="tea-shop")["status"] == "finished"


# A sign-in stays out of output and the repository configuration.
@pytest.mark.parametrize("ending", ["clean", "taken", "refused_push", "refused_call"])
def test_the_token_appears_in_nothing_the_py_script_prints(
	grove: Path, forge: _Forge, capsys: pytest.CaptureFixture[str], ending: str
) -> None:
	if ending == "taken":
		forge.taken.add("tea-shop")
	if ending == "refused_push":
		forge.refuse_ref = "refs/heads/main"
	if ending == "refused_call":
		forge.lacks.add("settings")
	code = create_a_remote_repository_py_script.main([])
	printed = capsys.readouterr()
	status = json.loads(printed.out)["status"]
	assert (code, status) == {
		"clean": (0, "created"),
		"taken": (1, "name_taken"),
		"refused_push": (1, "unfinished"),
		"refused_call": (1, "unfinished"),
	}[ending]
	for text in (printed.out, printed.err, _git("config", "--list", root=grove)):
		assert _TOKEN not in text
		assert _BASIC not in text



# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None: each internal is one step of a run, and a run shows each of them.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The folder is the `@Heirloom` of an `@Orchard`, on a `@Machine` where the author is signed in.
def test_a_heirloom_is_left_as_cloned_and_is_given_no_remote(
	tmp_path: Path, forge: _Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
	orchard_py_module.groves_folder(tmp_path / "Orchard").mkdir(parents=True)
	heirloom = _plant(orchard_py_module.heirloom_folder(tmp_path / "Orchard"), hub=forge.hub)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", heirloom)
	result = _create()
	assert (result["ok"], result["status"]) == (False, "heirloom")
	assert "left as cloned" in result["reason"]
	assert forge.asked == []
	assert _git("remote", root=heirloom) == ""


# The same folder sits among the other applications of the `@Orchard`.
def test_a_grove_inside_groves_is_given_one(
	tmp_path: Path, forge: _Forge, monkeypatch: pytest.MonkeyPatch
) -> None:
	orchard_py_module.heirloom_folder(tmp_path / "Orchard").mkdir(parents=True)
	planted = _plant(orchard_py_module.groves_folder(tmp_path / "Orchard") / "Tea Shop", hub=forge.hub)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", planted)
	assert _create()["status"] == "created"


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_TOKEN = "private-test-token"
_BASIC = base64.b64encode(f"author:{_TOKEN}".encode()).decode()
_ACCOUNT = "https://host.invalid/someone/"
_ADDRESS = _ACCOUNT + "tea-shop.git"
_UPGRADE = "Protection needs another plan."


def _create(*, name: str | None = None) -> dict:
	return create_a_remote_repository_py_module.create_a_remote_repository(name=name)


def _states(result: dict) -> dict[str, str]:
	return {step["step"]: step["state"] for step in result["steps"]}


def _made(grove: Path) -> str | None:
	return version_control_repository_py_module.local_setting("create-a-remote-repository.made", root=grove)


class _Forge:
	# The owner can change permissions and rerun setup after a refusal.
	def __init__(self, hub: Path) -> None:
		self.hub = hub
		self.asked: list[str] = []
		self.configured: set[str] = set()
		self.taken: set[str] = set()
		self.lacks: set[str] = set()
		self.protects = False
		self.signed_in = True
		self.refuse_ref: str | None = None

	def bare(self, name: str = "tea-shop") -> Path:
		return self.hub / f"{name}.git"

	def accept_pushes(self) -> None:
		for hook in self.hub.glob("*.git/hooks/pre-receive"):
			hook.unlink()

	def open(self, address: str) -> Remote:
		if not address.startswith(_ACCOUNT):
			raise UnsupportedHost("Unknown repository address")
		if not self.signed_in:
			raise SignInRequired("Sign in on this machine")
		name = address.removeprefix(_ACCOUNT).removesuffix(".git")
		access = Access(address=address, username="author", password=_TOKEN)
		return Remote(owner="someone", repo=name, access=access)

	def create(self, *, name: str) -> Remote:
		remote = self.open(_ACCOUNT + name + ".git")
		self.asked.append(f"create {name}")
		if "create" in self.lacks:
			raise Refused("Resource not accessible. Needs repository access.", permission="repository access")
		if name in self.taken or self.bare(name).exists():
			raise NameTaken("name already exists on this account")
		bare = self.bare(name)
		_git("init", "-q", "--bare", "-b", "main", str(bare), root=self.hub)
		if self.refuse_ref is not None:
			hook = bare / "hooks" / "pre-receive"
			hook.parent.mkdir(exist_ok=True)
			hook.write_text(
				"#!/bin/sh\nwhile read old new ref; do\n"
				f'\tif [ "$ref" = "{self.refuse_ref}" ]; then\n'
				'\t\techo "no room for $ref, $GIT_CONFIG_VALUE_0" >&2\n\t\texit 1\n\tfi\ndone\n',
				encoding="utf-8",
			)
			hook.chmod(0o755)
		return remote

	def configure(self, remote: Remote, *, delete_branch: bool) -> bool:
		assert delete_branch
		if remote.repo in self.configured:
			return False
		self.asked.append("configure")
		if "settings" in self.lacks:
			raise Refused("Needs repository access.", permission="repository access")
		self.configured.add(remote.repo)
		return True

	def refused_read(self, remote: Remote, *, of: str) -> Refused | None:
		self.asked.append(f"read {of}")
		if of == "check runs" and "runs" in self.lacks:
			return Refused("Access denied", permission="read checks")
		return None

	def protection(self, remote: Remote, *, version_control_branch: str) -> dict:
		self.asked.append(f"protection for {version_control_branch}")
		return {"offered": self.protects, "said": None if self.protects else _UPGRADE}


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")


@pytest.fixture
def forge(no_network: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Forge:
	hub = tmp_path / "hub"
	hub.mkdir()
	stand_in = _Forge(hub)
	monkeypatch.setattr(forge_authentication_py_module, "open_remote", stand_in.open)
	monkeypatch.setattr(forge_authentication_py_module, "refused_read", stand_in.refused_read)
	monkeypatch.setattr(forge_repository_py_module, "name_problem", lambda name: "Choose a single word" if " " in name else None)
	monkeypatch.setattr(forge_repository_py_module, "create_repository", stand_in.create)
	monkeypatch.setattr(forge_repository_py_module, "configure_merges", stand_in.configure)
	monkeypatch.setattr(forge_repository_py_module, "branch_protection", stand_in.protection)
	return stand_in


@pytest.fixture
def grove(forge: _Forge, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	root = _plant(tmp_path / "Tea Shop", hub=forge.hub)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	return root


@pytest.fixture
def pushes(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
	seen = []
	publish = remote_repository_py_module.publish_names

	def noted(remote: Remote, *, branches: dict, tags: dict, first_push: bool) -> None:
		assert first_push
		seen.append({"branches": branches, "tags": tags})
		publish(remote, branches=branches, tags=tags, first_push=first_push)

	monkeypatch.setattr(remote_repository_py_module, "publish_names", noted)
	return seen


def _plant(root: Path, *, hub: Path) -> Path:
	# A `@Grove` as a plant leaves it: the `@Main Branch`, the `@Staging Branch` and the
	# `@Dev Branch` from one commit, tagged `v0.0`, on the last of them, with no `@Remote Repository`.
	root.mkdir(parents=True)
	_git("init", "-q", "-b", "main", root=root)
	_commit(root, rel=".gitignore", text=".env\n")
	_git("branch", "staging", root=root)
	_git("tag", "v0.0", root=root)
	_git("switch", "-q", "-c", "dev", root=root)
	_commit(root, rel="unlanded.txt", text="not landed yet")
	# The forge's address for the account is found on this `@Machine`.
	_git("config", f"url.{hub}/.insteadOf", "https://host.invalid/someone/", root=root)
	return root


def _git(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	).stdout


def _head(root: Path, *, ref: str = "HEAD") -> str:
	return _git("rev-parse", ref, root=root).strip()


def _commit(root: Path, *, rel: str, text: str) -> None:
	path = root / rel
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(text, encoding="utf-8")
	_git("add", rel, root=root)
	_git("commit", "-q", "-m", f"write {rel}", root=root)
