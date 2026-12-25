import plistlib
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

import py_bootstrap

import grovehost_machine_entry_point_py_module
import operating_system_py_module
import artifact_history_py_module
import orchard_py_module
import py_lib_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Robin keeps an `@Orchard` on their `@Machine - Local`, inside their home folder: the
# `@Heirloom`, and Sandbox, another `@Grove` of the same `@Orchard`. Robin's `@Agent`
# runs a `@Py Script` of `@GroveHost`, which first finds the `@Orchard` it acts on
# and where that `@Orchard` is served, then the main config that address calls
# for, and what the install writes beside it. Robin later thinks of renting a
# `@Remote Machine` for the same `@Orchard`, under `robins-orchard.example`, and of
# opening it on a Mac, where Homebrew installed Caddy.
#
# The `@Orchard` is plain folders under a temporary one.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The `@Heirloom` is served at `localhost`, and its main config is the local one.
def test_the_heirloom_is_served_at_its_address(orchard: _Orchard) -> None:
	_write_record(orchard.heirloom, address="localhost")
	address = grovehost_machine_entry_point_py_module.orchard_address(root=orchard.heirloom)
	assert address == "localhost"
	assert "auto_https off" in grovehost_machine_entry_point_py_module.main_config(address)


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# heirloom_orchard
#
# Robin's `@Agent` runs a `@Py Script` of `@GroveHost`, `sync_a_grovehost_machine_entry_point_py_script`...


# ...in the folder of the `@Heirloom`, and is given the `@Orchard` to act on.
def test_the_heirloom_is_given_its_orchard(orchard: _Orchard) -> None:
	assert grovehost_machine_entry_point_py_module.heirloom_orchard(py_cli_command="sync_a_grovehost_machine_entry_point_py_script", root=orchard.heirloom) == orchard.orchard


# ...But it is in `@AI Chat` in Sandbox. The refusal gives the `@Py CLI - Command - Line`
# that runs the `@Py Script` in the `@Heirloom` from there.
def test_a_grove_inside_groves_is_refused_with_the_py_cli_command_line_for_the_heirloom(orchard: _Orchard) -> None:
	with pytest.raises(ValueError, match="another `@Grove` in this `@Orchard`") as refused:
		grovehost_machine_entry_point_py_module.heirloom_orchard(py_cli_command="sync_a_grovehost_machine_entry_point_py_script", root=orchard.sandbox)
	assert f'pycli -C "{orchard.heirloom}" sync_a_grovehost_machine_entry_point_py_script' in str(refused.value)


#     ...And from a `@Work Grove` of Sandbox the refusal is the same one: the
#        `@Py Script` still runs in the `@Heirloom`.
def test_a_work_grove_of_a_grove_inside_groves_is_sent_to_the_heirloom(orchard: _Orchard) -> None:
	with pytest.raises(ValueError, match="another `@Grove` in this `@Orchard`") as refused:
		grovehost_machine_entry_point_py_module.heirloom_orchard(py_cli_command="sync_a_grovehost_machine_entry_point_py_script", root=_work_grove(orchard.sandbox))
	assert f'pycli -C "{orchard.heirloom}" sync_a_grovehost_machine_entry_point_py_script' in str(refused.value)


# ...But it is in a `@Work Grove` of the `@Heirloom`, whose files are not the ones
# served. The refusal gives the `@Py CLI - Command - Line` that runs the `@Py Script`
# in the `@Grove`.
def test_a_work_grove_of_the_heirloom_is_refused_with_the_py_cli_command_line_for_the_primary_grove(orchard: _Orchard) -> None:
	work_grove = _work_grove(orchard.heirloom)
	with pytest.raises(ValueError, match="`@Work Grove`") as refused:
		grovehost_machine_entry_point_py_module.heirloom_orchard(py_cli_command="sync_a_grovehost_machine_entry_point_py_script", root=work_grove)
	assert str(work_grove) in str(refused.value)
	assert f'pycli -C "{orchard.heirloom}" sync_a_grovehost_machine_entry_point_py_script' in str(refused.value)


