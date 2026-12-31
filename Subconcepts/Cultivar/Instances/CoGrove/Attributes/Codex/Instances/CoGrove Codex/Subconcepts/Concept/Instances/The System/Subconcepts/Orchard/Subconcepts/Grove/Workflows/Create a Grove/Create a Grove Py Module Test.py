import json
import re
import subprocess
from pathlib import Path

import pytest

import py_bootstrap

import create_a_grove_py_module
import create_a_grove_py_script
import install_what_arrived_py_module
import orchard_py_module
import py_cli_py_module
import version_control_remote_py_module


def _make_grove(folder: Path) -> Path:
	folder.mkdir(parents=True, exist_ok=True)
	for marker in orchard_py_module.GROVE_MARKERS:
		(folder / marker).write_text("", encoding="utf-8")
	return folder


def _git(*args: str, root: Path) -> None:
	subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	)


def _read(*args: str, root: Path) -> str:
	return subprocess.run(
		["git", "-C", str(root), *args], capture_output=True, text=True, check=True
	).stdout.strip()


def _commit(message: str, *, root: Path) -> str:
	_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", message, root=root)
	return _read("rev-parse", "HEAD", root=root)


# A source with nothing uncommitted, planted with every step in the new `@Grove`
# stood in for, so only the plant's own git runs.
def _plant(source: Path | str, *, sandbox: Path, monkeypatch, run_py_script=None) -> dict:
	if isinstance(source, Path):
		(source / "untracked.txt").unlink(missing_ok=True)
	installed = {"ok": True, "steps": [], "findings": []}
	monkeypatch.setattr(py_cli_py_module, "run_py_script", run_py_script or (lambda *args, **kwargs: installed))
	return create_a_grove_py_module.plant(sandbox, source=source, run_move_test=False)


def _make_committed_grove(folder: Path) -> Path:
	_make_grove(folder)
	_git("init", "-q", root=folder)
	(folder / ".gitignore").write_text(".env\nsecret/\n", encoding="utf-8")
	(folder / "tracked.txt").write_text("kept", encoding="utf-8")
	(folder / "Subconcepts/Cultivar/Instances/Peer").mkdir(parents=True)
	(folder / "Subconcepts/Cultivar/Instances/Peer/Peer.mdai").write_text("# Peer\n", encoding="utf-8")
	(folder / ".env").write_text("SECRET=1\n", encoding="utf-8")
	(folder / "secret").mkdir()
	(folder / "secret/notes.txt").write_text("private", encoding="utf-8")
	(folder / "untracked.txt").write_text("not yet", encoding="utf-8")
	_git("add", "--", ".gitignore", "tracked.txt", "Subconcepts", *orchard_py_module.GROVE_MARKERS, root=folder)
	_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "root", root=folder)
	return folder


def test_validate_destination_refuses_nesting_and_clutter(tmp_path: Path) -> None:
	source = _make_grove(tmp_path / "Base")
	with pytest.raises(RuntimeError, match="not a `@Grove`"):
		create_a_grove_py_module._validate_destination(source=tmp_path / "nowhere", destination=tmp_path / "X")
	with pytest.raises(RuntimeError, match="inside the source"):
		create_a_grove_py_module._validate_destination(source=source, destination=source / "Nested/X")
	with pytest.raises(RuntimeError, match="contains the source"):
		create_a_grove_py_module._validate_destination(source=source, destination=tmp_path)
	with pytest.raises(RuntimeError, match="inside the source"):
		create_a_grove_py_module._validate_destination(source=source, destination=source)
	with pytest.raises(RuntimeError, match="no folder name"):
		create_a_grove_py_module._validate_destination(source=source, destination=Path(tmp_path.anchor))
	other = _make_grove(tmp_path / "Other")
	with pytest.raises(RuntimeError, match="never nest"):
		create_a_grove_py_module._validate_destination(source=source, destination=other / "Inner")
	busy = tmp_path / "Busy"
	busy.mkdir(parents=True)
	(busy / "file").write_text("", encoding="utf-8")
	with pytest.raises(RuntimeError, match="not empty"):
		create_a_grove_py_module._validate_destination(source=source, destination=busy)
	empty = tmp_path / "Empty"
	empty.mkdir()
	create_a_grove_py_module._validate_destination(source=source, destination=empty)
	create_a_grove_py_module._validate_destination(source=source, destination=tmp_path / "Anywhere/New")


