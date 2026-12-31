import http.client
import urllib.error
import urllib.request
from datetime import datetime

import pytest

import py_bootstrap

import artifact_history_py_module
import version_control_repository_py_module
import daysteward_registerbook_source_py_module
import system_probe_py_module
from mdai_file_py_module import MdaiFile, MdaiResolutionContext

_NOW = datetime(2026, 11, 10, 15, 0, 0)
_LATER = datetime(2026, 11, 10, 19, 0, 0)
_HOST = "feeds.example.test"
_SECRET = "secret-token-9f3"
_ADDRESS = f"https://{_HOST}/calendar/{_SECRET}/basic.ics"

_PATH = f"{py_bootstrap.CULTIVAR_INSTANCES}/DaySteward/Artifacts/Team Calendar/Team Calendar.mdai"
_RECORD = """# Team Calendar

A team's published calendar.

---

## Address

https://example.test/team.ics

---

## DaySteward Calendar Preferences

Follow each standup.
"""


def _findings(record: dict) -> list:
	context = MdaiResolutionContext.from_system_probe_records([])
	return list(MdaiFile.from_path(py_bootstrap.GROVE_FOLDER_ROOT / record["path"]).lint(context=context))


@pytest.fixture
def record(tmp_path, monkeypatch) -> dict:
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	path = tmp_path / _PATH
	path.parent.mkdir(parents=True)
	path.write_text(_RECORD, encoding="utf-8")
	artifact_history_py_module.commit_paths([_PATH], message="Set up a calendar")
	return {"name": "Team Calendar", "kind": "DaySteward Feed Source", "path": _PATH}


def _probed(concept: str, *, kind: str, parent: str, facet: str = "promise_facet") -> dict:
	return {
		"concept": concept,
		"concept_kind": kind,
		"parent_concept": parent,
		"facet": facet,
		"path": f"{parent}/{concept}.mdai",
	}


@pytest.fixture
def ecosystem(monkeypatch) -> None:
	scanned = [
		_probed("DaySteward Feed Source", kind="variant", parent=daysteward_registerbook_source_py_module.CONCEPT),
		_probed(
			"DaySteward Feed Source", kind="variant", parent=daysteward_registerbook_source_py_module.CONCEPT, facet="file_template"
		),
		_probed("DaySteward Page Source", kind="variant", parent=daysteward_registerbook_source_py_module.CONCEPT),
		_probed("town Pool", kind="artifact", parent="DaySteward Page Source"),
		_probed("Team Calendar", kind="artifact", parent="DaySteward Feed Source"),
		_probed("Team Calendar", kind="artifact", parent="DaySteward Feed Source", facet="asset"),
		_probed("DaySteward Calendar Artifact", kind="artifact", parent="DaySteward Calendar"),
		_probed("DaySteward Calendar", kind="variant", parent="DaySteward RegisterBook"),
	]
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda: scanned)


def test_each_record_of_a_kind_is_a_source(ecosystem) -> None:
	assert daysteward_registerbook_source_py_module.records() == [
		{
			"name": "Team Calendar",
			"kind": "DaySteward Feed Source",
			"path": "DaySteward Feed Source/Team Calendar.mdai",
		},
		{
			"name": "town Pool",
			"kind": "DaySteward Page Source",
			"path": "DaySteward Page Source/town Pool.mdai",
		},
	]


def test_a_source_is_found_by_its_name_in_any_case(ecosystem) -> None:
	assert daysteward_registerbook_source_py_module.record(" team calendar ")["kind"] == "DaySteward Feed Source"


def test_a_name_no_record_holds_is_refused_with_the_names_that_are(ecosystem) -> None:
	with pytest.raises(ValueError, match="No source is named 'Gym'.*Team Calendar, town Pool"):
		daysteward_registerbook_source_py_module.record("Gym")
	with pytest.raises(ValueError, match="named by the name of its `@Artifact`"):
		daysteward_registerbook_source_py_module.record(" ")


def test_a_grove_with_no_record_names_none(monkeypatch) -> None:
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda: [])
	assert daysteward_registerbook_source_py_module.records() == []
	with pytest.raises(ValueError, match="The sources, by name: none"):
		daysteward_registerbook_source_py_module.record("Gym")


def test_a_source_feeds_the_registerbook_its_preferences_are_titled_for(record, ecosystem) -> None:
	assert daysteward_registerbook_source_py_module.registerbook(record) == "DaySteward Calendar"


