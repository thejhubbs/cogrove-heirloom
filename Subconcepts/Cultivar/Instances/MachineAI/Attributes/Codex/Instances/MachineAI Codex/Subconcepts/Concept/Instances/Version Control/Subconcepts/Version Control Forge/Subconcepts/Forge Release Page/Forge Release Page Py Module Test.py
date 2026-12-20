import json
from unittest.mock import Mock

import pytest

import forge_release_page_py_module
import github_forge_py_module
from version_control_forge_py_module import Refused


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# The tag already exists. Its page has a title and notes.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# Publication takes a single call.


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

def test_a_page_is_published_for_the_existing_tag(monkeypatch: pytest.MonkeyPatch) -> None:
	address = "https://github.com/t/grove/releases/tag/v1"
	remote = github_forge_py_module.remote(owner="t", repo="grove", token="secret")
	send = Mock(return_value=github_forge_py_module.Answer(
		status=201, headers={}, body=json.dumps({"html_url": address}).encode()
	))
	monkeypatch.setattr(github_forge_py_module, "_send", send)
	assert forge_release_page_py_module.make_release_page(remote, tag="v1", title="Title", text="Notes") == address
	call = send.call_args.kwargs
	assert call["method"] == "POST" and call["url"].endswith("/releases")
	assert json.loads(call["body"]) == {"tag_name": "v1", "name": "Title", "body": "Notes"}
	send.return_value = github_forge_py_module.Answer(status=422, headers={}, body=b"{}")
	with pytest.raises(Refused):
		forge_release_page_py_module.make_release_page(remote, tag="v1", title="Title", text="Notes")


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The page has no private operations.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# The host receives the title and notes as given.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

# The test supplies the two replies directly.
