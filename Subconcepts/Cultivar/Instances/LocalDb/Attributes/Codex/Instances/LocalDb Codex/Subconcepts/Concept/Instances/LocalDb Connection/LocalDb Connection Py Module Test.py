import sqlite3
import subprocess
import sys

import pytest

import localdb_connection_py_module
import localdb_delete_py_module
import localdb_get_count_py_module
import localdb_get_list_py_module
import localdb_get_record_py_module
import localdb_insert_py_module
import localdb_update_py_module
import localdb_upsert_py_module


@pytest.fixture
def db(tmp_path, monkeypatch):
	path = tmp_path / "localdb.db"
	conn = sqlite3.connect(str(path))
	conn.execute(
		'CREATE TABLE "note" (id INTEGER PRIMARY KEY AUTOINCREMENT, '
		'"title" TEXT, "rank" INTEGER)'
	)
	conn.executemany(
		'INSERT INTO "note" ("title", "rank") VALUES (?, ?)',
		[("a", 1), ("b", 2), ("c", 3)],
	)
	conn.commit()
	conn.close()
	monkeypatch.setattr(localdb_connection_py_module, "DEFAULT_DB_PATH", path)
	return path


def test_quote_ident_doubles_embedded_quotes() -> None:
	assert localdb_connection_py_module.quote_ident('a"b') == '"a""b"'


def test_unknown_database_table_is_refused(db) -> None:
	with pytest.raises(ValueError, match="does not exist"):
		localdb_get_list_py_module.get_list(database_table="note; DROP TABLE note")


@pytest.mark.parametrize(
	"operation",
	[
		lambda: localdb_get_list_py_module.get_list(database_table="sqlite_sequence"),
		lambda: localdb_update_py_module.update_matching(
			database_table="sqlite_sequence", filter={"name": "note"}, row_dict={"seq": 0}
		),
		lambda: localdb_delete_py_module.delete(database_table="SQLITE_SEQUENCE", id=1),
	],
)
def test_sqlites_own_database_tables_are_refused(db, operation) -> None:
	with pytest.raises(ValueError, match="SQLite's own"):
		operation()
	localdb_delete_py_module.delete(database_table="note", id=3)
	assert localdb_insert_py_module.insert(database_table="note", row_dict={"title": "d"}) == 4


@pytest.mark.parametrize(
	"operation",
	[
		lambda: localdb_update_py_module.update(database_table="note", id=1, row_dict={"id": 500}),
		lambda: localdb_update_py_module.update_matching(
			database_table="note", filter={"title": "a"}, row_dict={"id": 500}
		),
		lambda: localdb_upsert_py_module.upsert(
			database_table="note", key="title", row_dict={"id": 500, "title": "a"}
		),
	],
)
def test_a_rows_id_cannot_be_rewritten(db, operation) -> None:
	with pytest.raises(ValueError, match="never changes"):
		operation()
	assert [
		row["id"] for row in localdb_get_list_py_module.get_list(database_table="note")
	] == [1, 2, 3]


def test_unknown_filter_column_is_refused(db) -> None:
	with pytest.raises(ValueError, match="Unknown column"):
		localdb_get_count_py_module.get_count(
			database_table="note", filter={"1=1 OR title": "x"}
		)


def test_a_filter_key_is_a_column_never_sql(db) -> None:
	with pytest.raises(ValueError, match="Unknown column"):
		localdb_update_py_module.update_matching(
			database_table="note", filter={"sql": "1=1"}, row_dict={"rank": 0}
		)
	assert localdb_get_count_py_module.get_count(database_table="note", filter={"rank": 0}) == 0


def test_where_sql_narrows_beside_a_filter(db) -> None:
	assert localdb_get_count_py_module.get_count(
		database_table="note", filter={"title": "b"}, where_sql="rank > ?", where_params=[0]
	) == 1
	assert localdb_get_count_py_module.get_count(
		database_table="note", filter={"title": "b"}, where_sql="rank > ?", where_params=[2]
	) == 0


@pytest.mark.parametrize(
	("where_sql", "where_params", "message"),
	[
		(1, None, "as text"),
		("", None, "as text"),
		(None, [1], "no where_sql"),
		("rank > ?", "1", "a list"),
	],
)
def test_where_sql_shape_is_checked(db, where_sql, where_params, message) -> None:
	with pytest.raises(ValueError, match=message):
		localdb_get_count_py_module.get_count(
			database_table="note", where_sql=where_sql, where_params=where_params
		)


