import forge_release_page_py_module
import version_control_forge_py_module
import remote_repository_py_module
import py_lib_py_module
import grove_version_control_py_module
import version_control_branch_py_module
import version_control_py_module
import version_control_remote_py_module


_MAIN_BRANCH = grove_version_control_py_module.MAIN_BRANCH
_STAGING_BRANCH = grove_version_control_py_module.STAGING_BRANCH
_TAG_LETTER = grove_version_control_py_module.RELEASE_TAG_LETTER


def make_a_release(
	*, release: str | None = None, title: str | None = None, notes: str | None = None, major: bool = False
) -> dict:
	asked_for = None if release is None else release.strip()
	if asked_for is not None and not version_control_py_module.valid_commit_id(asked_for):
		raise ValueError(
			"a `@Release` is made of the commit the `@Staging Branch` holds, as the `@Make a Release - Report` gives it under "
			f"`staging_branch`, and `{release}` is no commit id"
		)
	try:
		base: dict = {"remote": version_control_remote_py_module.has_remote()}
	except RuntimeError as exc:
		return py_lib_py_module.refused({"remote": None}, reason=f"Could not tell where to release. Nothing moved. {exc}")
	remote = None
	if base["remote"]:
		try:
			remote = remote_repository_py_module.open_remote()
		except version_control_forge_py_module.SignInRequired as exc:
			return py_lib_py_module.refused(
				base,
				reason=(
					"This `@Grove` has a remote and no token to move the `@Main Branch` there with: "
					f"{exc}. Nothing moved."
				),
			)
		except version_control_forge_py_module.UnsupportedHost as exc:
			return py_lib_py_module.refused(
				base,
				reason=(
					f"The remote of this `@Grove` takes no `@Release` from here: {exc}. "
					"Nothing moved."
				),
			)
		except RuntimeError as exc:
			return py_lib_py_module.refused(base, reason=f"Could not read the remote address. Nothing moved. {exc}")
	# With a `@Remote Repository`, the `@Main Branch`, the `@Staging Branch` and the
	# tags are read from it, and this `@Machine` is asked only for the history behind
	# them. Nothing here is fetched.
	try:
		version_control_branches = _version_control_branches_on_remote(remote) if remote is not None else _version_control_branches_on_machine()
	except version_control_forge_py_module.Refused as exc:
		return py_lib_py_module.refused(
			base,
			reason=f"The remote stopped `@Make a Release` before anything moved. {exc}",
		)
	main_branch = version_control_branches["main_branch"]
	staging_branch = version_control_branches["staging_branch"]
	base.update(main_branch=main_branch, staging_branch=staging_branch)
	if version_control_py_module.commit_of(staging_branch) is None:
		return py_lib_py_module.refused(
			base,
			status="staging_branch_not_here",
			reason=(
				"This `@Machine` does not hold the commit the `@Staging Branch` holds on the remote, so "
				"no `@Landing` to release can be read here. Run `@Bring Staging In`, which fetches "
				"it, and then run this again."
			),
		)

	numbered = grove_version_control_py_module.numbered_releases(version_control_branches["tags"])
	last = grove_version_control_py_module.last_release(numbered, until=staging_branch)
	if last is None:
		return py_lib_py_module.refused(
			base,
			reason=(
				"No tag of a `@Release` is in the history of the `@Staging Branch`, so no `@Landing` of this "
				f"`@Grove` can be counted. The count of a `@Grove` starts at "
				f"`{grove_version_control_py_module.FIRST_RELEASE_TAG}`. Nothing moved."
			),
		)
	landings = grove_version_control_py_module.landings(since=numbered[last], until=staging_branch)
	last_major, last_minor = last
	number = (last_major + 1, 0) if major else (last_major, last_minor + 1)
	tag = grove_version_control_py_module.release_tag(number)
	last_tag = grove_version_control_py_module.release_tag(last)
	# Newest first, so the newest has the highest count.
	for count, landing in zip(range(len(landings), 0, -1), landings):
		landing["version"] = f"{last_tag}.{count}"
	remarks = []
	if landings and main_branch == staging_branch:
		remarks.append(
			"The `@Main Branch` already stands on the commit the `@Staging Branch` holds, and that commit carries "
			"no tag of a `@Release`, as one left half made leaves it. Making this `@Release` only "
			"tags it."
		)
	base.update(
		last_release=last_tag,
		stands_at=grove_version_control_py_module.full_version(last, landings=len(landings), commit=staging_branch),
		version=tag if landings else None,
		landings=landings,
		remarks=remarks,
	)

	in_the_way = _in_the_way(base, tag=tag, taken=number in numbered)
	if in_the_way is not None:
		return in_the_way
	if remote is not None:
		try:
			remote_quality_gate = remote_repository_py_module.read_remote_quality_gate(remote, commit=staging_branch)
		except version_control_forge_py_module.Refused as exc:
			return py_lib_py_module.refused(
				base,
				reason=f"The remote stopped `@Make a Release` before anything moved. {exc}",
			)
		base.update(remote_quality_gate=remote_quality_gate["state"], run=remote_quality_gate["run"])
		held = _held_by_remote_quality_gate(base, remote_quality_gate=remote_quality_gate)
		if held is not None:
			return held
	if asked_for is None:
		return {**base, "ok": True, "status": "ready"}
	approved = version_control_py_module.commit_of(asked_for, id_only=True)
	if approved is None:
		return py_lib_py_module.refused(
			base,
			reason=(
				f"`{asked_for}` does not identify a single commit here. Nothing moved. "
				"Read the `@Make a Release - Report` again and use the full commit id."
			),
		)
	if approved != staging_branch:
		return py_lib_py_module.refused(
			base,
			status="staging_branch_moved",
			reason=(
				f"A `@Release` of `{asked_for}` was asked for, and the `@Staging Branch` holds `{staging_branch}`, "
				"so it moved after the `@Make a Release - Report` was read. Nothing moved. Read it again, "
				"and release what it names."
			),
		)
	if remote is not None:
		title = (title or "").strip()
		notes = (notes or "").strip()
		if not title or not notes:
			return py_lib_py_module.refused(
				base,
				status="no_page",
				reason=(
					f"A `@Release` on the remote has a `@Release - Page`, and this one was given no "
					f"{'title' if not title else 'notes'} for it. Nothing moved."
				),
			)
		return _release_on_remote(base, remote=remote, number=number, title=f"{tag}: {title}", notes=notes)
	return _release_on_machine(base, number=number)


