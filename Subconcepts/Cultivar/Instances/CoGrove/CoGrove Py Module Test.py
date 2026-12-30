import subprocess
from pathlib import Path

import pytest

import cogrove_py_module
import dependency_py_module
import heading_hook_py_module
import py_lib_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The mill supplies a bakery. Its owner can check the relationship before
# the bakery has installed any tools.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

def test_a_cultivar_declares_its_peer(bakery):
	with heading_hook_py_module.one_scan(shared_files=bakery, include_artifacts=False):
		peers, problems = cogrove_py_module.declared_peers()
	assert not problems
	assert peers["Bakery"] == {"Mill"}


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("listing", [
	"#### Mill", "#### `@Bakery`", "#### `@Mill`\n\n#### `@Mill`", "##### `@Mill`",
	"#### `@Mill`\n\nwords", "#### `@Mill - Floor`", "### `@Mill`", "",
])
def test_a_broken_list_names_the_bakery(bakery, listing):
	bakery[_SHOP] = bakery[_SHOP].replace(b"#### `@Mill`", listing.encode())
	with heading_hook_py_module.one_scan(shared_files=bakery, include_artifacts=False):
		_, problems = cogrove_py_module.declared_peers()
	assert problems and problems[0][0] == _SHOP


def test_an_unmoved_declaration_gives_its_owner_the_next_step(bakery):
	bakery[_SHOP] = b"# Bakery\n\n---\n\n## Uses\n\n### `@Mill`\n"
	with heading_hook_py_module.one_scan(shared_files=bakery, include_artifacts=False):
		_, problems = cogrove_py_module.declared_peers()
	assert problems[0][:2] == (_SHOP, 5)
	assert "Move Uses" in problems[0][2]


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

def test_git_identity_fails_on_either_key_unset(tmp_path: Path, monkeypatch) -> None:
	# The identity of the `@Machine` itself is kept out of the test.
	for scope in ("GLOBAL", "SYSTEM"):
		monkeypatch.setenv(f"GIT_CONFIG_{scope}", str(tmp_path / "absent"))
	_git("init", "-q", root=tmp_path)
	result = cogrove_py_module._check_commit_identity(tmp_path)
	assert result[0] == "fail"
	assert "user.name and user.email unset" in result[1]
	_git("config", "user.name", "t", root=tmp_path)
	result = cogrove_py_module._check_commit_identity(tmp_path)
	assert result[0] == "fail"
	assert "user.email unset" in result[1]
	_git("config", "user.email", "t@t", root=tmp_path)
	assert cogrove_py_module._check_commit_identity(tmp_path)[0] == "ok"


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

def test_the_absent_mill_reaches_the_inspection_through_both_hooks(bakery):
	del bakery[_MILL]
	with heading_hook_py_module.one_scan(shared_files=bakery, include_artifacts=False):
		need, = [need for need in dependency_py_module.needs(py_lib_py_module.CommittedFiles()) if need.name == "cultivars"]
		with pytest.raises(dependency_py_module.DependencyError, match=f"{_SHOP}.*Mill"):
			need.read()


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_SHOP = "Subconcepts/Cultivar/Instances/Bakery/Bakery.mdai"
_MILL = "Subconcepts/Cultivar/Instances/Mill/Mill.mdai"


@pytest.fixture
def bakery():
	return {
		_SHOP: (
			"# Bakery\n\n---\n\n## Introduces `@CoGrove` Dependencies\n\n"
			"`@CoGrove - Provides a Heading Hook - Introduces CoGrove Dependencies`\n\n"
			"### `@Cultivar`s\n\n#### `@Mill`\n"
		).encode(),
		_MILL: b"# Mill\n",
		"Subconcepts/Cultivar/Instances/CoGrove/CoGrove.mdai": (
			b"# CoGrove\n\n---\n\n## Manages Dependencies\n\n"
			b"`@Dependency - Provides a Heading Hook - Manages Dependencies`\n\n---\n\n"
			b"## Provides a `@Heading Hook`\n\n### Introduces `@CoGrove` Dependencies\n"
		),
		"Subconcepts/Cultivar/Instances/CoGrove/Attributes/Codex/Instances/CoGrove Codex/Subconcepts/Concept/Instances/Dependency/Dependency.mdai":
			b"# Dependency\n\n---\n\n## Provides a `@Heading Hook`\n\n### Manages Dependencies\n",
	}


def _git(*args: str, root: Path) -> None:
	subprocess.run(
		["git", "-C", str(root), *args],
		check=True,
		capture_output=True,
		text=True,
	)
