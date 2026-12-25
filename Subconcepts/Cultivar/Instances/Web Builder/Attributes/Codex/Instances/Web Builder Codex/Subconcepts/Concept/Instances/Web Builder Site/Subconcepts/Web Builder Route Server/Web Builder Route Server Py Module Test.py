import functools
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pytest
from starlette.testclient import TestClient

import py_bootstrap

import web_builder_route_server_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# Mara runs a bakery, and her `@Grove` holds its `@Web Builder Site`,
# Bakery Web Builder Site. The `@Py Module` of the `@Web Builder Site` holds a
# route for each thing its pages ask: the opening hours, whether a kind of bread
# is baked today, and a note a `@Visitor` leaves, which the route keeps in a file
# beside the `@Py Module`.
#
# Each test starts there, with `@Web Builder Route Server` built for Mara's
# `@Py Module`. Most send it a request, as the browser of a `@Visitor` would, and
# read what comes back.
#
# No test opens a port: a request reaches the router through Starlette's test
# client. Each route still runs in a child of its own, as it does when
# `@Web Builder Route Server` is up, from the `@Py Module` Staging writes at the foot
# of this file.


# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# A `@Visitor` opens the bakery's page, and it reads the opening hours.
def test_a_page_reads_a_route(bakery: _Bakery) -> None:
	response = bakery.visitor().get("/api/opening-hours")
	assert (response.status_code, response.json()) == (200, {"opens": "07:00", "closes": "15:00"})


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# build_app


# A `@Visitor` asks whether rye is baked today, and the route is given the kind
# from the address.
def test_a_get_gives_its_route_the_values_in_its_address(bakery: _Bakery) -> None:
	response = bakery.visitor().get("/api/bread", params={"kind": "rye"})
	assert (response.status_code, response.json()) == (200, {"kind": "rye", "baked_today": True})


# ...But they ask for a bread Mara does not bake, and the route turns them
# back in its own words.
def test_a_refusal_reaches_the_visitor_in_the_route_s_words(bakery: _Bakery) -> None:
	response = bakery.visitor().get("/api/bread", params={"kind": "cronut"})
	assert (response.status_code, response.json()) == (400, {"error": "we bake no cronut"})


# A `@Visitor` leaves a note, and the route keeps the fields it names.
def test_a_post_gives_its_route_the_json_and_answers_201(bakery: _Bakery) -> None:
	response = bakery.visitor().post(
		"/api/note", json={"name": "Ines", "note": "Save me a loaf.", "admin": True}
	)
	assert (response.status_code, response.json()) == (201, {"kept": True})
	assert bakery.notes() == [{"name": "Ines", "note": "Save me a loaf."}]


# ...But what they send is no JSON...
#     ...Because a form posted it as a form.
#     ...Because it is JSON and no object.
@pytest.mark.parametrize("sent", [b"name=Ines&note=Hello", b'["Ines", "Hello"]'])
def test_a_post_that_is_no_json_object_is_turned_back(bakery: _Bakery, sent: bytes) -> None:
	response = bakery.visitor().post("/api/note", content=sent)
	assert (response.status_code, response.json()) == (400, {"error": "not JSON"})
	assert bakery.notes() == []


# ...But they paste a whole book into the note.
def test_a_post_too_large_is_turned_back(bakery: _Bakery) -> None:
	response = bakery.visitor().post("/api/note", json={"name": "Ines", "note": "loaf " * 5000})
	assert (response.status_code, response.json()) == (413, {"error": "too large"})
	assert bakery.notes() == []


# ...But one `@Visitor` sends note after note, and the sixth inside a minute is
# turned back. The note of another `@Visitor` still lands.
def test_one_sender_s_posts_are_bounded(bakery: _Bakery) -> None:
	ines = bakery.visitor(address="203.0.113.7")
	statuses = [ines.post("/api/note", json={"name": "Ines", "note": str(count)}).status_code for count in range(6)]
	assert statuses == [201, 201, 201, 201, 201, 429]
	other = bakery.visitor(address="203.0.113.8").post("/api/note", json={"name": "Otto", "note": "Hello."})
	assert other.status_code == 201
	assert len(bakery.notes()) == 6


