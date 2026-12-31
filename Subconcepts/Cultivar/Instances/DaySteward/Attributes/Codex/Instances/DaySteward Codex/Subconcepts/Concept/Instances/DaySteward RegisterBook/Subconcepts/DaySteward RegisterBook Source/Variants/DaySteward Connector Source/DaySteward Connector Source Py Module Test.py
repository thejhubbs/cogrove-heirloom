import json
from datetime import datetime
from pathlib import Path

import pytest

import py_bootstrap

import artifact_history_py_module
import version_control_repository_py_module
import version_control_py_module
import coding_agent_harness_connector_py_module as connectors
import coding_agent_harness_py_module
import concept_py_module
import daysteward_connector_source_py_module
import grove_version_control_py_module
import aic_py_module
import dependency_py_module
import daysteward_registerbook_source_py_module
import py_lib_py_module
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
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	rows = []

	def add(name, *, parent, body="", kind="artifact"):
		parent_dir = tmp_path / py_bootstrap.CULTIVAR_INSTANCES / "DaySteward" / parent
		if kind == "artifact":
			parent_dir = parent_dir / "Artifacts" / name
		path = parent_dir / f"{name}.mdai"
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(f"# {name}\n\n---\n\n{body}\n", encoding="utf-8")
		rel = path.relative_to(tmp_path).as_posix()
		if kind == "artifact":
			artifact_history_py_module.commit_paths([rel], message="Set up an account or source")
		rows.append({
			"concept": name, "parent_concept": parent, "concept_kind": kind, "path": rel, "facet": "promise_facet",
			"text": path.read_text(encoding="utf-8"),
		})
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
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda **_: rows)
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
	assert opened["account"] == {"name": _ACCOUNT, "path": path.relative_to(py_bootstrap.GROVE_FOLDER_ROOT).as_posix(), "wrapper": wrapper}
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
	artifact_history_py_module.commit_paths(
		[path.relative_to(py_bootstrap.GROVE_FOLDER_ROOT).as_posix()], message="Remove the provider"
	)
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
	artifact_history_py_module.commit_paths(
		[path.relative_to(py_bootstrap.GROVE_FOLDER_ROOT).as_posix()], message="Link an account"
	)
	opened = sync.open_read(_SOURCE)
	assert opened["source"] == _SOURCE
	assert opened["sync_state"]["last_successful_read"] == _NOW.isoformat()
	assert "Only this team." in (py_bootstrap.GROVE_FOLDER_ROOT / opened["record"]).read_text(encoding="utf-8")
	assert opened["account"]["name"] == _ACCOUNT


# A source is private and comes and goes independently of the account.
def test_a_saved_edit_to_the_provider_list_does_not_change_the_account(test_grove: Path) -> None:
	owner = concept_py_module.path_to_file("E Mail")
	source = concept_py_module.path_to_file(_KIND)
	account_path = owner.parent / "Artifacts" / _ACCOUNT / f"{_ACCOUNT}.mdai"
	source_path = source.parent / "Artifacts" / _SOURCE / f"{_SOURCE}.mdai"
	artifact_history_py_module.save_changes({
		account_path.relative_to(test_grove).as_posix(): (
			f"# {_ACCOUNT}\n\n---\n\n## Provider\n\n`@Gmail`\n\n---\n\n## Identity\n\nhome@example.test\n"
		).encode(),
		source_path.relative_to(test_grove).as_posix(): (
			f"# {_SOURCE}\n\n---\n\n## Account\n\n`@{_ACCOUNT}`\n\n---\n\n## DaySteward Inbox Preferences\n\nTeam mail.\n"
		).encode(),
	}, message="Connect an inbox")
	record = daysteward_registerbook_source_py_module.record(_SOURCE)
	owner.write_text(owner.read_text().replace("`@Gmail`", "No providers."))
	assert daysteward_connector_source_py_module.account(record)["name"] == _ACCOUNT
	version_control_py_module.commit_paths([owner.relative_to(test_grove).as_posix()], message="Withdraw mail support")
	with pytest.raises(ValueError, match="outside the support"):
		daysteward_connector_source_py_module.account(record)


def test_the_last_source_removes_the_requirement_but_keeps_the_account(test_grove: Path, tmp_path: Path, monkeypatch) -> None:
	def add(name: str, *, parent: str, body: str) -> Path:
		folder = concept_py_module.path_to_file(parent).parent
		path = folder / "Artifacts" / name / f"{name}.mdai"
		path.parent.mkdir(parents=True)
		path.write_text(f"# {name}\n\n---\n\n{body}\n")
		return path

	account = add(_ACCOUNT, parent="E Mail", body="## Provider\n\n`@Gmail`\n\n---\n\n## Identity\n\nhome@example.test")
	original = account.read_bytes()
	source = (
		f"## Account\n\n`@{_ACCOUNT}`\n\n---\n\n## Introduces `@AIC` Dependencies\n\n"
		"`@AIC - Provides a Heading Hook - Introduces AIC Dependencies`\n\n"
		"### Connectors\n\n#### Gmail\n\n---\n\n## DaySteward Inbox Preferences\n\nOnly arrivals."
	)
	first, second = [add(name, parent=_KIND, body=source) for name in (_SOURCE, "Second Inbox")]
	artifact_history_py_module.commit_paths(
		[p.relative_to(test_grove).as_posix() for p in (account, first, second)], message="Connect two sources"
	)
	sources = daysteward_registerbook_source_py_module
	record = sources.record(_SOURCE)
	assert daysteward_connector_source_py_module.account(record)["name"] == _ACCOUNT
	sources.read_began(record, now=_NOW)
	sources.read_closed(record)
	assert sources.sync_state(record)["last_successful_read"]
	# No name, path or identity from either private file enters an installer output.
	need, = aic_py_module.needs(py_lib_py_module.CommittedFiles())
	assert need.prepare(need.read(), tmp_path) == dependency_py_module.Repair()

	monkeypatch.setattr(connectors, "instance_path", lambda: Path("Default Harness.mdai"))
	monkeypatch.setattr(connectors, "_connectors_address", lambda *, preference: "settings")
	monkeypatch.setattr(connectors, "_connectors_on", lambda *, preference: set())
	for remaining in ([first, second], [second], []):
		status, detail = connectors.check_connectors(aic_py_module._declared_connectors(test_grove))
		assert status == ("fail" if remaining else "ok")
		for path in (first, second):
			assert (path.relative_to(test_grove).as_posix() in detail) == (path in remaining)
		if remaining:
			remaining[0].unlink()
			artifact_history_py_module.commit_paths(
				[remaining[0].relative_to(test_grove).as_posix()], message="Drop a source"
			)
	assert account.read_bytes() == original


