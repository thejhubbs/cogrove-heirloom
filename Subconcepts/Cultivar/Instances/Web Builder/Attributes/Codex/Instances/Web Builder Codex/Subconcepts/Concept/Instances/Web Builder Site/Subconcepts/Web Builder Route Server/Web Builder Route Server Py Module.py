import asyncio
import contextlib
import fcntl
import hashlib
import importlib
import json
import multiprocessing
import os
import re
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable, Iterator
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

import py_bootstrap


_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

_ROUTE_SECONDS = 5.0
_ROUTES_AT_ONCE = 8
_BODY_BYTES = 16 * 1024
_POST_WINDOW_SECONDS = 60.0
_POSTS_PER_SENDER = 5
_POSTS_IN_ALL = 60

_RETURNED = "returned"
_REFUSED = "refused"
_MISSING = "missing"
_FAILED = "failed"
_OUTLASTED = "outlasted"

# What a `@Visitor` is told where `@Web Builder Route Server` turns a request
# back itself, or a route failed. A route's own words reach a `@Visitor` only
# through `RouteRefusal`.
_WORDS = {
	400: "not JSON",
	404: "not found",
	413: "too large",
	429: "too often",
	500: "failed",
	504: "timed out",
}


class RouteRefusal(Exception):
	pass


# ---------------------------------------------------------------------------
# A Route in a Child
# ---------------------------------------------------------------------------

def _answer(*, sender: Connection, py_module_name: str, function_name: str, request: dict) -> None:
	try:
		route = getattr(importlib.import_module(py_module_name), function_name, None)
		if not callable(route):
			outcome = (_MISSING, None)
		else:
			outcome = (_RETURNED, json.dumps(route(request)))
	except RouteRefusal as refusal:
		outcome = (_REFUSED, str(refusal))
	except Exception:
		# The error may hold what the route would not have returned, so it
		# goes to the log of `@Web Builder Route Server` and a `@Visitor` gets a
		# fixed word.
		traceback.print_exc()
		outcome = (_FAILED, None)
	sender.send(outcome)
	sender.close()


def run_in_child(
	*,
	py_module_name: str,
	function_name: str,
	request: dict,
	seconds: float = _ROUTE_SECONDS,
) -> tuple[str, str | None]:
	context = multiprocessing.get_context("forkserver")
	# Each server and its fork server share the same committed copy.
	# A route can still read the working data of the serving `@Grove`.
	context.set_forkserver_preload(["py_bootstrap"])
	receiver, sender = context.Pipe(duplex=False)
	child = context.Process(
		target=_answer,
		kwargs={
			"sender": sender,
			"py_module_name": py_module_name,
			"function_name": function_name,
			"request": request,
		},
		daemon=True,
	)
	child.start()
	sender.close()
	try:
		if not receiver.poll(seconds):
			return (_OUTLASTED, None)
		try:
			return receiver.recv()
		except EOFError:
			# The child ended without a word, as one the `@Operating System` killed does.
			return (_FAILED, None)
	finally:
		receiver.close()
		if child.is_alive():
			child.kill()
		child.join()


# ---------------------------------------------------------------------------
# The Bound on Posts
# ---------------------------------------------------------------------------

class _PostBound:
	def __init__(self, clock: Callable[[], float], *, folder: Path | None = None) -> None:
		self._clock = clock
		self._folder = folder
		self._let_through: deque[tuple[float, str]] = deque()
		self._lock = threading.Lock()

	def _allow(self, sender: str) -> bool:
		now = self._clock()
		while self._let_through and self._let_through[0][0] <= now - _POST_WINDOW_SECONDS:
			self._let_through.popleft()
		own = sum(1 for _, other in self._let_through if other == sender)
		if own >= _POSTS_PER_SENDER or len(self._let_through) >= _POSTS_IN_ALL:
			return False
		self._let_through.append((now, sender))
		return True

	def lets_through(self, sender: str) -> bool:
		if self._folder is None:
			with self._lock:
				return self._allow(sender)
		# Every server behind this listener uses the same short history.
		# Lock the read and the change together, even across two commits.
		# Only equality within this run matters. Leave the address itself
		# out of the shared history.
		sender = hashlib.sha256(os.fsencode(self._folder) + b"\0" + sender.encode()).hexdigest()
		history = self._folder / "posts.json"
		with (self._folder / "posts.lock").open("a") as lock:
			fcntl.flock(lock, fcntl.LOCK_EX)
			self._let_through = deque(json.loads(history.read_text(encoding="utf-8"))) if history.exists() else deque()
			if not self._allow(sender):
				return False
			staged = history.with_suffix(".new")
			staged.write_text(json.dumps(list(self._let_through)), encoding="utf-8")
			staged.replace(history)
			return True


