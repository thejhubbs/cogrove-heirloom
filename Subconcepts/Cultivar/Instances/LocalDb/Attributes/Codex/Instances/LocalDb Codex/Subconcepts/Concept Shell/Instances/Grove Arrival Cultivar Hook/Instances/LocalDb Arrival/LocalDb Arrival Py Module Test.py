import pytest

import localdb_arrival_py_module


# New work has arrived in a `@Grove` whose database holds the bakery's orders.
# What the migration would change is stood in for.

@pytest.fixture
def migrated(monkeypatch: pytest.MonkeyPatch) -> list[str]:
	ran: list[str] = []

	def migrate() -> dict:
		ran.append("migrate")
		return {"snapshot": None}

	monkeypatch.setattr(localdb_arrival_py_module.localdb_lifecycle_py_module, "is_new", lambda: False)
	monkeypatch.setattr(localdb_arrival_py_module.localdb_migrate_py_module, "migrate", migrate)
	return ran


def _ahead(monkeypatch: pytest.MonkeyPatch, *, tables: dict | None = None, renames: list[dict] | None = None) -> None:
	monkeypatch.setattr(
		localdb_arrival_py_module.localdb_migrate_py_module,
		"preview",
		lambda: {"database_tables": tables or {}, "possible_renames": renames or []},
	)


def test_nothing_changed_needs_nothing(migrated: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
	_ahead(monkeypatch)
	assert [step["state"] for step in localdb_arrival_py_module.install()] == ["not_needed"]
	assert migrated == []


def test_a_grove_with_no_database_yet_needs_nothing(migrated: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(localdb_arrival_py_module.localdb_lifecycle_py_module, "is_new", lambda: True)
	assert [step["state"] for step in localdb_arrival_py_module.install()] == ["not_needed"]
	assert migrated == []


def test_a_new_column_is_migrated(migrated: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
	_ahead(monkeypatch, tables={"orders": {"status": "altered", "dropped": []}})
	(step,) = localdb_arrival_py_module.install()
	assert (step["state"], step["database_tables"]) == ("done", ["orders"])
	assert migrated == ["migrate"]


@pytest.mark.parametrize(
	("tables", "renames", "said"),
	[
		({"orders": {"status": "rebuilt", "dropped": ["note"]}}, [], "`orders` would lose the values of note"),
		(
			{"sales": {"status": "created", "dropped": []}},
			[{"database_table": "sales", "renamed_from": "orders"}],
			"`sales` looks like `orders` renamed",
		),
	],
)
def test_what_could_lose_something_is_held_for_an_agent(
	migrated: list[str], monkeypatch: pytest.MonkeyPatch, tables: dict, renames: list[dict], said: str
) -> None:
	_ahead(monkeypatch, tables=tables, renames=renames)
	(step,) = localdb_arrival_py_module.install()
	assert step["state"] == "held"
	assert said in step["reason"]
	assert migrated == []