# And a minute later the next note of that `@Visitor` lands.
def test_a_sender_is_let_through_again_once_the_minute_has_passed(bakery: _Bakery) -> None:
	ines = bakery.visitor(address="203.0.113.7")
	for count in range(6):
		ines.post("/api/note", json={"name": "Ines", "note": str(count)})
	bakery.minutes_pass(1)
	assert ines.post("/api/note", json={"name": "Ines", "note": "Again."}).status_code == 201


# ...But a crowd of senders posts at once, and the sixty-first note inside a
# minute is turned back, whoever sent it.
def test_a_sender_cannot_post_again_just_because_the_server_changed(bakery: _Bakery, tmp_path: Path) -> None:
	servers = [bakery.app(run_route=_kept_without_a_child, program_folder=tmp_path) for _ in range(2)]
	ines = [TestClient(app, client=("203.0.113.7", 50000)) for app in servers]
	assert [ines[i % 2].post("/api/note", json={}).status_code for i in range(6)] == [201] * 5 + [429]
	otto = TestClient(servers[1], client=("203.0.113.8", 50000))
	assert otto.post("/api/note", json={}).status_code == 201
	assert "203.0.113." not in (tmp_path / "posts.json").read_text(encoding="utf-8")
	bakery.minutes_pass(1)
	assert ines[0].post("/api/note", json={}).status_code == 201


def test_servers_for_two_commits_keep_one_bound_on_all_posts(bakery: _Bakery, tmp_path: Path) -> None:
	servers = [bakery.app(run_route=_kept_without_a_child, program_folder=tmp_path) for _ in range(2)]
	statuses = [
		TestClient(servers[i % 2], client=(f"203.0.113.{i}", 50000)).post("/api/note", json={}).status_code
		for i in range(61)
	]
	assert statuses == [201] * 60 + [429]


# With one place left, two servers receiving writes together can only
# accept one of them.
def test_two_servers_cannot_spend_the_same_last_post(bakery: _Bakery, tmp_path: Path) -> None:
	clients = [
		TestClient(bakery.app(run_route=_kept_without_a_child, program_folder=tmp_path))
		for _ in range(2)
	]
	for _ in range(4):
		assert clients[0].post("/api/note", json={}).status_code == 201
	with ThreadPoolExecutor(max_workers=2) as pool:
		attempts = [pool.submit(client.post, "/api/note", json={}) for client in clients]
	assert sorted(job.result().status_code for job in attempts) == [201, 429]