@contextlib.contextmanager
def _route_slot(folder: Path | None) -> Iterator[None]:
	if folder is None:
		yield
		return
	# A process gives up its place even if it dies inside a route.
	while True:
		for slot in range(_ROUTES_AT_ONCE):
			with (folder / f"route-{slot}.lock").open("a") as lock:
				try:
					fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
				except BlockingIOError:
					continue
				yield
				return
		time.sleep(0.02)


# ---------------------------------------------------------------------------
# The Router
# ---------------------------------------------------------------------------

def build_app(
	*,
	py_module_name: str,
	run_route: Callable[..., tuple[str, str | None]] | None = None,
	clock: Callable[[], float] | None = None,
	program_folder: Path | None = None,
) -> Any:
	# A child that `@Web Builder Route Server` forks runs its main file again, and with
	# it `@Web Builder Route Server Py Module`, so Starlette is imported where the router is built.
	from starlette.applications import Starlette
	from starlette.requests import Request
	from starlette.responses import JSONResponse, Response
	from starlette.routing import Route

	run_route = run_route or run_in_child
	posts = _PostBound(clock or time.monotonic, folder=program_folder)
	at_once = threading.BoundedSemaphore(_ROUTES_AT_ONCE)

	def word(status: int) -> Response:
		return JSONResponse({"error": _WORDS[status]}, status_code=status)

	def run_bounded(*, function_name: str, request: dict) -> tuple[str, str | None]:
		with at_once, _route_slot(program_folder):
			return run_route(py_module_name=py_module_name, function_name=function_name, request=request)

	async def body_of(request: Request) -> bytes | None:
		declared = request.headers.get("content-length", "")
		if declared.isdecimal() and int(declared) > _BODY_BYTES:
			return None
		body = b""
		async for chunk in request.stream():
			body += chunk
			if len(body) > _BODY_BYTES:
				return None
		return body

	async def answer(request: Request) -> Response:
		slug = request.path_params["slug"]
		if request.method not in ("GET", "POST") or not _SLUG.fullmatch(slug):
			return word(404)
		if request.method == "POST":
			if not await asyncio.to_thread(posts.lets_through, request.client.host if request.client else ""):
				return word(429)
			body = await body_of(request)
			if body is None:
				return word(413)
			try:
				given = json.loads(body)
			except ValueError:
				return word(400)
			if not isinstance(given, dict):
				return word(400)
		else:
			given = dict(request.query_params)
		kind, value = await asyncio.to_thread(
			run_bounded,
			function_name=f"{request.method.lower()}_{slug.replace('-', '_')}",
			request=given,
		)
		if kind == _RETURNED:
			return Response(
				value,
				status_code=201 if request.method == "POST" else 200,
				media_type="application/json",
			)
		if kind == _REFUSED:
			return JSONResponse({"error": value}, status_code=400)
		return word({_MISSING: 404, _OUTLASTED: 504}.get(kind, 500))

	async def no_route(request: Request, exc: Exception) -> Response:
		return word(404)

	return Starlette(
		routes=[Route("/api/{slug}", answer, methods=["GET", "POST"])],
		exception_handlers={404: no_route, 405: no_route},
	)


# ---------------------------------------------------------------------------
# `@Web Builder Route Server` as It Runs
# ---------------------------------------------------------------------------

def web_builder_site_py_module_name(web_builder_site: str, *, root: Path | None = None) -> str:
	import py_lib_py_module

	# Each `@Grove` holds each `@Web Builder Site` at the path where this `@Grove`
	# holds its own.
	web_builder_sites = py_bootstrap.code_path(__file__).parents[2] / "Instances"
	py_module = f"{web_builder_site} Py Module"
	if Path(web_builder_site).name != web_builder_site or not ((root or py_bootstrap.CODE_FOLDER) / web_builder_sites / web_builder_site / f"{py_module}.py").is_file():
		raise ValueError(f"the `@Grove` holds no `@Web Builder Site` named `{web_builder_site}` that carries a `@Py Module`")
	return py_lib_py_module.identifier_from_concept(py_module)


def serve(*, web_builder_site: str, port: int | None = None, socket_path: str | None = None) -> None:
	py_module_name = web_builder_site_py_module_name(web_builder_site)
	if (port is None) == (socket_path is None):
		raise ValueError("Give the assigned port or the private socket")

	if port is not None:
		# Starting this service by hand gives it the same listener as the unit.
		import grovehost_program_py_module

		grovehost_program_py_module.serve(
			service="web_builder_route_server_py_service",
			arguments=["--web-builder-site", web_builder_site], port=port,
		)
		return

	import uvicorn

	assert socket_path is not None
	folder = Path(socket_path).parent
	if folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
		raise ValueError("The socket needs the private folder of the program listener")
	app = build_app(py_module_name=py_module_name, program_folder=folder)
	# The socket lives in the listener's private folder. Only the local
	# entry point forwards the address of the visitor on this connection.
	uvicorn.run(app, uds=socket_path, forwarded_allow_ips="*", ws="none", timeout_keep_alive=0)
