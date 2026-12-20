import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

import py_bootstrap  # noqa: F401

import ide_launch_py_module as launch
import ide_py_module
import operating_system_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A team opens its notes in the editor. A reminder can lead back to the
# folder, to a particular note or to a conversation inside an extension.

# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The team saves a link before it knows which question to ask.
def test_an_extension_link_can_wait_for_its_prompt(editor, open_link) -> None:
	link = launch.extension_link("team.notes", destination="ask?q=<prompt>")
	assert link == "padlink://team.notes/ask?q=<prompt>"
	open_link.assert_not_called()
	editor.assert_not_called()


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A team member opens the editor before choosing a folder.
def test_the_editor_can_start_on_its_own(editor) -> None:
	assert launch.launch() is None
	assert editor.call_args.args[0] == ["pad"]


# A note and the folder that holds it have names that mean something in a URL.
def test_local_links_keep_the_path_separate_from_the_query_and_fragment(editor, tmp_path, monkeypatch) -> None:
	monkeypatch.chdir(tmp_path)
	folder = Path("Team & Friends")
	folder.mkdir()
	base = f"padlink://file{tmp_path}/Team%20%26%20Friends/"
	assert launch.path_link(folder) == base
	assert launch.path_link(folder / "café #1?%.md") == base + "caf%C3%A9%20%231%3F%25.md"
	editor.assert_not_called()


# A teammate follows a link from Windows back to the right distribution.
def test_a_remote_file_and_folder_open_differently(wsl, tmp_path, monkeypatch) -> None:
	monkeypatch.setenv("WSL_DISTRO_NAME", "Team Linux")
	base = f"padlink://vscode-remote/wsl+Team%20Linux{tmp_path}"
	assert launch.path_link(tmp_path) == base
	assert launch.path_link(tmp_path / "a note") == base + "/a%20note:1:1"
	wsl.assert_not_called()


# A reminder made outside the login session can still link to the right note.
def test_a_job_can_identify_its_distribution_from_the_root_share(wsl) -> None:
	wsl.return_value.stdout = "\\\\wsl.localhost\\Team\\\n"
	assert launch.path_link(Path("/notes/today")) == "padlink://vscode-remote/wsl+Team/notes/today:1:1"
	assert wsl.call_args.args[0] == ["wslpath", "-w", "/"]


# Without a distribution the team would be sent to the wrong machine.
def test_an_unrecognized_root_cannot_turn_into_a_local_link(wsl) -> None:
	wsl.return_value.stdout = "C:\\"
	with pytest.raises(ide_py_module.IdeError, match="distribution"):
		launch.path_link(Path("/notes/today"))


# A teammate opens the same link now, with the question already filled in.
def test_opening_an_extension_hands_the_filled_link_to_the_system(editor, open_link) -> None:
	assert launch.launch_extension("team.notes", destination="ask?q=A%20%26%20B") is None
	open_link.assert_called_once_with("padlink://team.notes/ask?q=A%20%26%20B")
	editor.assert_not_called()


# The team hears why the request failed through the editor's usual error.
def test_the_editor_reports_a_refused_link(editor, open_link) -> None:
	open_link.side_effect = operating_system_py_module.OperatingSystemError("no application")
	with pytest.raises(ide_py_module.IdeError, match="no application"):
		launch.launch_extension("team.notes", destination="ask")
	editor.assert_not_called()


# A teammate pastes a whole link or leaves a space in the question.
@pytest.mark.parametrize(
	("extension", "destination"),
	[("team/notes", "ask"), ("team.notes", ""), ("team.notes", "/ask"), ("team.notes", "https://site"), ("team.notes", "ask?q=a b")],
)
def test_a_bad_destination_never_reaches_the_editor(editor, open_link, extension, destination) -> None:
	with pytest.raises(ValueError):
		launch.launch_extension(extension, destination=destination)
	open_link.assert_not_called()
	editor.assert_not_called()


# The link is ready to save, but the team has yet to choose a question.
def test_an_unfilled_link_cannot_be_opened(editor, open_link) -> None:
	with pytest.raises(ValueError, match="slot"):
		launch.launch_extension("team.notes", destination="ask?q=<prompt>")
	open_link.assert_not_called()
	editor.assert_not_called()


# The command is missing or stops answering.
@pytest.mark.parametrize(
	("failure", "reason"),
	[(FileNotFoundError("missing"), "missing"), (subprocess.TimeoutExpired("pad", 30), "30 seconds")],
)
def test_an_unavailable_editor_explains_why_it_could_not_open(editor, failure, reason) -> None:
	editor.side_effect = failure
	with pytest.raises(ide_py_module.IdeError, match=reason):
		launch.launch()


# The command refuses, sometimes because a restored terminal lost its window.
@pytest.mark.parametrize(("message", "reason"), [("access denied", "access denied"), ("ENOENT /tmp/vscode-ipc-x", "new terminal")])
def test_a_refusal_gives_the_team_a_reason_or_a_way_back(editor, message, reason) -> None:
	editor.return_value = subprocess.CompletedProcess([], 1, "", message)
	with pytest.raises(ide_py_module.IdeError, match=reason):
		launch.launch()


# The remote command can report a refusal while exiting successfully.
@pytest.mark.parametrize(
	("stdout", "stderr", "reason"),
	[
		("Command is only available in WSL or inside a Visual Studio Code terminal.", "", "no session"),
		("", "Error when invoking the open command: denied", "denied"),
	],
)
def test_a_refusal_counts_even_with_a_zero_exit_code(editor, stdout, stderr, reason) -> None:
	editor.return_value = subprocess.CompletedProcess([], 0, stdout, stderr)
	with pytest.raises(ide_py_module.IdeError, match=reason):
		launch.launch()


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# Each helper answers through a public operation.

# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The editor receives a single absolute path, even for a name that looks like a flag.
def test_a_folder_and_a_file_reach_the_command_as_one_argument_each(tmp_path, monkeypatch) -> None:
	monkeypatch.chdir(tmp_path)
	command = tmp_path / "team editor"
	command.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> received\n', encoding="utf-8")
	command.chmod(0o700)
	monkeypatch.setattr(ide_py_module, "cli", lambda: str(command))
	folder = Path("--team notes")
	folder.mkdir()
	note = folder / "a & b"
	note.touch()
	launch.launch(folder)
	launch.launch(note)
	assert Path("received").read_text(encoding="utf-8").splitlines() == [str(tmp_path / folder), str(tmp_path / note)]


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

@pytest.fixture
def editor(monkeypatch):
	monkeypatch.setattr(ide_py_module, "cli", lambda: "pad")
	monkeypatch.setattr(ide_py_module, "url_scheme", lambda: "padlink")
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Unix OS")
	run = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
	monkeypatch.setattr(ide_py_module, "_run", run)
	return run


@pytest.fixture
def open_link(monkeypatch):
	opener = Mock()
	monkeypatch.setattr(launch.operating_system_link_py_module, "open_link", opener)
	return opener


@pytest.fixture
def wsl(editor, monkeypatch):
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "WSL OS")
	monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
	return editor
