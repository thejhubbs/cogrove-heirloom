import asyncio
import fcntl
import json
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from starlette.testclient import TestClient

import py_bootstrap

import dependency_py_module
import grovehost_machine_entry_point_py_module
import grovehost_program_py_module
import grovehost_site_py_module
import operating_system_py_module
import artifact_history_py_module
import orchard_py_module
import version_control_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Robin keeps an `@Orchard` on their `@Machine - Local`, inside their home folder.
# Three `@Grove`s sit in it. The `@Heirloom` declares nothing, and holds the
# page GroveHost ships. Sandbox declares its folder `Web`, which anyone opens.
# Guest Book declares its folder `Pages` and asks for a password, which Robin
# wrote into its `.env`.
#
# Each test starts there. Most change one `@Grove`, then read the list of each
# `@Grove`. Robin later rents a `@Remote Machine` for the same `@Orchard`, under
# `robins-orchard.example`.
#
# The `@Machine` is plain folders under a temporary one. Reading the list
# runs nothing, so no `@Command` is staged.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# Robin's `@Agent` reads the list, and each `@Grove` is served.
def test_each_grove_of_the_orchard_is_served(machine: _Machine) -> None:
	assert [(grove["grove"], grove["served"]) for grove in machine.listed()] == [
		("Heirloom Grove", True),
		("Guest Book", True),
		("Sandbox", True),
	]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# grovehost_sites
#
# Robin's `@Agent` reads the list of each `@Grove`, to give Robin an address...


# ...and each `@Grove` is there at its name under `localhost`: the `@Heirloom`
# first, then each other `@Grove` by name. A `@Grove`
# that declares no folder shows the page the `@Heirloom` ships.
def test_each_grove_is_listed_at_its_name_under_localhost(machine: _Machine) -> None:
	assert machine.listed() == [
		{
			"grove": "Heirloom Grove",
			"root": str(machine.heirloom),
			"address": "http://localhost",
			"served": True,
			"reason": None,
			"folder": str(machine.page),
			"password": False,
			"service": None,
			"port": None,
			"grovehost_program_reason": None,
		},
		{
			"grove": "Guest Book",
			"root": str(machine.guest_book),
			"address": "http://guest-book.localhost",
			"served": True,
			"reason": None,
			"folder": str(machine.guest_book / "Pages"),
			"password": True,
			"service": None,
			"port": None,
			"grovehost_program_reason": None,
		},
		{
			"grove": "Sandbox",
			"root": str(machine.sandbox),
			"address": "http://sandbox.localhost",
			"served": True,
			"reason": None,
			"folder": str(machine.sandbox / "Web"),
			"password": False,
			"service": None,
			"port": None,
			"grovehost_program_reason": None,
		},
	]


#     ...And reading it changed no file on the `@Machine`.
def test_reading_the_list_changes_nothing(machine: _Machine) -> None:
	before = _texts(machine.home)
	machine.listed()
	assert _texts(machine.home) == before


#     ...And the password Robin wrote is in no part of it.
def test_the_list_never_holds_the_password(machine: _Machine) -> None:
	assert _PASSWORD not in json.dumps(machine.listed())


#     ...And where the `@GroveHost Machine Entry Point - Address` is a domain, each
#        `@Grove` is at its name under that domain, over HTTPS.
def test_under_a_domain_each_grove_is_listed_under_it(machine: _Machine) -> None:
	_rent(machine)
	assert [grove["address"] for grove in machine.listed()] == [
		"https://robins-orchard.example",
		"https://guest-book.robins-orchard.example",
		"https://sandbox.robins-orchard.example",
	]


#     ...And the `@Heirloom`, which declares no folder, is marked as asking for
#        a password before Robin has built anything in it. It shows the page
#        it ships, behind that password.
def test_a_grove_may_ask_for_a_password_and_declare_no_folder(machine: _Machine) -> None:
	_declare(machine.heirloom, password=True)
	(machine.heirloom / ".env").write_text(f"GROVEHOST_SITE_PASSWORD={_PASSWORD}\n", encoding="utf-8")
	heirloom = _grove(machine.listed(), name="Heirloom Grove")
	assert (heirloom["served"], heirloom["folder"], heirloom["password"]) == (True, str(machine.page), True)


