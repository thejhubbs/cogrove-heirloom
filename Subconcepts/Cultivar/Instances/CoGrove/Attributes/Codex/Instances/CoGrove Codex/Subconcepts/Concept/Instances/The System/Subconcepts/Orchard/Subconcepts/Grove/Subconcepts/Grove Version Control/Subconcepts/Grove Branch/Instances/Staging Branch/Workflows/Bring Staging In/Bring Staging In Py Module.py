from pathlib import Path

import install_what_arrived_py_module
import py_lib_py_module
import sync_probe_caches_py_module
import grove_version_control_py_module
import version_control_py_module


_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_REMOTE = version_control_py_module.REMOTE_NAME


def bring_staging_in(*, open_merge: bool = False) -> dict:
	with grove_version_control_py_module.merge_turn() as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(_base())
		# Followed before the `@Staging Branch` is read, so a clone that has none yet takes
		# that of the `@Remote Repository`.
		followed = _follow_remote()
		base = {**_base(), **followed}
		# While the run still holds its turn.
		return install_what_arrived_py_module.install_after_merge(
			grove_version_control_py_module.merge_in(
				base["staging_branch"],
				label="the `@Staging Branch`",
				base=base,
				generated_paths=sync_probe_caches_py_module.generated_paths,
				regenerate=_regenerate,
				open_merge=open_merge,
				# Named, not given by commit id, so git's message reads "Merge branch 'staging'".
				merge_as=_STAGING_BRANCH,
			)
		)


def conclude_merge() -> dict:
	with grove_version_control_py_module.merge_turn() as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(_base())
		return install_what_arrived_py_module.install_after_merge(
			grove_version_control_py_module.conclude_merge_in(
				base=_base(),
				generated_paths=sync_probe_caches_py_module.generated_paths,
				regenerate=_regenerate,
			)
		)


def abort_merge() -> dict:
	with grove_version_control_py_module.merge_turn() as mine:
		if not mine:
			return grove_version_control_py_module.merge_busy(_base())
		return grove_version_control_py_module.abort_merge_in(base=_base())


def _regenerate() -> list[str]:
	written = sync_probe_caches_py_module.generate_all()["output_paths"]
	return [py_lib_py_module.grove_path(Path(path)) for path in written]


def _follow_remote() -> dict:
	# In a `@Grove` where work is done, neither the `@Grove` nor a
	# `@Work Grove` has the `@Staging Branch` checked out, so
	# `@Staging Branch - Fetch` moves it and touches no file. Git refuses where the one
	# on this `@Machine` and that of the `@Remote Repository` have parted, and nothing is
	# forced. A `@Grove` with no `@Remote Repository` is not asked, and its report
	# carries neither key.
	if not version_control_py_module.has_remote():
		return {}
	said = version_control_py_module.fetch(f"{_STAGING_BRANCH}:{_STAGING_BRANCH}")
	if said is None:
		return {"fetched": True}
	return {
		"fetched": False,
		"fetch_error": (
			f"The `@Staging Branch` did not follow `{_REMOTE}`, so the one on this `@Machine` is "
			f"what was brought in: {said}"
		),
	}


def _base() -> dict:
	staging_branch = grove_version_control_py_module.staging_branch_commit()
	if staging_branch is None:
		raise RuntimeError("this `@Grove` has no `@Staging Branch`")
	return {
		"version_control_branch": version_control_py_module.current_version_control_branch(),
		"staging_branch": staging_branch,
		"head": version_control_py_module.run_git("rev-parse", "HEAD").strip(),
	}
