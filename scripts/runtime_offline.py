"""Start the runtime-only server with outbound network access refused inside the process.

Phase F kill switch. Before the server is imported:

- model and ontology credentials are removed from the environment;
- an audit hook refuses every DNS lookup of a non-local name and every socket connect
  to a non-loopback address, and appends each refusal to the egress log;
- a positive control attempts two outbound connections (an HTTPS request to the model
  API, a raw socket connect to a public address) and records that both were refused.

asyncio needs its own guard: on Windows the proactor loop connects with ConnectEx, which
raises no audit event, and a numeric address needs no DNS lookup. So the event loops'
sock_connect is wrapped too (found in Phase F: before this, asyncio.open_connection to
1.1.1.1 connected under the hook).

Limits: this is process-level, not a firewall. libpq (the database driver) opens its own
sockets in C, outside Python's audit events, so its connections are observed by
scripts/f_sample_connections.ps1 rather than blocked; its host comes from config
(localhost).

Usage (repo root):
  uv run python scripts/runtime_offline.py --port 8111 --static frontend/dist \
      --egress-log var/f_run/egress.jsonl
"""

import argparse
import asyncio
import asyncio.proactor_events
import asyncio.selector_events
import ipaddress
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

CREDENTIALS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "OPENAI_API_KEY",
    "NVIDIA_API_KEY",
    "AO_API_TOKEN",
)
LOCAL_NAMES = {"localhost", "127.0.0.1", "::1", ""}

_log: Path | None = None
_control = False


def _record(kind: str, target: object) -> None:
    entry = {"at": time.time(), "kind": kind, "target": repr(target), "control": _control}
    if _log is not None:
        with _log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


def _is_loopback(host: object) -> bool:
    if isinstance(host, bytes):
        host = host.decode()
    if not isinstance(host, str) or host in LOCAL_NAMES:
        return host in LOCAL_NAMES
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return False


def _hook(event: str, args: tuple[Any, ...]) -> None:
    if event == "socket.getaddrinfo":
        host = args[0]
        if host is not None and not _is_loopback(host):
            _record("dns", host)
            raise PermissionError(f"egress blocked: lookup of {host!r}")
    elif event == "socket.connect":
        sock, address = args
        families = (socket.AF_INET, socket.AF_INET6)
        if sock.family in families and not _is_loopback(address[0]):
            _record("connect", address)
            raise PermissionError(f"egress blocked: connect to {address!r}")


def _guard_asyncio() -> None:
    for cls in (
        asyncio.proactor_events.BaseProactorEventLoop,
        asyncio.selector_events.BaseSelectorEventLoop,
    ):
        original = cls.sock_connect

        async def sock_connect(
            self: asyncio.AbstractEventLoop,
            sock: socket.socket,
            address: Any,  # noqa: ANN401  (socket address of any family)
            _original: Any = original,  # noqa: ANN401
        ) -> None:
            if sock.family in (socket.AF_INET, socket.AF_INET6) and not _is_loopback(address[0]):
                _record("asyncio-connect", address)
                raise PermissionError(f"egress blocked: asyncio connect to {address!r}")
            return await _original(self, sock, address)

        cls.sock_connect = sock_connect  # pyright: ignore[reportAttributeAccessIssue]


async def _asyncio_connect(host: str) -> None:
    _, writer = await asyncio.wait_for(asyncio.open_connection(host, 443), timeout=3)
    writer.close()


def _raw_connect() -> None:
    # A numeric address straight to connect(), past name resolution.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(3)
        s.connect(("1.1.1.1", 443))


def _positive_control() -> dict[str, str]:
    global _control
    _control = True
    results: dict[str, str] = {}
    attempts = {
        "https://api.anthropic.com/v1/models": lambda: urllib.request.urlopen(
            "https://api.anthropic.com/v1/models", timeout=3
        ),
        "tcp 1.1.1.1:443": lambda: socket.create_connection(("1.1.1.1", 443), timeout=3),
        "raw connect 1.1.1.1:443": _raw_connect,
        "asyncio 1.1.1.1:443": lambda: asyncio.run(_asyncio_connect("1.1.1.1")),
        "asyncio api.anthropic.com:443": lambda: asyncio.run(_asyncio_connect("api.anthropic.com")),
        "asyncio selector 1.1.1.1:443": lambda: asyncio.run(
            _asyncio_connect("1.1.1.1"), loop_factory=asyncio.SelectorEventLoop
        ),
    }
    for name, attempt in attempts.items():
        try:
            attempt()
            results[name] = "CONNECTED"
        except PermissionError as e:
            results[name] = f"refused by guard: {e}"
        except OSError as e:
            cause = e.reason if isinstance(e, urllib.error.URLError) else e
            refused = isinstance(cause, PermissionError)
            results[name] = f"{'refused by guard' if refused else 'failed otherwise'}: {cause}"
    _control = False
    return results


def main() -> None:
    global _log
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8111)
    parser.add_argument("--static", type=Path, default=None)
    parser.add_argument("--egress-log", type=Path, required=True)
    args = parser.parse_args()
    log: Path = args.egress_log
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("", encoding="utf-8")
    _log = log
    removed = [k for k in CREDENTIALS if os.environ.pop(k, None) is not None]
    sys.addaudithook(_hook)
    _guard_asyncio()
    control = _positive_control()
    print(f"egress guard on; credentials removed from env: {removed}")
    for name, outcome in control.items():
        print(f"positive control {name}: {outcome}")
    if any(not v.startswith("refused by guard") for v in control.values()):
        raise SystemExit("positive control failed: the guard did not refuse an outbound attempt")
    from forma.api.__main__ import main as serve

    sys.argv = ["forma.api", "--runtime-only", "--port", str(args.port)]
    if args.static:
        sys.argv += ["--static", str(args.static)]
    serve()


if __name__ == "__main__":
    main()
