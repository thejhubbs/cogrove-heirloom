import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

import py_bootstrap  # noqa: F401

import ide_extension_management_py_module as extensions
import ide_py_module


pytestmark = pytest.mark.usefixtures("dependency_sections")


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A team recommends a spelling extension to everyone who works in its folder.
# Each person can check their editor and choose whether to install it.

# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The publisher writes its name differently from the team.
def test_the_editor_and_the_team_mean_the_same_extension(editor) -> None:
	editor.return_value = _reply("Publisher.Speller\n")
	assert extensions.extension_key("publisher.speller") in extensions.installed()
	assert editor.call_args.args[0] == ["pad", "--show"]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# In a remote window the list begins by naming the place it covers.
def test_the_heading_and_blank_lines_are_not_extensions(editor) -> None:
	editor.return_value = _reply("Extensions installed on WSL: Ubuntu:\n\nPublisher.Speller\npublisher.speller\nteam.tool-2\n")
	assert extensions.installed() == {"publisher.speller", "team.tool-2"}


# A fresh editor has nothing installed.
def test_an_empty_list_is_an_answer(editor) -> None:
	assert extensions.installed() == set()


# The editor can refuse with a zero exit code, or stop partway through a list.
@pytest.mark.parametrize(
	("out", "err", "status", "reason"),
	[
		("Command is only available in WSL or inside a Visual Studio Code terminal.\n", "", 0, "no session"),
		("", "Error when invoking the extension management command: unavailable", 0, "unavailable"),
		("publisher.speller\nCould not finish", "", 0, "Could not finish"),
		("", "permission denied", 1, "permission denied"),
	],
)
def test_an_unavailable_list_cannot_mean_an_extension_is_missing(editor, out, err, status, reason) -> None:
	editor.return_value = subprocess.CompletedProcess([], status, out, err)
	with pytest.raises(ide_py_module.IdeError, match=reason):
		extensions.installed()


# A terminal has lost its window or cannot reach the editor at all.
@pytest.mark.parametrize("failure", [FileNotFoundError("pad"), subprocess.TimeoutExpired("pad", 30)])
def test_a_missing_or_silent_editor_is_reported(editor, failure) -> None:
	editor.side_effect = failure
	with pytest.raises(ide_py_module.IdeError, match="pad"):
		extensions.installed()


# A copied path or option would make the editor do something else.
@pytest.mark.parametrize("name", ["", "speller", "a/b.c", "publisher.name extra", "--other.option", "a.b.c"])
def test_a_bad_id_never_reaches_the_editor_or_the_workspace(editor, tmp_path, name) -> None:
	with pytest.raises(ValueError):
		extensions.install_command(name)
	with pytest.raises(ValueError):
		extensions.install(name)
	with pytest.raises(ValueError):
		extensions.uninstall(name)
	with pytest.raises(ValueError):
		extensions.recommend(tmp_path, extension_ids=[name])
	assert not list(tmp_path.iterdir())
	editor.assert_not_called()


# One person wants the instructions, another asks for the installation.
def test_showing_the_installation_is_separate_from_carrying_it_out(editor) -> None:
	assert extensions.install_command("Publisher.Speller") == "pad --add Publisher.Speller"
	editor.assert_not_called()
	editor.side_effect = [_reply("installed"), _reply("publisher.speller\n")]
	extensions.install("Publisher.Speller")
	assert [call.args[0] for call in editor.call_args_list] == [["pad", "--add", "Publisher.Speller"], ["pad", "--show"]]


# An existing package can be handed to the editor in one piece.
def test_a_ready_package_goes_to_the_editor_by_absolute_path(editor, tmp_path, monkeypatch) -> None:
	monkeypatch.chdir(tmp_path)
	editor.side_effect = [_reply("installed"), _reply("publisher.speller")]
	extensions.install("publisher.speller", package=Path("team package.vsix"))
	assert editor.call_args_list[0].args[0] == ["pad", "--add", str(tmp_path / "team package.vsix")]


