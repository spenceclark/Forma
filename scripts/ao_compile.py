"""Enable Auto Ontology's semantic compilation (which triggers a run) and wait for it.

Polls the public status endpoint until a success or failure timestamp appears,
then prints elapsed time. Run from the repo root:

    uv run python scripts/ao_compile.py
"""

import time

import httpx

from forma.settings import get_settings

POLL_S = 15.0
TIMEOUT_S = 3 * 60 * 60.0


def main() -> None:
    s = get_settings()
    if s.ao_api_token is None:
        raise SystemExit("AO_API_TOKEN is not set")
    with httpx.Client(
        base_url=s.ao_base_url,
        headers={"x-api-key": s.ao_api_token.get_secret_value()},
        timeout=30.0,
    ) as http:
        before = http.get("/api/semantic-compilation/status").json()
        print("before:", before, flush=True)
        put = http.put("/api/configurations/semantic-compilation", json={"enabled": True})
        put.raise_for_status()
        print("enabled:", put.json(), flush=True)
        started = time.monotonic()
        last: object = None
        while time.monotonic() - started < TIMEOUT_S:
            status = http.get("/api/semantic-compilation/status").json()
            if status != last:
                print(f"[{time.monotonic() - started:7.0f}s] {status}", flush=True)
                last = status
            if (status.get("last_success_at") or status.get("last_failure_at")) and not status.get(
                "running"
            ):
                break
            time.sleep(POLL_S)
        print(f"elapsed_s={time.monotonic() - started:.0f}", flush=True)


if __name__ == "__main__":
    main()