# ...But the `@Grove` is Notebook, which Robin cloned on its own, outside any
# `@Orchard`. There is no entry point there, and the refusal says so.
def test_a_grove_outside_an_orchard_is_refused(tmp_path: Path) -> None:
	notebook = tmp_path / "elsewhere/Notebook"
	notebook.mkdir(parents=True)
	_git("init", "-q", root=notebook)
	with pytest.raises(ValueError, match="sits in no `@Orchard`") as refused:
		grovehost_machine_entry_point_py_module.heirloom_orchard(py_cli_command="sync_a_grovehost_machine_entry_point_py_script", root=notebook)
	assert "sync_a_grovehost_machine_entry_point_py_script runs in the `@Heirloom` of an `@Orchard`" in str(refused.value)


# orchard_address
#
# The `@Agent` reads where the `@Orchard` Robin keeps is served, from the
# `@GroveHost Machine Entry Point Artifact` of the `@Heirloom`...


# ...which says `localhost`, and sits in the Artifacts folder of its `@Concept`,
# where git ignores it.
def test_the_record_gives_localhost(orchard: _Orchard) -> None:
	record = _write_record(orchard.heirloom, address="localhost")
	assert grovehost_machine_entry_point_py_module.orchard_address(root=orchard.heirloom) == "localhost"
	assert py_lib_py_module.is_artifact_path(record.relative_to(orchard.heirloom).as_posix())


def test_a_draft_domain_does_not_change_the_address(orchard: _Orchard) -> None:
	record = _write_record(orchard.heirloom, address="localhost")
	record.write_text(record.read_text(encoding="utf-8").replace("localhost", "new.example"), encoding="utf-8")
	assert grovehost_machine_entry_point_py_module.orchard_address(root=orchard.heirloom) == "localhost"


# ...which says a domain, as it does on the `@Remote Machine` Robin rents.
def test_the_record_gives_a_domain(orchard: _Orchard) -> None:
	_write_record(orchard.heirloom, address="robins-orchard.example")
	assert grovehost_machine_entry_point_py_module.orchard_address(root=orchard.heirloom) == "robins-orchard.example"


# ...But the `@Artifact` is unfilled, and the refusal names the template it is
# filled from.
#
#     ...Because nobody has written it.
#     ...Because it is a stub, the `@Mdai File Title` alone.
#     ...Because its Address is left empty.
@pytest.mark.parametrize(
	"text",
	[
		None,
		"# GroveHost Machine Entry Point Artifact\n\n---\n",
		"# GroveHost Machine Entry Point Artifact\n\n---\n\n## Address\n",
	],
)
def test_an_unfilled_record_is_refused(orchard: _Orchard, text: str | None) -> None:
	if text is not None:
		_write_record(orchard.heirloom, text=text)
	with pytest.raises(ValueError, match="No committed `@GroveHost Machine Entry Point Artifact` gives an address") as refused:
		grovehost_machine_entry_point_py_module.orchard_address(root=orchard.heirloom)
	assert "GroveHost Machine Entry Point File Template" in str(refused.value)


#     ...Because Robin filled it in and has not committed it yet. The refusal
#        asks for the commit and calls nothing unfilled.
def test_a_record_filled_but_never_committed_is_refused(orchard: _Orchard) -> None:
	_write_record(orchard.heirloom, address="localhost", commit=False)
	with pytest.raises(ValueError, match="Fill and commit it") as refused:
		grovehost_machine_entry_point_py_module.orchard_address(root=orchard.heirloom)
	assert "unfilled" not in str(refused.value)


