from pathlib import Path
from types import SimpleNamespace

import pytest

import py_bootstrap
import aic_py_module
import dependency_py_module
import heading_hook_py_module


# Several sources can need the same account.
def test_each_name_keeps_its_first_spelling_and_all_declaring_paths(monkeypatch) -> None:
	fixtures = [
		("Alpha.mdai", "### connectors\n\n#### gmail"),
		("Beta.mdai", "### Connectors\n\n#### Gmail\n\n#### Google Docs"),
		("Notes.mdai", "### Connectors\n\n#### GMAIL\n\n#### Calendar"),
	]
	monkeypatch.setattr(heading_hook_py_module, "collect", lambda hook, **_: [
		{"path": path, "line": 5, "mdai_heading": "Introduces AIC Dependencies", "answer": text}
		for path, text in fixtures
	])
	root = py_bootstrap.GROVE_FOLDER_ROOT
	assert aic_py_module._declared_connectors(root) == {
		"Calendar": ["Notes.mdai"],
		"gmail": ["Alpha.mdai", "Beta.mdai", "Notes.mdai"],
		"Google Docs": ["Beta.mdai"],
	}


@pytest.mark.usefixtures("dependency_sections")
@pytest.mark.parametrize("entry", ["#### Gmail\n\na name", "#### Gmail\n\n#### gmail", "#### Gmail\n\n##### subentry"])
def test_an_unreadable_request_is_refused_before_contacting_a_service(tmp_path: Path, monkeypatch, entry) -> None:
	(tmp_path / "Source.mdai").write_text(
		"# Source\n\n---\n\n## Introduces AIC Dependencies\n\n### Connectors\n\n" + entry + "\n"
	)
	need, = aic_py_module.needs(SimpleNamespace(root=tmp_path))
	with pytest.raises(dependency_py_module.DeclarationError, match="Source.mdai"):
		need.read()
