"""Save a previewed draft as a published app: one insert-only transaction.

Usage (repo root):  uv run python scripts/publish_app.py <draft_id> <app_id>
"""

import sys

from forma.applications.store import Store
from forma.settings import REPO_ROOT, get_settings


def main(draft_id: str, app_id: str) -> None:
    store = Store(REPO_ROOT / get_settings().forma_library_path)
    bundle = store.publish(draft_id, app_id)
    print(
        f"published {draft_id} as {bundle.app_id}: {bundle.title} ({len(bundle.queries)} queries)"
    )


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2])
