"""Does runtime_offline's audit hook also refuse asyncio connections (Windows proactor loop)?

Usage (repo root): uv run python scripts/f_guard_asyncio_check.py
"""

import asyncio
import sys

import runtime_offline


async def attempt(host: str) -> str:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, 443), timeout=5)
    except PermissionError as e:
        return f"refused by guard: {e}"
    except TimeoutError:
        return "timed out (not refused)"
    except OSError as e:
        return f"failed otherwise: {type(e).__name__}: {e}"
    writer.close()
    return "CONNECTED"


async def main() -> None:
    print("event loop:", type(asyncio.get_running_loop()).__name__)
    for host in ("1.1.1.1", "api.anthropic.com"):
        print(f"asyncio.open_connection({host!r}, 443): {await attempt(host)}")


if __name__ == "__main__":
    sys.addaudithook(runtime_offline._hook)  # pyright: ignore[reportPrivateUsage]
    if "--with-asyncio-guard" in sys.argv:
        runtime_offline._guard_asyncio()  # pyright: ignore[reportPrivateUsage]
    asyncio.run(main())
