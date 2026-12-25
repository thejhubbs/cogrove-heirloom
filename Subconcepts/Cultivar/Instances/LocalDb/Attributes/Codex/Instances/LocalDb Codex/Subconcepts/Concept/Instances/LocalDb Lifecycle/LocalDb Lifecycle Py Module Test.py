import sqlite3

import pytest

import localdb_lifecycle_py_module
import localdb_connection_py_module
import localdb_migrate_py_module


def _count_notes(*, conn: sqlite3.Connection) -> int:
	return conn.execute('SELECT COUNT(*) FROM "note"').fetchone()[0]


def _declare(monkeypatch, *, database_tables: list[str]) -> None:
	monkeypatch.setattr(
		localdb_connection_py_module,
		"collect_database_table_metadata",
		lambda: {
			database_table: {
				"title": {"sqlite_type": "TEXT", "declared_type": "string", "default": None, "unique": False}
			}
			for database_table in database_tables
		},
	)


@pytest.mark.parametrize("existing", [None, b""], ids=["missing", "empty"])
def test_a_missing_or_empty_database_is_migrated_first(tmp_path, monkeypatch, existing) -> None:
	path = tmp_path / "localdb.db"
	if existing is not None:
		path.write_bytes(existing)
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)
	_declare(monkeypatch, database_tables=["note"])
	assert localdb_lifecycle_py_module.database(callback_function=_count_notes) == 0


def test_an_existing_database_is_not_migrated(tmp_path, monkeypatch) -> None:
	path = tmp_path / "localdb.db"
	conn = sqlite3.connect(str(path))
	conn.execute('CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, "title" TEXT)')
	conn.commit()
	conn.close()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)

	def _refuse() -> None:
		raise AssertionError("an existing database must not be migrated")

	monkeypatch.setattr(localdb_connection_py_module, "collect_database_table_metadata", _refuse)
	assert localdb_lifecycle_py_module.database(callback_function=_count_notes) == 0


def test_a_schema_that_differs_from_its_localdb_table_is_a_problem_until_migrated(tmp_path, monkeypatch) -> None:
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", tmp_path / "localdb.db")
	_declare(monkeypatch, database_tables=["note"])
	localdb_lifecycle_py_module.database(callback_function=_count_notes)
	assert localdb_lifecycle_py_module.problems() == []

	_declare(monkeypatch, database_tables=["note", "tag", "label"])
	assert localdb_lifecycle_py_module.problems() == [
		"`@LocalDb Lifecycle`: the live schema differs from the `@LocalDb Table` of `tag`, `label`. "
		"`pycli localdb_migrate_py_script` brings it in line, per `@Sync GroveDb Schema`."
	]

	localdb_migrate_py_module.migrate()
	assert localdb_lifecycle_py_module.problems() == []


@pytest.mark.parametrize("existing", [None, b""], ids=["missing", "empty"])
def test_a_missing_or_empty_database_is_no_problem_and_is_left_as_it_is(tmp_path, monkeypatch, existing) -> None:
	path = tmp_path / "localdb.db"
	if existing is not None:
		path.write_bytes(existing)
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)
	_declare(monkeypatch, database_tables=["note"])
	assert localdb_lifecycle_py_module.problems() == []
	assert (path.read_bytes() if path.exists() else None) == existing
