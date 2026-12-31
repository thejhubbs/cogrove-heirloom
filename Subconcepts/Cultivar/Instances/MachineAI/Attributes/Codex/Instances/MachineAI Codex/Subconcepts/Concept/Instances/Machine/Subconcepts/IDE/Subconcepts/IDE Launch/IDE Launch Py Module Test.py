import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

import py_bootstrap  # noqa: F401

import ide_launch_py_module as launch
import ide_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A team keeps its notes in the editor. A reminder can lead back to a
# conversation inside an extension.

# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The team saves a link before it knows which question to ask.
def test_an_extension_link_can_wait_for_its_prompt(editor) -> None:
	link = launch.extension_link("team.notes", destination="ask?q=<prompt>")
	assert link == "padlink://team.notes/ask?q=<prompt>"
	editor.assert_not_called()


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# A team member opens the editor before choosing a folder.
def test_the_editor_can_start_on_its_own(editor) -> None:
	assert launch.launch() is None
	assert editor.call_args.args[0] == ["pad"]


# A teammate pastes a whole link or leaves a space in the question.
@pytest.mark.parametrize(
	("extension", "destination"),
	[("team/notes", "ask"), ("team.notes", ""), ("team.notes", "/ask"), ("team.notes", "https://site"), ("team.notes", "ask?q=a b")],
)
def test_a_bad_destination_makes_no_link(editor, extension, destination) -> None:
	with pytest.raises(ValueError):
		launch.extension_link(extension, destination=destination)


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

# None.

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
	run = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
	monkeypatch.setattr(ide_py_module, "_run", run)
	return run
