"""Render vendor/auto-ontology/.env from upstream's .env.example plus our .env.

Only the keys below are overridden; every other upstream default is kept as-is,
so the deployment stays the documented one. Run from the repo root:

    uv run python scripts/ao_env.py
"""

import re
from collections.abc import Callable

from pydantic import SecretStr

from forma.settings import REPO_ROOT, Settings, get_settings

AO_DIR = REPO_ROOT / "vendor" / "auto-ontology"


def _secret(value: SecretStr | None, name: str) -> str:
    if value is None or not value.get_secret_value():
        raise SystemExit(f"{name} is empty in .env")
    return value.get_secret_value()


def _overrides(s: Settings) -> dict[str, Callable[[], str]]:
    def nvidia() -> str:
        return _secret(s.nvidia_api_key, "NVIDIA_API_KEY")

    return {
        "POSTGRES_PASSWORD": lambda: _secret(s.ao_postgres_password, "AO_POSTGRES_PASSWORD"),
        "PGADMIN_PASSWORD": lambda: _secret(s.ao_pgadmin_password, "AO_PGADMIN_PASSWORD"),
        "AUTO_ONTOLOGY_ADMIN_PASSWORD": lambda: _secret(s.ao_admin_password, "AO_ADMIN_PASSWORD"),
        "AUTH_SECRET": lambda: _secret(s.ao_auth_secret, "AO_AUTH_SECRET"),
        # AO's containers reach our business database through the host port.
        "CONNECTION_STRINGS": lambda: (
            "postgresql://ao_reader:"
            f"{_secret(s.wwi_ao_reader_password, 'WWI_AO_READER_PASSWORD')}"
            f"@host.docker.internal:{s.wwi_db_port}/{s.wwi_db_name}"
        ),
        "DEFAULT_MODELS_API_KEY": nvidia,
        "REASONING_API_KEY": nvidia,
        "NON_REASONING_API_KEY": nvidia,
        "EMBED_API_KEY": nvidia,
        "RERANK_API_KEY": nvidia,
    }


def main() -> None:
    overrides = _overrides(get_settings())
    template = (AO_DIR / ".env.example").read_text(encoding="utf-8")
    seen: set[str] = set()

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        seen.add(key)
        return f"{key}={overrides[key]()}"

    pattern = re.compile(rf"^({'|'.join(map(re.escape, overrides))})=.*$", re.MULTILINE)
    rendered = pattern.sub(replace, template)
    missing = set(overrides) - seen
    if missing:
        raise SystemExit(f"Upstream .env.example no longer has: {sorted(missing)}")
    (AO_DIR / ".env").write_text(rendered, encoding="utf-8", newline="\n")
    print(f"wrote {AO_DIR / '.env'} ({len(seen)} keys overridden)")


if __name__ == "__main__":
    main()
