import sqlite3
from pathlib import Path

import pytest

import localdb_connection_py_module
import grovedb_insert_py_module
import grovedb_migrate_py_module
import grovedb_update_py_module


@pytest.fixture
def db(tmp_path, monkeypatch):
	path = tmp_path / "localdb.db"
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)
	return path


def _declare(monkeypatch, *, database_tables: dict, defaults: dict | None = None) -> None:
	# A column's declaration is its type, then "unique" when it is one.
	# `defaults` gives the columns of the "note" `@Database Table` their defaults.
	metadata = {
		database_table: {
			column: {
				"sqlite_type": localdb_connection_py_module._sqlite_type(declared.split()[0]),
				"declared_type": declared.split()[0],
				"default": (defaults or {}).get(column) if database_table == "note" else None,
				"unique": declared.endswith(" unique"),
			}
			for column, declared in columns.items()
		}
		for database_table, columns in database_tables.items()
	}
	monkeypatch.setattr(localdb_connection_py_module, "collect_database_table_metadata", lambda: metadata)


def _query(path: Path, *, sql: str) -> list[tuple]:
	conn = sqlite3.connect(str(path))
	try:
		return conn.execute(sql).fetchall()
	finally:
		conn.close()


def test_creates_declared_database_tables(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"title": "string"}})
	result = grovedb_migrate_py_module.migrate()
	assert result["database_tables"]["note"]["status"] == "created"
	assert result["snapshot"] is None


def test_pending_is_what_a_migrate_would_change_and_changes_nothing(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"title": "string"}, "tag": {"name": "string"}})
	grovedb_migrate_py_module.migrate()
	assert grovedb_migrate_py_module.pending() == {}

	_declare(
		monkeypatch,
		database_tables={
			"note": {"title": "string", "rank": "integer"},
			"tag": {"name": "string"},
			"label": {"name": "string"},
		},
	)
	pending = grovedb_migrate_py_module.pending()

	assert {database_table: plan["status"] for database_table, plan in pending.items()} == {
		"note": "altered",
		"label": "created",
	}
	assert pending["note"]["added"] == ["rank"]
	assert _query(db, sql="SELECT name FROM pragma_table_info('note') WHERE name = 'rank'") == []
	assert _query(db, sql="SELECT name FROM sqlite_master WHERE name = 'label'") == []


def test_dropping_and_retyping_columns_keeps_rows(db, monkeypatch) -> None:
	_declare(
		monkeypatch,
		database_tables={"note": {"title": "string", "rank": "integer", "extra": "string"}},
	)
	grovedb_migrate_py_module.migrate()
	conn = sqlite3.connect(str(db))
	conn.executemany(
		'INSERT INTO "note" ("title", "rank", "extra") VALUES (?, ?, ?)',
		[("a", 1, "x"), ("b", 2, "y"), ("c", 3, "z")],
	)
	conn.execute('DELETE FROM "note" WHERE "title" = ?', ("c",))
	conn.commit()
	conn.close()

	_declare(monkeypatch, database_tables={"note": {"title": "string", "rank": "string"}})
	result = grovedb_migrate_py_module.migrate()

	plan = result["database_tables"]["note"]
	assert (plan["status"], plan["dropped"], plan["retyped"]) == ("rebuilt", ["extra"], ["rank"])
	assert _query(db, sql='SELECT id, "title", "rank" FROM "note" ORDER BY id') == [
		(1, "a", "1"),
		(2, "b", "2"),
	]
	assert _query(Path(result["snapshot"]), sql='SELECT "extra" FROM "note" ORDER BY id') == [
		("x",),
		("y",),
	]
	conn = sqlite3.connect(str(db))
	new_id = conn.execute('INSERT INTO "note" ("title") VALUES (?)', ("d",)).lastrowid
	conn.close()
	assert new_id == 4


def test_undeclared_database_tables_are_reported_and_kept(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"title": "string"}})
	grovedb_migrate_py_module.migrate()
	conn = sqlite3.connect(str(db))
	conn.execute('CREATE TABLE "stray" (id INTEGER PRIMARY KEY)')
	conn.commit()
	conn.close()

	result = grovedb_migrate_py_module.migrate()

	assert result["undeclared_database_tables"] == ["stray"]
	assert _query(db, sql="SELECT name FROM sqlite_master WHERE name = 'stray'") == [("stray",)]