def _in_the_way(base: dict, *, tag: str, taken: bool) -> dict | None:
	main_branch = base["main_branch"]
	staging_branch = base["staging_branch"]
	# Where this `@Machine` lacks the commit the `@Main Branch` holds, the `@Staging Branch`
	# lacks it as well, since the whole of its history is here.
	held = version_control_py_module.commit_of(main_branch)
	if held is None or not version_control_py_module.is_ancestor(ancestor=main_branch, descendant=staging_branch):
		return py_lib_py_module.refused(
			base,
			reason=(
				"The `@Main Branch` holds a commit that the `@Staging Branch` lacks, so it cannot move "
				"forward onto it. That should never happen, since the `@Main Branch` takes no commit of its "
				"own. Nothing moved, and nothing here repairs it."
			),
		)
	if not base["landings"]:
		return py_lib_py_module.refused(
			base,
			reason=(
				f"Nothing has landed since `{base['last_release']}`, so there is "
				"nothing to release."
			),
		)
	if taken:
		return py_lib_py_module.refused(
			base,
			reason=(
				f"A tag named `{tag}` already exists at a commit the `@Staging Branch` does not hold, so "
				"this `@Release` cannot be given its number. That should never happen. Nothing "
				"moved, and nothing here repairs it."
			),
		)
	return None


def _held_by_remote_quality_gate(base: dict, *, remote_quality_gate: dict) -> dict | None:
	state = remote_quality_gate["state"]
	if state == "green":
		return None
	if state == "missing":
		return py_lib_py_module.refused(
			base,
			reason=(
				"The remote holds no run of the `@Remote Quality Gate` for the commit the `@Staging Branch` holds, and "
				"the `@Main Branch` moves only to a commit whose `@Remote Quality Gate` ended in success. Nothing moved."
			),
		)
	if state == "running":
		return py_lib_py_module.refused(
			base,
			status="remote_quality_gate_running",
			reason=(
				"The `@Remote Quality Gate` for the commit the `@Staging Branch` holds is still running, so the "
				"`@Main Branch` did not move. Run again once it has ended."
			),
		)
	steps = [
		f"{step['job']}, {step['step']}" if step["step"] else f"{step['job']}, in no step"
		for step in remote_quality_gate["failed_steps"]
	]
	named = (
		"It failed in " + "; ".join(steps) + "."
		if steps
		else "The forge names no step that failed."
	)
	return py_lib_py_module.refused(
		base,
		status="remote_quality_gate_red",
		reason=(
			f"The `@Remote Quality Gate` for the commit the `@Staging Branch` holds ended in `{remote_quality_gate['conclusion']}`, so "
			f"the `@Main Branch` did not move. {named}"
		),
		conclusion=remote_quality_gate["conclusion"],
		failed_steps=remote_quality_gate["failed_steps"],
	)


