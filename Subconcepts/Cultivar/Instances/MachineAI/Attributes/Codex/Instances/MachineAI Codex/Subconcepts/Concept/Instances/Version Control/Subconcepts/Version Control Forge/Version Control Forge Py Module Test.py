import ast

from concept_py_module import Concept
import py_bootstrap
from version_control_forge_py_module import Remote
import version_control_py_module
from version_control_remote_py_module import Access


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A caller can send work to the repository without knowing which
# host supplied its address or how it got the sign-in.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# The shared values need no running service.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_the_address_is_the_one_for_the_transfer_and_the_password_stays_private() -> None:
	access = Access(address="https://example.invalid/t/notes", username="t", password="private")
	remote = Remote(owner="t", repo="notes", access=access)
	assert remote.address == access.address and "private" not in repr(remote)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The shared types have no private operations.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# A change of host should leave callers and their tests alone.
def test_only_the_forge_knows_its_host() -> None:
	home = Concept.parse(value="Version Control Forge").to_folder_path()
	for rel in version_control_py_module.listed_paths(under="Subconcepts"):
		if not rel.endswith(".py"):
			continue
		path = py_bootstrap.GROVE_FOLDER_ROOT / rel
		source = path.read_text(encoding="utf-8")
		if "github_forge_py_module" not in source and "git_py_module" not in source:
			continue
		for node in ast.walk(ast.parse(source)):
			if isinstance(node, ast.Import):
				names = {item.name for item in node.names}
			elif isinstance(node, ast.ImportFrom):
				names = {node.module}
			else:
				continue
			if "github_forge_py_module" in names:
				assert path.is_relative_to(home), rel
			if "git_py_module" in names:
				assert not path.is_relative_to(home), rel


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# Each test supplies its own address or reads the actual imports.
