import json
import os
import shutil
import signal
import stat
import subprocess
import sys
from pathlib import Path

import pytest

import py_bootstrap
import py_lib_py_module
import version_control_py_module


def _git(*args: str, root: Path) -> subprocess.CompletedProcess[str]:
	return subprocess.run(
		["git", "-C", str(root), *args],
		capture_output=True,
		text=True,
	)


def _identify(monkeypatch: pytest.MonkeyPatch) -> None:
	for role in ("AUTHOR", "COMMITTER"):
		monkeypatch.setenv(f"GIT_{role}_NAME", "t")
		monkeypatch.setenv(f"GIT_{role}_EMAIL", "t@t")


def _grove_with_work_grove(tmp_path: Path, *, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
	_identify(monkeypatch)
	grove = tmp_path / "grove"
	(grove / "sub").mkdir(parents=True)
	_git("init", "-q", root=grove)
	(grove / "sub" / "file.txt").write_text("base", encoding="utf-8")
	_git("add", ".", root=grove)
	_git("commit", "-q", "-m", "base", root=grove)
	added = _git("worktree", "add", "-q", "-b", "work/alpha", ".worktrees/alpha", root=grove)
	assert added.returncode == 0, added.stderr
	return grove.resolve(), (grove / ".worktrees" / "alpha").resolve()


def test_every_folder_names_the_primary_grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	grove, work_grove = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)

	for root in (grove, grove / "sub", work_grove, work_grove / "sub"):
		assert py_lib_py_module.primary_grove_folder(root=root) == grove


def test_only_a_work_grove_is_a_work_grove(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	grove, work_grove = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)

	assert not py_lib_py_module.is_work_grove(root=grove)
	assert not py_lib_py_module.is_work_grove(root=grove / "sub")
	assert py_lib_py_module.is_work_grove(root=work_grove)
	assert py_lib_py_module.is_work_grove(root=work_grove / "sub")


def test_the_default_folder_is_the_grove_folder_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	grove, work_grove = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", work_grove)

	assert py_lib_py_module.is_work_grove()
	assert py_lib_py_module.primary_grove_folder() == grove


def test_outside_a_repository_is_refused(tmp_path: Path) -> None:
	with pytest.raises(RuntimeError):
		py_lib_py_module.is_work_grove(root=tmp_path)


def test_nested_readers_finish_together_and_the_next_call_sees_the_commit(tmp_path: Path, monkeypatch) -> None:
	grove, _ = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", grove)
	path = grove / "sub/file.txt"
	with py_lib_py_module.one_commit() as first:
		path.write_text("changed", encoding="utf-8")
		version_control_py_module.commit_paths(["sub/file.txt"], message="Change the file", root=grove)
		with py_lib_py_module.one_commit() as second:
			assert second is first
			assert second.read_text(path) == "base"
	with py_lib_py_module.one_commit() as third:
		assert third.read_text(path) == "changed"


def test_a_call_keeps_its_commit_only_in_the_chosen_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	grove, pocket = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	start = version_control_py_module.current_commit(root=pocket)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", pocket)
	monkeypatch.setattr(py_bootstrap, "CALL_COMMIT", start)
	for folder in (grove, pocket):
		(folder / "sub/file.txt").write_text(folder.name, encoding="utf-8")
		version_control_py_module.commit_paths(["sub/file.txt"], message="Change the file", root=folder)

	assert version_control_py_module.current_commit(root=pocket) != start
	with py_lib_py_module.one_commit() as reading:
		assert reading.commit == start
		assert reading.read_text(pocket / "sub/file.txt") == "base"
	assert py_lib_py_module.CommittedFiles(root=pocket / "sub/..").commit == start
	other = py_lib_py_module.CommittedFiles(root=grove)
	assert other.read_text(grove / "sub/file.txt") == grove.name


