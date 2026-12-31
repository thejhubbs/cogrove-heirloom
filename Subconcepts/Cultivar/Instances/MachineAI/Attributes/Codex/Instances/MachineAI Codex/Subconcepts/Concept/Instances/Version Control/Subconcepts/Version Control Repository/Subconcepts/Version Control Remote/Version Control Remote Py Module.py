import base64
import re
from dataclasses import dataclass, field
from pathlib import Path

import git_py_module
import version_control_py_module


REMOTE_NAME = "origin"
UPSTREAM_NAME = "upstream"
_SCP_ADDRESS = re.compile(r"^(?:[^/@:]+@)?([^/:]+):(.+)$")
_SIGN_IN = re.compile(r"://[^/\s]+@")


# ---------------------------------------------------------------------------
# The address of a `@Version Control Remote`
# ---------------------------------------------------------------------------

def add_remote(name: str, *, address: str, root: Path | None = None) -> None:
	git_py_module.read("remote", "add", "--", name, address, root=root)


def has_remote(*, root: Path | None = None) -> bool:
	# Only a successful listing can establish that this repository stands alone.
	return REMOTE_NAME in git_py_module.read("remote", root=root).splitlines()


def remote_address(name: str, *, as_written: bool = False, root: Path | None = None) -> str | None:
	# The machine can rewrite an address for transport. The identity of a host comes
	# from the original address even on a machine that reaches it another way.
	address = git_py_module.setting(f"remote.{name}.url", root=root)
	if address is None or as_written:
		return address
	return git_py_module.read("remote", "get-url", name, root=root).strip()


@dataclass(frozen=True)
class Access:
	address: str
	username: str
	password: str = field(repr=False)


def without_sign_in(text: str, *, access: Access | None = None) -> str:
	if access is not None:
		for secret in (_basic(access), access.password):
			if secret:
				text = text.replace(secret, "<token>")
	# An address can carry a sign-in, which is kept out of every report.
	return _SIGN_IN.sub("://", text)


def _basic(access: Access) -> str:
	return base64.b64encode(f"{access.username}:{access.password}".encode()).decode("ascii")


def display_address(address: str, *, abbreviate: bool = True) -> str:
	shown = without_sign_in(address)
	return shown.removesuffix(".git") if abbreviate else shown


def same_repository(left: str, *, right: str) -> bool:
	return _repository_key(left) == _repository_key(right)


def repository_name(address: str) -> str:
	return Path(_repository_key(address)).name.removesuffix(".git")


def _repository_key(address: str) -> str:
	text = address.strip()
	if "://" in text:
		host, _, path = text.split("://", 1)[1].partition("/")
		host = host.rsplit("@", 1)[-1]
	elif not Path(text).drive and (scp := _SCP_ADDRESS.match(text)):
		host, path = scp[1], scp[2]
	else:
		return str(Path(text).resolve())
	return f"{host.lower()}/{path.strip('/').removesuffix('.git')}"


def local_source(address: str) -> Path | None:
	# A drive letter on Windows is part of the local path.
	path = Path(address)
	if "://" in address or (not path.drive and _SCP_ADDRESS.match(address)):
		return None
	return path.resolve()


# ---------------------------------------------------------------------------
# Reaching a `@Version Control Remote`
# ---------------------------------------------------------------------------

def _exchange(*args: str, access: Access | None = None, seconds: int = 60, root: Path | None = None) -> str:
	env = {"GIT_TERMINAL_PROMPT": "0"}
	if access is not None:
		# The sign-in belongs to this one repository, for this call alone.
		# No prompt, saved credentials or secret on the command line.
		env.update({
			"GIT_CONFIG_COUNT": "2",
			"GIT_CONFIG_KEY_0": f"http.{access.address}.extraheader",
			"GIT_CONFIG_VALUE_0": f"Authorization: Basic {_basic(access)}",
			"GIT_CONFIG_KEY_1": "credential.helper",
			"GIT_CONFIG_VALUE_1": "",
		})
	# An empty stdin leaves nothing to wait for.
	result = git_py_module.run(*args, stdin_text="", env=env, seconds=seconds, root=root)
	if result.returncode:
		said = _refusal(without_sign_in(result.stderr or result.stdout, access=access))
		raise RuntimeError(said or f"git {args[0]} exited {result.returncode}")
	return result.stdout


