import base64
import json
import os
import subprocess
from pathlib import Path

import pytest

import py_bootstrap
import orchard_py_module
import create_a_remote_repository_py_module
import create_a_remote_repository_py_script
import github_forge_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A `@Grove` named `Tea Shop` was planted a while ago. It is on the `@Dev Branch`, it
# has a `@Main Branch` and a `@Staging Branch` and the tag `v0.0`, and it has no `@Remote Repository`. One
# commit on the `@Dev Branch` has not landed, and the `gh` of this `@Machine` is logged in. `gh` is a
# stand-in, and so is GitHub, which makes each `@Remote Repository` as a bare `@Version Control Repository` on this `@Machine`, where git is told to
# find the address GitHub gives it, so a run pushes whole and reaches nothing.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# `@The User` said yes to a remote, and `@Create a Remote Repository` is run.
def test_a_planted_grove_is_given_a_private_remote_with_its_main_branch_its_staging_branch_and_its_tag(
	grove: Path, github: _GitHub
) -> None:
	result = _create()
	assert (result["ok"], result["status"]) == (True, "created")
	assert result["grove"] == "Tea Shop"
	assert (result["name"], result["repository"]) == ("tea-shop", "someone/tea-shop")
	assert result["address"] == "https://github.com/someone/tea-shop"
	assert result["private"] is True
	assert json.loads(github.asked[0]["body"]) == {"name": "tea-shop", "private": True}
	assert _git("config", "--get", "remote.origin.url", root=grove).strip() == _ADDRESS
	bare = github.bare()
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
	grove: Path, github: _GitHub
) -> None:
	before = _git("for-each-ref", "refs/heads", "refs/tags", root=grove)
	_create()
	assert _git("for-each-ref", "refs/heads", root=github.bare()).count("\n") == 2
	assert _git("branch", "--list", "dev", root=github.bare()) == ""
	# A push can leave a ref that tracks what the `@Remote Repository` holds, which is no `@Version Control Branch` of the `@Machine`.
	assert _git("for-each-ref", "refs/heads", "refs/tags", root=grove) == before
	assert _git("symbolic-ref", "--short", "HEAD", root=grove).strip() == "dev"
	assert _git("status", "--porcelain", root=grove) == ""


# Each push of the run is read in the order git was given it.
def test_the_main_branch_is_pushed_first_and_alone_and_nothing_is_forced(
	grove: Path, github: _GitHub, pushes: list[list[str]]
) -> None:
	_create()
	assert pushes == [
		["refs/heads/main:refs/heads/main"],
		["refs/heads/staging:refs/heads/staging"],
		["refs/tags/v0.0:refs/tags/v0.0"],
	]


# GitHub makes a `@Version Control Repository` with every way to merge allowed, and no `@Version Control Branch` deleted.
def test_the_squash_and_the_rebase_are_turned_off_and_a_merged_staging_changeset_branch_is_deleted(
	grove: Path, github: _GitHub
) -> None:
	_create()
	assert github.repos["tea-shop"]["settings"] == {
		"allow_merge_commit": True,
		"allow_squash_merge": False,
		"allow_rebase_merge": False,
		"delete_branch_on_merge": True,
	}


# `@The User` wants the `@Remote Repository` under another name than the `@Grove` has.
def test_a_name_given_is_the_repositorys_name(grove: Path, github: _GitHub) -> None:
	result = _create(name="field-notes")
	assert (result["status"], result["repository"]) == ("created", "someone/field-notes")
	assert _head(github.bare("field-notes"), ref="refs/heads/staging") == _head(grove, ref="staging")
	assert not github.bare().exists()


# The `@Grove` was cloned, or was given a remote before.
def test_a_grove_that_has_a_remote_is_refused_and_nothing_is_made(
	grove: Path, github: _GitHub
) -> None:
	_git("remote", "add", "origin", "https://x:secret@github.com/else/where.git", root=grove)
	result = _create()
	assert (result["ok"], result["status"]) == (False, "has_remote")
	assert "already has a remote" in result["reason"]
	# The address can carry a sign-in, so it is not repeated.
	assert "secret" not in json.dumps(result)
	assert github.asked == []


