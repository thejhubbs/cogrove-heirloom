import os
import subprocess
from unittest.mock import Mock

import pytest

import py_bootstrap  # noqa: F401

import operating_system_link_py_module as links
import operating_system_py_module


# ---------------------------------------------------------------------------
# Scenario
# ---------------------------------------------------------------------------

# A team can follow a link to its notes on the web, in an editor or in a
# message. The caller already has the complete address in each case.

# ---------------------------------------------------------------------------
# Smoke
# ---------------------------------------------------------------------------

# A web link goes to the desktop as one argument.
def test_a_link_reaches_the_opener_intact(opener) -> None:
	url = "https://example.org/team%20notes?q=A%26B&n=2#today"
	assert links.open_link(url) is None
	assert opener.call_args.args[0] == ["xdg-open", url]


# ---------------------------------------------------------------------------
# Public Unit Tests
# ---------------------------------------------------------------------------

# The editor registered its own scheme. Each teammate can use the same link.
@pytest.mark.parametrize(
	("system", "command"),
	[("Unix OS", "xdg-open"), ("Ubuntu OS", "xdg-open"), ("WSL OS", "xdg-open"), ("Mac OS", "open")],
)
def test_the_caller_names_no_application(opener, monkeypatch, system, command) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: system)
	url = "notes+team://team.pad/ask?q=caf%C3%A9%20%26%20tea"
	links.open_link(url)
	opener.assert_called_once()
	assert opener.call_args.args[0] == [command, url]
	assert opener.call_args.kwargs["stdin"] == subprocess.DEVNULL


# A teammate follows a link to an address without a double slash.
def test_a_mail_link_keeps_its_scheme(opener) -> None:
	url = "mailto:team@example.org?subject=Notes"
	links.open_link(url)
	assert opener.call_args.args[0][-1] == url


# A scheduled process has no Windows folders in its own search path.
def test_the_windows_tools_are_visible_to_the_opener_alone(opener, monkeypatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "WSL OS")
	monkeypatch.setenv("PATH", "/usr/bin:/bin")
	links.open_link("https://example.org")
	path = opener.call_args.kwargs["env"]["PATH"].split(os.pathsep)
	assert path == ["/usr/bin", "/bin", "/mnt/c/Windows", "/mnt/c/Windows/System32"]
	assert os.environ["PATH"] == "/usr/bin:/bin"


# A file name, option or unfinished address cannot be passed as a link.
@pytest.mark.parametrize(
	"url", ["", "--help", "/notes/today", "//example.org", "notes:", "https://", "notes:a b", "notes:a\nb", "notes:a\x00b"]
)
def test_a_bad_address_stops_before_the_opener(opener, url) -> None:
	with pytest.raises(ValueError):
		links.open_link(url)
	opener.assert_not_called()


# The system is known but lies outside the family.
def test_a_native_windows_process_never_tries_a_unix_opener(opener, monkeypatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Windows OS")
	with pytest.raises(operating_system_py_module.OperatingSystemError, match="Windows OS"):
		links.open_link("https://example.org")
	opener.assert_not_called()


# With no program registered the team gets whatever reason the desktop gave.
@pytest.mark.parametrize(
	("out", "err", "reason"),
	[("", "no method available", "no method available"), ("no application", "", "no application"), ("", "", "exit 3")],
)
def test_a_refusal_gives_the_reason(opener, out, err, reason) -> None:
	opener.return_value = subprocess.CompletedProcess([], 3, out, err)
	with pytest.raises(operating_system_py_module.OperatingSystemError, match=reason):
		links.open_link("notes:today")


# Sometimes the program that opens links is missing or never responds.
@pytest.mark.parametrize(
	("failure", "reason"),
	[(FileNotFoundError("missing"), "missing"), (subprocess.TimeoutExpired("xdg-open", 30), "30 seconds")],
)
def test_an_unreachable_opener_explains_what_happened(opener, failure, reason) -> None:
	opener.side_effect = failure
	with pytest.raises(operating_system_py_module.OperatingSystemError, match=reason):
		links.open_link("notes:today")


# ---------------------------------------------------------------------------
# Private Unit Tests
# ---------------------------------------------------------------------------

# The public call reaches each way through the same map.

# ---------------------------------------------------------------------------
# Integration Tests
# ---------------------------------------------------------------------------

# A question containing shell punctuation reaches a stand-in opener as written.
def test_the_process_receives_one_unchanged_argument(tmp_path, monkeypatch) -> None:
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Ubuntu OS")
	monkeypatch.chdir(tmp_path)
	monkeypatch.setenv("PATH", str(tmp_path))
	opener = tmp_path / "xdg-open"
	opener.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > received\n', encoding="utf-8")
	opener.chmod(0o700)
	url = "notes://team.pad/ask?q=A%20%26%20B&price=$5#today"
	links.open_link(url)
	assert (tmp_path / "received").read_text(encoding="utf-8") == url + "\n"


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------

@pytest.fixture
def opener(monkeypatch):
	monkeypatch.setattr(operating_system_py_module, "this_system", lambda: "Unix OS")
	run = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
	monkeypatch.setattr(links, "_run", run)
	return run
