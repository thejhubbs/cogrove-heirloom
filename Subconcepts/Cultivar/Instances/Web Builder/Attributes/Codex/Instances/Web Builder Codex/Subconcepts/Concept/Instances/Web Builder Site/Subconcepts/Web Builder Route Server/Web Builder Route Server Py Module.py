import asyncio
import importlib
import json
import multiprocessing
import re
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

import py_bootstrap


_LOCAL_ADDRESS = "127.0.0.1"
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
	# The fork server holds `py_bootstrap` alone, which lets a child find a
	# `@Py Module` by its programmatic name. Each child imports everything else
	# itself, so it runs the code of the `@Web Builder Site`, and reads the
	# `@Cultivar - Ecosystem`, as each stands.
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
	def __init__(self, clock: Callable[[], float]) -> None:
		self._clock = clock
		# Each post let through inside the window, oldest first. It never
		# holds more than `_POSTS_IN_ALL`, however many senders there are.
		self._let_through: deque[tuple[float, str]] = deque()
		self._lock = threading.Lock()

	def lets_through(self, sender: str) -> bool:
		now = self._clock()
		with self._lock:
			while self._let_through and self._let_through[0][0] <= now - _POST_WINDOW_SECONDS:
				self._let_through.popleft()
			own = sum(1 for _, other in self._let_through if other == sender)
			if own >= _POSTS_PER_SENDER or len(self._let_through) >= _POSTS_IN_ALL:
				return False
			self._let_through.append((now, sender))
			return True


# ---------------------------------------------------------------------------
# The Router
# ---------------------------------------------------------------------------

def build_app(
	*,
	py_module_name: str,
	run_route: Callable[..., tuple[str, str | None]] | None = None,
	clock: Callable[[], float] | None = None,
) -> Any:
	# A child that `@Web Builder Route Server` forks runs its main file again, and with
	# it `@Web Builder Route Server Py Module`, so Starlette is imported where the router is built.
	from starlette.applications import Starlette
	from starlette.requests import Request
	from starlette.responses import JSONResponse, Response
	from starlette.routing import Route

	run_route = run_route or run_in_child
	posts = _PostBound(clock or time.monotonic)
	at_once = threading.BoundedSemaphore(_ROUTES_AT_ONCE)

	def word(status: int) -> Response:
		return JSONResponse({"error": _WORDS[status]}, status_code=status)

	def run_bounded(*, function_name: str, request: dict) -> tuple[str, str | None]:
		with at_once:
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
			if not posts.lets_through(request.client.host if request.client else ""):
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
	web_builder_sites = Path(__file__).resolve().parents[2].relative_to(py_bootstrap.GROVE_FOLDER_ROOT) / "Instances"
	py_module = f"{web_builder_site} Py Module"
	if Path(web_builder_site).name != web_builder_site or not ((root or py_bootstrap.GROVE_FOLDER_ROOT) / web_builder_sites / web_builder_site / f"{py_module}.py").is_file():
		raise ValueError(f"the `@Grove` holds no `@Web Builder Site` named `{web_builder_site}` that carries a `@Py Module`")
	return py_lib_py_module.identifier_from_concept(py_module)


def serve(*, web_builder_site: str, port: int) -> None:
	py_module_name = web_builder_site_py_module_name(web_builder_site)

	import uvicorn

	uvicorn.run(build_app(py_module_name=py_module_name), host=_LOCAL_ADDRESS, port=port)