def test_the_servers_share_the_limit_on_routes_in_flight(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(web_builder_route_server_py_module, "_ROUTES_AT_ONCE", 1)
	waiting = threading.Event()

	def visit() -> str:
		waiting.set()
		with web_builder_route_server_py_module._route_slot(tmp_path):
			return "answered"

	with ThreadPoolExecutor(max_workers=1) as pool:
		with web_builder_route_server_py_module._route_slot(tmp_path):
			other = pool.submit(visit)
			assert waiting.wait(timeout=2)
			with pytest.raises(TimeoutError):
				other.result(timeout=0.1)
		assert other.result(timeout=2) == "answered"


def test_posts_are_bounded_across_every_sender(bakery: _Bakery) -> None:
	app = bakery.app(run_route=_kept_without_a_child)
	statuses = [
		TestClient(app, client=(f"203.0.113.{count}", 50000))
		.post("/api/note", json={"name": "A", "note": "B"})
		.status_code
		for count in range(61)
	]
	assert statuses == [201] * 60 + [429]


# ...But they ask an address no route answers...
#     ...Because the `@Py Module` holds no such route.
#     ...Because the address is spelled as no route is.
#     ...Because the address is outside `/api/`.
@pytest.mark.parametrize("address", ["/api/cakes", "/api/Opening_Hours", "/opening-hours", "/"])
def test_an_address_no_route_answers_gives_404(bakery: _Bakery, address: str) -> None:
	response = bakery.visitor().get(address)
	assert (response.status_code, response.json()) == (404, {"error": "not found"})


# ...But they send a method no route takes.
def test_a_method_no_route_takes_gives_404(bakery: _Bakery) -> None:
	response = bakery.visitor().delete("/api/note")
	assert (response.status_code, response.json()) == (404, {"error": "not found"})


# ...But the route fails, in words that name one of the columns of the `@Grove`, and
# none of them reach the `@Visitor`...
#     ...Because a `@Py Module` of the `@Grove` raised a `ValueError`.
#     ...Because the route returned what is no JSON.
@pytest.mark.parametrize("address", ["/api/ledger", "/api/oven"])
def test_a_route_that_fails_gives_a_fixed_word(bakery: _Bakery, address: str) -> None:
	response = bakery.visitor().get(address)
	assert (response.status_code, response.json()) == (500, {"error": "failed"})


# ...But one route never comes back. It is ended at its limit, and the
# opening hours answer in the meantime.
def test_a_route_that_outlasts_its_limit_is_ended_while_another_answers(bakery: _Bakery) -> None:
	app = bakery.app(run_route=functools.partial(web_builder_route_server_py_module.run_in_child, seconds=2.0))
	with ThreadPoolExecutor(max_workers=1) as waiting:
		proving = waiting.submit(TestClient(app).get, "/api/proving")
		hours = TestClient(app).get("/api/opening-hours")
		assert hours.status_code == 200
		assert not proving.done()
		assert (proving.result().status_code, proving.result().json()) == (504, {"error": "timed out"})


# Each child imports its own routes. Here Staging supplies the imports
# directly. In a running `@GroveHost Program` a change reaches the import
# path only through the server's copy of the commit.
def test_the_child_imports_routes_afresh(bakery: _Bakery) -> None:
	visitor = bakery.visitor()
	assert visitor.get("/api/special").status_code == 404
	bakery.rewrite(
		_ROUTES.replace('"closes": "15:00"', '"closes": "17:00"')
		+ '\n\ndef get_special(request):\n\treturn {"special": "plum cake"}\n'
	)
	assert visitor.get("/api/opening-hours").json() == {"opens": "07:00", "closes": "17:00"}
	assert visitor.get("/api/special").json() == {"special": "plum cake"}


# run_in_child


# The outcome of a route is a kind and a value, and the value of a route that
# returned is JSON text.
def test_a_route_run_in_a_child_gives_its_outcome(bakery: _Bakery) -> None:
	outcome = web_builder_route_server_py_module.run_in_child(py_module_name=_PY_MODULE, function_name="get_opening_hours", request={})
	assert outcome == ("returned", json.dumps({"opens": "07:00", "closes": "15:00"}))
	missing = web_builder_route_server_py_module.run_in_child(py_module_name=_PY_MODULE, function_name="get_cakes", request={})
	assert missing == ("missing", None)


# web_builder_site_py_module_name


# `@Web Builder Route Server` is started for Mara's `@Web Builder Site`, by the name its folder has.
def test_a_web_builder_site_s_py_module_is_named_from_its_folder(bakery: _Bakery) -> None:
	name = web_builder_route_server_py_module.web_builder_site_py_module_name("Bakery Web Builder Site", root=bakery.grove)
	assert name == "bakery_web_builder_site_py_module"


# ...But the `@Grove` holds no `@Web Builder Site` to run `@Web Builder Route Server` for...
#     ...Because no `@Web Builder Site` has that name.
#     ...Because the `@Web Builder Site` is pages alone, and carries no `@Py Module`.
#     ...Because the name is a path out of the folder that holds each `@Web Builder Site`.
@pytest.mark.parametrize("web_builder_site", ["Butcher Web Builder Site", "Flyer Web Builder Site", "../Bakery Web Builder Site"])
def test_a_web_builder_site_the_grove_does_not_hold_is_refused(bakery: _Bakery, web_builder_site: str) -> None:
	with pytest.raises(ValueError, match="holds no `@Web Builder Site` named"):
		web_builder_route_server_py_module.web_builder_site_py_module_name(web_builder_site, root=bakery.grove)


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# None: each internal is reached through a request.


# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# None: the router holds no branch of the code for another `@Concept`.


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

_PY_MODULE = "bakery_web_builder_site_py_module"

# Mara's `@Py Module` of routes. A child finds it by that name in a folder the test
# puts on the import path, since it sits outside the `@Cultivar - Ecosystem` of the `@Grove`.
_ROUTES = '''
import json
import time
from pathlib import Path

from web_builder_route_server_py_module import RouteRefusal

_NOTES = Path(__file__).with_name("notes.jsonl")
_BAKED_TODAY = {"rye": True, "spelt": False}


def get_opening_hours(request):
	return {"opens": "07:00", "closes": "15:00"}


def get_bread(request):
	kind = request.get("kind", "")
	if kind not in _BAKED_TODAY:
		raise RouteRefusal(f"we bake no {kind}")
	return {"kind": kind, "baked_today": _BAKED_TODAY[kind]}


def post_note(request):
	with _NOTES.open("a", encoding="utf-8") as notes:
		notes.write(json.dumps({"name": request["name"], "note": request["note"]}) + "\\n")
	return {"kept": True}


def get_ledger(request):
	raise ValueError("`bakery_ledger` has no column `owed`")


def get_oven(request):
	return {"lit": object()}


def get_proving(request):
	time.sleep(60)
'''


def _kept_without_a_child(*, py_module_name: str, function_name: str, request: dict) -> tuple[str, str | None]:
	return ("returned", json.dumps({"kept": True}))


@dataclass
class _Bakery:
	grove: Path
	routes: Path
	now: list[float]

	def app(self, **given: object) -> object:
		return web_builder_route_server_py_module.build_app(py_module_name=_PY_MODULE, clock=lambda: self.now[0], **given)

	def visitor(self, *, address: str = "203.0.113.1") -> TestClient:
		if not hasattr(self, "_app"):
			self._app = self.app()
		return TestClient(self._app, client=(address, 50000))

	def notes(self) -> list[dict]:
		kept = self.routes.with_name("notes.jsonl")
		return [json.loads(line) for line in kept.read_text(encoding="utf-8").splitlines()] if kept.is_file() else []

	def minutes_pass(self, minutes: int) -> None:
		self.now[0] += 60 * minutes

	def rewrite(self, routes: str) -> None:
		self.routes.write_text(routes, encoding="utf-8")


@pytest.fixture
def bakery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Bakery:
	on_the_path = tmp_path / "on the import path"
	on_the_path.mkdir()
	routes = on_the_path / f"{_PY_MODULE}.py"
	routes.write_text(_ROUTES, encoding="utf-8")
	monkeypatch.syspath_prepend(str(on_the_path))

	# The `@Grove`'s own folders, for the names `@Web Builder Route Server` is started
	# under: one `@Web Builder Site` with a `@Py Module`, and one of pages alone.
	grove = tmp_path / "Mara's Place"
	web_builder_sites = grove / Path(web_builder_route_server_py_module.__file__).resolve().parents[2].relative_to(py_bootstrap.GROVE_FOLDER_ROOT) / "Instances"
	for web_builder_site, files in {
		"Bakery Web Builder Site": ["Bakery Web Builder Site.mdai", "Bakery Web Builder Site Py Module.py"],
		"Flyer Web Builder Site": ["Flyer Web Builder Site.mdai"],
	}.items():
		(web_builder_sites / web_builder_site).mkdir(parents=True)
		for name in files:
			(web_builder_sites / web_builder_site / name).write_text("", encoding="utf-8")
	return _Bakery(grove=grove, routes=routes, now=[1000.0])
