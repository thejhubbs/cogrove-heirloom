import github_forge_py_module
from version_control_forge_py_module import Remote


def make_release_page(remote: Remote, *, tag: str, title: str, text: str) -> str:
	made = github_forge_py_module.api(
		remote,
		method="POST",
		path="/releases",
		body={"tag_name": tag, "name": title, "body": text},
		expect=(201,),
	)
	return github_forge_py_module.value(made, key="html_url", kind=str, what="a release page")
