import re
from pathlib import Path
from urllib.parse import unquote

import pytest

import py_bootstrap
from mdai_file_py_module import MdaiNotFoundError
import concept_py_module
import readme_py_module
import version_control_py_module


def test_a_new_application_keeps_its_promises_in_any_checkout(test_grove: Path) -> None:
	old = concept_py_module.grove_promise_facet()
	old.unlink()
	old.with_name(f"{old.stem} Charter.mdai").unlink(missing_ok=True)
	promise_facet = test_grove / "Bakery Grove.mdai"
	text = (
		"# Bakery Grove\n\nBread for everyone.\n\n---\n\n## Maturity\n\n`@Grove Maturity - Alpha`"
		"\n\n---\n\n## Promises\n\n### Hours\n\nOpen daily.\n\n#### Sundays\n\nOpen at noon."
	)
	promise_facet.write_text(text + "\n\n---\n\n## Notes\n\nOther work.\n", encoding="utf-8")
	readme = test_grove / "README.md"
	readme.unlink()
	assert readme_py_module.write()
	generated = readme.read_text(encoding="utf-8")
	assert generated.startswith(f"{text}\n\n---\n\n## Plant One\n\n")
	assert "cogrove-orchard" not in generated
	assert "https://github.com/thejhubbs/cogrove-heirloom" in generated
	visible, reading = generated.split("<details>")
	assert "[`@Inspect the Heirloom Skill`](" in visible
	assert "[`@Set Up an Orchard Skill`](" in visible
	assert "[`@Create a Grove Skill`](" in reading
	assert "[`@Set Up a Grove Skill`](" in reading
	assert reading.count("[`@Tension`](") == 1
	assert "[`Set Up an Orchard Py Module.py`](" in reading
	assert "[`Install Dependencies Py Module.py`](" in reading
	assert "[`@Create a Tension Skill`](" in reading
	for label, path in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", generated):
		if path.startswith("https://"):
			continue
		assert " " not in path
		target = test_grove / unquote(path)
		assert target.is_file() and target.resolve().is_relative_to(test_grove)
		if label.startswith("`@"):
			assert target.stem == label[2:-1]
	assert not readme_py_module.write()
	linked = text.replace("## Promises", "## `@Promise`s").replace("noon", "ten")
	promise_facet.write_text(linked + "\n", encoding="utf-8")
	assert readme_py_module.write()
	assert readme.read_text(encoding="utf-8") == generated.replace("noon", "ten")


def test_setup_reading_follows_shared_steps_at_the_commit(test_grove: Path) -> None:
	folder = test_grove / py_bootstrap.CULTIVAR_INSTANCES / "SampleBakery"
	step = folder / "SampleBakery.mdai"
	step.parent.mkdir(parents=True)
	step.write_text(
		"# SampleBakery\n\n---\n\n## Before opening\n\n"
		"`@Set Up a Grove - Provides a Heading Hook - Takes Part in Grove Setup`\n\n"
		"Check the flour.\n\n---\n\n## Introduces `@MachineAI` Dependencies\n\n"
		"`@MachineAI - Provides a Heading Hook - Introduces MachineAI Dependencies`\n\n"
		"### Commands\n\n#### grain-mill\n\n>=3.5\n\n#### oven-bell\n\nOn `@Mac OS`\n\n"
		"### IDE Extensions\n\n#### bakery.proofing\n", encoding="utf-8",
	)
	before = readme_py_module.render()
	assert "[`@SampleBakery`](" not in before
	assert "grain-mill" not in before and "bakery.proofing" not in before
	version_control_py_module.commit_paths(
		[step.relative_to(test_grove).as_posix()], message="Check supplies at setup", root=test_grove,
	)
	step.unlink()
	generated = readme_py_module.render()
	assert generated.count("[`@SampleBakery`](") == 1
	assert "Check the flour." not in generated
	path = step.relative_to(test_grove).as_posix()
	assert f"[`grain-mill >= 3.5`]({path}) ·" in generated
	# Every machine renders the same README, so the system stands beside the program.
	assert f"[`oven-bell`]({path}) on [`@Mac OS`](" in generated
	assert f"[`bakery.proofing`]({path})" in generated


def test_the_setup_list_reads_commands_and_extensions_even_with_a_bad_package(test_grove: Path) -> None:
	folder = test_grove / py_bootstrap.CULTIVAR_INSTANCES / "SampleBakery"
	step = folder / "SampleBakery.mdai"
	folder.mkdir()
	step.write_text(
		"# SampleBakery\n\n---\n\n## Introduces `@Py` Dependencies\n\n`@Py - Provides a Heading Hook - Introduces Py Dependencies`\n\n"
		"### Python Packages\n\n#### flour\n\nwrong\n\n---\n\n## Introduces `@MachineAI` Dependencies\n\n`@MachineAI - Provides a Heading Hook - Introduces MachineAI Dependencies`\n\n"
		"### Commands\n\n#### grain-mill\n\n>=3.5\n\n### IDE Extensions\n\n#### bakery.proofing\n"
	)
	path = step.relative_to(test_grove).as_posix()
	version_control_py_module.commit_paths([path], message="Ask for a tool and an extension beside a bad range")
	generated = readme_py_module.render()
	assert f"[`grain-mill >= 3.5`]({path})" in generated
	assert f"[`bakery.proofing`]({path})" in generated


def test_an_incomplete_promise_facet_leaves_the_last_readme_alone(test_grove: Path) -> None:
	path = concept_py_module.grove_promise_facet()
	readme = test_grove / "README.md"
	before = readme.read_bytes()
	path.write_text(f"# {path.stem}\n\nBread.\n\n---\n\n## Maturity\n\nAlpha.\n", encoding="utf-8")
	with pytest.raises(MdaiNotFoundError, match="Promises"):
		readme_py_module.write()
	assert readme.read_bytes() == before


def test_the_application_must_be_at_the_root(test_grove: Path) -> None:
	path = concept_py_module.grove_promise_facet()
	path.rename(test_grove / "Subconcepts" / path.name)
	before = (test_grove / "README.md").read_bytes()
	with pytest.raises(ValueError, match="at the root"):
		readme_py_module.write()
	assert (test_grove / "README.md").read_bytes() == before