# ...But Robin cloned a `@Grove` into the `@Orchard` as `Notes & Things`, a name that
# makes no hostname. It has no address, and each other `@Grove` keeps its own.
def test_a_grove_whose_name_makes_no_hostname_is_not_served(machine: _Machine) -> None:
	_plant(machine, name="Notes & Things")
	listed = machine.listed()
	notes = _grove(listed, name="Notes & Things")
	assert (notes["address"], notes["served"]) == (None, False)
	assert "makes no hostname: `notes-&-things`" in notes["reason"]
	assert [grove["grove"] for grove in listed if grove["served"]] == ["Heirloom Grove", "Guest Book", "Sandbox"]


# ...But Robin renamed a `@Grove` in place to `guest_book`, which makes the
# hostname Guest Book already has. Neither is served, and each names the
# other.
def test_two_groves_that_make_one_hostname_are_neither_served(machine: _Machine) -> None:
	_plant(machine, name="guest_book")
	listed = machine.listed()
	first, second = _grove(listed, name="Guest Book"), _grove(listed, name="guest_book")
	assert (first["served"], second["served"]) == (False, False)
	assert first["reason"] == "it shares the hostname `guest-book.localhost` with guest_book"
	assert second["reason"] == "it shares the hostname `guest-book.localhost` with Guest Book"
	assert _grove(listed, name="Sandbox")["served"] is True


# ...But Sandbox declares a folder a `@Grove` cannot show.
#
#     ...Because it is the `@Grove`'s own root, which holds `.env`.
#     ...Because it climbs out of the `@Grove`, or names the folder of another
#        `@Grove`.
#     ...Because nothing is there.
@pytest.mark.parametrize(
	("folder", "reason"),
	[
		(".", "is not inside the `@Grove` and below its root"),
		("Web/..", "is not inside the `@Grove` and below its root"),
		("..", "is not inside the `@Grove` and below its root"),
		("../Guest Book/Pages", "is not inside the `@Grove` and below its root"),
		("Missing", "is no folder"),
	],
)
def test_a_folder_a_grove_cannot_show_is_turned_back(machine: _Machine, folder: str, reason: str) -> None:
	_declare(machine.sandbox, folder=folder)
	sandbox = _grove(machine.listed(), name="Sandbox")
	assert (sandbox["served"], sandbox["folder"]) == (False, None)
	assert f"its folder `{folder}` {reason}" in sandbox["reason"]


#     ...Because its path holds a dot-folder. A `@GroveHost Site` hides each
#        dotfile, and Caddy hides every file under a dot-folder with them. The
#        reason names the dot-folder.
@pytest.mark.parametrize(("folder", "hidden"), [(".pages", ".pages"), ("Web/.drafts", ".drafts")])
def test_a_folder_under_a_dot_folder_is_turned_back(machine: _Machine, folder: str, hidden: str) -> None:
	(machine.sandbox / folder).mkdir()
	_declare(machine.sandbox, folder=folder)
	sandbox = _grove(machine.listed(), name="Sandbox")
	assert (sandbox["served"], sandbox["folder"]) == (False, None)
	assert sandbox["reason"] == (
		f"the path of its folder holds the dot-folder `{hidden}`, "
		f"which hides every file in it: {machine.sandbox / folder}"
	)


#     ...Because a link inside it leads out of it, here to the `.env` of
#        the `@Grove`. The reason names the link.
def test_a_folder_that_holds_a_link_leaving_it_is_turned_back(machine: _Machine) -> None:
	(machine.sandbox / ".env").write_text("TOKEN=made-up\n", encoding="utf-8")
	(machine.sandbox / "Web/pages").mkdir()
	(machine.sandbox / "Web/pages/settings").symlink_to(machine.sandbox / ".env")
	version_control_py_module.commit_paths(["Web/pages/settings"], root=machine.sandbox, message="Publish the link")
	sandbox = _grove(machine.listed(), name="Sandbox")
	assert sandbox["served"] is False
	assert sandbox["reason"] == "its folder `Web` holds a link that leaves it: pages/settings"


#        ...And a link that stays inside the folder is no reason.
def test_a_link_that_stays_inside_the_folder_is_shown(machine: _Machine) -> None:
	(machine.sandbox / "Web/latest.html").symlink_to(machine.sandbox / "Web/index.html")
	version_control_py_module.commit_paths(["Web/latest.html"], root=machine.sandbox, message="Publish the link")
	assert _grove(machine.listed(), name="Sandbox")["served"] is True


