import json
from datetime import datetime
from pathlib import Path

import pytest

import coding_agent_harness_connector_py_module as connectors
import concept_py_module
import daysteward_connector_source_py_module
import install_dependencies_py_module
import daysteward_registerbook_source_py_module
import sync_a_daysteward_registerbook_source_py_module
import sync_daysteward_registerbooks_py_module
import system_probe_py_module

_KIND = "DaySteward Connector Source"
_ACCOUNT = "Home Mail Account"
_SOURCE = "Home Inbox"
_NOW = datetime(2026, 11, 10, 11, 0)
_LATER = datetime(2026, 11, 10, 12, 0)


@pytest.fixture
def grove(tmp_path, monkeypatch):
	rows = []

	def add(name, *, parent, body="", kind="artifact"):
		path = tmp_path / parent / f"{name}.mdai"
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(f"# {name}\n\n---\n\n{body}\n", encoding="utf-8")
		rows.append({"concept": name, "parent_concept": parent, "concept_kind": kind, "path": str(path), "facet": "spec"})
		return path

	add(_KIND, parent="DaySteward RegisterBook Source", kind="variant")
	for book, wrapper, provider in (
		("DaySteward Inbox", "E Mail", "Mail Service"),
		("DaySteward Calendar", "E Calendar", "Calendar Service"),
		("DaySteward Notebook", "E Document", "Document Service"),
	):
		add(book, parent="DaySteward RegisterBook", kind="variant")
		add(wrapper, parent="Concept", kind="instance", body=f"## Support\n\n`@{provider}`")
		add(provider, parent=wrapper, kind="instance")
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda: rows)
	monkeypatch.setattr(sync_a_daysteward_registerbook_source_py_module, "_calendar", lambda: [])
	monkeypatch.setattr(sync_a_daysteward_registerbook_source_py_module, "_now", lambda: _NOW)
	return add


def _account(grove, *, name=_ACCOUNT, wrapper="E Mail", provider="Mail Service", identity="home@example.test"):
	return grove(name, parent=wrapper, body=f"## Provider\n\n`@{provider}`\n\n---\n\n## Identity\n\n{identity}")


def _source(grove, *, name=_SOURCE, book="DaySteward Inbox", link=f"## Account\n\n`@{_ACCOUNT}`"):
	return grove(name, parent=_KIND, body=f"{link}\n\n---\n\n## {book} Preferences\n\nOnly this team.")


@pytest.mark.parametrize(("book", "wrapper", "provider"), [
	("DaySteward Inbox", "E Mail", "Mail Service"),
	("DaySteward Calendar", "E Calendar", "Calendar Service"),
	("DaySteward Notebook", "E Document", "Document Service"),
])
def test_open_names_the_private_account_without_returning_the_sign_in(grove, book, wrapper, provider) -> None:
	path = _account(grove, wrapper=wrapper, provider=provider)
	_source(grove, book=book)
	opened = sync_a_daysteward_registerbook_source_py_module.open_read(_SOURCE)
	assert opened["account"] == {"name": _ACCOUNT, "path": str(path), "wrapper": wrapper}
	assert "home@example.test" not in json.dumps(opened)


def test_sources_keep_their_own_read_positions_even_when_they_share_an_account(grove, monkeypatch) -> None:
	account = _account(grove)
	before = account.read_bytes()
	_account(grove, name="Work Mail Account", identity="work@example.test")
	_source(grove)
	_source(grove, name="Other Inbox")
	_source(grove, name="Work Inbox", link="## Account\n\n`@Work Mail Account`")
	sync = sync_a_daysteward_registerbook_source_py_module
	assert sync.open_read(_SOURCE)["account"]["name"] == _ACCOUNT
	sync.close_read(_SOURCE, read={})
	monkeypatch.setattr(sync, "_now", lambda: _LATER)
	assert sync.open_read("Work Inbox")["account"]["name"] == "Work Mail Account"
	sync.close_read("Work Inbox", read={})
	assert sync.open_read("Other Inbox")["account"]["name"] == _ACCOUNT
	sync.fail_read("Other Inbox", error="No access.")
	rows = sync_daysteward_registerbooks_py_module.sources()
	assert {row["name"]: row["sync_state"]["last_successful_read"] for row in rows} == {
		_SOURCE: _NOW.isoformat(), "Other Inbox": None, "Work Inbox": _LATER.isoformat()
	}
	assert account.read_bytes() == before


