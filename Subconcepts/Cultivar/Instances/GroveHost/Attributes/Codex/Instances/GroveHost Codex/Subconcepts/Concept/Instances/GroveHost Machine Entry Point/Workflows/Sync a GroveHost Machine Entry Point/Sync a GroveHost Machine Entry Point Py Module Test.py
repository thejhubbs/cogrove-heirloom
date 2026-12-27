import json
import os
import shutil
import stat
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import py_bootstrap

import commit_a_writeset_py_script
import grove_version_control_py_module
import grovehost_program_py_module
import grovehost_machine_entry_point_py_module
import grovehost_site_py_module
import operating_system_py_module
import artifact_history_py_module
import orchard_py_module
import version_control_py_module
import version_control_repository_py_module
import sync_a_grovehost_machine_entry_point_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Robin keeps an `@Orchard` on their `@Machine - Local`, inside their home folder, with
# its entry point installed. Three `@Grove`s sit in it. The `@Heirloom` declares
# nothing, and holds the page GroveHost ships. Sandbox declares its folder
# `Web`, which anyone opens. Guest Book declares its folder `Pages` and asks
# for a password, which Robin wrote into its `.env`.
#
# Each test starts there. Most change one `@Grove`, then run
# `@Sync a GroveHost Machine Entry Point` and read what landed in the
# `@GroveHost Machine Entry Point - Site Config - Folder`. What
# `@GroveHost Site Py Module` reads of each `@Grove` is tested beside it.
# Robin later rents a `@Remote Machine` for the same `@Orchard`, under `robins-orchard.example`.
#
# The `@GroveHost Site` of Guest Book comes to take what each `@Visitor` writes, so the
# `@Grove` runs a `@GroveHost Program`, `serve_guest_book_py_service`, which it
# declares on port 18100.
# Sandbox tries one too.
#
# The `@Machine` is plain folders under a temporary one. No test runs `caddy`,
# `systemctl`, asks a real `@Grove` for its check, or opens a
# socket: Staging, at the foot of this file, says what each `@Command - Run`
# prints and what each address and each port answers.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# `@Sync a GroveHost Machine Entry Point` has run: each `@Grove` has its
# `@GroveHost Machine Entry Point - Site Config`, Caddy took them up, and each address answers.
def test_a_sync_lands_a_grovehost_machine_entry_point_site_config_for_each_grove(machine: _Machine) -> None:
	report = machine.sync()
	assert report["ok"] is True
	assert sorted(_texts(machine.grovehost_machine_entry_point_site_config_folder)) == ["guest-book.caddy", "heirloom.root.caddy", "sandbox.caddy"]
	assert [(grove["grove"], grove["served"], grove["answered"]) for grove in report["groves"]] == [
		("Heirloom Grove", True, True),
		("Guest Book", True, True),
		("Sandbox", True, True),
	]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# sync_grovehost_machine_entry_point
#
# Robin's `@Agent` runs `@Sync a GroveHost Machine Entry Point`...