@pytest.mark.parametrize(
	"operation",
	[
		lambda: localdb_insert_py_module.insert(database_table="note", row_dict=[]),
		lambda: localdb_insert_py_module.insert(database_table="note", row_dict=0),
		lambda: localdb_update_py_module.update(database_table="note", id=1, row_dict="rank"),
		lambda: localdb_upsert_py_module.upsert(database_table="note", key="title", row_dict=["x"]),
		lambda: localdb_get_count_py_module.get_count(database_table="note", filter=["rank"]),
		lambda: localdb_get_list_py_module.get_list(database_table="note", filter=0),
	],
)
def test_a_record_or_filter_that_is_not_an_object_is_refused(db, operation) -> None:
	with pytest.raises(ValueError, match="is an object of column names"):
		operation()
	assert localdb_get_count_py_module.get_count(database_table="note") == 3


def test_an_empty_record_inserts_a_blank_row(db) -> None:
	new_id = localdb_insert_py_module.insert(database_table="note", row_dict={})
	assert localdb_get_record_py_module.get_record(database_table="note", id=new_id) == {
		"id": new_id,
		"title": None,
		"rank": None,
	}


@pytest.mark.parametrize(
	"order_by",
	[["rank"], {"column": 1}, {"column": "rank", "direction": 1}, {}, {"column": " "}],
)
def test_order_by_shape_is_checked(db, order_by) -> None:
	with pytest.raises(ValueError, match="order_by"):
		localdb_get_list_py_module.get_list(database_table="note", order_by=order_by)


def test_unknown_order_by_column_is_refused(db) -> None:
	with pytest.raises(ValueError, match="Unknown column"):
		localdb_get_list_py_module.get_list(
			database_table="note", order_by={"column": "rank; DROP TABLE note"}
		)


def test_offset_without_limit_returns_the_rest(db) -> None:
	rows = localdb_get_list_py_module.get_list(
		database_table="note",
		limit=0,
		offset=1,
		order_by={"column": "rank"},
	)
	assert [r["title"] for r in rows] == ["b", "c"]


def test_insert_update_delete_validate_columns(db) -> None:
	new_id = localdb_insert_py_module.insert(
		database_table="note", row_dict={"title": "d", "rank": 4}
	)
	localdb_update_py_module.update(database_table="note", id=new_id, row_dict={"rank": 5})
	assert localdb_get_count_py_module.get_count(
		database_table="note", filter={"rank": 5}
	) == 1
	with pytest.raises(ValueError, match="Unknown column"):
		localdb_update_py_module.update(
			database_table="note", id=new_id, row_dict={"rank = 0, title": "x"}
		)
	localdb_delete_py_module.delete(database_table="note", id=new_id)
	assert localdb_get_count_py_module.get_count(database_table="note") == 3


@pytest.mark.parametrize(
	"operation",
	[
		lambda: localdb_update_py_module.update(database_table="note", id=99, row_dict={"rank": 1}),
		lambda: localdb_delete_py_module.delete(database_table="note", id=99),
		lambda: localdb_get_record_py_module.get_record(database_table="note", id=99),
	],
)
def test_missing_row_is_refused(db, operation) -> None:
	with pytest.raises(localdb_connection_py_module.RecordNotFoundError, match="no row with id 99"):
		operation()


def test_a_write_waits_out_another_writer(db) -> None:
	holder = subprocess.Popen(
		[
			sys.executable,
			"-c",
			(
				"import sqlite3, sys, time\n"
				"conn = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
				"conn.execute('BEGIN IMMEDIATE')\n"
				"conn.execute(\"INSERT INTO note (title) VALUES ('held')\")\n"
				"print('locked', flush=True)\n"
				"time.sleep(1)\n"
				"conn.execute('COMMIT')\n"
			),
			str(db),
		],
		stdout=subprocess.PIPE,
		text=True,
	)
	try:
		assert holder.stdout.readline().strip() == "locked"
		localdb_insert_py_module.insert(database_table="note", row_dict={"title": "mine"})
	finally:
		holder.wait()
	assert localdb_get_count_py_module.get_count(database_table="note") == 5