# `gh` is logged out on this `@Machine`, or gives an empty token.
@pytest.mark.parametrize("token", [None, ""])
def test_a_grove_with_no_token_is_refused_before_any_call(
	grove: Path, github: _GitHub, monkeypatch: pytest.MonkeyPatch, token: str | None
) -> None:
	_gh_answering(grove.parent, monkeypatch=monkeypatch, token=token)
	result = _create()
	assert result["status"] == "no_token"
	assert "gh auth login --scopes workflow" in result["reason"]
	assert github.asked == []
	assert _git("remote", root=grove) == ""


# The folder lacks the `@Main Branch` or the `@Staging Branch`, and a `@Remote Repository` is given both.
@pytest.mark.parametrize("lacking", ["main", "staging"])
def test_a_folder_without_the_main_branch_or_the_staging_branch_is_refused_and_told_which(
	grove: Path, github: _GitHub, lacking: str
) -> None:
	_git("branch", "-D", lacking, root=grove)
	result = _create()
	assert result["status"] == "version_control_branch_missing"
	assert result["missing"] == [lacking]
	assert f"no `@{lacking.capitalize()} Branch`" in result["reason"]
	assert github.asked == []


# The name asked for is one GitHub would rewrite, or would not take.
@pytest.mark.parametrize("name", ["two words", "shop.git", "..", "é", "a" * 101])
def test_a_name_github_would_not_keep_is_refused_before_any_call(
	grove: Path, github: _GitHub, name: str
) -> None:
	result = _create(name=name)
	assert result["status"] == "bad_name"
	assert github.asked == []


# The account already holds a `@Version Control Repository` named for the `@Grove`.
def test_a_name_the_account_holds_is_refused_in_githubs_own_words(
	grove: Path, github: _GitHub
) -> None:
	github.taken.add("tea-shop")
	result = _create()
	assert (result["ok"], result["status"]) == (False, "name_taken")
	assert "name already exists on this account" in result["reason"]
	assert "--name" in result["reason"]
	# No other name is tried, and the `@Grove` is left with no remote.
	assert len(github.asked) == 1
	assert _git("remote", root=grove) == ""
	assert _made(grove) is None


# The token may not make a `@Version Control Repository`.
def test_a_refusal_to_make_the_repository_names_the_permission_github_asked_for(
	grove: Path, github: _GitHub
) -> None:
	github.lacks.add("create")
	result = _create()
	assert result["status"] == "github_refused"
	assert result["permission"] == "Administration at write"
	assert "Administration at write" in result["reason"]
	assert "Resource not accessible" in result["reason"]
	assert _git("remote", root=grove) == ""


# The `@Machine` is offline.
def test_a_github_that_cannot_be_reached_makes_nothing(
	grove: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	def offline(**_: object) -> None:
		raise OSError("Temporary failure in name resolution")

	monkeypatch.setattr(github_forge_py_module, "_send", offline)
	result = _create()
	assert result["status"] == "github_refused"
	assert "could not be reached" in result["reason"]
	assert _git("remote", root=grove) == ""


# GitHub takes the `@Main Branch` and refuses the `@Staging Branch`.
def test_a_run_that_stops_halfway_leaves_the_repository_and_says_what_is_done_and_what_is_not(
	grove: Path, github: _GitHub
) -> None:
	github.refuse_ref = "refs/heads/staging"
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
		"github_forge_branch_protection": "waiting",
	}
	failed = next(step for step in result["steps"] if step["state"] == "failed")
	assert "no room" in failed["reason"]
	assert "Done: the repository is made; `origin` names it; the `@Main Branch` is pushed." in result["reason"]
	assert "Not done: the `@Staging Branch` is not pushed; the tags are not pushed;" in result["reason"]
	assert "https://github.com/someone/tea-shop" in result["reason"]
	# The `@Remote Repository` is left as it is, with what reached it.
	bare = github.bare()
	assert _head(bare, ref="refs/heads/main") == _head(grove, ref="main")
	assert _git("for-each-ref", "refs/heads/staging", "refs/tags", root=bare) == ""
	assert _git("config", "--get", "remote.origin.url", root=grove).strip() == _ADDRESS
	assert result["pushed"] == {"main_branch": _head(grove, ref="main")}