def test_failed_migrate_changes_nothing(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"title": "string"}})
	grovedb_migrate_py_module.migrate()

	real_create = grovedb_migrate_py_module._create_ddl

	def failing_create(database_table, *, desired_cols):
		if database_table == "other":
			raise RuntimeError("boom")
		return real_create(database_table, desired_cols=desired_cols)

	monkeypatch.setattr(grovedb_migrate_py_module, "_create_ddl", failing_create)
	_declare(
		monkeypatch,
		database_tables={"note": {"title": "string", "rank": "integer"}, "other": {"x": "string"}},
	)
	with pytest.raises(RuntimeError):
		grovedb_migrate_py_module.migrate()

	assert [row[1] for row in _query(db, sql='PRAGMA table_info("note")')] == ["id", "title"]


@pytest.mark.parametrize(
	("row_dict", "message"),
	[
		({"rank": "high"}, "cannot store TEXT value in INTEGER column"),
		({"rank": 1.5}, "cannot store REAL value in INTEGER column"),
		({"done": 2}, "CHECK constraint failed"),
		({"title": {"nested": 1}}, "takes a single value"),
	],
)
def test_migrated_database_tables_refuse_values_their_types_cannot_hold(
	db, monkeypatch, row_dict, message
) -> None:
	_declare(monkeypatch, database_tables={"note": {"title": "string", "rank": "integer", "done": "bool"}})
	grovedb_migrate_py_module.migrate()
	with pytest.raises(ValueError, match=message):
		grovedb_insert_py_module.insert(database_table="note", row_dict=row_dict)
	new_id = grovedb_insert_py_module.insert(database_table="note", row_dict={"rank": "7", "done": True})
	with pytest.raises(ValueError, match="CHECK constraint failed"):
		grovedb_update_py_module.update(database_table="note", id=new_id, row_dict={"done": 5})
	assert _query(db, sql='SELECT "rank", "done" FROM "note"') == [(7, 1)]


def test_a_loose_database_table_is_made_strict_keeping_its_rows(db, monkeypatch) -> None:
	conn = sqlite3.connect(str(db))
	conn.execute('CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, "rank" INTEGER)')
	conn.execute('INSERT INTO "note" ("rank") VALUES (3)')
	conn.commit()
	conn.close()
	_declare(monkeypatch, database_tables={"note": {"rank": "integer"}})

	plan = grovedb_migrate_py_module.migrate()["database_tables"]["note"]

	assert (plan["status"], plan["made_strict"]) == ("rebuilt", True)
	assert _query(db, sql="SELECT strict FROM pragma_table_list WHERE name = 'note'") == [(1,)]
	assert _query(db, sql='SELECT "rank" FROM "note"') == [(3,)]
	assert grovedb_migrate_py_module.migrate()["database_tables"]["note"]["status"] == "unchanged"


def test_a_row_the_new_types_refuse_stops_the_migrate(db, monkeypatch) -> None:
	conn = sqlite3.connect(str(db))
	conn.execute('CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, "rank" INTEGER)')
	conn.execute("INSERT INTO \"note\" (\"rank\") VALUES ('high')")
	conn.commit()
	conn.close()
	_declare(monkeypatch, database_tables={"note": {"rank": "integer"}})

	with pytest.raises(ValueError, match="`@Database Table` 'note' holds a value"):
		grovedb_migrate_py_module.migrate()

	assert _query(db, sql="SELECT strict FROM pragma_table_list WHERE name = 'note'") == [(0,)]
	assert _query(db, sql='SELECT "rank" FROM "note"') == [("high",)]


def test_integer_to_bool_is_a_retype(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"done": "integer"}})
	grovedb_migrate_py_module.migrate()
	_declare(monkeypatch, database_tables={"note": {"done": "bool"}})
	plan = grovedb_migrate_py_module.migrate()["database_tables"]["note"]
	assert (plan["status"], plan["retyped"]) == ("rebuilt", ["done"])
	_declare(monkeypatch, database_tables={"note": {"done": "bool"}})
	assert grovedb_migrate_py_module.migrate()["database_tables"]["note"]["status"] == "unchanged"


@pytest.mark.parametrize(
	"value",
	[
		"3pm tomorrow",
		"2026-11-10",
		"2026-11-10 15:00:00",
		"2026-11-10T15:00",
		"2026-11-10T15:00:00.500",
		"2026-11-10T15:00:00Z",
		"2026-11-10T15:00:00+02:00",
		"2026-02-30T15:00:00",
		"2026-11-10T25:00:00",
		"2026-11-10T24:00:00",
		"",
		20261110,
	],
)
def test_a_datetime_column_refuses_what_is_not_a_time_to_the_second(db, monkeypatch, value) -> None:
	_declare(monkeypatch, database_tables={"note": {"due": "datetime"}})
	grovedb_migrate_py_module.migrate()
	with pytest.raises(ValueError, match="CHECK constraint failed"):
		grovedb_insert_py_module.insert(database_table="note", row_dict={"due": value})
	assert _query(db, sql='SELECT COUNT(*) FROM "note"') == [(0,)]