#     ...Because its name holds a double quote, which would end the path
#        where it is written in the `@GroveHost Machine Entry Point - Site Config` of the
#        `@Grove`.
def test_a_folder_whose_path_a_config_cannot_carry_is_turned_back(machine: _Machine) -> None:
	(machine.sandbox / 'Web "new"').mkdir()
	_declare(machine.sandbox, folder='Web "new"')
	sandbox = _grove(machine.listed(), name="Sandbox")
	assert sandbox["served"] is False
	assert "holds a quote, a brace, a backslash or a line break" in sandbox["reason"]


# ...But Robin moved the whole `@Orchard` into `.orchards`, to keep the home
# folder tidy. Every file of every `@Grove` is now under a dot-folder, so no
# `@Grove` is served: neither one that declares a folder, nor the `@Heirloom`,
# whose page sits under the same dot-folder. Each has its address still.
def test_an_orchard_under_a_dot_folder_serves_no_grove(machine: _Machine) -> None:
	_hide(machine)
	listed = machine.listed()
	assert [(grove["address"], grove["served"]) for grove in listed] == [
		("http://localhost", False),
		("http://guest-book.localhost", False),
		("http://sandbox.localhost", False),
	]
	assert _grove(listed, name="Heirloom Grove")["reason"] == (
		f"the path of its folder holds the dot-folder `.orchards`, which hides every file in it: {machine.page}"
	)
	assert f"`.orchards`, which hides every file in it: {machine.sandbox / 'Web'}" in _grove(listed, name="Sandbox")["reason"]


# ...But Sandbox's declaration cannot be read, and each other `@Grove` is
# listed as it was.
#
#     ...Because it names two folders.
#     ...Because it is not text.
@pytest.mark.parametrize(
	"written",
	[
		b"# GroveHost Site Artifact\n\n---\n\n## Folder\n\nWeb\n\n---\n\n## Folder\n\nPages\n",
		b"\xff\xfe\x00 not text",
	],
)
def test_a_declaration_that_cannot_be_read_is_not_served(machine: _Machine, written: bytes) -> None:
	path = _declaration(machine.sandbox)
	path.write_bytes(written)
	artifact_history_py_module.commit_paths(
		[path.relative_to(machine.sandbox).as_posix()], root=machine.sandbox, message="Break the declaration",
	)
	listed = machine.listed()
	sandbox = _grove(listed, name="Sandbox")
	assert sandbox["served"] is False
	assert sandbox["reason"].startswith("its declaration cannot be read")
	assert [grove["grove"] for grove in listed if grove["served"]] == ["Heirloom Grove", "Guest Book"]


#     ...Because its `@Artifact History` cannot be read. Sandbox gives the
#        error for both declarations, and Guest Book is read as usual.
def test_a_grove_whose_private_history_cannot_be_read_is_not_served(machine: _Machine) -> None:
	_break_history(machine.sandbox)
	listed = machine.listed()
	sandbox = _grove(listed, name="Sandbox")
	assert (sandbox["served"], sandbox["folder"]) == (False, None)
	assert sandbox["reason"].startswith("its declaration cannot be read: Could not read the separate history")
	assert sandbox["grovehost_program_reason"].startswith(
		"the declaration of its `@GroveHost Program` cannot be read: Could not read the separate history"
	)
	guest_book = _grove(listed, name="Guest Book")
	assert (guest_book["served"], guest_book["folder"], guest_book["password"]) == (True, str(machine.guest_book / "Pages"), True)
	assert [grove["grove"] for grove in listed if grove["served"]] == ["Heirloom Grove", "Guest Book"]


# ...But Guest Book asks for a password and none can be had.
#
#     ...Because it has no `.env`.
#     ...Because the line is there with nothing after it.
#     ...Because its `.env` is not text.
@pytest.mark.parametrize(
	("env", "reason"),
	[
		(None, "holds none under `GROVEHOST_SITE_PASSWORD`"),
		(b"GROVEHOST_SITE_PASSWORD=\n", "holds none under `GROVEHOST_SITE_PASSWORD`"),
		(b"\xff\xfe\x00 not text", "its .env cannot be read"),
	],
)
def test_a_grove_that_asks_for_a_password_it_has_not_got_is_not_served(
	machine: _Machine, env: bytes | None, reason: str
) -> None:
	(machine.guest_book / ".env").unlink()
	if env is not None:
		(machine.guest_book / ".env").write_bytes(env)
	guest_book = _grove(machine.listed(), name="Guest Book")
	assert (guest_book["served"], guest_book["password"]) == (False, True)
	assert reason in guest_book["reason"]


