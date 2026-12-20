import re
import urllib.parse

import github_forge_py_module
from version_control_forge_py_module import Refused, Remote


_COMMIT = re.compile(r"^[0-9a-f]{40}$")


def open_pull_request(remote: Remote, *, head: str, base: str, title: str, body: str) -> dict:
	query = urllib.parse.urlencode({"state": "open", "head": f"{remote.owner}:{head}", "base": base})
	listed = github_forge_py_module.api(remote, method="GET", path=f"/pulls?{query}")
	if not isinstance(listed, list):
		raise github_forge_py_module.unknown("the list of open pull requests is no list")
	# A pull request already open from `head` is used again.
	for found in listed:
		held = github_forge_py_module.value(found, key="head", kind=dict, what="a pull request")
		if github_forge_py_module.value(held, key="ref", kind=str, what="the head of a pull request") != head:
			continue
		pull_request = _pull_request(found)
		if found.get("title") != title or found.get("body") != body:
			github_forge_py_module.api(
				remote,
				method="PATCH",
				path=f"/pulls/{pull_request['number']}",
				body={"title": title, "body": body},
			)
		return pull_request
	opened = github_forge_py_module.api(
		remote,
		method="POST",
		path="/pulls",
		body={"title": title, "head": head, "base": base, "body": body},
		expect=(201,),
	)
	return _pull_request(opened)


def merge(
	remote: Remote, *, pull_request: dict, commit: str, title: str, message: str
) -> str:
	# GitHub refuses the merge when the `@Version Control Branch` holds another commit
	# than the one named, so what merges is what the check ran on.
	merged = github_forge_py_module.api(
		remote,
		method="PUT",
		path=f"/pulls/{pull_request['number']}/merge",
		body={
			# The number links the commit back to its pull request on GitHub.
			"commit_title": f"{title} (#{pull_request['number']})",
			"commit_message": message,
			"sha": commit,
			"merge_method": "merge",
		},
	)
	if github_forge_py_module.value(merged, key="merged", kind=bool, what="a merge") is not True:
		raise Refused(f"GitHub did not merge it: {github_forge_py_module.brief(str(merged.get('message', '')), remote=remote)}")
	sha = github_forge_py_module.value(merged, key="sha", kind=str, what="a merge")
	if _COMMIT.match(sha) is None:
		raise github_forge_py_module.unknown("a merge's `sha` is no commit id")
	return sha


def retry_checks(remote: Remote, *, pull_request: dict) -> None:
	for state in ("closed", "open"):
		github_forge_py_module.api(
			remote,
			method="PATCH",
			path=f"/pulls/{pull_request['number']}",
			body={"state": state},
		)


def _pull_request(answer: object) -> dict:
	number = github_forge_py_module.value(answer, key="number", kind=int, what="a pull request")
	address = github_forge_py_module.value(answer, key="html_url", kind=str, what="a pull request")
	return {"number": number, "address": address}