def _refusal(output: str) -> str:
	# Git says why on the line it marks, and follows it with advice.
	lines = [line.strip() for line in output.splitlines() if line.strip()]
	marked = [line for line in lines if line.startswith(("fatal:", "error:", "!", "remote:"))]
	said = " ".join(marked or lines[:1])
	return " ".join(said.split())[:500]


# ---------------------------------------------------------------------------
# What a `@Version Control Remote` holds
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RemoteNames:
	branches: dict[str, str]
	tags: dict[str, str]


def remote_names(*, access: Access | None = None, root: Path | None = None) -> RemoteNames:
	target = access.address if access else REMOTE_NAME
	listed = _exchange("ls-remote", "--refs", target, access=access, root=root)
	held = {}
	for line in listed.splitlines():
		value, ref = line.split("\t", 1)
		held[ref] = value
	return RemoteNames(
		branches={ref.removeprefix("refs/heads/"): value for ref, value in held.items() if ref.startswith("refs/heads/")},
		tags={ref.removeprefix("refs/tags/"): value for ref, value in held.items() if ref.startswith("refs/tags/")},
	)


def remote_branch_commit(name: str, *, seconds: int = 60, root: Path | None = None) -> str:
	ref = git_py_module.ref("heads", name=name, root=root)
	tracking = f"refs/remotes/{REMOTE_NAME}/{name}"
	_exchange("fetch", REMOTE_NAME, f"{ref}:{tracking}", seconds=seconds, root=root)
	commit = version_control_py_module.commit_of(tracking, root=root)
	if commit is None:
		raise RuntimeError(f"The remote gave no commit for `{name}`.")
	return commit


def source_commit(source: str, *, root: Path | None = None) -> str:
	# Asking about a separate history takes no tag or branch name into this one.
	listed = _exchange("ls-remote", "--", source, "HEAD", root=root)
	commit = next(iter(listed.split()), None)
	if commit is None:
		raise RuntimeError(f"{repository_name(source)} holds no commit.")
	if version_control_py_module.commit_of(commit, root=root) is None:
		_exchange("fetch", "-q", "--no-tags", "--no-write-fetch-head", "--", source, "HEAD", root=root)
		if version_control_py_module.commit_of(commit, root=root) is None:
			raise RuntimeError(f"{repository_name(source)} moved while it was read. Run again.")
	return commit


# ---------------------------------------------------------------------------
# `@Version Control Remote - Push` and `@Version Control Remote - Pull`
# ---------------------------------------------------------------------------

def push(
	*, branches: dict[str, str | None], tags: dict[str, str | None], access: Access | None = None,
	seconds: int = 120, root: Path | None = None,
) -> None:
	# A named local tag may carry a message. Send it intact, or give a
	# commit its first tag on the remote without touching local names.
	specs = []
	for kind, names in (("heads", branches), ("tags", tags)):
		for name, commit in names.items():
			ref = git_py_module.ref(kind, name=name, root=root)
			source = ref
			if commit is not None:
				held = version_control_py_module.commit_of(commit, id_only=True, root=root)
				if held is None:
					raise ValueError(f"Invalid commit id: {commit}")
				source = held
			specs.append(f"{source}:{ref}")
	# No default push or inherited push.followTags can send unrequested work.
	if specs:
		target = access.address if access else REMOTE_NAME
		_exchange(
			"push", "--no-follow-tags", "--", target, *specs, access=access, seconds=seconds, root=root
		)


def follow_branch(
	name: str, *, tag: str | None = None, access: Access | None = None, root: Path | None = None
) -> None:
	# A local branch as the destination rejects a move backwards or under an open folder.
	ref = git_py_module.ref("heads", name=name, root=root)
	specs = [f"{ref}:{ref}"]
	if tag is not None:
		ref = git_py_module.ref("tags", name=tag, root=root)
		specs.append(f"{ref}:{ref}")
	target = access.address if access else REMOTE_NAME
	_exchange("fetch", target, *specs, access=access, seconds=120, root=root)