# ...after setup chose a new folder for Sandbox, whose private save failed. The
# sync keeps serving the folder last committed until the retry succeeds.
def test_a_sync_waits_for_the_retry_of_a_failed_save(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	# Give the temporary Grove the two shared declarations that a real submission reads.
	shared = []
	for module, name in (
		(commit_a_writeset_py_script, "Commit a Writeset.mdai"), (artifact_history_py_module, "Artifact History.mdai"),
	):
		source = Path(module.__file__).resolve().with_name(name)
		rel = source.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
		(machine.sandbox / rel).parent.mkdir(parents=True, exist_ok=True)
		shutil.copyfile(source, machine.sandbox / rel)
		shared.append(rel.as_posix())
	version_control_py_module.commit_paths(shared, root=machine.sandbox, message="Provide the private save")
	path = _declaration(machine.sandbox)
	private = path.relative_to(machine.sandbox).as_posix()
	(machine.sandbox / "Preview").mkdir()
	(machine.sandbox / "Preview/index.html").write_text("preview")
	version_control_py_module.commit_paths(["Preview"], root=machine.sandbox, message="Publish the preview")
	path.write_text(path.read_text(encoding="utf-8").replace("Web", "Preview"), encoding="utf-8")

	def submit() -> dict:
		with monkeypatch.context() as patch:
			patch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", machine.sandbox)
			result = grove_version_control_py_module.commit(paths=[private], message="Choose a site folder")
		return result["artifact_history"]

	def refuse(*args, **kwargs):
		raise RuntimeError("Cannot write separate history")

	with monkeypatch.context() as patch:
		patch.setattr(artifact_history_py_module, "commit_paths", refuse)
		failed = submit()
	assert private in failed["error"] and "committed" not in failed
	waiting = machine.sync()
	assert waiting["ok"] and _grove(waiting["groves"], name="Sandbox")["folder"] == str(machine.sandbox / "Web")
	config = _texts(machine.grovehost_machine_entry_point_site_config_folder)["sandbox.caddy"]
	first = _source(machine.sandbox)
	assert first in config and "Preview" not in config
	saved = submit()
	assert saved["paths"] == [private] and saved["committed"]
	path.unlink()
	applied = machine.sync()
	assert applied["ok"] and applied["written"] == ["sandbox.caddy"]
	config = _texts(machine.grovehost_machine_entry_point_site_config_folder)["sandbox.caddy"]
	assert _source(machine.sandbox) in config and first not in config
	assert _grove(applied["groves"], name="Sandbox")["folder"] == str(machine.sandbox / "Preview")


# ...and the `@GroveHost Machine Entry Point - Site Config` of Sandbox serves its folder at its
# name, over plain HTTP, with its dotfiles hidden.
def test_the_file_of_a_local_grove(machine: _Machine) -> None:
	machine.sync()
	assert (machine.grovehost_machine_entry_point_site_config_folder / "sandbox.caddy").read_text(encoding="utf-8") == (
		"http://sandbox.localhost {\n"
		f'\treverse_proxy "unix/{machine.heirloom}/.cache/grovehost-site.sock" {{\n'
		"\t\theader_up -Authorization\n"
		f"\t\theader_up X-GroveHost-Source {_source(machine.sandbox)}\n"
		"\t}\n"
		"}\n"
	)


#     ...And the `@GroveHost Machine Entry Point - Site Config` of Guest Book asks for the
#        password first, under the `@Grove`'s own name, and holds the
#        hash Caddy gave.
def test_the_file_of_a_local_grove_that_asks_for_a_password(machine: _Machine) -> None:
	machine.sync()
	assert (machine.grovehost_machine_entry_point_site_config_folder / "guest-book.caddy").read_text(encoding="utf-8") == (
		"http://guest-book.localhost {\n"
		"\tbasic_auth {\n"
		f"\t\tguest-book {_HASH}\n"
		"\t}\n"
		f'\treverse_proxy "unix/{machine.heirloom}/.cache/grovehost-site.sock" {{\n'
		"\t\theader_up -Authorization\n"
		f"\t\theader_up X-GroveHost-Source {_source(machine.guest_book)}\n"
		"\t}\n"
		"}\n"
	)


#     ...And the `@GroveHost Machine Entry Point - Site Config` of the `@Heirloom` serves the
#        page it ships, from the `@Heirloom`'s own copy.
def test_a_grove_that_declares_no_folder_shows_the_page_it_ships(machine: _Machine) -> None:
	machine.sync()
	assert "\theader_up X-GroveHost-Source placeholder\n" in (machine.grovehost_machine_entry_point_site_config_folder / "heirloom.root.caddy").read_text(encoding="utf-8")


#     ...And where the `@GroveHost Machine Entry Point - Address` is a domain, a
#        `@GroveHost Machine Entry Point - Site Config` opens at the hostname of the
#        `@Grove` alone, which Caddy takes as HTTPS and gets a certificate for.
def test_the_file_of_a_remote_grove(machine: _Machine) -> None:
	_rent(machine)
	machine.sync()
	assert (machine.grovehost_machine_entry_point_site_config_folder / "sandbox.caddy").read_text(encoding="utf-8") == (
		"sandbox.robins-orchard.example {\n"
		f'\treverse_proxy "unix/{machine.heirloom}/.cache/grovehost-site.sock" {{\n'
		"\t\theader_up -Authorization\n"
		f"\t\theader_up X-GroveHost-Source {_source(machine.sandbox)}\n"
		"\t}\n"
		"}\n"
	)
	assert (machine.grovehost_machine_entry_point_site_config_folder / "guest-book.caddy").read_text(encoding="utf-8").startswith(
		f"guest-book.robins-orchard.example {{\n\tbasic_auth {{\n\t\tguest-book {_HASH}\n\t}}\n"
	)


#     ...And the password reached Caddy on its standard input, with the
#        line's end Caddy reads up to. It is in no `@Command - Line`, no file
#        under Caddy's folder, and no part of the report.
def test_the_password_goes_to_caddy_on_standard_input_alone(machine: _Machine) -> None:
	report = machine.sync()
	assert [given for argv, given in machine.ran if argv[:2] == ["caddy", "hash-password"]] == [f"{_PASSWORD}\n"]
	assert all(given is None for argv, given in machine.ran if argv[:2] != ["caddy", "hash-password"])
	assert _PASSWORD not in json.dumps([argv for argv, _ in machine.ran])
	assert _PASSWORD not in json.dumps(_texts(machine.config_folder))
	assert _PASSWORD not in json.dumps(report)


#     ...And Caddy read the whole new set before any of it landed: the main
#        config and the `@GroveHost Machine Entry Point - Site Config` of each `@Grove`,
#        in a folder made for the check and gone after it. The old
#        `@GroveHost Machine Entry Point - Site Config` of Sandbox was still in place while
#        Caddy read. Caddy was reloaded once each had landed, from its own
#        main config.
def test_the_new_set_is_read_by_caddy_before_any_of_it_lands(machine: _Machine) -> None:
	(machine.grovehost_machine_entry_point_site_config_folder / "sandbox.caddy").write_text("http://sandbox.localhost {\n}\n", encoding="utf-8")
	before = _texts(machine.grovehost_machine_entry_point_site_config_folder)
	machine.sync()
	assert machine.grovehost_machine_entry_point_site_config_folder_while_read == before
	assert machine.read_by_caddy == {
		"Caddyfile": grovehost_machine_entry_point_py_module.main_config("localhost"),
		**{f"sites/{name}": text for name, text in _texts(machine.grovehost_machine_entry_point_site_config_folder).items()},
	}
	validate, probe, reload = [argv for argv, _ in machine.ran[-3:]]
	assert probe[:3] == ["caddy", "reload", "--config"] and not Path(probe[3]).exists()
	assert "bind 127.0.0.1" in machine.probe and "X-GroveHost-Source placeholder" in machine.probe
	assert validate[:3] == ["caddy", "validate", "--config"]
	assert not Path(validate[3]).exists()
	assert reload == ["caddy", "reload", "--config", str(machine.config_folder / "Caddyfile")]


#     ...And each `@GroveHost Machine Entry Point - Site Config` is readable by every user, the
#        service's account among them, though Robin's shell makes each new
#        file their own alone.
def test_a_grovehost_machine_entry_point_site_config_is_open_to_the_services_account(machine: _Machine) -> None:
	shell = os.umask(0o077)
	try:
		machine.sync()
	finally:
		os.umask(shell)
	assert {stat.S_IMODE(path.stat().st_mode) for path in machine.grovehost_machine_entry_point_site_config_folder.iterdir()} == {0o644}


@pytest.mark.parametrize("remote", [False, True])
def test_two_copies_of_heirloom_keep_distinct_sites(machine: _Machine, remote: bool) -> None:
	if remote:
		_rent(machine)
	working = _plant(machine, name=machine.heirloom.name)
	(working / "Preview").mkdir()
	(working / "Preview/index.html").write_text("preview")
	version_control_py_module.commit_paths(["Preview"], root=working, message="Publish the preview")
	_declare(working, folder="Preview")
	machine.statuses["heirloom-grove"] = 200
	report = machine.sync()
	assert report["ok"]
	configs = _texts(machine.grovehost_machine_entry_point_site_config_folder)
	prefix = "" if remote else "http://"
	assert configs["heirloom.root.caddy"].startswith(f"{prefix}{machine.address} {{")
	assert configs["heirloom-grove.caddy"].startswith(f"{prefix}heirloom-grove.{machine.address} {{")
	assert _source(working) in configs["heirloom-grove.caddy"]
	assert "X-GroveHost-Source placeholder" in configs["heirloom.root.caddy"]
	scheme = "https" if remote else "http"
	assert [(g["root"], g["address"]) for g in report["groves"] if g["grove"] == working.name] == [
		(str(machine.heirloom), f"{scheme}://{machine.address}"),
		(str(working), f"{scheme}://heirloom-grove.{machine.address}"),
	]


#     ...And each address was asked for at the address of the `@Machine` itself, by
#        the hostname of the `@Grove`. A page answers with 200, and Guest Book
#        answers by asking for its password.
def test_at_localhost_a_grove_is_asked_for_at_the_address_of_the_machine(machine: _Machine) -> None:
	report = machine.sync()
	assert machine.asked == [
		("http://127.0.0.1/", "localhost"),
		("http://127.0.0.1/", "guest-book.localhost"),
		("http://127.0.0.1/", "sandbox.localhost"),
	]
	assert [(grove["status"], grove["answered"]) for grove in report["groves"]] == [
		(200, True),
		(401, True),
		(200, True),
	]


#     ...And on a Mac, where Caddy answers on port 2015, each `@Grove` is asked for
#        on that port, and listed with it.
def test_on_a_mac_a_grove_is_asked_for_on_the_port_caddy_answers_on(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	_move_to_a_mac(machine, monkeypatch=monkeypatch)
	report = machine.sync()
	assert machine.asked == [
		("http://127.0.0.1:2015/", "localhost"),
		("http://127.0.0.1:2015/", "guest-book.localhost"),
		("http://127.0.0.1:2015/", "sandbox.localhost"),
	]
	assert [(grove["address"], grove["answered"]) for grove in report["groves"]] == [
		("http://localhost:2015", True),
		("http://guest-book.localhost:2015", True),
		("http://sandbox.localhost:2015", True),
	]


#     ...And where the `@GroveHost Machine Entry Point - Address` is a domain, each
#        address is asked for over HTTPS, by its own name. Sandbox was added a moment ago and still waits on its
#        certificate: it is served, and has not answered yet.
def test_a_remote_grove_is_asked_for_over_https(machine: _Machine) -> None:
	_rent(machine)
	machine.statuses["sandbox"] = None
	report = machine.sync()
	assert machine.asked == [
		("https://robins-orchard.example/", None),
		("https://guest-book.robins-orchard.example/", None),
		("https://sandbox.robins-orchard.example/", None),
	]
	sandbox = _grove(report["groves"], name="Sandbox")
	assert (sandbox["served"], sandbox["status"], sandbox["answered"]) == (True, None, False)


#     ...But a listener unable to start the selected service does not
#        count as an answer from that service.
def test_a_running_listener_can_still_have_no_server(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	machine.unavailable.add(18100)
	book = _grove(machine.sync()["groves"], name="Guest Book")
	assert book["running"] and not book["port_answered"]


#     ...And a second sync, with nothing changed, writes no
#        `@GroveHost Machine Entry Point - Site Config` and still has Caddy take up what is
#        there.
def test_a_sync_with_nothing_new_writes_nothing(machine: _Machine) -> None:
	first = machine.sync()
	second = machine.sync()
	assert first["written"] == ["guest-book.caddy", "heirloom.root.caddy", "sandbox.caddy"]
	assert (second["ok"], second["written"], second["removed"]) == (True, [], [])
	assert machine.ran[-1][0][:2] == ["caddy", "reload"]


#     ...And the `@GroveHost Machine Entry Point - Site Config` of Old Shed, which Robin
#        deleted last week, is removed. A note Robin left in the
#        `@GroveHost Machine Entry Point - Site Config - Folder` is no
#        `@GroveHost Machine Entry Point - Site Config`, and stays.
def test_the_file_of_a_grove_no_longer_there_is_removed(machine: _Machine) -> None:
	(machine.grovehost_machine_entry_point_site_config_folder / "old-shed.caddy").write_text("http://old-shed.localhost {\n}\n", encoding="utf-8")
	(machine.grovehost_machine_entry_point_site_config_folder / "notes.txt").write_text("the sync writes this folder\n", encoding="utf-8")
	report = machine.sync()
	assert report["removed"] == ["old-shed.caddy"]
	assert sorted(_texts(machine.grovehost_machine_entry_point_site_config_folder)) == ["guest-book.caddy", "heirloom.root.caddy", "notes.txt", "sandbox.caddy"]


# ...But Sandbox's folder is gone since the last sync. Its
# `@GroveHost Machine Entry Point - Site Config` is removed, it is not asked for, and each other
# `@Grove` is synced all the same.
def test_a_grove_that_is_not_served_stops_no_other(machine: _Machine) -> None:
	machine.sync()
	_declare(machine.sandbox, folder="Missing")
	report = machine.sync()
	assert (report["ok"], report["removed"]) == (True, ["sandbox.caddy"])
	assert sorted(_texts(machine.grovehost_machine_entry_point_site_config_folder)) == ["guest-book.caddy", "heirloom.root.caddy"]
	sandbox = _grove(report["groves"], name="Sandbox")
	assert (sandbox["served"], sandbox["status"], sandbox["answered"]) == (False, None, False)
	assert ("http://127.0.0.1/", "sandbox.localhost") not in machine.asked[3:]


#     ...Or Sandbox's `@Artifact History` cannot be read since the last sync.
#        Sandbox is not served and gives the error, and Guest Book keeps its
#        `@GroveHost Machine Entry Point - Site Config` and its `@GroveHost Program`.
def test_a_grove_whose_private_history_cannot_be_read_stops_no_other(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	machine.sync()
	_break_history(machine.sandbox)
	report = machine.sync()
	assert (report["ok"], report["removed"]) == (True, ["sandbox.caddy"])
	assert sorted(_texts(machine.grovehost_machine_entry_point_site_config_folder)) == ["guest-book.caddy", "heirloom.root.caddy"]
	sandbox = _grove(report["groves"], name="Sandbox")
	assert (sandbox["served"], sandbox["answered"]) == (False, False)
	assert "Could not read the separate history" in sandbox["reason"]
	guest_book = _grove(report["groves"], name="Guest Book")
	assert (guest_book["served"], guest_book["answered"], guest_book["port"], guest_book["running"]) == (True, True, 18100, True)


# ...But the `@Orchard` has been moved under a dot-folder since the last sync.
# No `@Grove` is served, so each `@GroveHost Machine Entry Point - Site Config` is removed,
# no address is asked for, and no password is hashed.
def test_a_sync_of_an_orchard_under_a_dot_folder_removes_each_file(machine: _Machine) -> None:
	machine.sync()
	_hide(machine)
	done = len(machine.ran)
	report = machine.sync()
	assert (report["ok"], report["written"]) == (True, [])
	assert report["removed"] == ["guest-book.caddy", "heirloom.root.caddy", "sandbox.caddy"]
	assert _texts(machine.grovehost_machine_entry_point_site_config_folder) == {}
	assert [grove["answered"] for grove in report["groves"]] == [False, False, False]
	assert len(machine.asked) == 3
	assert ["caddy", "hash-password"] not in [argv[:2] for argv, _ in machine.ran[done:]]


# ...But Caddy gives no hash for Guest Book's password. Guest Book is not
# served, and Sandbox and the `@Heirloom` are.
def test_a_password_caddy_does_not_hash_leaves_its_grove_unserved(machine: _Machine) -> None:
	machine.answers["caddy hash-password"] = (1, "", '{"level":"error","msg":"plaintext is required"}')
	report = machine.sync()
	guest_book = _grove(report["groves"], name="Guest Book")
	assert (guest_book["served"], guest_book["reason"], guest_book["folder"]) == (False, "Caddy gave no hash of its password", None)
	assert (report["ok"], sorted(_texts(machine.grovehost_machine_entry_point_site_config_folder))) == (True, ["heirloom.root.caddy", "sandbox.caddy"])


# ...But Caddy refuses the new set. The `@GroveHost Machine Entry Point - Site Config - Folder`
# is as it was, Caddy is not reloaded, and the report carries Caddy's own word.
def test_a_set_caddy_refuses_changes_nothing(machine: _Machine) -> None:
	(machine.grovehost_machine_entry_point_site_config_folder / "sandbox.caddy").write_text("http://sandbox.localhost {\n}\n", encoding="utf-8")
	before = _texts(machine.grovehost_machine_entry_point_site_config_folder)
	said = "Error: adapting config using caddyfile: sites/sandbox.caddy:2: unrecognized directive: rot"
	machine.answers["caddy validate"] = (1, "", f'{{"level":"info","msg":"using config from file"}}\n{said}\n')
	report = machine.sync()
	assert _texts(machine.grovehost_machine_entry_point_site_config_folder) == before
	assert machine.ran[-1][0][:2] == ["caddy", "validate"]
	assert (report["ok"], report["written"], report["removed"]) == (False, [], [])
	assert report["detail"].endswith(f"is as it was: {said}")


# ...But Caddy does not take up the `@GroveHost Machine Entry Point - Site Config` of any
# `@Grove`, since its service stopped a moment ago. Each has landed,
# and the report says the reload is what failed.
def test_a_reload_that_fails_is_reported(machine: _Machine) -> None:
	machine.answers["caddy reload"] = (1, "", "Error: sending configuration to instance: connection refused\n")
	report = machine.sync()
	assert report["ok"] is False
	assert report["detail"].endswith("Caddy did not reload: Error: sending configuration to instance: connection refused")
	assert sorted(_texts(machine.grovehost_machine_entry_point_site_config_folder)) == ["guest-book.caddy", "heirloom.root.caddy", "sandbox.caddy"]


# ...But an address does not answer as its `@Grove` should.
#
#     ...Because the page is not found there.
#     ...Because nothing answers at all.
#     ...Because Guest Book's page opens without its password being asked.
#     ...Because Sandbox, which asks for none, is asked for one.
@pytest.mark.parametrize(
	("grove", "name", "status"),
	[
		("Sandbox", "sandbox", 404),
		("Sandbox", "sandbox", None),
		("Guest Book", "guest-book", 200),
		("Sandbox", "sandbox", 401),
	],
)
def test_an_address_that_answers_otherwise_has_not_answered(
	machine: _Machine, grove: str, name: str, status: int | None
) -> None:
	machine.statuses[name] = status
	asked = _grove(machine.sync()["groves"], name=grove)
	assert (asked["served"], asked["status"], asked["answered"]) == (True, status, False)


# ...and Guest Book runs its `@GroveHost Program` by now. Its
# `@GroveHost Machine Entry Point - Site Config` asks for the password first, passes each request
# under `/api/` to the port of that `@GroveHost Program`, and serves its folder
# for every other.
def test_the_file_of_a_grove_that_runs_a_grovehost_program(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	machine.sync()
	assert (machine.grovehost_machine_entry_point_site_config_folder / "guest-book.caddy").read_text(encoding="utf-8") == (
		"http://guest-book.localhost {\n"
		"\tbasic_auth {\n"
		f"\t\tguest-book {_HASH}\n"
		"\t}\n"
		"\thandle /api/* {\n"
		"\t\treverse_proxy 127.0.0.1:18100 {\n"
		"\t\t\ttransport http {\n"
		"\t\t\t\tkeepalive off\n"
		"\t\t\t}\n"
		"\t\t}\n"
		"\t}\n"
		"\thandle {\n"
		f'\t\treverse_proxy "unix/{machine.heirloom}/.cache/grovehost-site.sock" {{\n'
		"\t\t\theader_up -Authorization\n"
		f"\t\t\theader_up X-GroveHost-Source {_source(machine.guest_book)}\n"
		"\t\t}\n"
		"\t}\n"
		"}\n"
	)


#     ...And its `@GroveHost Program` is started through the template once each
#        `@GroveHost Machine Entry Point - Site Config` has landed. The words it
#        is started with land in the `@Grove`, ending in the port, and the
#        `@Heirloom` lists it for the boot service. The report says it runs,
#        its port answered, and the `@Heirloom` holds the list of each
#        `@Grove` with its address, for a `@GroveHost Program` there.
def test_the_grovehost_program_of_a_grove_is_started(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	report = machine.sync()
	assert (machine.guest_book / ".cache/grovehost-program").read_text(encoding="utf-8") == (
		"grovehost_program_py_service\n--service\nserve_guest_book_py_service\n--arguments\n[]\n--port\n18100\n"
	)
	assert (machine.heirloom / ".cache/grovehost-programs").read_text(encoding="utf-8") == "Subconcepts-Grove-Instances-Guest\\x20Book\n"
	command_lines = [argv for argv, _ in machine.ran]
	assert command_lines.index(["caddy", "reload", "--config", str(machine.config_folder / "Caddyfile")]) < command_lines.index(
		["systemctl", "--no-ask-password", "start", _GUEST_BOOK]
	)
	assert _program_command_lines(machine) == [
		["start", _GUEST_BOOK],
		["is-active", _GUEST_BOOK],
	]
	assert report["units"]["started"] == [_GUEST_BOOK]
	guest_book = _grove(report["groves"], name="Guest Book")
	assert {key: guest_book[key] for key in ("service", "port", "grovehost_program_reason", "unit", "running", "port_answered")} == {
		"service": "serve_guest_book_py_service",
		"port": 18100,
		"grovehost_program_reason": None,
		"unit": _GUEST_BOOK,
		"running": True,
		"port_answered": True,
	}
	assert _grove(machine.listed(), name="Guest Book")["port"] == 18100
	assert json.loads((machine.heirloom / ".cache/grovehost-sites.json").read_text(encoding="utf-8")) == [
		{"grove": "Heirloom Grove", "address": "http://localhost"},
		{"grove": "Guest Book", "address": "http://guest-book.localhost"},
		{"grove": "Sandbox", "address": "http://sandbox.localhost"},
	]


#     ...And a second sync, with nothing changed, restarts nothing. Once
#        Guest Book's port changes, its `@GroveHost Program` alone is
#        restarted, and Sandbox's is left as it runs.
def test_a_grovehost_program_is_restarted_only_where_it_changed(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	_run_grovehost_program(machine.sandbox, port=18101, service="serve_sandbox_py_service")
	machine.sync()
	done = len(machine.ran)
	machine.sync()
	assert _program_command_lines(machine, done=done) == [
		["is-active", _GUEST_BOOK],
		["is-active", _SANDBOX],
	]
	_run_grovehost_program(machine.guest_book, port=18105)
	done = len(machine.ran)
	report = machine.sync()
	assert report["units"]["restarted"] == [_GUEST_BOOK]
	assert ["restart", _GUEST_BOOK] in _program_command_lines(machine, done=done)
	assert ["restart", _SANDBOX] not in _program_command_lines(machine, done=done)
	assert "reverse_proxy 127.0.0.1:18105 {\n" in (machine.grovehost_machine_entry_point_site_config_folder / "guest-book.caddy").read_text(encoding="utf-8")


#     ...And once Guest Book declares no `@GroveHost Program` any longer, its
#        `@GroveHost Program` is stopped and leaves the list, and its
#        `@GroveHost Machine Entry Point - Site Config` serves its folder alone.
def test_a_grovehost_program_no_longer_declared_is_stopped(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	machine.sync()
	rel = (_GROVEHOST_PROGRAM_CONCEPT / "Artifacts/GroveHost Program Artifact/GroveHost Program Artifact.mdai").as_posix()
	artifact_history_py_module.save_changes({rel: None}, root=machine.guest_book, message="Remove the declaration")
	done = len(machine.ran)
	report = machine.sync()
	assert report["units"]["removed"] == [_GUEST_BOOK]
	assert _program_command_lines(machine, done=done) == [["stop", _GUEST_BOOK]]
	assert (machine.heirloom / ".cache/grovehost-programs").read_text(encoding="utf-8") == ""
	assert "reverse_proxy 127.0.0.1" not in (machine.grovehost_machine_entry_point_site_config_folder / "guest-book.caddy").read_text(encoding="utf-8")


#     ...And once Sandbox's folder is gone, the `@Grove` is not served, and its
#        `@GroveHost Program` goes with its `@GroveHost Machine Entry Point - Site Config`.
def test_a_grove_that_is_not_served_runs_no_grovehost_program(machine: _Machine) -> None:
	_run_grovehost_program(machine.sandbox, port=18101, service="serve_sandbox_py_service")
	machine.sync()
	_declare(machine.sandbox, folder="Missing")
	report = machine.sync()
	assert report["units"]["removed"] == [_SANDBOX]
	sandbox = _grove(report["groves"], name="Sandbox")
	assert (sandbox["served"], sandbox["port"], sandbox["unit"], sandbox["running"]) == (False, 18101, None, False)


# ...But Sandbox was declared outside `@Declare a GroveHost Program`, on the
# port Guest Book holds. Neither `@GroveHost Program` is run, each folder is
# served, and the report names both.
def test_two_groves_on_one_port_run_neither_grovehost_program(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	_run_grovehost_program(machine.sandbox, port=18100, service="serve_sandbox_py_service")
	report = machine.sync()
	assert not (machine.guest_book / ".cache/grovehost-program").exists()
	assert _program_command_lines(machine) == []
	guest_book = _grove(report["groves"], name="Guest Book")
	sandbox = _grove(report["groves"], name="Sandbox")
	assert (guest_book["served"], sandbox["served"]) == (True, True)
	assert guest_book["grovehost_program_reason"] == "it shares the port 18100 with Sandbox"
	assert sandbox["grovehost_program_reason"] == "it shares the port 18100 with Guest Book"
	assert "reverse_proxy 127.0.0.1" not in json.dumps(_texts(machine.grovehost_machine_entry_point_site_config_folder))


# ...But Caddy refuses a new `@GroveHost Machine Entry Point - Site Config`, so no
# `@GroveHost Program` is started or stopped: the one of Old Shed, which Robin
# deleted last week, stays on the list as it was, and no new list of each `@Grove` is written.
def test_a_set_caddy_refuses_changes_no_grovehost_program(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	(machine.heirloom / ".cache").mkdir()
	(machine.heirloom / ".cache/grovehost-programs").write_text("Subconcepts-Grove-Instances-Old\\x20Shed\n", encoding="utf-8")
	machine.answers["caddy validate"] = (1, "", "Error: adapting config using caddyfile: unrecognized directive: rot\n")
	report = machine.sync()
	assert (report["ok"], report["units"]) == (False, None)
	assert _texts(machine.heirloom / ".cache") == {"grovehost-programs": "Subconcepts-Grove-Instances-Old\\x20Shed\n"}
	assert _program_command_lines(machine) == []
	assert _grove(report["groves"], name="Guest Book")["unit"] is None


# ...But the `@GroveHost Program` of Guest Book does not come up. Its address
# still answers by asking for the password, which does not hide the
# `@GroveHost Program`: its port is
# asked on the `@Machine` itself, again and again until the bound has passed,
# and is reported as not answering.
def test_a_password_does_not_hide_a_stopped_grovehost_program(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	machine.silent.add(18100)
	guest_book = _grove(machine.sync()["groves"], name="Guest Book")
	assert (guest_book["status"], guest_book["answered"], guest_book["port_answered"]) == (401, True, False)
	assert set(machine.asked_ports) == {18100}
	assert len(machine.waited) == len(machine.asked_ports) - 1 > 0


# A listener can restart to take new packages even with unchanged words.
def test_an_automatic_restart_can_still_be_opening_its_port(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	machine.sync()
	machine.asked_ports.clear()
	ask = machine.ask

	def starting(url: str, *, host: str | None = None) -> int | None:
		reply = ask(url, host=host)
		if url.startswith(_PORT_URL) and len(machine.asked_ports) == 1:
			return None
		return reply

	monkeypatch.setattr(machine, "ask", starting)
	result = machine.sync()
	assert result["units"]["restarted"] == []
	assert _grove(result["groves"], name="Guest Book")["port_answered"]
	assert machine.asked_ports == [18100, 18100] and machine.waited == [0.5]


# A 503 from an unchanged listener is a reply. Asking again cannot install a missing package.
def test_an_unchanged_listener_that_answers_is_asked_once(machine: _Machine) -> None:
	_run_grovehost_program(machine.guest_book, port=18100)
	machine.sync()
	machine.unavailable.add(18100)
	machine.asked_ports.clear()
	guest_book = _grove(machine.sync()["groves"], name="Guest Book")
	assert (machine.asked_ports, machine.waited, guest_book["port_answered"]) == ([18100], [], False)


# ...But the `@Orchard` has no entry point: Caddy's service is stopped. The sync
# is refused and names what is lacking and the install that puts it there.
# No password is hashed, and no `@GroveHost Machine Entry Point - Site Config` is written.
def test_an_orchard_with_no_entry_point_is_refused(machine: _Machine) -> None:
	machine.answers["systemctl show"] = (0, "LoadState=loaded\nActiveState=inactive\nUnitFileState=enabled", "")
	machine.answers["systemctl show caddy.service"] = (0, "LoadState=loaded\nActiveState=inactive\nUnitFileState=disabled", "")
	with pytest.raises(ValueError, match="has no entry point, since its `@Machine` lacks: service") as refused:
		machine.sync()
	assert "Install a GroveHost Machine Entry Point" in str(refused.value)
	assert [argv[:3] for argv, _ in machine.ran] == [
		["caddy", "--version"],
		["systemctl", "show", "caddy.service"],
		["systemctl", "show", "grovehost-programs.service"],
		["systemctl", "show", "grovehost-site.service"],
	]
	assert _texts(machine.grovehost_machine_entry_point_site_config_folder) == {}


# A loaded service can still be starting, or unreachable from Caddy.
def test_a_reader_that_never_serves_the_placeholder_preserves_sites(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	machine.sync()
	existing = _texts(machine.grovehost_machine_entry_point_site_config_folder)
	_declare(machine.sandbox, folder="Missing")
	monkeypatch.setattr(sync_a_grovehost_machine_entry_point_py_module, "_matches", lambda port, *, expected: False)
	with pytest.raises(ValueError, match="committed placeholder"):
		machine.sync()
	assert _texts(machine.grovehost_machine_entry_point_site_config_folder) == existing
	assert machine.waited
	assert machine.ran[-1][0] == ["caddy", "reload", "--config", str(machine.config_folder / "Caddyfile")]


def test_caddy_must_get_the_committed_placeholder_after_startup(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	page = machine.page / "index.html"
	first = page.read_bytes()
	page.write_bytes(b"draft")
	seen = []

	def ready(port: int, *, expected: bytes) -> bool:
		seen.append((port, expected))
		return len(seen) == 2

	monkeypatch.setattr(sync_a_grovehost_machine_entry_point_py_module, "_matches", ready)
	assert machine.sync()["ok"]
	assert len(machine.waited) == 1
	assert len(seen) == 2 and seen[0] == seen[1] and seen[0][1] == first


# A package change stops the reader briefly before the service manager starts it again.
def test_the_reader_can_be_between_starts_at_arrival(machine: _Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	run = machine.run
	unit = "systemctl show grovehost-site.service"
	machine.answers[unit] = (0, "LoadState=loaded\nActiveState=activating\nUnitFileState=enabled", "")

	def starting(argv, *, stdin=None):
		reply = run(argv, stdin=stdin)
		if " ".join(argv[:3]) == unit:
			machine.answers[unit] = (0, _SERVING, "")
		return reply

	monkeypatch.setattr(machine, "run", starting)
	assert machine.sync()["ok"] and machine.waited == [0.5]


# A stopped reader must be caught before the old configuration changes.
def test_a_sync_needs_the_reader_before_changing_sites(machine: _Machine) -> None:
	machine.sync()
	before = _texts(machine.grovehost_machine_entry_point_site_config_folder)
	_declare(machine.sandbox, folder="Missing")
	machine.answers["systemctl show grovehost-site.service"] = (0, "LoadState=loaded\nActiveState=inactive\nUnitFileState=enabled", "")
	with pytest.raises(ValueError, match="lacks: grovehost-site reader"):
		machine.sync()
	assert _texts(machine.grovehost_machine_entry_point_site_config_folder) == before


#     ...And where the install has not yet put the template of each
#        `@GroveHost Program` in place, the sync names it as lacking too.
def test_an_orchard_with_no_template_is_refused(machine: _Machine) -> None:
	(machine.system_folder / "etc/systemd/system/grovehost-program@.service").unlink()
	with pytest.raises(ValueError, match="lacks: service template"):
		machine.sync()


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None. `_ask` opens a socket, so no test calls it.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None. `@Sync a GroveHost Machine Entry Point Py Module` makes room for no other `@Concept`: each
# one its code names, it is built from.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# The `@Machine` of the Scenario runs Ubuntu, whatever the tests themselves run on.
@pytest.fixture(autouse=True)
def on_ubuntu(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")


# The password Robin wrote for Guest Book, and the hash Caddy gives for it.
_PASSWORD = "made-up-pass"
_HASH = "$2a$14$MadeUpHashOfTheMadeUpPassword.For.A.Test"

# What `systemctl show` prints for a service that runs, and starts with the
# `@Machine`.
_SERVING = "LoadState=loaded\nActiveState=active\nUnitFileState=enabled"

# The unit that runs the `@GroveHost Program` of each `@Grove` that declares one.
_GUEST_BOOK = "grovehost-program@Subconcepts-Grove-Instances-Guest\\x20Book.service"
_SANDBOX = "grovehost-program@Subconcepts-Grove-Instances-Sandbox.service"

# `@GroveHost Site`, as its path from the `@Grove` `@Folder - Root`. Each
# `@Grove` holds its declaration there, and the `@Heirloom` its copy of the page.
_CONCEPT = Path(grovehost_site_py_module.__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)

# The `@Concept` the `@GroveHost Program` of a `@Grove` belongs to, where each
# `@Grove` holds what it declares of one, and the address a
# `@GroveHost Program` is asked at.
_GROVEHOST_PROGRAM_CONCEPT = Path(grovehost_program_py_module.__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
_PORT_URL = "http://127.0.0.1:"


# The `@Machine` Robin works on: the `@Orchard`, Caddy's folder, the folder `/` stands
# for and the home folder, with what each `@Command - Run` answers and what each
# address answers. A test changes one of these, then reads the list or syncs.
@dataclass
class _Machine:
	home: Path
	orchard: Path
	config_folder: Path
	system_folder: Path
	address: str = "localhost"
	# What a `@Command - Run` answers, by its first two words, or its first three
	# where those are given, with `--no-ask-password` left out: its exit code,
	# what it prints, and what it says on standard error.
	answers: dict[str, tuple[int, str, str]] = field(
		default_factory=lambda: {
			"caddy --version": (0, "v2.11.9 h1:abc=\n", ""),
			"systemctl show": (0, _SERVING, ""),
			"caddy hash-password": (0, f"{_HASH}\n", ""),
			"caddy validate": (0, "", "Valid configuration\n"),
			"caddy reload": (0, "", ""),
			"systemctl start": (0, "", ""),
			"systemctl stop": (0, "", ""),
			"systemctl restart": (0, "", ""),
			"systemctl is-active": (0, "active\n", ""),
		}
	)
	# Each subdomain and the bare address answer separately.
	statuses: dict[str, int | None] = field(
		default_factory=lambda: {"": 200, "sandbox": 200, "guest-book": 401}
	)
	# Each `@Command - Line` run with what it was given on standard input, and
	# each address asked for with the hostname sent, in order.
	ran: list[tuple[list[str], str | None]] = field(default_factory=list)
	asked: list[tuple[str, str | None]] = field(default_factory=list)
	# Each port that gives no reply, each port asked, and each wait between
	# two asks of a `@GroveHost Program` just started, in order.
	unavailable: set[int] = field(default_factory=set)
	silent: set[int] = field(default_factory=set)
	asked_ports: list[int] = field(default_factory=list)
	waited: list[float] = field(default_factory=list)
	# What Caddy was given to read, and what the
	# `@GroveHost Machine Entry Point - Site Config - Folder` held while it read.
	probe: str = ""
	read_by_caddy: dict[str, str] = field(default_factory=dict)
	grovehost_machine_entry_point_site_config_folder_while_read: dict[str, str] = field(default_factory=dict)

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

	@property
	def grovehost_machine_entry_point_site_config_folder(self) -> Path:
		return self.config_folder / "sites"

	def run(self, argv: Sequence[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
		self.ran.append((list(argv), stdin))
		if argv[:2] == ["caddy", "reload"] and Path(argv[3]).parent != self.config_folder:
			main = Path(argv[3])
			self.probe = main.read_text(encoding="utf-8")
			assert (main.parent / "sites").resolve() == self.grovehost_machine_entry_point_site_config_folder
			return subprocess.CompletedProcess(list(argv), returncode=0, stdout="", stderr="")
		if argv[:2] == ["caddy", "validate"]:
			self.read_by_caddy = _texts(Path(argv[3]).parent)
			self.grovehost_machine_entry_point_site_config_folder_while_read = _texts(self.grovehost_machine_entry_point_site_config_folder)
		words = [word for word in argv if word != "--no-ask-password"]
		key = " ".join(words[:3]) if " ".join(words[:3]) in self.answers else " ".join(words[:2])
		code, printed, said = self.answers[key]
		return subprocess.CompletedProcess(list(argv), returncode=code, stdout=printed, stderr=said)

	def ask(self, url: str, *, host: str | None = None) -> int | None:
		# A `@GroveHost Program` is asked on its port, at the address of the `@Machine` itself,
		# by no hostname.
		if host is None and url.startswith(_PORT_URL):
			port = int(url.removeprefix(_PORT_URL).rstrip("/"))
			self.asked_ports.append(port)
			if port in self.unavailable:
				return 503
			return None if port in self.silent else 404
		self.asked.append((url, host))
		hostname = host or url.removeprefix("https://").rstrip("/")
		return self.statuses["" if hostname == self.address else hostname.removesuffix(f".{self.address}")]

	def listed(self) -> list[dict]:
		return grovehost_site_py_module.grovehost_sites(orchard=self.orchard, address=self.address)

	def sync(self) -> dict:
		return sync_a_grovehost_machine_entry_point_py_module.sync_grovehost_machine_entry_point(
			orchard=self.orchard,
			address=self.address,
			config_folder=self.config_folder,
			system_folder=self.system_folder,
			user="robin",
			run=self.run,
			ask=self.ask,
			wait=self.waited.append,
		)


# The `@Machine` as the Scenario tells it. Under a temporary folder that itself
# sits under a dot-folder, no `@Grove` of it could be served, and there is no
# such `@Machine` to stage.
@pytest.fixture
def machine(tmp_path: Path, stage_committed_orchard, monkeypatch: pytest.MonkeyPatch) -> _Machine:
	if any(part.startswith(".") for part in tmp_path.parts):
		pytest.skip(f"the temporary folder sits under a dot-folder: {tmp_path}")
	home = tmp_path / "home/robin"
	staged = _Machine(home=home, orchard=home / "Orchard", config_folder=tmp_path / "etc/caddy", system_folder=tmp_path / "system")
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
	staged.grovehost_machine_entry_point_site_config_folder.mkdir(parents=True)
	(staged.config_folder / "Caddyfile").write_text(grovehost_machine_entry_point_py_module.main_config("localhost"), encoding="utf-8")
	_install(staged)
	page = (staged.page / "index.html").read_bytes()
	monkeypatch.setattr(sync_a_grovehost_machine_entry_point_py_module, "_matches", lambda port, *, expected: expected == page)
	return staged


# What the install writes beside Caddy's config, for the `@Orchard` where it now sits.
def _install(machine: _Machine) -> None:
	for machine_file in grovehost_machine_entry_point_py_module.machine_files(machine.orchard, user="robin", system_folder=machine.system_folder):
		Path(machine_file["path"]).parent.mkdir(parents=True, exist_ok=True)
		Path(machine_file["path"]).write_text(machine_file["text"], encoding="utf-8")


# The same `@Orchard` on a Mac, as Robin's `@Agent` installed the entry point there:
# Homebrew gave Caddy, the main config is the one a Mac calls for, and launchd holds
# the LaunchAgent of Caddy, which runs.
def _move_to_a_mac(machine: _Machine, *, monkeypatch: pytest.MonkeyPatch) -> None:
	homebrew = machine.system_folder / "opt/homebrew"
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Mac OS")
	monkeypatch.setenv("HOME", str(machine.home))
	monkeypatch.setattr(shutil, "which", lambda command: str(homebrew / "bin" / command))
	(homebrew / "bin").mkdir(parents=True)
	(homebrew / "bin/caddy").write_text("", encoding="utf-8")
	machine.answers["launchctl print"] = (0, "gui/501/orchard-caddy = {\n\tstate = running\n}\n", "")
	(machine.config_folder / "Caddyfile").write_text(grovehost_machine_entry_point_py_module.main_config("localhost"), encoding="utf-8")
	_install(machine)


# The same `@Orchard` on the `@Remote Machine` Robin rents: its
# `@GroveHost Machine Entry Point Artifact` names the domain, and the main config in
# place is the one for that domain.
def _rent(machine: _Machine) -> None:
	machine.address = "robins-orchard.example"
	(machine.config_folder / "Caddyfile").write_text(grovehost_machine_entry_point_py_module.main_config(machine.address), encoding="utf-8")


# The whole `@Orchard` moved into a dot-folder of the home folder.
def _hide(machine: _Machine) -> None:
	hidden = machine.home / ".orchards"
	hidden.mkdir()
	machine.orchard = machine.orchard.rename(hidden / "Orchard")
	_install(machine)


# One more `@Grove` in the `@Orchard`, which declares nothing.
def _plant(machine: _Machine, *, name: str) -> Path:
	grove = orchard_py_module.groves_folder(machine.orchard) / name
	grove.mkdir()
	version_control_repository_py_module.start_repository("dev", root=grove)
	for marker in orchard_py_module.GROVE_MARKERS:
		(grove / marker).write_text("", encoding="utf-8")
	return grove


# Where a `@Grove` holds its declaration: the path it has in this `@Grove`.
def _source(grove: Path) -> str:
	return f"{os.fsencode(grove.name).hex()}.{artifact_history_py_module.snapshot(root=grove).commit}"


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


# The `@GroveHost Program` of a `@Grove`, declared as
# `@Declare a GroveHost Program` writes it.
def _run_grovehost_program(grove: Path, *, port: int, service: str = "serve_guest_book_py_service", arguments: str = "") -> None:
	path = grove / _GROVEHOST_PROGRAM_CONCEPT / "Artifacts/GroveHost Program Artifact/GroveHost Program Artifact.mdai"
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(
		f"# GroveHost Program Artifact\n\n---\n\n## Service\n\n{service}\n\n---\n\n"
		f"## Arguments\n\n{arguments}\n\n---\n\n## Port\n\n{port}\n",
		encoding="utf-8",
	)
	artifact_history_py_module.commit_paths([path.relative_to(grove).as_posix()], root=grove, message="Set up a program")


# Each `@Command - Line` given to systemd for a `@GroveHost Program` after the
# first `done` `@Command - Line`s, without `systemctl` and `--no-ask-password`.
def _program_command_lines(machine: _Machine, *, done: int = 0) -> list[list[str]]:
	return [
		[word for word in argv[1:] if word != "--no-ask-password"]
		for argv, _ in machine.ran[done:]
		if argv[0] == "systemctl" and argv[1] != "show"
	]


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