def test_committed_names_and_contents_stay_together_for_one_call(tmp_path: Path, monkeypatch) -> None:
	grove, work = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	first = py_lib_py_module.CommittedFiles(root=grove)
	path = grove / "sub/file.txt"
	moved = grove / path.name
	path.unlink()
	moved.write_text("moved", encoding="utf-8")
	assert py_lib_py_module.CommittedFiles(root=grove).named("file.txt") == path
	version_control_py_module.commit_paths(["sub/file.txt", "file.txt"], message="Move the file", root=grove)
	assert first.read_text(first.named("file.txt")) == "base"
	later = py_lib_py_module.CommittedFiles(root=grove)
	assert later.read_text(later.named("file.txt")) == "moved"
	assert py_lib_py_module.CommittedFiles(root=work).named("file.txt") == work / "sub/file.txt"
	with pytest.raises(FileNotFoundError):
		later.read_text(path)
	with pytest.raises(RuntimeError, match="file.txt"):
		first.named("another-file.txt")


def test_one_read_supplies_names_and_text_for_the_rest_of_the_call(tmp_path: Path, monkeypatch) -> None:
	grove, _ = _grove_with_work_grove(tmp_path, monkeypatch=monkeypatch)
	source = py_lib_py_module.CommittedFiles(root=grove)
	path = grove / "sub/file.txt"
	path.write_text("later", encoding="utf-8")
	version_control_py_module.commit_paths(["sub/file.txt"], message="Change the file", root=grove)
	files = source.read_all()
	assert files == {"sub/file.txt": b"base"}
	files.clear()

	def again(*args, **kwargs):
		pytest.fail("Opened the commit again")

	for name in ("files_at", "tracked_paths", "text_at"):
		monkeypatch.setattr(version_control_py_module, name, again)
	assert source.read_all() == {"sub/file.txt": b"base"}
	assert source.read_text(source.named("file.txt")) == "base"
	with pytest.raises(FileNotFoundError):
		source.read_text(grove / "missing.txt")


def test_an_unmerged_file_is_listed_once(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
	_identify(monkeypatch)
	shared = tmp_path / "shared.txt"
	_git("init", "-q", root=tmp_path)
	shared.write_text("base", encoding="utf-8")
	_git("add", "shared.txt", root=tmp_path)
	_git("commit", "-q", "-m", "base", root=tmp_path)
	_git("branch", "theirs", root=tmp_path)
	shared.write_text("ours", encoding="utf-8")
	_git("commit", "-q", "-am", "ours", root=tmp_path)
	_git("switch", "-q", "theirs", root=tmp_path)
	shared.write_text("theirs", encoding="utf-8")
	_git("commit", "-q", "-am", "theirs", root=tmp_path)
	_git("switch", "-q", "-", root=tmp_path)
	assert _git("merge", "theirs", root=tmp_path).returncode == 1
	# Git itself names the conflicted file once for each side of it.
	assert _git("ls-files", root=tmp_path).stdout.split().count("shared.txt") == 3
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)

	assert py_lib_py_module.listed_paths().count("shared.txt") == 1


def test_a_url_name_writes_each_underscore_as_a_hyphen() -> None:
	assert py_lib_py_module.url_name_from_concept("Tea Shop") == "tea-shop"
	assert py_lib_py_module.url_name_from_concept("Coloring Book Py Script") == "coloring-book-py-script"
	assert py_lib_py_module.url_name_from_concept("Subconcept") == "subconcept"
	# An underscore the name itself holds is written the same way.
	assert py_lib_py_module.url_name_from_concept("tea_shop") == "tea-shop"


@pytest.mark.parametrize(
	"label",
	["a", "a" * 63, "tea-shop", "Tea-Shop", "2026"],
	ids=["one character", "63 characters", "a hyphen inside", "capital letters", "digits alone"],
)
def test_a_label_inside_every_edge_is_a_hostname_label(label: str) -> None:
	assert py_lib_py_module.is_hostname_label(label)


@pytest.mark.parametrize(
	"label",
	[
		"",
		"a" * 64,
		"tea!shop",
		"tea_shop",
		"tea shop",
		"tea.shop",
		"caf\N{LATIN SMALL LETTER E WITH ACUTE}",
		"\N{ARABIC-INDIC DIGIT THREE}",
		"-shop",
		"shop-",
		"-",
		"shop\n",
	],
	ids=[
		"empty",
		"64 characters",
		"a mark",
		"an underscore",
		"a space",
		"a dot",
		"an accented letter",
		"a digit of another writing system",
		"a hyphen first",
		"a hyphen last",
		"a hyphen alone",
		"a line break last",
	],
)
def test_a_label_past_any_edge_is_no_hostname_label(label: str) -> None:
	assert not py_lib_py_module.is_hostname_label(label)


