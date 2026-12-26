import re
from pathlib import Path

import pytest

import py_bootstrap  # noqa: F401
from mdai_file_py_module import MdaiFile, MdaiNotFoundError
import readme_py_module


def test_a_new_application_keeps_its_promises_in_any_checkout(test_grove: Path) -> None:
	declaration = next(test_grove.rglob("Grove.mdai"))
	old = readme_py_module.application_path()
	promise_facet = test_grove / "Bakery Grove.mdai"
	declaration.write_text(
		declaration.read_text(encoding="utf-8").replace(f"/{old.name}", f"/{promise_facet.name}"), encoding="utf-8"
	)
	text = (
		"# Bakery Grove\n\nBread for everyone.\n\n---\n\n## Maturity\n\n`@Grove Maturity - Alpha`"
		"\n\n---\n\n## Promises\n\n### Hours\n\nOpen daily.\n\n#### Sundays\n\nOpen at noon."
	)
	promise_facet.write_text(text + "\n\n---\n\n## Notes\n\nOther work.\n", encoding="utf-8")
	readme = test_grove / "README.md"
	readme.unlink()
	assert readme_py_module.write()
	plant = MdaiFile.read_concept_reference("Readme File Template - Format - Plant One")
	generated = readme.read_text(encoding="utf-8")
	assert generated == f"{text}\n\n---\n\n## Plant One\n\n{plant}\n"
	setup, create = re.findall(r"^```\n(.*?)\n```$", generated, re.MULTILINE | re.DOTALL)
	assert "git --version" in setup
	assert "https://github.com/thejhubbs/cogrove-orchard.git" in setup
	assert "AGENTS.md" in setup
	assert "`@Create a Grove`" in create
	assert "<repository link>" in create
	assert not readme_py_module.write()
	linked = text.replace("## Promises", "## `@Promise`s").replace("noon", "ten")
	promise_facet.write_text(linked + "\n", encoding="utf-8")
	assert readme_py_module.write()
	assert readme.read_text(encoding="utf-8") == generated.replace("noon", "ten")


def test_an_incomplete_promise_facet_leaves_the_last_readme_alone(test_grove: Path) -> None:
	path = readme_py_module.application_path()
	readme = test_grove / "README.md"
	before = readme.read_bytes()
	path.write_text(f"# {path.stem}\n\nBread.\n\n---\n\n## Maturity\n\nAlpha.\n", encoding="utf-8")
	with pytest.raises(MdaiNotFoundError, match="Promises"):
		readme_py_module.write()
	assert readme.read_bytes() == before


def test_the_application_must_be_at_the_root(test_grove: Path) -> None:
	declaration = next(test_grove.rglob("Grove.mdai"))
	old = readme_py_module.application_path()
	declaration.write_text(
		declaration.read_text(encoding="utf-8").replace(f"/{old.name}", "/../Other.mdai"), encoding="utf-8"
	)
	with pytest.raises(ValueError, match="Application"):
		readme_py_module.application_path()