# ...But what it holds is neither `localhost` nor a domain.
#
#     ...Because it is a web address, with its scheme.
#     ...Because it carries a port, or a path.
#     ...Because it is one bare word, which no `@Machine` outside this one
#        answers to.
#     ...Because it holds an underscore, which no hostname does.
#     ...Because the template's own placeholder was left in.
@pytest.mark.parametrize(
	"address",
	[
		"https://robins-orchard.example",
		"robins-orchard.example:8080",
		"robins-orchard.example/",
		"orchard",
		"robins_orchard.example",
		"[ `localhost`, which keeps the `@Orchard` to the `@Machine` it is on, or the domain it is served under, as the bare name. ]",
	],
)
def test_an_address_that_is_neither_is_refused(orchard: _Orchard, address: str) -> None:
	_write_record(orchard.heirloom, address=address)
	with pytest.raises(ValueError, match="neither `localhost` nor a domain"):
		grovehost_machine_entry_point_py_module.orchard_address(root=orchard.heirloom)


# main_config
#
# The `@Agent` asks for the main config Robin's `@Artifact` calls for...


# ...where the `@GroveHost Machine Entry Point - Address` is `localhost`: no certificate, a bind to the
# `@Machine` alone, each `@GroveHost Machine Entry Point - Site Config`, and a 404 for a name
# no `@Grove` claims.
def test_the_local_main_config() -> None:
	assert grovehost_machine_entry_point_py_module.main_config("localhost") == (
		"{\n"
		"\tauto_https off\n"
		"\tdefault_bind 127.0.0.1\n"
		"}\n"
		"\n"
		"import sites/*.caddy\n"
		"\n"
		"http:// {\n"
		"\trespond 404\n"
		"}\n"
	)


# ...where the `@GroveHost Machine Entry Point - Address` is a domain: each
# `@GroveHost Machine Entry Point - Site Config` and the 404, with HTTPS and every address left
# as Caddy has them.
def test_the_remote_main_config() -> None:
	assert grovehost_machine_entry_point_py_module.main_config("robins-orchard.example") == (
		"import sites/*.caddy\n"
		"\n"
		"http:// {\n"
		"\trespond 404\n"
		"}\n"
	)


# ...where the `@GroveHost Machine Entry Point - Address` is `localhost` on the Mac: macOS keeps port 80
# of the `@Machine` itself for root, so Caddy answers on port 2015.
def test_the_local_main_config_on_a_mac(mac: None) -> None:
	assert grovehost_machine_entry_point_py_module.main_config("localhost") == (
		"{\n"
		"\tauto_https off\n"
		"\tdefault_bind 127.0.0.1\n"
		"\thttp_port 2015\n"
		"}\n"
		"\n"
		"import sites/*.caddy\n"
		"\n"
		"http:// {\n"
		"\trespond 404\n"
		"}\n"
	)


# site_address
#
# The `@Agent` gives Robin the address Sandbox opens at...


# ...at `localhost`, over HTTP with no port, and under the domain, over HTTPS.
def test_a_grove_opens_at_its_name() -> None:
	assert grovehost_machine_entry_point_py_module.site_address("sandbox.localhost", address="localhost") == "http://sandbox.localhost"
	assert (
		grovehost_machine_entry_point_py_module.site_address("sandbox.robins-orchard.example", address="robins-orchard.example")
		== "https://sandbox.robins-orchard.example"
	)


# ...But at `localhost` on the Mac, the address carries the port Caddy answers on.
def test_a_grove_on_a_mac_opens_at_its_name_and_port(mac: None) -> None:
	assert grovehost_machine_entry_point_py_module.site_address("sandbox.localhost", address="localhost") == "http://sandbox.localhost:2015"


# main_config_path, site_config_folder
#
# The `@Agent` asks where the main config and the
# `@GroveHost Machine Entry Point - Site Config - Folder` sit...


# ...and they sit in Caddy's own config folder.
def test_the_entry_points_files_sit_in_caddys_config_folder() -> None:
	assert grovehost_machine_entry_point_py_module.main_config_path() == Path("/etc/caddy/Caddyfile")
	assert grovehost_machine_entry_point_py_module.site_config_folder() == Path("/etc/caddy/sites")