def test_a_database_held_past_the_wait_is_reported_busy(db, monkeypatch) -> None:
	monkeypatch.setattr(localdb_connection_py_module, "_BUSY_TIMEOUT_SECONDS", 0.1)
	holder = sqlite3.connect(str(db), isolation_level=None)
	holder.execute("BEGIN IMMEDIATE")
	try:
		with pytest.raises(localdb_connection_py_module.DatabaseBusyError, match="try again"):
			localdb_get_count_py_module.get_count(database_table="note")
	finally:
		holder.execute("ROLLBACK")
		holder.close()
	assert localdb_get_count_py_module.get_count(database_table="note") == 3


@pytest.mark.parametrize(
	("where_sql", "where_params"),
	[
		("rank >", None),
		("rank > ?", []),
		("no_such_column = 1", None),
		("1=1); DROP TABLE note; --", None),
	],
)
def test_a_where_sql_sqlite_refuses_is_reported_as_such(db, where_sql, where_params) -> None:
	with pytest.raises(ValueError, match="SQLite refused where_sql"):
		localdb_get_list_py_module.get_list(
			database_table="note", where_sql=where_sql, where_params=where_params
		)
	assert localdb_get_count_py_module.get_count(database_table="note") == 3


def test_failed_operation_rolls_back(db) -> None:
	def insert_then_fail(*, conn) -> None:
		localdb_insert_py_module.insert_row(conn=conn, database_table="note", row_dict={"title": "d"})
		raise RuntimeError("boom")

	with pytest.raises(RuntimeError):
		localdb_connection_py_module.transaction(callback_function=insert_then_fail)
	assert localdb_get_count_py_module.get_count(database_table="note") == 3


@pytest.mark.parametrize("column", ["id", "ID"])
def test_declared_id_column_is_refused(tmp_path, monkeypatch, column) -> None:
	localdb_table = tmp_path / "Note LocalDb Table.mdai"
	localdb_table.write_text(
		"# Note LocalDb Table\n\n---\n\n## `@Note` LocalDb Table\n\n"
		f"### {column}\n\n#### type\n\ninteger\n",
		encoding="utf-8",
	)
	monkeypatch.setattr(localdb_connection_py_module, "_probe_localdb_table_paths", lambda: [localdb_table])
	with pytest.raises(ValueError, match="declares 'id'"):
		localdb_connection_py_module.collect_database_table_metadata()


@pytest.mark.parametrize(
	"body",
	[
		"## `@Note` LocalDb Tabel\n\n### title\n\n#### type\n\nstring\n",
		"## `@Memo` LocalDb Table\n\n### title\n\n#### type\n\nstring\n",
		"## `@Note` LocalDb Table\n\n### title\n\n#### type\n\nstring\n\n---\n\n"
		"## `@Memo` LocalDb Table\n\n### title\n\n#### type\n\nstring\n",
	],
	ids=["misspelt mdai body section title", "the name of another `@Concept`", "two mdai tables"],
)
def test_a_localdb_table_holds_one_mdai_table_named_for_its_own_concept(tmp_path, monkeypatch, body) -> None:
	localdb_table = tmp_path / "Note LocalDb Table.mdai"
	localdb_table.write_text(f"# Note LocalDb Table\n\n---\n\n{body}", encoding="utf-8")
	monkeypatch.setattr(localdb_connection_py_module, "_probe_localdb_table_paths", lambda: [localdb_table])
	with pytest.raises(ValueError, match="one `@Mdai Table` named for its own `@Concept`"):
		localdb_connection_py_module.collect_database_table_metadata()


def _keyed_database_table(db) -> None:
	conn = sqlite3.connect(str(db))
	conn.execute(
		'CREATE TABLE "run" (id INTEGER PRIMARY KEY AUTOINCREMENT, '
		'"name" TEXT UNIQUE, "state" TEXT, "seen" TEXT) STRICT'
	)
	conn.commit()
	conn.close()


def test_upsert_inserts_then_updates_by_key(db) -> None:
	_keyed_database_table(db)
	assert localdb_upsert_py_module.upsert(
		database_table="run", key="name", row_dict={"name": "a", "state": "idle"}
	)
	assert localdb_upsert_py_module.upsert(
		database_table="run", key="name", row_dict={"name": "a", "state": "busy"}
	)
	assert localdb_get_list_py_module.get_list(database_table="run") == [
		{"id": 1, "name": "a", "state": "busy", "seen": None}
	]