def test_a_source_with_no_preferences_feeds_none(record, ecosystem) -> None:
	path = py_bootstrap.GROVE_FOLDER_ROOT / record["path"]
	with open(path, "w", encoding="utf-8") as file:
		file.write(_RECORD.split("\n---\n\n## DaySteward Calendar Preferences")[0] + "\n")
	artifact_history_py_module.commit_paths([_PATH], message="Clear preferences")
	assert daysteward_registerbook_source_py_module.registerbook(record) is None


def test_a_source_with_preferences_for_two_registerbooks_is_refused(record, ecosystem, monkeypatch) -> None:
	scanned = system_probe_py_module.scan_system_probe_records() + [
		_probed("DaySteward Inbox", kind="variant", parent="DaySteward RegisterBook")
	]
	monkeypatch.setattr(system_probe_py_module, "scan_system_probe_records", lambda: scanned)
	with open(py_bootstrap.GROVE_FOLDER_ROOT / record["path"], "a", encoding="utf-8") as file:
		file.write("\n---\n\n## DaySteward Inbox Preferences\n\nEach message.\n")
	artifact_history_py_module.commit_paths([_PATH], message="Add inbox preferences")
	with pytest.raises(ValueError, match="holds preferences for DaySteward Calendar, DaySteward Inbox"):
		daysteward_registerbook_source_py_module.registerbook(record)


def test_an_mdai_body_section_is_read_as_its_text(record) -> None:
	assert daysteward_registerbook_source_py_module.mdai_body_section_text(record, mdai_body_section_title="Address") == "https://example.test/team.ics"
	assert daysteward_registerbook_source_py_module.mdai_body_section_text(record, mdai_body_section_title="Pages") is None


def test_each_mdai_heading_under_an_mdai_body_section_is_read_with_its_text(record) -> None:
	path = py_bootstrap.GROVE_FOLDER_ROOT / record["path"]
	with open(path, "a", encoding="utf-8") as held:
		held.write("\n---\n\n## Pages\n\n### Weekly Schedule\n\nhttps://example.test/schedule\n\n### Camps\n")
	artifact_history_py_module.commit_paths([_PATH], message="Add pages")
	assert daysteward_registerbook_source_py_module.mdai_heading_texts(record, mdai_body_section_title="Pages") == {
		"Weekly Schedule": "https://example.test/schedule",
		"Camps": None,
	}
	assert daysteward_registerbook_source_py_module.mdai_heading_texts(record, mdai_body_section_title="Address") == {}
	assert daysteward_registerbook_source_py_module.mdai_heading_texts(record, mdai_body_section_title="Feeds") == {}


@pytest.mark.parametrize(
	"text, address",
	[
		("https://example.test/a", "https://example.test/a"),
		("  `https://example.test/a`  \nA note under it.", "https://example.test/a"),
		("<https://example.test/a>", "https://example.test/a"),
		("``", None),
		("  \n ", None),
		(None, None),
	],
)
def test_an_address_is_the_first_line_as_written(text, address) -> None:
	assert daysteward_registerbook_source_py_module.written_address(text) == address


def test_a_record_never_read_holds_no_state(record) -> None:
	assert daysteward_registerbook_source_py_module.sync_state(record) == {
		"last_successful_read": None,
		"last_error": None,
		"last_error_at": None,
		"read_began": None,
	}


def test_a_read_that_opens_and_closes_is_the_last_successful_read(record) -> None:
	opened = daysteward_registerbook_source_py_module.read_began(record, now=_NOW)
	assert opened["read_began"] == "2026-11-10T15:00:00"
	assert opened["last_successful_read"] is None
	closed = daysteward_registerbook_source_py_module.read_closed(record)
	assert closed["last_successful_read"] == "2026-11-10T15:00:00"
	assert closed["read_began"] is None
	assert daysteward_registerbook_source_py_module.sync_state(record) == closed


def test_the_state_is_written_under_the_record_and_leaves_the_rest(record) -> None:
	daysteward_registerbook_source_py_module.read_began(record, now=_NOW)
	doc = MdaiFile.from_path(py_bootstrap.GROVE_FOLDER_ROOT / record["path"])
	assert _findings(record) == []
	assert doc.get_mdai_heading("Address").mdai_heading_body_text == "https://example.test/team.ics"
	assert doc.get_mdai_heading("DaySteward Calendar Preferences").mdai_heading_body_text == "Follow each standup."
	assert [mdai_body_section.mdai_heading for mdai_body_section in doc.mdai_body_sections][-1] == "Sync State"
	assert doc.get_mdai_heading("Sync State", "Read Began").mdai_heading_body_text == "2026-11-10T15:00:00"