#     ...And on the Mac, Caddy's config folder sits under Homebrew.
def test_the_entry_points_files_on_a_mac_sit_under_homebrew(mac: None) -> None:
	assert grovehost_machine_entry_point_py_module.main_config_path() == Path("/opt/homebrew/etc/caddy/Caddyfile")
	assert grovehost_machine_entry_point_py_module.site_config_folder() == Path("/opt/homebrew/etc/caddy/sites")


#     ...And in the folder a caller names in its place.
def test_the_entry_points_files_sit_in_the_folder_given(tmp_path: Path) -> None:
	assert grovehost_machine_entry_point_py_module.main_config_path(config_folder=tmp_path) == tmp_path / "Caddyfile"
	assert grovehost_machine_entry_point_py_module.site_config_folder(config_folder=tmp_path) == tmp_path / "sites"


# machine_files
#
# The `@Agent` asks what the install writes beside Caddy's config, for the `@Orchard`
# Robin keeps under a folder with a space in its name...


# ...and Caddy is given a view that holds the `@Orchard` alone, to read, and then
# comes what each `@GroveHost Program` needs in place, with a view of its own `@Grove`
# alone and no privilege gained.
def test_caddy_sees_the_orchard_and_each_grovehost_program_its_grove() -> None:
	files = grovehost_machine_entry_point_py_module.machine_files(_ROBINS_ORCHARD, user="robin")
	assert [(machine_file["name"], machine_file["path"]) for machine_file in files] == [
		("caddy view", "/etc/systemd/system/caddy.service.d/grovehost.conf"),
		("service template", "/etc/systemd/system/grovehost-program@.service"),
		("service rule", "/usr/share/polkit-1/rules.d/50-grovehost-program.rules"),
		("boot service", "/etc/systemd/system/grovehost-programs.service"),
		("grovehost-site reader", "/etc/systemd/system/grovehost-site.service"),
	]
	assert 'ProtectHome=tmpfs\nBindReadOnlyPaths="/home/robin/My Orchard"\n' in files[0]["text"]
	assert 'NoNewPrivileges=yes\nProtectHome=tmpfs\nBindPaths="/home/robin/My Orchard/%I"\n' in files[1]["text"]

	reader = files[-1]["text"]
	assert 'User=robin\nGroup=caddy\n' in reader
	assert 'BindReadOnlyPaths="/home/robin/My Orchard"\n' in reader
	assert 'BindPaths="/home/robin/My Orchard/Attributes/Heirloom Grove/.cache"\n' in reader
	assert 'ExecStart="/home/robin/My Orchard/Attributes/Heirloom Grove/.venv/bin/python" "-I" ".venv/bin/pycli_launcher.py" "grovehost_site_py_service"\n' in reader
	assert "%I" not in reader and "xargs" not in reader


#     ...And on the Mac, where Homebrew starts no service for Caddy, the install
#        writes the reader and the LaunchAgent that runs Caddy on the main config, in a view
#        that holds the `@Orchard` alone, to read. Each `@GroveHost Program` waits on
#        no file.
def test_on_a_mac_the_install_writes_the_launch_agent_of_caddy(mac: None) -> None:
	files = grovehost_machine_entry_point_py_module.machine_files(Path("/Users/robin/My Orchard"), user="robin")
	assert [(machine_file["name"], machine_file["path"]) for machine_file in files] == [
		("caddy view", "/Users/robin/Library/LaunchAgents/orchard-caddy.plist"),
		("grovehost-site reader", "/Users/robin/Library/LaunchAgents/orchard-grovehost-site.plist"),
	]
	sandbox_exec, flag, profile, *caddy = plistlib.loads(files[0]["text"].encode("utf-8"))["ProgramArguments"]
	assert caddy == ["/opt/homebrew/bin/caddy", "run", "--config", "/opt/homebrew/etc/caddy/Caddyfile"]
	assert '(deny file-read* (subpath "/Users"))\n(allow file-read* (subpath "/Users/robin/My Orchard"))\n' in profile

	reader = plistlib.loads(files[-1]["text"].encode("utf-8"))
	assert reader["WorkingDirectory"] == "/Users/robin/My Orchard/Attributes/Heirloom Grove"
	_, _, profile, *command = reader["ProgramArguments"]
	assert '(allow file-read* (subpath "/Users/robin/My Orchard"))' in profile
	assert '(allow file-read* file-write* (subpath "/Users/robin/My Orchard/Attributes/Heirloom Grove/.cache"))' in profile
	assert command == [reader["WorkingDirectory"] + "/.venv/bin/python", "-I", ".venv/bin/pycli_launcher.py", "grovehost_site_py_service"]