# A team member removes the speller and keeps another extension.
def test_removal_checks_the_result(editor) -> None:
	editor.side_effect = [_reply("removed"), _reply("team.other")]
	extensions.uninstall("publisher.speller")
	assert [call.args[0] for call in editor.call_args_list] == [["pad", "--drop", "publisher.speller"], ["pad", "--show"]]


# The editor accepted a request but its list shows no change.
def test_a_successful_exit_does_not_prove_a_change(editor) -> None:
	editor.side_effect = [_reply(""), _reply(""), _reply(""), _reply("Publisher.Speller")]
	with pytest.raises(ide_py_module.IdeError, match="did not list"):
		extensions.install("publisher.speller")
	with pytest.raises(ide_py_module.IdeError, match="still lists"):
		extensions.uninstall("publisher.speller")


# The team checks what would change before writing its recommendations.
def test_recommendations_replace_the_whole_set_without_installing_anything(editor, tmp_path, monkeypatch) -> None:
	monkeypatch.setattr(ide_py_module, "_recommended_extensions_spans", lambda: ("/.pad/wanted.json", "wanted"))
	names = ["team.other", "Publisher.Speller", "publisher.speller"]
	file = extensions.recommend(tmp_path, extension_ids=names, check_only=True)
	assert file == ".pad/wanted.json"
	assert not (tmp_path / ".pad").exists()
	assert extensions.recommend(tmp_path, extension_ids=names) == file
	path = tmp_path / file
	expected = '{\n\t"wanted": [\n\t\t"Publisher.Speller",\n\t\t"team.other"\n\t]\n}\n'
	assert path.read_text(encoding="utf-8") == expected
	assert extensions.recommend(tmp_path, extension_ids=names) is None
	assert extensions.recommend(tmp_path, extension_ids=[], check_only=True) == file
	assert path.read_text(encoding="utf-8") == expected
	assert extensions.recommend(tmp_path, extension_ids=[]) == file
	assert path.read_text(encoding="utf-8") == '{\n\t"wanted": []\n}\n'
	editor.assert_not_called()


@pytest.mark.parametrize("link_folder", [True, False])
def test_recommendations_cannot_replace_another_workspaces_file(tmp_path, monkeypatch, link_folder) -> None:
	monkeypatch.setattr(ide_py_module, "_recommended_extensions_spans", lambda: ("/.pad/wanted.json", "wanted"))
	other = tmp_path / "other"
	other.mkdir()
	original = other / "wanted.json"
	original.write_text("private\n")
	folder = tmp_path / "here/.pad"
	folder.parent.mkdir()
	if link_folder:
		folder.symlink_to(other, target_is_directory=True)
	else:
		folder.mkdir()
		(folder / "wanted.json").symlink_to(original)
	with pytest.raises(ide_py_module.IdeError, match="symbolic links"):
		extensions.recommend(folder.parent, extension_ids=["pub.tool"])
	assert original.read_text() == "private\n"


def test_each_declared_ide_extension_is_asked_of_the_ide(tmp_path: Path, monkeypatch) -> None:
	(tmp_path / "Subconcepts/Cultivar/Instances").mkdir(parents=True)
	result = extensions.check_extensions(tmp_path)
	assert result == (
		"ok",
		"nothing declared under `@MachineAI - IDE Extensions`",
	)
	_declare_ide_extensions(tmp_path, concept="Beta", extensions=["local.cogrove-ide", "pub.tool"])
	_declare_ide_extensions(tmp_path, concept="Alpha", extensions=["Pub.Tool"])
	monkeypatch.setattr(extensions, "_extension_id", lambda: "local.cogrove-ide")
	monkeypatch.setattr(extensions, "install_command", lambda name: f"pad --add {name}")
	monkeypatch.setattr(extensions, "installed", lambda: {"local.cogrove-ide", "pub.tool", "other.one"})
	result = extensions.check_extensions(tmp_path)
	assert result == ("ok", "local.cogrove-ide, Pub.Tool")
	monkeypatch.setattr(extensions, "installed", lambda: {"other.one"})
	result = extensions.check_extensions(tmp_path)
	assert result[0] == "fail"
	assert result[1] == (
		"Missing extensions: local.cogrove-ide (Beta.mdai): run install_a_cogrove_ide_extension_py_script; "
		"Pub.Tool (Alpha.mdai, Beta.mdai): `pad --add Pub.Tool`"
	)