def _release_on_remote(
	base: dict, *, remote: version_control_forge_py_module.Remote, number: tuple[int, int], title: str, notes: str
) -> dict:
	tag = grove_version_control_py_module.release_tag(number)
	staging_branch = base["staging_branch"]
	try:
		remote_repository_py_module.publish_names(remote, branches={_MAIN_BRANCH: staging_branch}, tags={})
	except version_control_forge_py_module.Refused as exc:
		return py_lib_py_module.refused(
			base,
			reason=f"The remote did not move the `@Main Branch`, so nothing moved and no tag was made. {exc}",
		)
	try:
		remote_repository_py_module.publish_names(remote, branches={}, tags={tag: staging_branch})
	except version_control_forge_py_module.Refused as exc:
		return _half_made(base, tag=tag, said=str(exc))
	released = _released(base, number=number)
	# The `@Release` stands without its page, so a page the forge refuses takes nothing back.
	try:
		released["page"] = forge_release_page_py_module.make_release_page(remote, tag=tag, title=title, text=notes)
	except version_control_forge_py_module.Refused as exc:
		released.update(page=None, page_error=f"The `@Release` is made, and its `@Release - Page` is not: {exc}")
	# The `@Release` is made on the `@Remote Repository`, and the `@Main Branch` and the
	# tag on this `@Machine` follow it. A fetch that fails takes nothing back.
	try:
		remote_repository_py_module.follow_release(remote, tag=tag)
	except version_control_forge_py_module.Refused as exc:
		return {
			**released,
			"fetched": False,
			"fetch_error": (
				"The `@Release` is made on the remote, and the `@Main Branch` and the tag on this "
				f"`@Machine` did not follow it: {exc}"
			),
		}
	return {**released, "fetched": True}


def _release_on_machine(base: dict, *, number: tuple[int, int]) -> dict:
	tag = grove_version_control_py_module.release_tag(number)
	staging_branch = base["staging_branch"]
	try:
		version_control_branch_py_module.advance_branch(_MAIN_BRANCH, expected=base["main_branch"], commit=staging_branch)
	except RuntimeError as exc:
		return py_lib_py_module.refused(base, reason=f"The `@Main Branch` did not move and no tag was made. {exc}")
	try:
		version_control_py_module.make_tag(tag, commit=staging_branch)
	except RuntimeError as exc:
		return _half_made(base, tag=tag, said=str(exc))
	return _released(base, number=number)


def _released(base: dict, *, number: tuple[int, int]) -> dict:
	return {
		**base,
		"ok": True,
		"status": "released",
		"main_branch": base["staging_branch"],
		"last_release": base["version"],
		"stands_at": grove_version_control_py_module.full_version(number, landings=0, commit=base["staging_branch"]),
	}


def _half_made(base: dict, *, tag: str, said: str) -> dict:
	return py_lib_py_module.refused(
		{**base, "main_branch": base["staging_branch"]},
		status="tag_refused",
		reason=(
			f"The `@Main Branch` moved onto the commit the `@Staging Branch` holds, and the tag `{tag}` was not "
			f"made, so the `@Release` is half made. Run `@Make a Release` again to make the tag. {said}"
		),
	)


def _version_control_branches_on_remote(remote: version_control_forge_py_module.Remote) -> dict:
	held = remote_repository_py_module.published_names(remote)
	for name in (_MAIN_BRANCH, _STAGING_BRANCH):
		if name not in held.branches:
			raise version_control_forge_py_module.Refused(f"The remote has no branch named `{name}`.")
	return {
		"main_branch": held.branches[_MAIN_BRANCH],
		"staging_branch": held.branches[_STAGING_BRANCH],
		"tags": {name: value for name, value in held.tags.items() if name.startswith(_TAG_LETTER)},
	}


def _version_control_branches_on_machine() -> dict:
	version_control_branches = {}
	for version_control_branch, said in ((_MAIN_BRANCH, "`@Main Branch`"), (_STAGING_BRANCH, "`@Staging Branch`")):
		version_control_branches[version_control_branch] = version_control_branch_py_module.branch_commit(version_control_branch)
		if version_control_branches[version_control_branch] is None:
			raise RuntimeError(f"this `@Grove` has no {said}")
	return {
		"main_branch": version_control_branches[_MAIN_BRANCH],
		"staging_branch": version_control_branches[_STAGING_BRANCH],
		"tags": grove_version_control_py_module.release_tags(),
	}