# grovehost_site_records
#
# `@Sync a GroveHost Machine Entry Point` reads each `@Grove` as a record...


# ...and the record of Guest Book holds the password Robin wrote, to be
# hashed, and shows it in no `repr`. Its entry is what the list gives.
def test_a_record_holds_the_password_and_shows_it_nowhere(machine: _Machine) -> None:
	records = grovehost_site_py_module.grovehost_site_records(orchard=machine.orchard, address=machine.address)
	guest_book = next(record for record in records if record.grove.name == "Guest Book")
	assert guest_book.password == _PASSWORD
	assert _PASSWORD not in repr(guest_book)
	assert [record.entry() for record in records] == machine.listed()


#     ...And a `@Grove` that is served and declares no `@GroveHost Program`
#        runs none.
def test_a_grove_that_declares_no_grovehost_program_runs_none(machine: _Machine) -> None:
	records = grovehost_site_py_module.grovehost_site_records(orchard=machine.orchard, address=machine.address)
	assert [record.runs_grovehost_program for record in records] == [False, False, False]


# ...But Robin opens the `@Orchard` on a Mac, where Caddy answers on port 2015, so
# each address carries that port.
def test_each_grove_on_a_mac_is_listed_with_the_port_caddy_answers_on(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Mac OS")
	assert [grove["address"] for grove in machine.listed()] == [
		"http://localhost:2015",
		"http://guest-book.localhost:2015",
		"http://sandbox.localhost:2015",
	]


# write_grovehost_site_list, listed_grovehost_sites
#
# `@Sync a GroveHost Machine Entry Point` lists each `@Grove` it found in the
# `@Heirloom`, for a `@GroveHost Program` there that sees the `@Heirloom` alone...


# ...and the `@Heirloom` reads back each `@Grove` with its address, and nothing
# else of it: no folder, and no word of a password.
def test_the_heirloom_reads_back_each_grove_and_its_address(machine: _Machine) -> None:
	path = grovehost_site_py_module.write_grovehost_site_list(orchard=machine.orchard, groves=machine.listed())
	assert path == machine.heirloom / ".cache/grovehost-sites.json"
	assert grovehost_site_py_module.listed_grovehost_sites(root=machine.heirloom) == [
		{"grove": "Heirloom Grove", "address": "http://localhost"},
		{"grove": "Guest Book", "address": "http://guest-book.localhost"},
		{"grove": "Sandbox", "address": "http://sandbox.localhost"},
	]
	assert "Pages" not in path.read_text(encoding="utf-8")


# ...But no sync has listed anything there yet, and the refusal names the sync.
def test_a_grove_with_no_list_is_refused(machine: _Machine) -> None:
	with pytest.raises(ValueError, match="holds no list of the `@Grove`s of its `@Orchard`"):
		grovehost_site_py_module.listed_grovehost_sites(root=machine.heirloom)


# serve
#
# The `@Operating System` starts the reader of the pages...


# ...and hears that an install asks for its turn. The install waits until it has stopped.
def test_an_install_waits_until_the_reader_has_stopped(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed_packages,
) -> None:
	async def install_meanwhile(orchard: Path, *, changing: Callable[[], bool]) -> None:
		with (tmp_path / ".cache/packages-changing").open("a") as notice:
			fcntl.flock(notice, fcntl.LOCK_EX)
			assert changing()
		with dependency_py_module.changing_packages(tmp_path):
			pass

	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	monkeypatch.setattr(dependency_py_module, "_CHANGE_SECONDS", 0)
	monkeypatch.setattr(grovehost_machine_entry_point_py_module, "heirloom_orchard", lambda **kwargs: tmp_path)
	monkeypatch.setattr(grovehost_site_py_module, "_read_pages", install_meanwhile)
	with pytest.raises(dependency_py_module.DependencyError, match="still in use"):
		grovehost_site_py_module.serve()


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# ...while the page is saved, removed on disk, and eventually committed.
def test_the_declaration_and_the_page_change_at_different_times(machine: _Machine) -> None:
	site = _record(machine)
	grove = machine.sandbox
	page = grove / "Web/index.html"
	first = page.read_bytes()
	page.write_bytes(b"second")
	assert _page(machine, record=site) == ("index.html", first)
	version_control_py_module.commit_paths(["Web"], message="Change the page", root=grove)
	assert _page(machine, record=site) == ("index.html", b"second")
	page.unlink()
	page.parent.rmdir()
	assert _record(machine).folder == grove / "Web"
	assert _page(machine, record=site) == ("index.html", b"second")
	(grove / "Preview").mkdir()
	(grove / "Preview/index.html").write_bytes(b"preview")
	_declare(grove, folder="Preview")
	assert _record(machine).reason == "its folder `Preview` is no folder"
	version_control_py_module.commit_paths(["Preview"], message="Publish preview", root=grove)
	assert _page(machine, record=site) == ("index.html", b"second")
	assert _page(machine, record=_record(machine)) == ("index.html", b"preview")
	version_control_py_module.commit_paths(["Web"], message="Take down the old page", root=grove)
	with pytest.raises(grovehost_site_py_module._NotServed):
		_page(machine, record=site)


# ...while the declaration itself is opening. The request keeps the commit
# it started with through a later commit in the same folder.
def test_a_request_keeps_its_first_read(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	site = _record(machine)
	page = machine.sandbox / "Web/index.html"
	first = page.read_bytes()
	read = grovehost_site_py_module._declaration

	def during(*args, **kwargs):
		page.write_bytes(b"second")
		version_control_py_module.commit_paths(["Web"], message="Change during a request", root=machine.sandbox)
		return read(*args, **kwargs)

	with monkeypatch.context() as patch:
		patch.setattr(grovehost_site_py_module, "_declaration", during)
		assert _page(machine, record=site) == ("index.html", first)
	assert _page(machine, record=site) == ("index.html", b"second")


# A page already being read finishes before the reader gives up its installation.
def test_the_reader_stops_after_the_last_reply(monkeypatch: pytest.MonkeyPatch) -> None:
	reading = threading.Event()
	stopping = threading.Event()

	def page(*args, **kwargs):
		reading.set()
		assert stopping.wait(5)
		return "index.html", b"first"

	def changing() -> bool:
		if reading.is_set():
			stopping.set()
		return stopping.is_set()

	async def request(orchard: Path) -> None:
		path, server, reader, writer = await _open_page(orchard, changing=changing)
		try:
			async with asyncio.timeout(10):
				reply = await reader.read()
			assert reply.startswith(b"HTTP/1.1 200") and reply.endswith(b"first")
		finally:
			writer.close()
			stopping.set()
			await asyncio.wait_for(server, timeout=5)
		assert not path.exists()

	monkeypatch.setattr(grovehost_site_py_module, "_page", page)
	# Socket paths have a small limit even when the test folder is long.
	with tempfile.TemporaryDirectory(dir="/tmp") as folder:
		asyncio.run(request(Path(folder)))


# ...But one visitor stops halfway down a long page. An install still gets its turn.
def test_a_visitor_who_stops_reading_holds_up_no_change_of_packages(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(grovehost_program_py_module, "STOP_SECONDS", 0.1)
	monkeypatch.setattr(grovehost_site_py_module, "_page", lambda *args, **kwargs: ("index.html", b"x" * 20_000_000))

	async def stop_reading(orchard: Path) -> None:
		change = asyncio.Event()
		path, server, reader, writer = await _open_page(orchard, changing=change.is_set)
		try:
			async with asyncio.timeout(10):
				assert (await reader.readline()).startswith(b"HTTP/1.1 200")
		finally:
			change.set()
			await asyncio.wait_for(server, timeout=5)
			writer.close()
		assert not path.exists()

	with tempfile.TemporaryDirectory(dir="/tmp") as folder:
		asyncio.run(stop_reading(Path(folder)))


def test_the_placeholder_uses_the_heirlooms_commit(machine: _Machine) -> None:
	_declare(machine.sandbox)
	site = _record(machine)
	page = machine.page / "index.html"
	first = page.read_bytes()
	page.write_bytes(b"new")
	assert _page(machine, record=site) == ("index.html", first)
	version_control_py_module.commit_paths([str(page.relative_to(machine.heirloom))], message="Change the placeholder", root=machine.heirloom)
	assert _page(machine, record=site) == ("index.html", b"new")


def test_links_and_hidden_names_belong_to_the_page_commit(machine: _Machine) -> None:
	folder = machine.sandbox / "Web"
	site = _record(machine)
	(folder / "new").mkdir()
	(folder / "new/page.html").write_bytes(b"linked")
	(folder / "new/index.html").write_bytes(b"nested")
	(folder / ".notes").write_bytes(b"hidden")
	(folder / ".drafts").mkdir()
	(folder / ".drafts/note").write_bytes(b"hidden")
	(folder / "current").symlink_to("new")
	(folder / "latest").symlink_to("current/page.html")
	(folder / "absolute").symlink_to(folder / "latest")
	(folder / "notes").symlink_to(".notes")
	version_control_py_module.commit_paths(["Web"], message="Keep the links", root=machine.sandbox)
	(folder / "current").unlink()
	(folder / "current").symlink_to("../elsewhere")
	assert _record(machine).reason is None
	assert _page(machine, record=site, path="/absolute") == ("new/page.html", b"linked")
	assert _page(machine, record=site, path="/current/") == ("new/index.html", b"nested")
	for path in ("/.notes", "/notes", "/.drafts/note", "/new/page.html/", "/nowhere"):
		assert _page(machine, record=site, path=path) is None
	version_control_py_module.commit_paths(["Web"], message="A link leaves the folder", root=machine.sandbox)
	assert "leaves it" in _record(machine).reason
	with pytest.raises(grovehost_site_py_module._NotServed):
		_page(machine, record=site)
	(folder / "current").unlink()
	(folder / "current").symlink_to("new")
	assert "leaves it" in _record(machine).reason
	version_control_py_module.commit_paths(["Web"], message="Repair the link", root=machine.sandbox)
	assert _page(machine, record=site, path="/latest") == ("new/page.html", b"linked")


def test_the_saved_folder_itself_cannot_redirect_the_page(machine: _Machine) -> None:
	site = _record(machine)
	folder = machine.sandbox / "Web"
	first = (folder / "index.html").read_bytes()
	folder.rename(machine.sandbox / "draft")
	folder.symlink_to(machine.guest_book / "Pages")
	assert _record(machine).folder == folder
	assert _page(machine, record=site) == ("index.html", first)


# The reader receives a source chosen by Caddy. The path is the only part
# the browser supplies.
def test_the_page_in_a_browser(machine: _Machine) -> None:
	grove = machine.sandbox
	(grove / "Web/Notes").mkdir()
	(grove / "Web/Notes/index.html").write_text("notes")
	(grove / "Web/assets.bin").write_bytes(b"\x00\xff\n\x03")
	(grove / "Web/.private").write_text("hidden")
	version_control_py_module.commit_paths(["Web"], root=grove, message="Publish the notes")
	client = TestClient(grovehost_site_py_module._app(machine.orchard))
	assert client.get("/").status_code == 404
	client.headers["X-GroveHost-Source"] = _record(machine).page_source
	page = client.get("/")
	assert page.content == (grove / "Web/index.html").read_bytes()
	assert page.headers["content-type"].startswith("text/html")
	head = client.head("/")
	assert not head.content and int(head.headers["Content-Length"]) == len(page.content)
	held = {"If-None-Match": page.headers["etag"]}
	assert client.get("/", headers=held).status_code == 304
	assert client.post("/").status_code == 405
	assert client.get("/missing").status_code == 404
	assert client.get("/.private").status_code == 404
	assert client.get("/%2e%2e/.env").status_code == 404
	assert client.get("/index.html/").status_code == 404
	redirect = client.get("/Notes?lang=es", follow_redirects=False)
	assert redirect.status_code == 308 and redirect.headers["location"] == "/Notes/?lang=es"
	assert client.get("/Notes/").content == b"notes"
	part = client.get("/assets.bin", headers={"Range": "bytes=1-2"})
	assert (part.status_code, part.content, part.headers["Content-Range"]) == (206, b"\xff\n", "bytes 1-2/4")
	assert client.get("/assets.bin", headers={"Range": "bytes=9-"}).status_code == 416
	(grove / "Web/index.html").write_bytes(b"new")
	assert client.get("/", headers=held).status_code == 304
	version_control_py_module.commit_paths(["Web"], root=grove, message="Publish the change")
	assert client.get("/", headers=held).content == b"new"


def test_an_unknown_source_never_chooses_another_folder(machine: _Machine) -> None:
	client = TestClient(grovehost_site_py_module._app(machine.orchard))
	private = artifact_history_py_module.snapshot(root=machine.sandbox).commit
	for source in ("", "root.HEAD", "../Sandbox", "2e2e." + private, "2f." + private, "nothex." + private):
		assert client.get("/", headers={"X-GroveHost-Source": source}).status_code == 404


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None. `@GroveHost Site Py Module` makes room for no other `@Concept`: each
# one its code names, it is built from.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# The `@Machine` of the Scenario runs Ubuntu, whatever the tests themselves run on.
@pytest.fixture(autouse=True)
def on_ubuntu(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")


# The password Robin wrote for Guest Book.
_PASSWORD = "made-up-pass"

# `@GroveHost Site`, as its path from the `@Grove` `@Folder - Root`. Each
# `@Grove` holds its declaration there, and the `@Heirloom` its copy of the page.
_CONCEPT = Path(grovehost_site_py_module.__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)


# The `@Machine` Robin works on: the home folder and the `@Orchard` in it. A test changes
# one `@Grove`, then reads the list.
@dataclass
class _Machine:
	home: Path
	orchard: Path
	address: str = "localhost"

	@property
	def heirloom(self) -> Path:
		return orchard_py_module.heirloom_folder(self.orchard)

	@property
	def sandbox(self) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / "Sandbox"

	@property
	def guest_book(self) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / "Guest Book"

	@property
	def page(self) -> Path:
		return self.heirloom / _CONCEPT / "Assets"

	def listed(self) -> list[dict]:
		return grovehost_site_py_module.grovehost_sites(orchard=self.orchard, address=self.address)


# The `@Machine` as the Scenario tells it. Under a temporary folder that
# itself sits under a dot-folder, no `@Grove` of it could be served, and there
# is no such `@Machine` to stage.
@pytest.fixture
def machine(tmp_path: Path, stage_committed_orchard) -> _Machine:
	if any(part.startswith(".") for part in tmp_path.parts):
		pytest.skip(f"the temporary folder sits under a dot-folder: {tmp_path}")
	home = tmp_path / "home/robin"
	staged = _Machine(home=home, orchard=home / "Orchard")
	stage_committed_orchard(staged.orchard, ("Guest Book", "Sandbox"))
	staged.page.mkdir(parents=True)
	(staged.page / "index.html").write_text("<h1>This <code>@Grove</code> has nothing to show yet.</h1>\n", encoding="utf-8")
	(staged.sandbox / "Web").mkdir()
	(staged.sandbox / "Web/index.html").write_text("<h1>Sandbox</h1>\n", encoding="utf-8")
	_declare(staged.sandbox, folder="Web")
	(staged.guest_book / "Pages").mkdir()
	(staged.guest_book / "Pages/index.html").write_text("<h1>Guest Book</h1>\n", encoding="utf-8")
	_declare(staged.guest_book, folder="Pages", password=True)
	for grove, folder in ((staged.heirloom, staged.page), (staged.sandbox, staged.sandbox / "Web"), (staged.guest_book, staged.guest_book / "Pages")):
		version_control_py_module.commit_paths([folder.relative_to(grove).as_posix()], root=grove, message="Publish the pages")
	(staged.guest_book / ".env").write_text(f"GROVEHOST_SITE_PASSWORD={_PASSWORD}\n", encoding="utf-8")
	(staged.guest_book / ".env").chmod(0o600)
	return staged


# The reader behind its socket, once one visitor has asked for a page.
async def _open_page(
	orchard: Path, *, changing: Callable[[], bool],
) -> tuple[Path, asyncio.Task[None], asyncio.StreamReader, asyncio.StreamWriter]:
	path = orchard_py_module.heirloom_folder(orchard) / grovehost_machine_entry_point_py_module.SITE_SOCKET
	path.parent.mkdir(parents=True)
	server = asyncio.create_task(grovehost_site_py_module._read_pages(orchard, changing=changing))
	async with asyncio.timeout(10):
		while True:
			try:
				reader, writer = await asyncio.open_unix_connection(path)
				break
			except (FileNotFoundError, ConnectionRefusedError):
				if server.done():
					await server
					pytest.fail("The reader stopped before opening the socket")
				await asyncio.sleep(0.01)
	writer.write(b"GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
	return path, server, reader, writer


def _record(machine: _Machine) -> grovehost_site_py_module.GroveHostSiteRecord:
	records = grovehost_site_py_module.grovehost_site_records(orchard=machine.orchard, address=machine.address)
	return next(record for record in records if record.grove == machine.sandbox)


def _page(machine: _Machine, *, record: grovehost_site_py_module.GroveHostSiteRecord, path: str = "/") -> tuple[str, bytes] | None:
	return grovehost_site_py_module._page(machine.orchard, source=record.page_source, path=path)


# The same `@Orchard` on the `@Remote Machine` Robin rents, whose
# `@GroveHost Machine Entry Point Artifact` names the domain.
def _rent(machine: _Machine) -> None:
	machine.address = "robins-orchard.example"


# The whole `@Orchard` moved into a dot-folder of the home folder.
def _hide(machine: _Machine) -> None:
	hidden = machine.home / ".orchards"
	hidden.mkdir()
	machine.orchard = machine.orchard.rename(hidden / "Orchard")


# One more `@Grove` in the `@Orchard`, which declares nothing.
def _plant(machine: _Machine, *, name: str) -> Path:
	grove = orchard_py_module.groves_folder(machine.orchard) / name
	grove.mkdir()
	for marker in orchard_py_module.GROVE_MARKERS:
		(grove / marker).write_text("", encoding="utf-8")
	return grove


# Where a `@Grove` holds its declaration: the path it has in this `@Grove`.
def _declaration(grove: Path) -> Path:
	return grove / _CONCEPT / "Artifacts/GroveHost Site Artifact/GroveHost Site Artifact.mdai"


# The declaration of a `@Grove`, written as the template shapes it.
def _declare(grove: Path, *, folder: str | None = None, password: bool = False) -> None:
	sections = []
	if folder is not None:
		sections.append(f"\n## Folder\n\n{folder}\n")
	if password:
		sections.append("\n## Password Asked\n")
	path = _declaration(grove)
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text("# GroveHost Site Artifact\n\n---\n" + "\n---\n".join(sections), encoding="utf-8")
	artifact_history_py_module.commit_paths([path.relative_to(grove).as_posix()], root=grove, message="Set up a site")


# The `@Artifact History` of a `@Grove`, left naming a commit it does not hold.
def _break_history(grove: Path) -> None:
	history = artifact_history_py_module.history_folder(root=grove)
	branch = (history / "HEAD").read_text(encoding="utf-8").removeprefix("ref: ").strip()
	(history / branch).write_text("1" * 40 + "\n", encoding="utf-8")


# One `@Grove` of a list, by its name.
def _grove(groves: list[dict], *, name: str) -> dict:
	return next(grove for grove in groves if grove["grove"] == name)


# Each file under a folder, by its path from that folder, with what it holds.
# A file that is not text is held as its bytes read loosely.
def _texts(folder: Path) -> dict[str, str]:
	return {
		path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8", errors="replace")
		for path in sorted(folder.rglob("*"))
		if path.is_file()
	}


# Each `@Grove` gives both of its declarations from one private commit of its
# own. A commit Sandbox makes while it is read reaches only the next read, and
# a draft port in Guest Book reaches neither.
def test_site_and_program_use_one_version_per_grove(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	grovehost_program_py_module.write_declaration(machine.sandbox, service="serve_sandbox_py_service", arguments=(), port=18101)
	draft = grovehost_program_py_module.write_declaration(machine.guest_book, service="serve_guest_book_py_service", arguments=(), port=18100)
	draft.write_text(draft.read_text(encoding="utf-8").replace("18100", "18125"), encoding="utf-8")
	read = grovehost_program_py_module.declared_grovehost_program

	def read_then_change(grove: Path):
		program = read(grove)
		if grove == machine.sandbox:
			grovehost_program_py_module.write_declaration(grove, service="serve_preview_py_service", arguments=(), port=18102)
			_declare(grove, folder="Preview")
		return program

	def both(listed: list[dict], *, name: str) -> tuple:
		grove = _grove(listed, name=name)
		return grove["folder"], grove["service"], grove["port"], grove["grovehost_program_reason"]

	(machine.sandbox / "Preview").mkdir()
	(machine.sandbox / "Preview/index.html").write_text("preview")
	version_control_py_module.commit_paths(["Preview"], root=machine.sandbox, message="Publish the preview")
	with monkeypatch.context() as patch:
		patch.setattr(grovehost_program_py_module, "declared_grovehost_program", read_then_change)
		first = machine.listed()
	assert both(first, name="Sandbox") == (str(machine.sandbox / "Web"), "serve_sandbox_py_service", 18101, None)
	assert both(first, name="Guest Book") == (str(machine.guest_book / "Pages"), "serve_guest_book_py_service", 18100, None)
	second = machine.listed()
	assert both(second, name="Sandbox") == (str(machine.sandbox / "Preview"), "serve_preview_py_service", 18102, None)
	assert both(second, name="Guest Book") == both(first, name="Guest Book")
