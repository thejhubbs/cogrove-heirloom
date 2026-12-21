import socket
from collections.abc import Callable, Sequence
from pathlib import Path

import artifact_history_py_module
import grovehost_program_py_module
import orchard_py_module


_LOCAL_ADDRESS = "127.0.0.1"
_FIRST_PORT = 18100
_PAST_LAST_PORT = 65536


def _listening(port: int) -> bool:
	# A port something holds refuses a second holder.
	with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
		try:
			probe.bind((_LOCAL_ADDRESS, port))
		except OSError:
			return True
	return False


def _declared_port(grove: Path) -> int | None:
	try:
		grovehost_program = grovehost_program_py_module.declared_grovehost_program(grove)
	except ValueError:
		# A declaration that cannot be read holds no port another `@Grove` is kept from.
		return None
	return None if grovehost_program is None else grovehost_program["port"]


@artifact_history_py_module.one_snapshot()
def declare_grovehost_program(
	*,
	orchard: Path,
	primary_grove: str,
	service: str,
	arguments: Sequence[str] = (),
	listening: Callable[[int], bool] | None = None,
) -> dict:
	listening = listening or _listening
	target = orchard_py_module.grove_named(orchard, name=primary_grove)
	taken = {
		port
		for other in orchard_py_module.orchard_groves(orchard)
		if other != target and (port := _declared_port(other)) is not None
	}
	standing = _declared_port(target)
	# A `@Grove` keeps the port its own `@GroveHost Program` already listens on.
	if standing is not None and standing not in taken:
		port = standing
	else:
		port = next(
			(candidate for candidate in range(_FIRST_PORT, _PAST_LAST_PORT) if candidate not in taken and not listening(candidate)),
			None,
		)
		if port is None:
			raise ValueError(f"no port from {_FIRST_PORT} up is free on this `@Machine`")
	path = grovehost_program_py_module.write_declaration(target, service=service, arguments=arguments, port=port)
	return {
		"primary_grove": target.name,
		"declaration": str(path),
		"service": service,
		"arguments": list(arguments),
		"port": port,
	}
