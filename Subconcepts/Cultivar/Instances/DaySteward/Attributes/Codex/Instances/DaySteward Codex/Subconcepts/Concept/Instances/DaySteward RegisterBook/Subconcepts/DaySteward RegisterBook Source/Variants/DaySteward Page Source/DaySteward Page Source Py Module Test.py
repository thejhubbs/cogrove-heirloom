import json

import pytest

import py_bootstrap

import artifact_history_py_module
import version_control_repository_py_module
import daysteward_registerbook_source_py_module
import daysteward_page_source_py_module
import daysteward_page_source_py_script

_SCHEDULE = "https://pool.example.test/schedule"
_CAMPS = "https://pool.example.test/camps"

_PATH = f"{py_bootstrap.CULTIVAR_INSTANCES}/DaySteward/Artifacts/Town Pool/Town Pool.mdai"

_RECORD = f"""# Town Pool

The town's pool.

---

## Pages

### Weekly Schedule

`{_SCHEDULE}`

### Camps: Summer/Fall

{_CAMPS}
"""


@pytest.fixture(autouse=True)
def grove(tmp_path, monkeypatch):
	version_control_repository_py_module.start_repository("dev", root=tmp_path)
	monkeypatch.setattr(py_bootstrap, "GROVE_FOLDER_ROOT", tmp_path)
	path = tmp_path / _PATH
	path.parent.mkdir(parents=True)
	path.write_text(_RECORD, encoding="utf-8")
	artifact_history_py_module.commit_paths([_PATH], message="Set up a page")
	record = {"name": "Town Pool", "kind": "DaySteward Page Source", "path": _PATH}
	monkeypatch.setattr(daysteward_page_source_py_module, "_root", lambda: tmp_path)
	monkeypatch.setattr(daysteward_registerbook_source_py_module, "record", lambda source: record)
	return tmp_path


@pytest.fixture
def serve(monkeypatch):
	def _serve(answers: dict) -> list[str]:
		asked: list[str] = []

		def _fetch(address: str) -> bytes:
			asked.append(address)
			if address not in answers:
				raise TimeoutError("timed out")
			return answers[address]

		monkeypatch.setattr(daysteward_registerbook_source_py_module, "_fetch", _fetch)
		return asked

	return _serve


def test_each_page_is_written_as_fetched_to_a_file_of_its_own(grove, serve) -> None:
	asked = serve({_SCHEDULE: b"<html>Mon 6pm</html>", _CAMPS: b"\xff\xfe<html>"})
	fetched = daysteward_page_source_py_module.fetch_pages("Town Pool")
	assert asked == [_SCHEDULE, _CAMPS]
	assert fetched == {
		"source": "Town Pool",
		"pages": [
			{
				"page": "Weekly Schedule",
				"file": ".cache/daysteward-page-source/Town Pool/Weekly Schedule.html",
				"bytes": 20,
			},
			{
				"page": "Camps: Summer/Fall",
				"file": ".cache/daysteward-page-source/Town Pool/Camps- Summer-Fall.html",
				"bytes": 8,
			},
		],
		"failed": [],
	}
	assert (grove / fetched["pages"][0]["file"]).read_bytes() == b"<html>Mon 6pm</html>"
	assert (grove / fetched["pages"][1]["file"]).read_bytes() == b"\xff\xfe<html>"


def test_a_page_that_fails_is_named_beside_the_ones_that_were_fetched(grove, serve) -> None:
	serve({_SCHEDULE: b"<html></html>"})
	fetched = daysteward_page_source_py_module.fetch_pages("Town Pool")
	assert [page["page"] for page in fetched["pages"]] == ["Weekly Schedule"]
	assert fetched["failed"] == [
		{
			"page": "Camps: Summer/Fall",
			"why": "The page Camps: Summer/Fall of Town Pool could not be fetched: timed out",
		}
	]


def test_a_place_none_of_whose_pages_answer_is_refused(grove, serve) -> None:
	serve({})
	with pytest.raises(ValueError, match="Weekly Schedule of Town Pool could not be fetched.*Camps"):
		daysteward_page_source_py_module.fetch_pages("Town Pool")