def test_require_clean_refuses_untracked_and_modified_but_not_ignored(tmp_path: Path) -> None:
	source = _make_committed_grove(tmp_path / "Source")
	(source / "untracked.txt").rename(source / "in progress.txt")
	with pytest.raises(RuntimeError, match=r"\?\? in progress\.txt"):
		create_a_grove_py_module._require_clean(source)
	(source / "in progress.txt").unlink()
	assert (source / ".env").is_file()
	create_a_grove_py_module._require_clean(source)
	(source / "tracked.txt").write_text("edited", encoding="utf-8")
	with pytest.raises(RuntimeError, match=r" M tracked\.txt"):
		create_a_grove_py_module._require_clean(source)


def test_move_test_prepares_an_agent_in_the_moved_grove(tmp_path: Path, monkeypatch) -> None:
	destination = _make_grove(tmp_path / "New Grove")
	moved = tmp_path / "New Grove~moved"
	(destination / ".cache").mkdir()
	other = destination / ".cache/prepare-an-agent-other.json"
	other.write_text("untouched", encoding="utf-8")

	def run(name, *, root):
		assert root == moved
		assert moved.is_dir() and not destination.exists()
		assert name == "prepare_an_agent_py_script"
		bundle = ".cache/prepare-an-agent-test.json"
		(moved / bundle).write_text("{}", encoding="utf-8")
		return subprocess.CompletedProcess([name], 0, stdout=json.dumps({"bundle_path": bundle}))

	monkeypatch.setattr(py_cli_py_module, "run_command", run)
	report = create_a_grove_py_module._move_test(destination=destination)
	assert report == {"ok": True, "command_line": "pycli prepare_an_agent_py_script"}
	assert destination.is_dir() and not moved.exists()
	assert list((destination / ".cache").iterdir()) == [other]


def test_move_test_leaves_a_file_outside_the_cache_alone(tmp_path: Path, monkeypatch) -> None:
	destination = _make_grove(tmp_path / "New Grove")
	note = destination / "prepare-an-agent-note.json"
	note.write_text("keep this", encoding="utf-8")
	reply = json.dumps({"bundle_path": note.name})
	monkeypatch.setattr(
		py_cli_py_module, "run_command",
		lambda args, **kwargs: subprocess.CompletedProcess(args, 0, stdout=reply),
	)
	report = create_a_grove_py_module._move_test(destination=destination)
	assert not report["ok"] and "unexpected bundle path" in report["error"]
	assert note.read_text(encoding="utf-8") == "keep this"


def test_plant_validates_before_writing(tmp_path: Path) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	with pytest.raises(RuntimeError, match="inside the source"):
		create_a_grove_py_module.plant(source / "Nested/Sandbox", source=source)
	assert not (source / "Nested").exists()


