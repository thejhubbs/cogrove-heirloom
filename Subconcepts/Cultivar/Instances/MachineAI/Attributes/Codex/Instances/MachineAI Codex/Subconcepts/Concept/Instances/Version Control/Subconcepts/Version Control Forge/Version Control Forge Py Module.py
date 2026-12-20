from dataclasses import dataclass, field

from version_control_remote_py_module import Access


class Refused(RuntimeError):
	def __init__(self, said: str, *, permission: str | None = None) -> None:
		super().__init__(said)
		self.permission = permission


class UnsupportedHost(Refused):
	pass


class SignInRequired(Refused):
	pass


class NameTaken(Refused):
	pass


@dataclass(frozen=True)
class Remote:
	owner: str
	repo: str
	access: Access = field(repr=False)

	@property
	def address(self) -> str:
		return self.access.address
