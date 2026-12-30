from pathlib import Path

import pytest

import command_py_module
import dependency_py_module
import machineai_gate_py_module
import machineai_py_module
import quality_gate_py_module
import version_control_py_module


def test_ignore_findings_name_each_section_and_leave_the_files_alone(test_grove: Path) -> None:
	check, _ = machineai_gate_py_module.checks()
	assert check.tier == "fast" and not check.packages
	locations = set()
	for name in ("GroveDb Data", "Ts Language"):
		path = next(test_grove.rglob(name + ".mdai"))
		text = path.read_text()
		before, heading, answer = text.partition("## Introduces `@MachineAI` Dependencies")
		path.write_text(before + heading + answer.replace("```", ""))
		locations.add((path.relative_to(test_grove).as_posix(), before.count("\n") + 1))
	version_control_py_module.commit_paths([path for path, _ in locations], message="Lose two fences")
	with quality_gate_py_module.checked_files() as files:
		findings = check.run(files)
	assert {(finding.path, finding.start_line) for finding in findings} == locations
	assert all(finding.code == "ignore-declaration" and "closed fence" in finding.message for finding in findings)
	assert not version_control_py_module.uncommitted_paths()


def test_the_gate_checks_the_commit_even_when_a_draft_fixes_both_files(test_grove: Path) -> None:
	check, _ = machineai_gate_py_module.checks()
	originals = {name: (test_grove / name).read_bytes() for name in (".gitignore", ".ignore")}
	(test_grove / ".gitignore").write_text("# Missing the exclusions\n")
	(test_grove / ".ignore").unlink()
	version_control_py_module.commit_paths(list(originals), message="Lose the ignore rules")
	for name, data in originals.items():
		(test_grove / name).write_bytes(data)
	expected = version_control_py_module.ignore_files(machineai_py_module.declared_ignores(test_grove))
	assert not dependency_py_module.stale_files(test_grove, expected=expected)
	with quality_gate_py_module.checked_files() as files:
		findings = check.run(files)
	assert [finding.path for finding in findings] == [".gitignore", ".ignore"]
	assert all(finding.code == "ignore-file-stale" for finding in findings)


@pytest.mark.parametrize("body", ["unknown", "On `@Caddyfile`"])
def test_a_bad_request_is_reported_without_using_the_command(test_grove: Path, monkeypatch, body: str) -> None:
	_, check = machineai_gate_py_module.checks()
	assert check.tier == "fast" and not check.packages
	path = next(test_grove.rglob("GroveHost Machine Entry Point.mdai"))
	before, heading, answer = path.read_text().partition("## Introduces `@MachineAI` Dependencies")
	path.write_text(before + heading + answer.replace(">=2.8", body))
	rel = path.relative_to(test_grove).as_posix()
	version_control_py_module.commit_paths([rel], message="Break the request for Caddy")
	monkeypatch.setattr(command_py_module, "_machine_path", lambda _: 1 / 0)
	with quality_gate_py_module.checked_files() as files:
		finding, = check.run(files)
	assert finding.path == rel and finding.start_line == before.count("\n") + 1
	assert finding.code == "command-declaration"
	assert "declares caddy" in finding.message and body.removeprefix("On ") in finding.message