#     ...And under the folder a caller names in place of `/`.
def test_each_file_goes_under_the_folder_given(tmp_path: Path) -> None:
	files = grovehost_machine_entry_point_py_module.machine_files(_ROBINS_ORCHARD, user="robin", system_folder=tmp_path)
	assert all(Path(machine_file["path"]).is_relative_to(tmp_path) for machine_file in files)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None. `@GroveHost Machine Entry Point Py Module` makes room for no other
# `@Concept`: each one its code names, it is built from.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# The `@Machine` of the Scenario runs Ubuntu, whatever the tests themselves run on.
@pytest.fixture(autouse=True)
def on_ubuntu(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")


# The Mac Robin thinks of: Robin's account, with Homebrew where it installs on Apple silicon.
@pytest.fixture
def mac(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Mac OS")
	monkeypatch.setenv("HOME", "/Users/robin")
	monkeypatch.setattr(shutil, "which", lambda command: f"/opt/homebrew/bin/{command}")


# Where Robin keeps the `@Orchard` the install writes for.
_ROBINS_ORCHARD = Path("/home/robin/My Orchard")


# Robin's `@Orchard`: the `@Heirloom` and Sandbox.
@dataclass
class _Orchard:
	orchard: Path

	@property
	def heirloom(self) -> Path:
		return orchard_py_module.heirloom_folder(self.orchard)

	@property
	def sandbox(self) -> Path:
		return orchard_py_module.groves_folder(self.orchard) / "Sandbox"


# The `@Orchard` as the Scenario tells it.
@pytest.fixture
def orchard(tmp_path: Path, stage_committed_orchard) -> _Orchard:
	staged = _Orchard(orchard=tmp_path / "home/robin/Orchard")
	stage_committed_orchard(staged.orchard, ("Sandbox",))
	return staged


def _git(*args: str, root: Path) -> None:
	subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)


# A `@Work Grove` inside a `@Grove`, where `@Plant a Work Grove` puts one.
def _work_grove(grove: Path) -> Path:
	_git("worktree", "add", "-q", "-b", "work/alpha", ".worktrees/alpha", root=grove)
	return grove / ".worktrees/alpha"


# `@GroveHost Machine Entry Point Artifact` in a `@Grove`, at the path it has in this one: the
# Artifacts folder of the `@Concept` this `@Workflow` belongs to. It is written as
# the template shapes it, or with `text` as its whole content.
def _write_record(grove: Path, *, address: str = "", text: str | None = None, commit: bool = True) -> Path:
	concept = Path(grovehost_machine_entry_point_py_module.__file__).resolve().parent.relative_to(py_bootstrap.GROVE_FOLDER_ROOT)
	record = grove / concept / "Artifacts/GroveHost Machine Entry Point Artifact/GroveHost Machine Entry Point Artifact.mdai"
	record.parent.mkdir(parents=True)
	if text is None:
		text = f"# GroveHost Machine Entry Point Artifact\n\n---\n\n## Address\n\n{address}\n"
	record.write_text(text, encoding="utf-8")
	if commit:
		artifact_history_py_module.commit_paths([record.relative_to(grove).as_posix()], root=grove, message="Choose an address")
	return record