def test_a_read_opened_over_one_that_never_closed_keeps_the_earlier_time(record) -> None:
	daysteward_registerbook_source_py_module.read_began(record, now=_NOW)
	assert daysteward_registerbook_source_py_module.read_began(record, now=_LATER)["read_began"] == "2026-11-10T15:00:00"


def test_a_read_closes_only_once_it_is_open(record) -> None:
	with pytest.raises(ValueError, match="No read of Team Calendar is open"):
		daysteward_registerbook_source_py_module.read_closed(record)
	daysteward_registerbook_source_py_module.read_began(record, now=_NOW)
	daysteward_registerbook_source_py_module.read_closed(record)
	with pytest.raises(ValueError, match="No read of Team Calendar is open"):
		daysteward_registerbook_source_py_module.read_closed(record)


def test_a_failed_read_holds_why_and_when_and_keeps_the_last_successful_read(record) -> None:
	daysteward_registerbook_source_py_module.read_began(record, now=_NOW)
	daysteward_registerbook_source_py_module.read_closed(record)
	daysteward_registerbook_source_py_module.read_began(record, now=_LATER)
	failed = daysteward_registerbook_source_py_module.read_failed(
		record, error="The feed gave\n  `404`:\nnot found.", now=_LATER.replace(minute=5)
	)
	assert failed == {
		"last_successful_read": "2026-11-10T15:00:00",
		"last_error": "The feed gave '404': not found.",
		"last_error_at": "2026-11-10T19:05:00",
		"read_began": None,
	}
	assert daysteward_registerbook_source_py_module.sync_state(record) == failed
	assert _findings(record) == []


def test_a_read_that_closes_clears_the_error(record) -> None:
	daysteward_registerbook_source_py_module.read_failed(record, error="No answer.", now=_NOW)
	daysteward_registerbook_source_py_module.read_began(record, now=_LATER)
	closed = daysteward_registerbook_source_py_module.read_closed(record)
	assert (closed["last_error"], closed["last_error_at"]) == (None, None)
	assert MdaiFile.from_path(py_bootstrap.GROVE_FOLDER_ROOT / record["path"]).get_mdai_heading("Sync State", "Last Error", required=False) is None


def test_a_failed_read_says_why(record) -> None:
	with pytest.raises(ValueError, match="says why it failed"):
		daysteward_registerbook_source_py_module.read_failed(record, error="  \n ", now=_NOW)
	assert daysteward_registerbook_source_py_module.sync_state(record)["last_error"] is None


def test_a_long_error_is_cut_to_a_line_the_user_can_read(record) -> None:
	failed = daysteward_registerbook_source_py_module.read_failed(record, error="x" * 2000, now=_NOW)
	assert len(failed["last_error"]) == 500


def test_a_read_file_is_named_for_its_source_under_the_cache_folder_whatever_its_kind(record) -> None:
	page = {**record, "kind": "DaySteward Page Source"}
	assert daysteward_registerbook_source_py_module.read_file_path(record) == ".cache/daysteward-information-source/Team Calendar.json"
	assert daysteward_registerbook_source_py_module.read_file_path(page) == daysteward_registerbook_source_py_module.read_file_path(record)


def test_the_fetch_names_no_grove_and_stops_at_the_size_limit(monkeypatch) -> None:
	seen: dict = {}

	class _Response:
		def __enter__(self):
			return self

		def __exit__(self, *raised) -> None:
			return None

		def read(self, limit: int) -> bytes:
			seen["limit"] = limit
			return b"BEGIN:VCALENDAR"

	def _urlopen(request, *, timeout):
		seen["address"] = request.full_url
		seen["headers"] = dict(request.header_items())
		seen["timeout"] = timeout
		return _Response()

	monkeypatch.setattr(urllib.request, "urlopen", _urlopen)
	assert daysteward_registerbook_source_py_module.fetch(_ADDRESS, what="The feed of Team Calendar") == b"BEGIN:VCALENDAR"
	assert seen == {
		"address": _ADDRESS,
		"headers": {"User-agent": "reader/1.0"},
		"timeout": 30,
		"limit": 10 * 1024 * 1024 + 1,
	}


@pytest.mark.parametrize(
	"address", ["file:///etc/passwd", "ftp://feeds.example.test/team.ics", "team.ics", "https://", "http://[::1"]
)
def test_only_an_http_address_is_fetched(monkeypatch, address) -> None:
	asked: list[str] = []
	monkeypatch.setattr(daysteward_registerbook_source_py_module, "_fetch", asked.append)
	with pytest.raises(ValueError, match="The page is fetched from an http or https address") as refused:
		daysteward_registerbook_source_py_module.fetch(address, what="The page")
	assert address not in str(refused.value)
	assert asked == []