def test_plant_starts_from_the_commit_its_source_holds(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	(source / "tracked.txt").write_text("later", encoding="utf-8")
	_git("add", "tracked.txt", root=source)
	head = _commit("later", root=source)
	sandbox = tmp_path / "Sandbox"
	planted = _plant(source, sandbox=sandbox, monkeypatch=monkeypatch)
	assert (planted["ok"], planted["status"], planted["commit"]) == (True, "planted", head)
	assert "Continue in this `@AI Chat`" in planted["next"]
	assert "`@Set Up a Grove`" in planted["next"]
	assert "copied" not in planted
	# The source's own commits, and no new one on top of them.
	assert _read("rev-parse", "HEAD", root=sandbox) == head
	assert _read("log", "--format=%s", root=sandbox).splitlines() == ["later", "root"]
	assert _read("log", "--format=%H", root=sandbox) == _read("log", "--format=%H", root=source)
	# Each tracked file is checked out, and nothing git ignores travels.
	assert (sandbox / "tracked.txt").read_text(encoding="utf-8") == "later"
	assert (sandbox / "Subconcepts/Cultivar/Instances/Peer/Peer.mdai").is_file()
	assert not (sandbox / ".env").exists()
	assert not (sandbox / "secret").exists()
	assert _read("status", "--porcelain", root=sandbox) == ""


def test_plant_from_a_link_starts_from_the_commit_its_repository_holds(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	sandbox = tmp_path / "Sandbox"
	planted = _plant(source.as_uri(), sandbox=sandbox, monkeypatch=monkeypatch)
	assert planted["source"] == source.as_uri()
	assert planted["commit"] == _read("rev-parse", "HEAD", root=source)
	assert (sandbox / "tracked.txt").read_text(encoding="utf-8") == "kept"
	assert _read("remote", "get-url", "upstream", root=sandbox) == source.as_uri()


def test_plant_reports_the_source_without_its_sign_in(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	address = "https://someone:private@host.invalid/base.git"
	# Reach a real local source by this address, without contacting a service.
	monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
	monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{source.as_uri()}.insteadOf")
	monkeypatch.setenv("GIT_CONFIG_VALUE_0", address)
	result = _plant(address, sandbox=tmp_path / "Copy", monkeypatch=monkeypatch)
	assert result["commit"] == _read("rev-parse", "HEAD", root=source)
	assert result["source"] == "https://host.invalid/base.git"
	assert "private" not in json.dumps(result)


def test_plant_starts_each_version_control_branch_at_that_commit_and_is_on_the_dev_branch(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	_git("branch", "-m", "trunk", root=source)
	head = _read("rev-parse", "HEAD", root=source)
	sandbox = tmp_path / "Sandbox"
	_plant(source, sandbox=sandbox, monkeypatch=monkeypatch)
	assert _read("symbolic-ref", "--short", "HEAD", root=sandbox) == "dev"
	for version_control_branch in ("dev", "staging", "main"):
		assert _read("rev-parse", version_control_branch, root=sandbox) == head
	# The `@Version Control Branch` the source `@Grove` was on is not carried under its own name.
	assert _read("for-each-ref", "--format=%(refname)", root=sandbox).split() == [
		"refs/heads/dev", "refs/heads/main", "refs/heads/staging", "refs/tags/v0.0"
	]


def test_plant_from_a_detached_source_starts_at_its_commit(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	(source / "tracked.txt").write_text("later", encoding="utf-8")
	_git("add", "tracked.txt", root=source)
	_commit("later", root=source)
	_git("checkout", "-q", "--detach", "HEAD~1", root=source)
	held = _read("rev-parse", "HEAD", root=source)
	sandbox = tmp_path / "Sandbox"
	planted = _plant(source, sandbox=sandbox, monkeypatch=monkeypatch)
	assert planted["commit"] == held
	assert _read("log", "--format=%s", "--all", root=sandbox).splitlines() == ["root"]
	assert (sandbox / "tracked.txt").read_text(encoding="utf-8") == "kept"


def test_plant_is_given_no_origin_and_names_its_source_upstream(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	_git("remote", "add", "origin", "https://example.invalid/base.git", root=source)
	_git("remote", "add", "upstream", "https://example.invalid/upstream.git", root=source)
	sandbox = tmp_path / "Sandbox"
	_plant(source, sandbox=sandbox, monkeypatch=monkeypatch)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", source)
	assert version_control_remote_py_module.has_remote()
	# No remote of the source's own comes along, and nothing lands in the source.
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", sandbox)
	assert not version_control_remote_py_module.has_remote()
	assert _read("remote", root=sandbox) == "upstream"
	assert _read("remote", "get-url", "upstream", root=sandbox) == str(source.resolve())
	assert _read("for-each-ref", "refs/remotes", root=sandbox) == ""
	assert not (sandbox / ".git/FETCH_HEAD").exists()


def test_plant_from_the_heirloom_names_no_upstream(tmp_path: Path, monkeypatch) -> None:
	heirloom = _make_committed_grove(orchard_py_module.heirloom_folder(tmp_path / "Orchard"))
	sandbox = orchard_py_module.groves_folder(tmp_path / "Orchard") / "Sandbox"
	sandbox.parent.mkdir(parents=True)
	_plant(heirloom, sandbox=sandbox, monkeypatch=monkeypatch)
	assert _read("remote", root=sandbox) == ""


def test_plant_carries_no_tag_of_its_source_and_tags_its_start_v0_0(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	# The source's own count: a first tag, one `@Release` and then another, and a tag of no `@Release`.
	_git("tag", "v0.0", root=source)
	(source / "tracked.txt").write_text("later", encoding="utf-8")
	_git("add", "tracked.txt", root=source)
	_commit("later", root=source)
	_git("tag", "v0.1", root=source)
	_git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", "v0.2", "-m", "second", root=source)
	_git("tag", "keepsake", root=source)
	(source / "tracked.txt").write_text("latest", encoding="utf-8")
	_git("add", "tracked.txt", root=source)
	head = _commit("latest", root=source)
	sandbox = tmp_path / "Sandbox"
	_plant(source, sandbox=sandbox, monkeypatch=monkeypatch)
	assert _read("tag", root=sandbox).split() == ["v0.0"]
	# Its v0.0 is its own start, where the source's v0.0 is two commits back.
	assert _read("rev-parse", "v0.0^{commit}", root=sandbox) == head
	assert _read("rev-parse", "v0.0^{commit}", root=source) != head
	assert _read("rev-list", "--count", "v0.0..staging", root=sandbox) == "0"


# ...and the git of the `@Machine` signs each tag.
def test_plant_tags_its_start_with_a_plain_tag_where_git_signs_each_tag(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
	monkeypatch.setenv("GIT_CONFIG_KEY_0", "tag.gpgsign")
	monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
	sandbox = tmp_path / "Sandbox"
	_plant(source, sandbox=sandbox, monkeypatch=monkeypatch)
	assert _read("cat-file", "-t", "refs/tags/v0.0", root=sandbox) == "commit"


def test_plant_carries_only_the_history_that_leads_to_its_start(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	_git("branch", "-m", "dev", root=source)
	_git("branch", "staging", root=source)
	# A `@Version Control Branch` with a commit of its own, a `@Work Grove - Branch` with
	# another, and a stash: none is behind the commit the source `@Folder` holds.
	_git("switch", "-q", "-c", "side", root=source)
	(source / "side.txt").write_text("side", encoding="utf-8")
	_git("add", "side.txt", root=source)
	side = _commit("side only", root=source)
	_git("switch", "-q", "dev", root=source)
	work_grove = tmp_path / "Piece"
	_git("worktree", "add", "-q", "-b", "work/piece", str(work_grove), root=source)
	(work_grove / "piece.txt").write_text("piece", encoding="utf-8")
	_git("add", "piece.txt", root=work_grove)
	piece = _commit("piece only", root=work_grove)
	(source / "tracked.txt").write_text("set aside", encoding="utf-8")
	_git("-c", "user.name=t", "-c", "user.email=t@t", "stash", "-q", root=source)
	stash = _read("rev-parse", "refs/stash", root=source)
	head = _read("rev-parse", "HEAD", root=source)
	sandbox = tmp_path / "Sandbox"
	_plant(source, sandbox=sandbox, monkeypatch=monkeypatch)
	assert _read("for-each-ref", "--format=%(refname:short)", "refs/heads", root=sandbox).split() == [
		"dev", "main", "staging"
	]
	assert _read("stash", "list", root=sandbox) == ""
	assert _read("worktree", "list", "--porcelain", root=sandbox).count("worktree ") == 1
	assert _read("rev-list", "--all", root=sandbox).split() == [head]
	for left_behind in (side, piece, stash):
		gone = subprocess.run(
			["git", "-C", str(sandbox), "cat-file", "-e", left_behind], capture_output=True, text=True
		)
		assert gone.returncode != 0
	# Its reflog is its own: each entry is one the plant made, at its start.
	entries = _read("reflog", "--all", "--format=%H", root=sandbox).split()
	assert entries and set(entries) == {head}
	assert len(_read("reflog", "dev", "--format=%H", root=source).split()) > 1


def test_plant_from_a_work_grove_starts_at_the_commit_that_folder_holds(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	(source / "untracked.txt").unlink()
	work_grove = tmp_path / "Piece"
	_git("worktree", "add", "-q", "-b", "work/piece", str(work_grove), root=source)
	(work_grove / "tracked.txt").write_text("piece", encoding="utf-8")
	_git("add", "tracked.txt", root=work_grove)
	piece = _commit("piece only", root=work_grove)
	sandbox = tmp_path / "Sandbox"
	planted = _plant(work_grove, sandbox=sandbox, monkeypatch=monkeypatch)
	assert planted["commit"] == piece
	assert _read("rev-parse", "dev", root=sandbox) == piece
	assert (sandbox / "tracked.txt").read_text(encoding="utf-8") == "piece"
	# A `@Version Control Repository` of its own, and no `@Work Grove` of the source.
	assert (sandbox / ".git").is_dir()


def test_plant_commits_what_the_install_wrote_on_the_dev_branch_through_commit_a_writeset(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	head = _read("rev-parse", "HEAD", root=source)
	sandbox = tmp_path / "Sandbox"
	calls: list[tuple[str, list[str]]] = []

	def fake_run_py_script(name: str, *, root: Path, args=()) -> dict:
		assert root == sandbox
		calls.append((name, list(args)))
		if name == "install_dependencies_py_script":
			# A tracked file changed, a new file, and one git ignores.
			(root / ".gitignore").write_text(".env\nsecret/\n.venv/\n", encoding="utf-8")
			(root / "requirements.lock").write_text("lock", encoding="utf-8")
			(root / ".venv").mkdir()
			(root / ".venv/pyvenv.cfg").write_text("", encoding="utf-8")
		if name == "commit_a_writeset_py_script":
			flags = dict(zip(args[::2], args[1::2]))
			paths = json.loads(flags["--paths"])
			_git("add", "--", *paths, root=root)
			_git(
				"-c", "user.name=t", "-c", "user.email=t@t",
				"commit", "-q", "-m", flags["--message"], "--", *paths,
				root=root,
			)
		return {}

	planted = _plant(source, sandbox=sandbox, monkeypatch=monkeypatch, run_py_script=fake_run_py_script)
	assert [name for name, _ in calls] == [
		"install_dependencies_py_script",
		"commit_a_writeset_py_script",
		"install_what_arrived_py_script",
	]
	assert json.loads(calls[1][1][3]) == [".gitignore", "requirements.lock"]
	# The commit the new `@Grove` starts from chooses its own steps.
	assert calls[2][1] == []
	assert _read("status", "--porcelain", root=sandbox) == ""
	# The commit is on the `@Dev Branch` alone. The `@Staging Branch`, the `@Main Branch`
	# and the tag stay at the start.
	assert _read("rev-list", "--count", "staging..dev", root=sandbox) == "1"
	for name in ("staging", "main", "v0.0^{commit}"):
		assert _read("rev-parse", name, root=sandbox) == head
	assert planted["commit"] == head


def test_plant_commits_nothing_when_the_install_changed_no_tracked_file(tmp_path: Path, monkeypatch) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	head = _read("rev-parse", "HEAD", root=source)
	sandbox = tmp_path / "Sandbox"
	names: list[str] = []

	def fake_run_py_script(name: str, *, root: Path, args=()) -> dict:
		names.append(name)
		if name == "install_dependencies_py_script":
			(root / ".env").write_text("SECRET=2\n", encoding="utf-8")
		return {}

	_plant(source, sandbox=sandbox, monkeypatch=monkeypatch, run_py_script=fake_run_py_script)
	assert "commit_a_writeset_py_script" not in names
	assert _read("rev-parse", "dev", root=sandbox) == head


def test_a_step_that_is_left_keeps_the_new_grove_and_is_said_as_after_an_update(tmp_path: Path, monkeypatch, capsys) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	(source / "untracked.txt").unlink()
	oven = install_what_arrived_py_module.step("oven", command_line="pycli heat", state="held", reason="no flour")
	report = {**install_what_arrived_py_module.verdict([oven]), "findings": []}
	monkeypatch.setattr(py_cli_py_module, "run_py_script", lambda *args, **kwargs: report)
	assert create_a_grove_py_script.main([str(tmp_path / "Sandbox"), "--source", str(source), "--no-move-test"]) == 1
	planted = json.loads(capsys.readouterr().out)
	assert (planted["status"], planted["steps"], planted["error"]) == ("unfinished", [oven], report["reason"])
	assert (tmp_path / "Sandbox/tracked.txt").is_file()


def test_plant_refuses_a_dirty_source_before_writing(tmp_path: Path) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	with pytest.raises(RuntimeError, match="uncommitted changes"):
		create_a_grove_py_module.plant(tmp_path / "Sandbox", source=source)
	assert not (tmp_path / "Sandbox").exists()


def test_plant_refuses_a_name_that_makes_no_hostname(tmp_path: Path) -> None:
	source = _make_committed_grove(tmp_path / "Base")
	with pytest.raises(
		RuntimeError,
		match="makes no hostname; its Url Name, `sand!box`, has to be 1 to 63",
	):
		create_a_grove_py_module.plant(tmp_path / "Sand!box", source=source)
	assert not (tmp_path / "Sand!box").exists()


def test_a_working_copy_can_have_the_serving_groves_name(tmp_path: Path, monkeypatch) -> None:
	orchard = tmp_path / "Orchard"
	heirloom = _make_committed_grove(orchard_py_module.heirloom_folder(orchard))
	destination = orchard_py_module.groves_folder(orchard) / heirloom.name
	destination.parent.mkdir(parents=True)
	planted = _plant(heirloom, sandbox=destination, monkeypatch=monkeypatch)
	assert planted["name"] == heirloom.name


def test_plant_refuses_a_hostname_another_grove_of_the_orchard_holds(tmp_path: Path) -> None:
	heirloom = _make_committed_grove(orchard_py_module.heirloom_folder(tmp_path / "Orchard")).resolve()
	groves = orchard_py_module.groves_folder(tmp_path / "Orchard")
	planted = _make_grove(groves / "Tea Shop")
	for name, holder in (("tea_shop", planted), ("TEA-SHOP", planted)):
		with pytest.raises(
			RuntimeError,
			match=re.escape(f"which the `@Grove` at {holder} holds"),
		):
			create_a_grove_py_module.plant(groves / name, source=heirloom)
		assert not (groves / name).exists()


def test_plant_goes_ahead_past_a_folder_of_its_hostname_that_is_no_grove(tmp_path: Path, monkeypatch) -> None:
	heirloom = _make_committed_grove(orchard_py_module.heirloom_folder(tmp_path / "Orchard"))
	# A folder left by an unfinished planting, with a file in it and neither marker.
	leftover = orchard_py_module.groves_folder(tmp_path / "Orchard") / "tea_shop"
	leftover.mkdir(parents=True)
	(leftover / "tracked.txt").write_text("kept", encoding="utf-8")
	planted = _plant(heirloom, sandbox=orchard_py_module.groves_folder(tmp_path / "Orchard") / "Tea Shop", monkeypatch=monkeypatch)
	assert planted["name"] == "Tea Shop"


def test_plant_refuses_a_grove_at_the_destination_as_a_folder_in_the_way(tmp_path: Path) -> None:
	heirloom = _make_committed_grove(orchard_py_module.heirloom_folder(tmp_path / "Orchard"))
	standing = _make_grove(orchard_py_module.groves_folder(tmp_path / "Orchard") / "Sandbox")
	with pytest.raises(RuntimeError, match="exists and is not empty"):
		create_a_grove_py_module.plant(standing, source=heirloom)
