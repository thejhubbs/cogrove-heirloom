import re

import forge_authentication_py_module
import github_forge_py_module
from version_control_forge_py_module import NameTaken, Refused, Remote


# A name GitHub keeps as it is given. It rewrites any other character.
_REPOSITORY_NAME = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def name_problem(name: str) -> str | None:
	if (
		_REPOSITORY_NAME.fullmatch(name) is not None
		and name not in (".", "..")
		and not name.lower().endswith(".git")
	):
		return None
	return (
		"GitHub accepts 1 to 100 letters, digits, hyphens, underscores and periods. "
		"The name cannot be `.` or `..` or end in `.git`."
	)


def create_repository(*, name: str) -> Remote:
	# The account is the token's own, so the owner is read from the answer.
	problem = name_problem(name)
	if problem:
		raise Refused(problem)
	token = forge_authentication_py_module.read_token()
	asked = github_forge_py_module.remote(owner="", repo=name, token=token)
	answer, parsed = github_forge_py_module.call(
		asked, method="POST", path="/user/repos", body={"name": name, "private": True}, account=True
	)
	if answer.status != 201:
		taken = answer.status == 422 and _name_is_taken(parsed)
		raise github_forge_py_module.refusal(answer, parsed=parsed, remote=asked, kind=NameTaken if taken else Refused)
	# From here on GitHub holds a repository, which is left as it is whatever follows.
	try:
		owner = github_forge_py_module.value(parsed, key="owner", kind=dict, what="a new repository")
		login = github_forge_py_module.value(owner, key="login", kind=str, what="a new repository's owner")
		made = github_forge_py_module.value(parsed, key="name", kind=str, what="a new repository")
		private = github_forge_py_module.value(parsed, key="private", kind=bool, what="a new repository")
	except Refused as exc:
		raise Refused(
			f"GitHub made a repository named `{name}` and answered in a way that does not say whose "
			f"it is, so nothing was pushed to it. The repository is left as it is. {exc}"
		) from None
	if not private:
		raise Refused(
			f"GitHub made `{github_forge_py_module.brief(f'{login}/{made}', remote=asked)}` and did not make it "
			"private, so nothing was pushed to it. The repository is left as it is."
		)
	if made != name:
		actual = github_forge_py_module.brief(f"{login}/{made}", remote=asked)
		raise Refused(
			f"GitHub made `{actual}` under a different name than `{name}`. "
			"Nothing was pushed to it. The repository is left as it is."
		)
	return github_forge_py_module.remote(owner=login, repo=made, token=token)


def configure_merges(remote: Remote, *, delete_branch: bool) -> bool:
	# Only this method of merging preserves the record of what was merged.
	settings = {
		"allow_merge_commit": True,
		"allow_squash_merge": False,
		"allow_rebase_merge": False,
		"delete_branch_on_merge": delete_branch,
	}
	found = github_forge_py_module.api(remote, method="GET", path="")
	if _has_settings(found, settings=settings):
		return False
	changed = github_forge_py_module.api(remote, method="PATCH", path="", body=dict(settings))
	if not _has_settings(changed, settings=settings):
		raise Refused(
			"GitHub took the change to the repository's merge settings, and its answer does not "
			"read as the settings it was sent"
		)
	return True


def branch_protection(remote: Remote, *, version_control_branch: str) -> dict:
	# A read, so nothing is protected by asking. GitHub answers 404 where it offers
	# `@GitHub Forge - Branch Protection` and none is set, and 403 where it offers none.
	answer, parsed = github_forge_py_module.call(remote, method="GET", path=f"/branches/{version_control_branch}/protection")
	said = github_forge_py_module.github_said(parsed, remote=remote)
	if answer.status == 200 or (answer.status == 404 and "not protected" in said.lower()):
		return {"offered": True, "said": None}
	if answer.status == 403:
		return {"offered": False, "said": said}
	raise github_forge_py_module.refusal(answer, parsed=parsed, remote=remote)


def _name_is_taken(parsed: object) -> bool:
	errors = parsed.get("errors") if isinstance(parsed, dict) else None
	return any(
		isinstance(error, dict)
		and error.get("field") == "name"
		and "already exists" in str(error.get("message", "")).lower()
		for error in (errors if isinstance(errors, list) else [])
	)


def _has_settings(repository: object, *, settings: dict[str, bool]) -> bool:
	return isinstance(repository, dict) and all(
		repository.get(key) is value for key, value in settings.items()
	)