@pytest.mark.parametrize(
	"raised, said",
	[
		(urllib.error.HTTPError(_ADDRESS, 404, "Not Found", None, None), "its address answered 404"),
		(urllib.error.URLError(f"no route to {_HOST}"), "no route to its address"),
		(TimeoutError("timed out"), "timed out"),
		(
			http.client.InvalidURL(f"URL can't contain control characters. '/calendar/{_SECRET}/basic.ics'"),
			"URL can't contain control characters. 'its address'",
		),
		(ConnectionResetError(f"reset while reading {_ADDRESS}"), "reset while reading its address"),
	],
)
def test_a_fetch_that_fails_says_why_without_the_address(monkeypatch, raised, said) -> None:
	def _fetch(address: str) -> bytes:
		raise raised

	monkeypatch.setattr(daysteward_registerbook_source_py_module, "_fetch", _fetch)
	with pytest.raises(ValueError, match="The page could not be fetched") as refused:
		daysteward_registerbook_source_py_module.fetch(_ADDRESS, what="The page")
	assert said in str(refused.value)
	assert _SECRET not in str(refused.value) and _HOST not in str(refused.value)


def test_an_answer_past_the_size_limit_is_refused(monkeypatch) -> None:
	monkeypatch.setattr(daysteward_registerbook_source_py_module, "_FETCH_LIMIT", 4)
	monkeypatch.setattr(daysteward_registerbook_source_py_module, "_fetch", lambda address: b"12345")
	with pytest.raises(ValueError, match="The page is larger than"):
		daysteward_registerbook_source_py_module.fetch(_ADDRESS, what="The page")


@pytest.mark.parametrize("deleted", [False, True])
def test_a_sync_leaves_draft_preferences_and_an_uncommitted_removal_alone(record, tmp_path, deleted) -> None:
	path = tmp_path / _PATH
	source = daysteward_registerbook_source_py_module
	prior = artifact_history_py_module.snapshot()
	if deleted:
		path.unlink()
	else:
		path.write_text(_RECORD.replace("each standup", "only Fridays"), encoding="utf-8")
	assert source.mdai_body_section_text(record, mdai_body_section_title="DaySteward Calendar Preferences") == "Follow each standup."
	with pytest.raises(RuntimeError, match="Team Calendar.mdai"):
		source.read_began(record, now=_NOW)
	assert artifact_history_py_module.snapshot().commit == prior.commit
	if deleted:
		assert not path.exists()
		return
	assert "only Fridays" in path.read_text(encoding="utf-8")
	artifact_history_py_module.commit_paths([_PATH], message="Choose Fridays")
	source.read_began(record, now=_NOW)
	opened = artifact_history_py_module.snapshot()
	assert "only Fridays" in opened.read_text(_PATH)
	assert "### Read Began" in opened.read_text(_PATH)
	source.read_closed(record)
	assert "### Last Successful Read" in artifact_history_py_module.snapshot().read_text(_PATH)


def test_an_edit_after_the_sync_checks_the_path_is_left_for_its_author(record, tmp_path, monkeypatch) -> None:
	path = tmp_path / _PATH
	save = artifact_history_py_module.save_changes
	prior = artifact_history_py_module.snapshot()

	def late_edit(changes, **kwargs):
		path.write_text("Still editing.", encoding="utf-8")
		return save(changes, **kwargs)

	monkeypatch.setattr(artifact_history_py_module, "save_changes", late_edit)
	with pytest.raises(RuntimeError, match="Team Calendar.mdai"):
		daysteward_registerbook_source_py_module.read_began(record, now=_NOW)
	assert path.read_text(encoding="utf-8") == "Still editing."
	assert artifact_history_py_module.snapshot().commit == prior.commit


def test_a_draft_of_a_different_source_stays_out_of_a_sync(record, tmp_path) -> None:
	other = _PATH.replace("Team Calendar", "Town Pool")
	path = tmp_path / other
	path.parent.mkdir(parents=True)
	path.write_text("Unfinished.", encoding="utf-8")
	daysteward_registerbook_source_py_module.read_failed(record, error="No answer.", now=_NOW)
	snapshot = artifact_history_py_module.snapshot()
	assert snapshot.paths() == [_PATH]
	assert "No answer." in snapshot.read_text(_PATH)
	assert path.read_text(encoding="utf-8") == "Unfinished."