def test_the_advice_for_a_local_extension_uses_the_committed_name(test_grove: Path, monkeypatch) -> None:
	manifest = next(test_grove.rglob("CoGrove IDE Extension.mdai")).with_name("package.json")
	data = json.loads(manifest.read_text())
	own = f"{data['publisher']}.{data['name']}"
	monkeypatch.setattr(extensions, "installed", lambda: set())
	before = extensions.check_extensions(test_grove)
	assert before[0] == "fail" and own in before[1]
	assert "run install_a_cogrove_ide_extension_py_script" in before[1]
	manifest.write_text(json.dumps({**data, "name": "new-name"}))
	assert extensions.check_extensions(test_grove) == before


def test_an_editor_without_a_session_cannot_report_every_extension_missing(tmp_path: Path, monkeypatch) -> None:
	_declare_ide_extensions(tmp_path, concept="Alpha", extensions=["pub.tool", "local.cogrove-ide"])

	def _decline(argv, **options):
		return subprocess.CompletedProcess(
			argv, 0, stdout="Command is only available in WSL or inside a Visual Studio Code terminal.\n", stderr=""
		)

	monkeypatch.setattr(ide_py_module, "_run", _decline)
	result = extensions.check_extensions(tmp_path)
	assert result[0] == "warn"
	assert "no session" in result[1]
	assert "pub.tool" not in result[1]
	assert "install_a_cogrove_ide_extension_py_script" not in result[1]


def test_an_invalid_extension_names_who_declared_it(tmp_path: Path) -> None:
	_declare_ide_extensions(tmp_path, concept="Alpha", extensions=["--bad.id"])
	with pytest.raises(ValueError, match="Alpha.mdai.*--bad.id"):
		extensions.check_extensions(tmp_path)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# Each case reaches the editor through a public operation.

# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The team installs the speller and takes it out again through a local stand-in.
def test_install_and_remove_round_trip_through_the_cli(tmp_path, monkeypatch) -> None:
	monkeypatch.chdir(tmp_path)
	command = tmp_path / "pad"
	command.write_text(
		'#!/bin/sh\ncase "$1" in\n'
		'--add) echo "$2" > enabled ;;\n'
		'--show) cat enabled ;;\n'
		'--drop) : > enabled ;;\nesac\n',
		encoding="utf-8",
	)
	command.chmod(0o700)
	_pad(monkeypatch, command=str(command))
	extensions.install("publisher.speller")
	assert extensions.installed() == {"publisher.speller"}
	extensions.uninstall("publisher.speller")
	assert extensions.installed() == set()


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

def _reply(text: str):
	return subprocess.CompletedProcess([], 0, text, "")


def _pad(monkeypatch, *, command: str) -> None:
	monkeypatch.setattr(ide_py_module, "install_extension_line", lambda source: [command, "--add", str(source)])
	monkeypatch.setattr(ide_py_module, "uninstall_extension_line", lambda name: [command, "--drop", name])
	monkeypatch.setattr(ide_py_module, "list_extensions_line", lambda: [command, "--show"])


@pytest.fixture
def editor(monkeypatch):
	_pad(monkeypatch, command="pad")
	run = Mock(return_value=_reply(""))
	monkeypatch.setattr(ide_py_module, "_run", run)
	return run


def _declare_ide_extensions(root: Path, *, concept: str, extensions: list[str]) -> None:
	lines = [f"# {concept}", "", "---", "", "## Introduces MachineAI Dependencies", "", "### IDE Extensions", ""]
	for extension in extensions:
		lines.extend([f"#### {extension}", ""])
	(root / f"{concept}.mdai").write_text("\n".join(lines) + "\n", encoding="utf-8")