# The run is made again, once GitHub takes the `@Staging Branch`.
def test_a_run_made_again_finishes_what_is_left_and_repeats_nothing(
	grove: Path, github: _GitHub, pushes: list[list[str]]
) -> None:
	github.refuse_ref = "refs/heads/staging"
	_create()
	github.accept_pushes()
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
		"github_forge_branch_protection": "done",
	}
	# One `@Remote Repository` was made in all, and the `@Main Branch` was not pushed a second time.
	assert [asked["url"] for asked in github.asked].count(_MAKE) == 1
	assert pushes == [
		["refs/heads/staging:refs/heads/staging"],
		["refs/tags/v0.0:refs/tags/v0.0"],
	]
	bare = github.bare()
	for ref in ("refs/heads/main", "refs/heads/staging", "refs/tags/v0.0"):
		assert _head(bare, ref=ref) == _head(grove, ref=ref)
	assert "private" not in result


# The run finished, and `@Create a Remote Repository` is run once more.
def test_a_grove_whose_remote_is_finished_is_a_grove_with_a_remote(
	grove: Path, github: _GitHub, pushes: list[list[str]]
) -> None:
	_create()
	assert _made(grove) is None
	asked = len(github.asked)
	pushes.clear()
	again = _create()
	assert again["status"] == "has_remote"
	assert (len(github.asked), pushes) == (asked, [])


# GitHub refuses the change to the settings of the `@Remote Repository`, then allows it.
def test_a_step_github_refuses_names_the_permission_and_a_run_made_again_sets_it(
	grove: Path, github: _GitHub, pushes: list[list[str]]
) -> None:
	github.lacks.add("settings")
	result = _create()
	assert result["status"] == "unfinished"
	failed = next(step for step in result["steps"] if step["state"] == "failed")
	assert (failed["step"], failed["permission"]) == ("settings", "Administration at write")
	assert "Administration at write" in result["reason"]
	assert _made(grove) == _ADDRESS
	github.lacks.clear()
	pushes.clear()
	again = _create()
	assert again["status"] == "finished"
	assert _states(again)["settings"] == "done"
	assert pushes == []
	assert github.repos["tea-shop"]["settings"]["allow_squash_merge"] is False


# The settings were made, and a later step stopped the run.
def test_settings_that_are_made_are_not_sent_again(grove: Path, github: _GitHub) -> None:
	github.lacks.add("runs")
	_create()
	github.lacks.clear()
	again = _create()
	assert _states(again)["settings"] == "already"
	changes = [asked for asked in github.asked if asked["method"] == "PATCH"]
	assert len(changes) == 1


# The token may not read the runs of the `@Remote Quality Gate`, which `@Make a Landing` waits on.
def test_a_token_that_cannot_read_what_make_a_landing_reads_stops_the_run_and_is_told_why(
	grove: Path, github: _GitHub
) -> None:
	github.lacks.add("runs")
	result = _create()
	assert result["status"] == "unfinished"
	failed = next(step for step in result["steps"] if step["state"] == "failed")
	assert (failed["step"], failed["permission"]) == ("token", "Actions at read")
	assert "could not read the runs of the `@Remote Quality Gate`, which `@Make a Landing` does" in failed["reason"]
	assert _states(result)["github_forge_branch_protection"] == "waiting"


# The account is a free one, and the `@Remote Repository` is private.
def test_the_report_says_in_githubs_words_that_it_offers_no_github_forge_branch_protection(
	grove: Path, github: _GitHub
) -> None:
	result = _create()
	assert result["github_forge_branch_protection"] == {"offered": False, "said": _UPGRADE}
	(note,) = [note for note in result["notes"] if "Branch Protection" in note]
	assert "GitHub offers no `@GitHub Forge - Branch Protection`" in note
	assert _UPGRADE in note
	# It was asked, and nothing was set by asking.
	asked = [asked for asked in github.asked if asked["url"].endswith("/branches/staging/protection")]
	assert [asked["method"] for asked in asked] == ["GET"]