@pytest.mark.parametrize("link", [
	"## Account", "## Account\n\nHome Mail Account", "## Account\n\n`@Missing`",
	"## Account\n\n`@Home Mail Account` and `@Other Mail Account`",
	"## Account\n\n`@Home Mail Account`\n\n---\n\n## Connector\n\nOld service",
])
def test_a_broken_account_never_falls_back_to_the_active_sign_in(grove, link) -> None:
	_account(grove)
	path = _source(grove, link=link)
	before = path.read_bytes()
	with pytest.raises(ValueError):
		sync_a_daysteward_registerbook_source_py_module.open_read(_SOURCE)
	assert path.read_bytes() == before


@pytest.mark.parametrize("options", [
	{"identity": ""}, {"identity": "first\nsecond"}, {"provider": "Unknown"},
	{"provider": "Unlisted"}, {"wrapper": "E Document", "provider": "Document Service"},
])
def test_an_account_must_resolve_to_one_supported_provider_for_the_book(grove, options) -> None:
	grove("Unlisted", parent="E Mail", kind="instance")
	_account(grove, **options)
	_source(grove)
	record = daysteward_registerbook_source_py_module.record(_SOURCE)
	with pytest.raises(ValueError):
		daysteward_connector_source_py_module.account(record)


def test_a_broken_link_during_a_read_does_not_advance_the_source(grove) -> None:
	path = _account(grove)
	_source(grove)
	sync = sync_a_daysteward_registerbook_source_py_module
	sync.open_read(_SOURCE)
	path.write_text("# Home Mail Account\n", encoding="utf-8")
	for action in (sync.check_read, sync.close_read):
		with pytest.raises(ValueError, match="Provider"):
			action(_SOURCE, read={})
	state = sync.fail_read(_SOURCE, error="Account missing.")["sync_state"]
	assert state["last_successful_read"] is None
	assert "Account missing" in state["last_error"]


def test_an_existing_direct_source_can_link_in_place_after_a_successful_read(grove) -> None:
	_account(grove)
	path = _source(grove, link="## Connector\n\nMail Service")
	sync = sync_a_daysteward_registerbook_source_py_module
	assert "account" not in sync.open_read(_SOURCE)
	sync.close_read(_SOURCE, read={})
	text = path.read_text(encoding="utf-8").replace("## Connector\n\nMail Service", "## Account\n\n`@Home Mail Account`")
	path.write_text(text, encoding="utf-8")
	opened = sync.open_read(_SOURCE)
	assert opened["source"] == _SOURCE
	assert opened["sync_state"]["last_successful_read"] == _NOW.isoformat()
	assert "Only this team." in Path(opened["record"]).read_text(encoding="utf-8")
	assert opened["account"]["name"] == _ACCOUNT


# A source is private and comes and goes independently of the account.
def test_the_last_source_removes_the_requirement_but_keeps_the_account(test_grove: Path, monkeypatch) -> None:
	def add(name: str, *, parent: str, body: str) -> Path:
		folder = concept_py_module.path_to_file(parent).parent
		path = folder / "Artifacts" / name / f"{name}.mdai"
		path.parent.mkdir(parents=True)
		path.write_text(f"# {name}\n\n---\n\n{body}\n")
		return path

	before = install_dependencies_py_module.collect_declarations(test_grove)
	account = add(_ACCOUNT, parent="E Mail", body="## Provider\n\n`@Gmail`\n\n---\n\n## Identity\n\nhome@example.test")
	original = account.read_bytes()
	source = (
		f"## Account\n\n`@{_ACCOUNT}`\n\n---\n\n## Depends On\n\n"
		"`@Dependency - Provides a Heading Hook - Depends On`\n\n"
		"### Connectors\n\n#### Gmail\n\n---\n\n## DaySteward Inbox Preferences\n\nOnly arrivals."
	)
	first, second = [add(name, parent=_KIND, body=source) for name in (_SOURCE, "Second Inbox")]
	sources = daysteward_registerbook_source_py_module
	record = sources.record(_SOURCE)
	assert daysteward_connector_source_py_module.account(record)["name"] == _ACCOUNT
	sources.read_began(record, now=_NOW)
	sources.read_closed(record)
	assert sources.sync_state(record)["last_successful_read"]
	# No name, path or identity from either private file enters an installer output.
	assert install_dependencies_py_module.collect_declarations(test_grove) == before

	monkeypatch.setattr(connectors, "instance_path", lambda: Path("Default Harness.mdai"))
	monkeypatch.setattr(connectors, "connectors_address", lambda *, preference: "settings")
	monkeypatch.setattr(connectors, "connectors_on", lambda *, preference: set())
	for remaining in ([first, second], [second], []):
		status, detail = connectors.check_grove(root=test_grove, environ={})
		assert status == ("fail" if remaining else "ok")
		for path in (first, second):
			assert (path.relative_to(test_grove).as_posix() in detail) == (path in remaining)
		if remaining:
			remaining[0].unlink()
	assert account.read_bytes() == original