# The menu hangs by the door. A guest who is reading it when a new one goes up
# finishes the old one, and the same menu is not hung twice. A pointer to the
# menu in the kitchen is no menu for the door.
def test_a_reader_finds_the_earlier_file_or_the_new_one(tmp_path: Path) -> None:
	menu = tmp_path / "door" / "menu.txt"
	assert py_lib_py_module.write_whole(menu, text="Bread\n")
	with menu.open(encoding="utf-8") as guest:
		assert py_lib_py_module.write_whole(menu, text="Cake\n")
		assert guest.read() == "Bread\n"
	assert menu.read_bytes() == b"Cake\n"
	hung = menu.stat()
	assert not py_lib_py_module.write_whole(menu, text="Cake\n")
	assert (menu.stat().st_ino, menu.stat().st_mtime_ns) == (hung.st_ino, hung.st_mtime_ns)
	kitchen = menu.rename(tmp_path / "kitchen.txt")
	menu.symlink_to(kitchen)
	assert py_lib_py_module.write_whole(menu, text="Cake\n")
	assert not menu.is_symlink() and menu.read_bytes() == kitchen.read_bytes() == b"Cake\n"


# ...But the new menu does not fit the frame, and the old one stays up.
def test_a_file_that_cannot_be_replaced_stays_as_it_was(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	menu = tmp_path / "menu.txt"
	py_lib_py_module.write_whole(menu, text="Bread\n")

	def refuse(source: Path, target: Path) -> None:
		assert source.read_bytes() == b"Cake\n" and target == menu
		raise PermissionError("busy")

	monkeypatch.setattr(Path, "replace", refuse)
	with pytest.raises(PermissionError, match="busy"):
		py_lib_py_module.write_whole(menu, text="Cake\n")
	assert menu.read_bytes() == b"Bread\n"
	assert list(tmp_path.iterdir()) == [menu]


# A copy of the menu goes up at the door. At the window somebody hangs their own while
# the copy is still being made. Not every disk can give one file two names.
@pytest.mark.parametrize("links", [True, False])
def test_a_copy_lands_only_where_nothing_stands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, links: bool) -> None:
	menu, door, window = (tmp_path / place / "menu.txt" for place in ("desk", "door", "window"))
	py_lib_py_module.write_whole(menu, text="Bread\n")
	if not links:
		monkeypatch.setattr(py_lib_py_module.os, "link", _refused_link)
	assert py_lib_py_module.copy_missing(menu, target=door)
	copy = shutil.copy2

	def hang_another(source: Path, target: Path) -> None:
		copy(source, target)
		window.write_text("Cake\n", encoding="utf-8")

	monkeypatch.setattr(py_lib_py_module.shutil, "copy2", hang_another)
	for _ in range(2):
		assert not py_lib_py_module.copy_missing(menu, target=window)
	assert (door.read_text(encoding="utf-8"), window.read_text(encoding="utf-8")) == ("Bread\n", "Cake\n")
	assert [list(place.parent.iterdir()) for place in (door, window)] == [[door], [window]]


def _refused_link(source: Path, target: Path) -> None:
	raise PermissionError("no links on this disk")


def test_a_value_lands_only_once_its_file_is_closed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	stood = tmp_path / "stood.txt"
	stood.write_bytes(b"what it held, and longer")
	stood.chmod(0o664)
	fresh = tmp_path / "fresh.txt"
	held: list[bytes] = []
	set_mode = os.fchmod

	def closing(descriptor: int, mode: int) -> None:
		# What the file holds at the moment it is closed.
		held.append(target.read_bytes())
		set_mode(descriptor, mode)

	monkeypatch.setattr(py_lib_py_module.os, "fchmod", closing)
	for target in (stood, fresh):
		py_lib_py_module.write_closed(target, content=b"a value")
		assert target.read_bytes() == b"a value"
		assert stat.S_IMODE(target.stat().st_mode) == py_lib_py_module._CLOSED_MODE == 0o600
	assert held == [b"what it held, and longer", b""]


