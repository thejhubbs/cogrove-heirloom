import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import git_py_module
import version_control_py_module


REMOTE_NAME = "origin"
UPSTREAM_NAME = "upstream"
_PENDING_REMOTE = "create-a-remote-repository.made"
_SCP_ADDRESS = re.compile(r"^(?:[^/@:]+@)?([^/:]+):(.+)$")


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


def display_address(address: str, *, abbreviate: bool = True) -> str:
	shown = git_py_module.without_sign_in(address)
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


def pending_remote(*, root: Path | None = None) -> str | None:
	return git_py_module.setting(_PENDING_REMOTE, root=root, local=True)


def remember_pending_remote(address: str | None, *, root: Path | None = None) -> None:
	if address is None:
		if pending_remote(root=root) is not None:
			git_py_module.read("config", "--local", "--unset", _PENDING_REMOTE, root=root)
	else:
		git_py_module.read("config", "--local", _PENDING_REMOTE, address, root=root)


# ---------------------------------------------------------------------------
# What a `@Version Control Remote` holds
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class RemoteNames:
	branches: dict[str, str]
	tags: dict[str, str]


def remote_names(
	*, read: Callable[[], dict[str, str]] | None = None, root: Path | None = None
) -> RemoteNames:
	if read is None:
		listed = git_py_module.exchange("ls-remote", "--refs", REMOTE_NAME, root=root)
		held = {}
		for line in listed.splitlines():
			value, ref = line.split("\t", 1)
			held[ref] = value
	else:
		held = read()
	return RemoteNames(
		branches={ref.removeprefix("refs/heads/"): value for ref, value in held.items() if ref.startswith("refs/heads/")},
		tags={ref.removeprefix("refs/tags/"): value for ref, value in held.items() if ref.startswith("refs/tags/")},
	)


def remote_branch_commit(name: str, *, seconds: int = 60, root: Path | None = None) -> str:
	ref = git_py_module.ref("heads", name=name, root=root)
	tracking = f"refs/remotes/{REMOTE_NAME}/{name}"
	git_py_module.exchange("fetch", REMOTE_NAME, f"{ref}:{tracking}", seconds=seconds, root=root)
	commit = version_control_py_module.commit_of(tracking, root=root)
	if commit is None:
		raise RuntimeError(f"The remote gave no commit for `{name}`.")
	return commit


def source_commit(source: str, *, root: Path | None = None) -> str:
	# Asking about a separate history takes no tag or branch name into this one.
	listed = git_py_module.exchange("ls-remote", "--", source, "HEAD", root=root)
	commit = next(iter(listed.split()), None)
	if commit is None:
		raise RuntimeError(f"{repository_name(source)} holds no commit.")
	if version_control_py_module.commit_of(commit, root=root) is None:
		git_py_module.exchange("fetch", "-q", "--no-tags", "--no-write-fetch-head", "--", source, "HEAD", root=root)
		if version_control_py_module.commit_of(commit, root=root) is None:
			raise RuntimeError(f"{repository_name(source)} moved while it was read. Run again.")
	return commit


# ---------------------------------------------------------------------------
# `@Version Control Remote - Push` and `@Version Control Remote - Pull`
# ---------------------------------------------------------------------------

def push(
	*, branches: dict[str, str | None], tags: list[str], send: Callable[..., None] | None = None,
	root: Path | None = None,
) -> None:
	# Build only ordinary, non-forcing updates. In particular, an empty
	# request must not fall through to Git's configured default push.
	specs = []
	for name, commit in branches.items():
		ref = git_py_module.ref("heads", name=name, root=root)
		if commit is not None:
			held = version_control_py_module.commit_of(commit, id_only=True, root=root)
			if held is None:
				raise ValueError(f"Invalid commit id: {commit}")
			commit = held
		specs.append(f"{commit or ref}:{ref}")
	for name in tags:
		ref = git_py_module.ref("tags", name=name, root=root)
		specs.append(f"{ref}:{ref}")
	if not specs:
		return
	# Both transports pass these arguments after the remote address.
	# An inherited push.followTags must never publish an unrequested tag.
	updates = ["--no-follow-tags", *specs]
	if send is None:
		git_py_module.exchange("push", REMOTE_NAME, *updates, root=root)
	else:
		send(refspecs=updates)


def follow_branch(
	name: str, *, tag: str | None = None, receive: Callable[..., None] | None = None, root: Path | None = None
) -> None:
	# A local branch as the destination rejects a move backwards or under an open folder.
	ref = git_py_module.ref("heads", name=name, root=root)
	specs = [f"{ref}:{ref}"]
	if tag is not None:
		ref = git_py_module.ref("tags", name=tag, root=root)
		specs.append(f"{ref}:{ref}")
	if receive is None:
		git_py_module.exchange("fetch", REMOTE_NAME, *specs, root=root)
	else:
		receive(refspecs=specs)