# The account is on a plan that offers `@GitHub Forge - Branch Protection` for a private `@Version Control Repository`.
def test_the_report_says_so_where_github_offers_github_forge_branch_protection(
	grove: Path, github: _GitHub
) -> None:
	github.protects = True
	result = _create()
	assert result["github_forge_branch_protection"] == {"offered": True, "said": None}
	assert any("GitHub offers `@GitHub Forge - Branch Protection`" in note for note in result["notes"])


# `@The User` is told what the `@Remote Quality Gate` will cost them.
def test_the_report_says_the_remote_quality_gate_draws_on_the_accounts_own_minutes(
	grove: Path, github: _GitHub
) -> None:
	result = _create()
	assert any("this account's own allowance of minutes" in note for note in result["notes"])
	assert any("shows only at the first `@Landing`" in note for note in result["notes"])


# After a run stopped, `origin` is pointed at another `@Version Control Repository` by a raw `git remote set-url`.
def test_an_origin_that_is_no_longer_the_repository_it_made_is_left_alone(
	grove: Path, github: _GitHub, pushes: list[list[str]]
) -> None:
	github.refuse_ref = "refs/heads/staging"
	_create()
	github.accept_pushes()
	_git("remote", "set-url", "origin", "https://github.com/else/where.git", root=grove)
	asked = len(github.asked)
	pushes.clear()
	result = _create()
	assert result["status"] == "has_remote"
	assert "names another place" in result["reason"]
	assert (len(github.asked), pushes) == (asked, [])


# After a run stopped, `origin` is removed by a raw `git remote remove`.
def test_a_run_made_again_adds_the_origin_a_stopped_run_lost(
	grove: Path, github: _GitHub
) -> None:
	github.refuse_ref = "refs/heads/staging"
	_create()
	github.accept_pushes()
	_git("remote", "remove", "origin", root=grove)
	result = _create()
	assert result["status"] == "finished"
	assert _states(result)["origin"] == "done"
	assert _git("config", "--get", "remote.origin.url", root=grove).strip() == _ADDRESS
	assert [asked["url"] for asked in github.asked].count(_MAKE) == 1


# A run that finishes a `@Remote Repository` is given another name than it has.
def test_a_run_that_finishes_a_repository_takes_no_other_name(grove: Path, github: _GitHub) -> None:
	github.refuse_ref = "refs/heads/staging"
	_create()
	github.accept_pushes()
	result = _create(name="another")
	assert result["status"] == "bad_name"
	assert not github.bare("another").exists()
	assert _create(name="tea-shop")["status"] == "finished"


