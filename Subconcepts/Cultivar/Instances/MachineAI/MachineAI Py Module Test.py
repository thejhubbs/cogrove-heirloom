from pathlib import Path

import pytest

import dependency_py_module
import ide_extension_management_py_module as extensions
import ide_py_module
import machineai_py_module


pytestmark = pytest.mark.usefixtures("dependency_sections")


# A recommended extension can be missing even when all the local files agree.
def test_the_editor_has_to_confirm_the_recommendation(tmp_path: Path, monkeypatch) -> None:
	(tmp_path / "Proofreader.mdai").write_text(
		"# Proofreader\n\n---\n\n## Introduces MachineAI Dependencies\n\n"
		"### IDE Extensions\n\n#### pub.tool\n\n### Version Control\n\n#### Ignores\n\nmissing fence\n"
	)
	monkeypatch.setattr(ide_py_module, "recommended_extensions_path", lambda: "extensions.json")
	monkeypatch.setattr(ide_py_module, "recommended_extensions_text", lambda ids: str(ids))
	monkeypatch.setattr(extensions, "_extension_id", lambda: None)
	monkeypatch.setattr(extensions, "install_command", lambda name: f"pad --add {name}")
	monkeypatch.setattr(extensions, "installed", lambda: set())
	ids = list(extensions.declared_extensions(tmp_path))
	extensions.recommend(tmp_path, extension_ids=ids)
	assert not extensions.recommend(tmp_path, extension_ids=ids)

	def inspect():
		request = dependency_py_module.Inspection(root=tmp_path, environ={})
		machineai_py_module.manage_dependencies(request)
		return {check["name"]: check for check in request.checks}

	missing = inspect()
	assert missing["ignore files"]["status"] == "fail"
	assert missing["commands"]["status"] == "ok"
	assert missing["ide extensions"]["status"] == "fail"
	assert "pub.tool (Proofreader.mdai)" in missing["ide extensions"]["detail"]
	monkeypatch.setattr(extensions, "installed", lambda: {"pub.tool"})
	assert inspect()["ide extensions"]["status"] == "ok"

	def offline():
		raise ide_py_module.IdeError("No session")

	monkeypatch.setattr(extensions, "installed", offline)
	assert inspect()["ide extensions"]["status"] == "warn"