def test_a_datetime_column_takes_a_time_or_nothing(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"due": "datetime"}})
	grovedb_migrate_py_module.migrate()
	new_id = grovedb_insert_py_module.insert(database_table="note", row_dict={"due": "2026-11-10T15:00:00"})
	grovedb_insert_py_module.insert(database_table="note", row_dict={"due": None})
	with pytest.raises(ValueError, match="CHECK constraint failed"):
		grovedb_update_py_module.update(database_table="note", id=new_id, row_dict={"due": "3pm tomorrow"})
	assert _query(db, sql='SELECT "due" FROM "note" ORDER BY id') == [("2026-11-10T15:00:00",), (None,)]


def test_string_to_datetime_is_a_retype_that_keeps_rows(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"due": "string"}})
	grovedb_migrate_py_module.migrate()
	for value in ("2026-11-10T15:00:00", None, "2027-01-02T03:04:05"):
		grovedb_insert_py_module.insert(database_table="note", row_dict={"due": value})
	_declare(monkeypatch, database_tables={"note": {"due": "datetime"}})

	plan = grovedb_migrate_py_module.migrate()["database_tables"]["note"]

	assert (plan["status"], plan["retyped"]) == ("rebuilt", ["due"])
	assert _query(db, sql='SELECT id, "due" FROM "note" ORDER BY id') == [
		(1, "2026-11-10T15:00:00"),
		(2, None),
		(3, "2027-01-02T03:04:05"),
	]
	assert grovedb_migrate_py_module.migrate()["database_tables"]["note"]["status"] == "unchanged"


def test_a_string_column_holding_other_text_does_not_retype_to_datetime(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"due": "string"}})
	grovedb_migrate_py_module.migrate()
	grovedb_insert_py_module.insert(database_table="note", row_dict={"due": "3pm tomorrow"})
	_declare(monkeypatch, database_tables={"note": {"due": "datetime"}})

	with pytest.raises(ValueError, match="`@Database Table` 'note' holds a value"):
		grovedb_migrate_py_module.migrate()

	assert _query(db, sql='SELECT "due" FROM "note"') == [("3pm tomorrow",)]


def test_adding_a_datetime_column_alters_and_then_refuses(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"title": "string"}})
	grovedb_migrate_py_module.migrate()
	grovedb_insert_py_module.insert(database_table="note", row_dict={"title": "a"})
	_declare(monkeypatch, database_tables={"note": {"title": "string", "due": "datetime"}})

	plan = grovedb_migrate_py_module.migrate()["database_tables"]["note"]

	assert (plan["status"], plan["added"]) == ("altered", ["due"])
	assert grovedb_migrate_py_module.migrate()["database_tables"]["note"]["status"] == "unchanged"
	with pytest.raises(ValueError, match="CHECK constraint failed"):
		grovedb_insert_py_module.insert(database_table="note", row_dict={"due": "3pm tomorrow"})


def test_marking_a_column_unique_rebuilds_and_then_refuses_duplicates(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"name": "string"}})
	grovedb_migrate_py_module.migrate()
	grovedb_insert_py_module.insert(database_table="note", row_dict={"name": "a"})
	_declare(monkeypatch, database_tables={"note": {"name": "string unique"}})

	plan = grovedb_migrate_py_module.migrate()["database_tables"]["note"]

	assert (plan["status"], plan["unique_changed"]) == ("rebuilt", ["name"])
	assert grovedb_migrate_py_module.migrate()["database_tables"]["note"]["status"] == "unchanged"
	with pytest.raises(ValueError, match="UNIQUE constraint failed"):
		grovedb_insert_py_module.insert(database_table="note", row_dict={"name": "a"})


def test_existing_duplicates_stop_a_unique_migrate(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"name": "string"}})
	grovedb_migrate_py_module.migrate()
	for _ in range(2):
		grovedb_insert_py_module.insert(database_table="note", row_dict={"name": "a"})
	_declare(monkeypatch, database_tables={"note": {"name": "string unique"}})
	with pytest.raises(ValueError, match="`@Database Table` 'note' holds a value"):
		grovedb_migrate_py_module.migrate()