# GitHub and git each repeat the sign-in they were sent, wherever they can.
@pytest.mark.parametrize("ending", ["clean", "taken", "refused_push", "refused_call"])
def test_the_token_appears_in_nothing_the_py_script_prints(
	grove: Path, github: _GitHub, capsys: pytest.CaptureFixture[str], ending: str
) -> None:
	github.repeats_the_sign_in = True
	if ending == "taken":
		github.taken.add("tea-shop")
	if ending == "refused_push":
		github.refuse_ref = "refs/heads/main"
	if ending == "refused_call":
		github.lacks.add("settings")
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
	# The stand-in did repeat it, so the scrub is what kept it out.
	assert github.repeated or ending == "clean"


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None: each internal is one step of a run, and a run shows each of them.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The folder is the `@Heirloom` of an `@Orchard`, on a `@Machine` whose `gh` is logged in all the same.
def test_a_heirloom_is_left_as_cloned_and_is_given_no_remote(
	tmp_path: Path, github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
	orchard_py_module.groves_folder(tmp_path / "Orchard").mkdir(parents=True)
	heirloom = _plant(orchard_py_module.heirloom_folder(tmp_path / "Orchard"), hub=github.hub)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", heirloom)
	result = _create()
	assert (result["ok"], result["status"]) == (False, "heirloom")
	assert "left as cloned" in result["reason"]
	assert github.asked == []
	assert _git("remote", root=heirloom) == ""


# The same folder sits among the other applications of the `@Orchard`.
def test_a_grove_inside_groves_is_given_one(
	tmp_path: Path, github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
	orchard_py_module.heirloom_folder(tmp_path / "Orchard").mkdir(parents=True)
	planted = _plant(orchard_py_module.groves_folder(tmp_path / "Orchard") / "Tea Shop", hub=github.hub)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", planted)
	assert _create()["status"] == "created"


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_TOKEN = "github_pat_STANDIN0123456789"
_BASIC = base64.b64encode(f"x-access-token:{_TOKEN}".encode()).decode()
_ADDRESS = "https://github.com/someone/tea-shop.git"
_MAKE = "https://api.github.com/user/repos"


@pytest.fixture(autouse=True)
def gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	_gh_answering(tmp_path, monkeypatch=monkeypatch, token=_TOKEN)


def _gh_answering(folder: Path, *, monkeypatch: pytest.MonkeyPatch, token: str | None) -> None:
	# A `gh` of one line, ahead of the rest of PATH: logged in where it has a token
	# to give, and logged out where `token` is None.
	machine = folder / "machine"
	machine.mkdir(exist_ok=True)
	gh = machine / "gh"
	gh.write_text("#!/bin/sh\n" + ("exit 1\n" if token is None else f"printf '%s\\n' '{token}'\n"), encoding="utf-8")
	gh.chmod(0o755)
	if not os.environ.get("PATH", "").startswith(f"{machine}{os.pathsep}"):
		monkeypatch.setenv("PATH", f"{machine}{os.pathsep}{os.environ.get('PATH', '')}")
_REPOS = "https://api.github.com/repos/someone/"
_UPGRADE = "Upgrade to GitHub Pro or make this repository public to enable this feature."
_PERMISSIONS = "x-accepted-github-permissions"


def _create(*, name: str | None = None) -> dict:
	return create_a_remote_repository_py_module.create_a_remote_repository(name=name)


def _states(result: dict) -> dict[str, str]:
	return {step["step"]: step["state"] for step in result["steps"]}


def _made(grove: Path) -> str | None:
	found = subprocess.run(
		["git", "-C", str(grove), "config", "--get", "create-a-remote-repository.made"],
		capture_output=True,
		text=True,
	)
	return found.stdout.strip() or None


class _GitHub:
	# GitHub as the making of a remote meets it: an account named `someone`
	# that makes a `@Version Control Repository`, keeps its settings, and answers for each
	# pull request, its runs and its protection. Each one it makes is a bare one
	# under `hub`, so what is pushed to it can be read there.
	def __init__(self, hub: Path) -> None:
		self.hub = hub
		self.asked: list[dict] = []
		self.repos: dict[str, dict] = {}
		self.taken: set[str] = set()
		# What the token may not do: `create`, `settings`, `pulls` or `runs`.
		self.lacks: set[str] = set()
		self.protects = False
		self.refuse_ref: str | None = None
		self.repeats_the_sign_in = False
		self.repeated = False
		self._authorization = ""

	def bare(self, name: str = "tea-shop") -> Path:
		return self.hub / f"{name}.git"

	def accept_pushes(self) -> None:
		for hook in self.hub.glob("*.git/hooks/pre-receive"):
			hook.unlink()

	def send(
		self, *, method: str, url: str, headers: dict[str, str], body: bytes | None, limit: int
	) -> github_forge_py_module._Answer:
		self.asked.append({"method": method, "url": url, "body": body})
		assert headers["Authorization"] == f"Bearer {_TOKEN}"
		self._authorization = headers["Authorization"]
		sent = json.loads(body) if body else {}
		if (method, url) == ("POST", _MAKE):
			return self._make(sent)
		assert url.startswith(_REPOS), url
		name, _, rest = url.removeprefix(_REPOS).partition("?")[0].partition("/")
		repo = self.repos[name]
		if (method, rest) == ("GET", ""):
			return self._answer(status=200, body=self._shown(name))
		if (method, rest) == ("PATCH", ""):
			if "settings" in self.lacks:
				return self._lacking("administration=write")
			repo["settings"].update(sent)
			return self._answer(status=200, body=self._shown(name))
		if (method, rest) == ("GET", "pulls"):
			if "pulls" in self.lacks:
				return self._lacking("pull_requests=read")
			return self._answer(status=200, body=[])
		if (method, rest) == ("GET", "actions/runs"):
			if "runs" in self.lacks:
				return self._lacking("actions=read")
			return self._answer(status=200, body={"workflow_runs": []})
		if (method, rest) == ("GET", "branches/staging/protection"):
			if self.protects:
				return self._answer(status=404, body={"message": "Branch not protected"})
			return self._answer(status=403, body={"message": _UPGRADE})
		raise AssertionError(f"the stand-in knows no {method} {rest}")

	def _make(self, sent: dict) -> github_forge_py_module._Answer:
		if "create" in self.lacks:
			return self._lacking("administration=write")
		name = sent["name"]
		if name in self.taken or name in self.repos:
			return self._answer(
				status=422,
				body={
					"message": "Repository creation failed.",
					"errors": [
						{
							"resource": "Repository",
							"code": "custom",
							"field": "name",
							"message": f"name already exists on this account{self._repeat()}",
						}
					],
				},
				headers={_PERMISSIONS: "administration=write"},
			)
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
			self.repeated = True
		self.repos[name] = {
			"private": sent["private"],
			"settings": {
				"allow_merge_commit": True,
				"allow_squash_merge": True,
				"allow_rebase_merge": True,
				"delete_branch_on_merge": False,
			},
		}
		return self._answer(status=201, body=self._shown(name))

	def _shown(self, name: str) -> dict:
		repo = self.repos[name]
		return {
			"name": name,
			"full_name": f"someone/{name}",
			"owner": {"login": "someone"},
			"private": repo["private"],
			"html_url": f"https://github.com/someone/{name}",
			**repo["settings"],
		}

	def _lacking(self, permission: str) -> github_forge_py_module._Answer:
		return self._answer(
			status=403,
			body={"message": f"Resource not accessible by personal access token{self._repeat()}"},
			headers={_PERMISSIONS: permission},
		)

	def _repeat(self) -> str:
		if not self.repeats_the_sign_in:
			return ""
		self.repeated = True
		return f", sent as {self._authorization}"

	def _answer(
		self, *, status: int, body: object, headers: dict[str, str] | None = None
	) -> github_forge_py_module._Answer:
		return github_forge_py_module._Answer(
			status=status, headers=headers or {}, body=json.dumps(body).encode("utf-8")
		)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
	def reached(**_: object) -> None:
		raise AssertionError("a test reached for the network")

	monkeypatch.setattr(github_forge_py_module, "_send", reached)
	# Git is left the one transport that stays on this `@Machine`.
	monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")


@pytest.fixture
def github(no_network: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _GitHub:
	hub = tmp_path / "hub"
	hub.mkdir()
	stand_in = _GitHub(hub)
	monkeypatch.setattr(github_forge_py_module, "_send", stand_in.send)
	return stand_in


@pytest.fixture
def grove(github: _GitHub, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	root = _plant(tmp_path / "Tea Shop", hub=github.hub)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", root)
	return root


@pytest.fixture
def pushes(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
	# Each push git is asked for, as the refs it was given, in order.
	seen: list[list[str]] = []
	run = subprocess.run

	def noted(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
		if "push" in args:
			assert not any(arg.startswith(("+", "-f", "--force")) for arg in args)
			options = args[args.index("push") + 2:]
			assert options[0] == "--no-follow-tags"
			seen.append(options[1:])
		return run(args, **kwargs)

	monkeypatch.setattr(github_forge_py_module.subprocess, "run", noted)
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
	# GitHub's address for the account is found on this `@Machine`.
	_git("config", f"url.{hub}/.insteadOf", "https://github.com/someone/", root=root)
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