def test_setup_must_commit_its_own_choices_before_the_first_read(test_grove, monkeypatch) -> None:
	def declaration(name: str, *, parent: str, body: str) -> str:
		folder = concept_py_module.path_to_file(parent).parent
		path = folder / "Artifacts" / name / f"{name}.mdai"
		path.parent.mkdir(parents=True)
		path.write_text(f"# {name}\n\n---\n\n{body}\n", encoding="utf-8")
		return path.relative_to(test_grove).as_posix()

	account = declaration(_ACCOUNT, parent="E Mail", body="## Provider\n\n`@Gmail`\n\n---\n\n## Identity\n\nhome@example.test")
	source = declaration(
		_SOURCE, parent=_KIND, body=f"## Account\n\n`@{_ACCOUNT}`\n\n---\n\n## DaySteward Inbox Preferences\n\nTeam mail."
	)
	rules = declaration("DaySteward Inbox Artifact", parent="DaySteward Inbox", body="## Mail\n\nWork only.")
	harness = declaration("Codex Harness Artifact", parent="Codex Harness", body="## Default")
	other = declaration("Another Inbox", parent=_KIND, body="## DaySteward Inbox Preferences")
	choices = [source, account, rules, harness]
	sync = sync_a_daysteward_registerbook_source_py_module
	monkeypatch.setattr(sync, "_calendar", lambda: [])
	monkeypatch.setattr(sync, "_now", lambda: _NOW)

	def failed_save(*args, **kwargs):
		raise RuntimeError("No room for setup.")

	with monkeypatch.context() as patch:
		patch.setattr(artifact_history_py_module, "commit_paths", failed_save)
		failed = grove_version_control_py_module.commit(paths=choices, message="Set up a mail source")
	assert failed["artifact_history"]["paths"] == choices
	assert "error" in failed["artifact_history"]
	assert artifact_history_py_module.snapshot().paths() == []
	with pytest.raises(ValueError, match="No source"):
		sync.open_read(_SOURCE)
	with pytest.raises(coding_agent_harness_py_module.CodingAgentHarnessError):
		coding_agent_harness_py_module.instance_path()

	result = grove_version_control_py_module.commit(paths=choices, message="Set up a mail source")
	saved = result["artifact_history"]
	assert saved["paths"] == choices
	assert saved["committed"] == artifact_history_py_module.snapshot().commit
	assert coding_agent_harness_py_module.instance_path().stem == "Codex Harness"
	assert (test_grove / other).is_file()
	assert other not in artifact_history_py_module.snapshot().paths()

	# The open read keeps the account the author chose even if its name and contents change on disk.
	path = test_grove / account
	path.rename(path.with_name("Different Name.mdai"))
	opened = sync.open_read(_SOURCE)
	assert opened["commit"] == saved["committed"]
	assert opened["account"]["path"] == account
	assert "home@example.test" in artifact_history_py_module.snapshot(commit=opened["commit"]).read_text(account)
	assert "### Read Began" in artifact_history_py_module.snapshot().read_text(source)

	# A draft rename affects neither discovery nor the settings in a read.
	renamed = (test_grove / source).parent.with_name("Another Name")
	(test_grove / source).parent.rename(renamed)
	(renamed / f"{_SOURCE}.mdai").rename(renamed / "Another Name.mdai")
	listed = sync_daysteward_registerbooks_py_module.sources()
	assert [(row["name"], row["registerbook"]) for row in listed] == [(_SOURCE, "DaySteward Inbox")]
	with pytest.raises(RuntimeError, match="Home Inbox.mdai"):
		sync.open_read(_SOURCE)


def test_an_account_committed_after_discovery_waits_for_the_next_read(grove, monkeypatch) -> None:
	path = _account(grove)
	_source(grove)
	sources = daysteward_registerbook_source_py_module
	lookup = sources.record
	commit = artifact_history_py_module.snapshot().commit

	def change_after_lookup(name):
		record = lookup(name)
		path.write_text("# Home Mail Account\n", encoding="utf-8")
		artifact_history_py_module.commit_paths(
			[path.relative_to(py_bootstrap.GROVE_FOLDER_ROOT).as_posix()], message="Remove the provider"
		)
		return record

	with monkeypatch.context() as patch:
		patch.setattr(sources, "record", change_after_lookup)
		opened = sync_a_daysteward_registerbook_source_py_module.open_read(_SOURCE)
	assert opened["commit"] == commit
	assert opened["account"]["name"] == _ACCOUNT
	with pytest.raises(ValueError, match="Provider"):
		sync_a_daysteward_registerbook_source_py_module.check_read(_SOURCE, read={})