def test_adding_a_unique_column_rebuilds(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"title": "string"}})
	grovedb_migrate_py_module.migrate()
	_declare(monkeypatch, database_tables={"note": {"title": "string", "code": "string unique"}})
	plan = grovedb_migrate_py_module.migrate()["database_tables"]["note"]
	assert (plan["status"], plan["added"]) == ("rebuilt", ["code"])


def test_a_new_database_table_shaped_like_an_undeclared_one_is_named_a_likely_rename(
	db, monkeypatch
) -> None:
	_declare(monkeypatch, database_tables={"cron_run": {"concept": "string unique", "runs": "integer"}})
	grovedb_migrate_py_module.migrate()
	_declare(
		monkeypatch,
		database_tables={
			"cron_run_state": {"concept": "string unique", "runs": "integer"},
			"other": {"concept": "string", "runs": "integer"},
		},
	)

	result = grovedb_migrate_py_module.migrate()

	assert result["possible_renames"] == [
		{"database_table": "cron_run_state", "renamed_from": "cron_run"},
	]
	assert result["undeclared_database_tables"] == ["cron_run"]


def test_a_column_left_out_of_a_new_row_takes_its_default(db, monkeypatch) -> None:
	columns = {"title": "string", "rank": "integer", "done": "bool", "ratio": "real", "due": "datetime"}
	defaults = {"title": "it's new", "rank": -7, "done": 0, "ratio": 1.5, "due": "2026-11-10T15:00:00"}
	_declare(monkeypatch, database_tables={"note": columns}, defaults=defaults)
	grovedb_migrate_py_module.migrate()

	grovedb_insert_py_module.insert(database_table="note", row_dict={})
	grovedb_insert_py_module.insert(database_table="note", row_dict={"title": "b", "rank": None})

	assert _query(db, sql='SELECT "title", "rank", "done", "ratio", "due" FROM "note" ORDER BY id') == [
		("it's new", -7, 0, 1.5, "2026-11-10T15:00:00"),
		("b", None, 0, 1.5, "2026-11-10T15:00:00"),
	]
	assert grovedb_migrate_py_module.migrate()["database_tables"]["note"]["status"] == "unchanged"


@pytest.mark.parametrize("new_default", [7, None])
def test_a_changed_default_rebuilds_and_leaves_stored_values(db, monkeypatch, new_default) -> None:
	_declare(monkeypatch, database_tables={"note": {"rank": "integer"}}, defaults={"rank": 3})
	grovedb_migrate_py_module.migrate()
	grovedb_insert_py_module.insert(database_table="note", row_dict={})
	grovedb_insert_py_module.insert(database_table="note", row_dict={"rank": None})
	_declare(monkeypatch, database_tables={"note": {"rank": "integer"}}, defaults={"rank": new_default})

	plan = grovedb_migrate_py_module.migrate()["database_tables"]["note"]
	grovedb_insert_py_module.insert(database_table="note", row_dict={})

	assert (plan["status"], plan["default_changed"]) == ("rebuilt", ["rank"])
	assert _query(db, sql='SELECT "rank" FROM "note" ORDER BY id') == [(3,), (None,), (new_default,)]
	assert grovedb_migrate_py_module.migrate()["database_tables"]["note"]["status"] == "unchanged"


def test_an_added_column_gives_stored_rows_its_default(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"title": "string"}})
	grovedb_migrate_py_module.migrate()
	grovedb_insert_py_module.insert(database_table="note", row_dict={"title": "a"})
	_declare(
		monkeypatch,
		database_tables={"note": {"title": "string", "done": "bool"}},
		defaults={"done": 1},
	)

	plan = grovedb_migrate_py_module.migrate()["database_tables"]["note"]

	assert (plan["status"], plan["added"], plan["default_changed"]) == ("altered", ["done"], [])
	assert _query(db, sql='SELECT "title", "done" FROM "note"') == [("a", 1)]
	assert grovedb_migrate_py_module.migrate()["database_tables"]["note"]["status"] == "unchanged"


def test_a_default_its_column_refuses_stops_the_migrate(db, monkeypatch) -> None:
	_declare(monkeypatch, database_tables={"note": {"title": "string"}})
	grovedb_migrate_py_module.migrate()
	_declare(
		monkeypatch,
		database_tables={"note": {"title": "string", "due": "datetime"}},
		defaults={"due": "3pm tomorrow"},
	)

	with pytest.raises(ValueError, match="declares the default '3pm tomorrow'"):
		grovedb_migrate_py_module.migrate()

	assert [row[1] for row in _query(db, sql='PRAGMA table_info("note")')] == ["id", "title"]