def test_upsert_leaves_a_row_that_no_longer_matches(db) -> None:
	_keyed_database_table(db)
	localdb_upsert_py_module.upsert(
		database_table="run", key="name", row_dict={"name": "a", "state": "busy"}
	)
	written = localdb_upsert_py_module.upsert(
		database_table="run",
		key="name",
		row_dict={"name": "a", "state": "claimed"},
		where_sql="state IS NOT ?",
		where_params=["busy"],
	)
	assert written is False
	assert localdb_get_count_py_module.get_count(database_table="run", filter={"state": "busy"}) == 1


@pytest.mark.parametrize(
	("key", "row_dict", "message"),
	[
		("title", {"title": "a"}, "is not unique"),
		("title", {"rank": 1}, "needs a value for its key column"),
	],
)
def test_upsert_needs_a_unique_key_with_a_value(db, key, row_dict, message) -> None:
	with pytest.raises(ValueError, match=message):
		localdb_upsert_py_module.upsert(database_table="note", key=key, row_dict=row_dict)


def test_update_matching_counts_rows_and_matches_null(db) -> None:
	_keyed_database_table(db)
	localdb_upsert_py_module.upsert(database_table="run", key="name", row_dict={"name": "a"})
	localdb_upsert_py_module.upsert(
		database_table="run", key="name", row_dict={"name": "b", "seen": "x"}
	)
	assert localdb_update_py_module.update_matching(
		database_table="run", filter={"seen": None}, row_dict={"state": "fresh"}
	) == 1
	assert [
		r["name"]
		for r in localdb_get_list_py_module.get_list(database_table="run", filter={"state": "fresh"})
	] == ["a"]
	with pytest.raises(ValueError, match="needs a filter"):
		localdb_update_py_module.update_matching(
			database_table="run", filter={}, row_dict={"state": "x"}
		)


@pytest.mark.parametrize(("body", "unique"), [("", True), ("\n\nfalse", None)])
def test_unique_is_marked_by_presence_alone(tmp_path, monkeypatch, body, unique) -> None:
	localdb_table = tmp_path / "Note LocalDb Table.mdai"
	localdb_table.write_text(
		"# Note LocalDb Table\n\n---\n\n## `@Note` LocalDb Table\n\n"
		f"### title\n\n#### type\n\nstring\n\n#### unique{body}\n",
		encoding="utf-8",
	)
	monkeypatch.setattr(localdb_connection_py_module, "_probe_localdb_table_paths", lambda: [localdb_table])
	if unique is None:
		with pytest.raises(ValueError, match="gives 'unique' a value"):
			localdb_connection_py_module.collect_database_table_metadata()
	else:
		assert localdb_connection_py_module.collect_database_table_metadata()["note"]["title"]["unique"] is unique


def test_a_negative_offset_is_refused(db) -> None:
	with pytest.raises(ValueError, match="offset"):
		localdb_get_list_py_module.get_list(database_table="note", offset=-1)


@pytest.mark.parametrize(
	("declared", "body", "default"),
	[
		("integer", "7", 7),
		("bool", "true", 1),
		("real", "1.5", 1.5),
		("string", "open", "open"),
		("string", "", None),
		("integer", "high", ValueError),
		("bool", "maybe", ValueError),
	],
)
def test_a_default_is_read_as_its_columns_type(tmp_path, monkeypatch, declared, body, default) -> None:
	localdb_table = tmp_path / "Note LocalDb Table.mdai"
	localdb_table.write_text(
		"# Note LocalDb Table\n\n---\n\n## `@Note` LocalDb Table\n\n"
		f"### state\n\n#### type\n\n{declared}\n\n#### default\n\n{body}\n",
		encoding="utf-8",
	)
	monkeypatch.setattr(localdb_connection_py_module, "_probe_localdb_table_paths", lambda: [localdb_table])
	if default is ValueError:
		with pytest.raises(ValueError, match="declares a default its column refuses"):
			localdb_connection_py_module.collect_database_table_metadata()
	else:
		assert localdb_connection_py_module.collect_database_table_metadata()["note"]["state"]["default"] == default