# A table orders the fish, and it is gone. The waiter says why and brings the soup.
def test_a_result_is_printed_with_its_exit_code(capsys: pytest.CaptureFixture[str]) -> None:
	table = {"table": 4}
	gone = py_lib_py_module.refused(table, status="sold_out", reason="The fish is gone.", left=["soup"])
	assert gone == {"table": 4, "ok": False, "status": "sold_out", "reason": "The fish is gone.", "left": ["soup"]}
	assert py_lib_py_module.emit_result(gone) == 1
	assert json.loads(capsys.readouterr().out) == {"error": "The fish is gone.", **gone}
	served = {**table, "ok": True, "status": "served"}
	assert py_lib_py_module.emit_result(served) == 0
	assert json.loads(capsys.readouterr().out) == served


# Some exceptions carry no words, and the name of the type stands in for them.
@pytest.mark.parametrize(
	("exc", "said"),
	[(RuntimeError("the oven is cold\n"), "the oven is cold"), (TimeoutError(), "TimeoutError"), (ValueError(" "), "ValueError")],
)
def test_what_an_exception_said(exc: Exception, said: str) -> None:
	assert py_lib_py_module.said(exc) == said


_BAKING = """
import sys, time
from pathlib import Path
import py_bootstrap
from py_lib_py_module import run_main

def main():
	dough = Path("dough")
	dough.touch()
	try:
		print("baking", flush=True)
		time.sleep(60)
	except KeyboardInterrupt:
		print("clearing", flush=True)
		time.sleep(0.2)
		dough.unlink()
		raise

sys.exit(run_main(main))
"""


# The dough is out when the baker is called away. A shutdown reaches a call
# directly and through its launcher, and somebody who pressed Ctrl-C can press it
# again or close the terminal. Every later signal finds the baker clearing.
@pytest.mark.skipif(os.name != "posix", reason="These signals exist on Unix")
@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM", "SIGHUP"])
def test_a_stopped_call_undoes_what_is_underway(tmp_path: Path, name: str) -> None:
	(tmp_path / "bake.py").write_text(_BAKING, encoding="utf-8")
	with subprocess.Popen(
		[sys.executable, "bake.py"], cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(py_bootstrap.CODE_FOLDER)},
		stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
	) as call:
		assert call.stdout.readline().strip() == "baking"
		call.send_signal(signal.Signals[name])
		assert call.stdout.readline().strip() == "clearing"
		for later in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
			call.send_signal(later)
		assert call.wait(timeout=20)
	assert not (tmp_path / "dough").exists()


# A `@Command` is run for real here: this Python, which every `@Machine` that runs
# a test has.
def test_a_command_run_reads_what_it_is_given_on_standard_input() -> None:
	result = py_lib_py_module.run_command_line(
		[sys.executable, "-c", "import sys; print(sys.stdin.read().upper(), end='')"], stdin="made-up\n"
	)
	assert (result.returncode, result.stdout) == (0, "MADE-UP\n")


# A `@Command - Run` given nothing finds nothing to read, and does not wait on
# a terminal for it.
def test_a_command_run_given_nothing_reads_nothing() -> None:
	result = py_lib_py_module.run_command_line([sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"])
	assert (result.returncode, result.stdout.strip()) == (0, "''")


# ...But the `@Command` is not on the `@Machine`, and the `@Command - Run` comes
# back as one that failed.
def test_a_command_that_is_not_found_has_failed() -> None:
	assert py_lib_py_module.run_command_line(["no-such-command", "validate"]).returncode == 127


# The last line a `@Command - Run` said is taken from its standard error first,
# and its exit code stands in where it said nothing.
@pytest.mark.parametrize(
	("stdout", "stderr", "said"),
	[
		("printed\n", "first\nlast\n", "last"),
		("first\nlast\n", "", "last"),
		("", "", "exit 3"),
	],
)
def test_the_last_line_a_command_run_said(stdout: str, stderr: str, said: str) -> None:
	result = subprocess.CompletedProcess(["made-up"], returncode=3, stdout=stdout, stderr=stderr)
	assert py_lib_py_module.last_line(result) == said