def test_a_page_the_record_no_longer_names_leaves_no_file(grove, serve) -> None:
	serve({_SCHEDULE: b"a", _CAMPS: b"b"})
	daysteward_page_source_py_module.fetch_pages("Town Pool")
	serve({_SCHEDULE: b"a"})
	daysteward_page_source_py_module.fetch_pages("Town Pool")
	folder = grove / ".cache/daysteward-page-source/Town Pool"
	assert [file.name for file in folder.iterdir()] == ["Weekly Schedule.html"]


def test_a_page_with_no_address_fails_alone(grove, serve) -> None:
	(grove / _PATH).write_text(
		_RECORD + "\n### Lessons\n\n### Swim Meets\n\nftp://pool.example.test/meets\n", encoding="utf-8"
	)
	artifact_history_py_module.commit_paths([_PATH], message="Add a page without an address")
	asked = serve({_SCHEDULE: b"a", _CAMPS: b"b"})
	fetched = daysteward_page_source_py_module.fetch_pages("Town Pool")
	assert asked == [_SCHEDULE, _CAMPS]
	assert [page["page"] for page in fetched["failed"]] == ["Lessons", "Swim Meets"]
	assert fetched["failed"][0]["why"] == "The page Lessons of Town Pool holds no address."
	assert "is fetched from an http or https address" in fetched["failed"][1]["why"]


def test_two_pages_named_alike_once_written_keep_a_file_each(grove, serve) -> None:
	(grove / _PATH).write_text(
		_RECORD + f"\n### Camps- Summer-Fall\n\n{_SCHEDULE}?all\n", encoding="utf-8"
	)
	artifact_history_py_module.commit_paths([_PATH], message="Add a page with a similar name")
	serve({_SCHEDULE: b"a", _CAMPS: b"b", f"{_SCHEDULE}?all": b"c"})
	files = [page["file"].rsplit("/", 1)[-1] for page in daysteward_page_source_py_module.fetch_pages("Town Pool")["pages"]]
	assert files == ["Weekly Schedule.html", "Camps- Summer-Fall.html", "3 Camps- Summer-Fall.html"]


def test_a_record_that_names_no_page_is_refused(grove, serve) -> None:
	(grove / _PATH).write_text("# Town Pool\n\n---\n\n## Pages\n", encoding="utf-8")
	artifact_history_py_module.commit_paths([_PATH], message="Clear the list of pages")
	asked = serve({})
	with pytest.raises(ValueError, match="Town Pool holds no page under `## Pages`"):
		daysteward_page_source_py_module.fetch_pages("Town Pool")
	assert asked == []
	assert not (grove / ".cache").exists()


def test_the_py_script_prints_each_file(grove, serve, capsys) -> None:
	serve({_SCHEDULE: b"a", _CAMPS: b"b"})
	assert daysteward_page_source_py_script.main(["--source", "Town Pool"]) == 0
	printed = json.loads(capsys.readouterr().out)
	assert [page["bytes"] for page in printed["pages"]] == [1, 1]


def test_the_py_script_exits_1_and_says_why_when_no_page_answers(grove, serve, capsys) -> None:
	serve({})
	assert daysteward_page_source_py_script.main(["--source", "Town Pool"]) == 1
	assert "could not be fetched" in json.loads(capsys.readouterr().out)["error"]


def test_a_page_uses_the_version_that_supplied_its_preferences(grove, serve, capsys) -> None:
	commit = artifact_history_py_module.snapshot().commit
	(grove / _PATH).write_text(_RECORD.replace(_SCHEDULE, "https://other.example.test"), encoding="utf-8")
	artifact_history_py_module.commit_paths([_PATH], message="Move the schedule")
	asked = serve({_SCHEDULE: b"a", _CAMPS: b"b"})
	assert daysteward_page_source_py_script.main(["--source", "Town Pool", "--commit", commit]) == 0
	assert not json.loads(capsys.readouterr().out)["failed"]
	assert asked == [_SCHEDULE, _CAMPS]
