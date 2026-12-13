"""App bundles in SQLite: insert-only, drafts kept apart, publish is one transaction.

- `drafts`: what a build produced, previewable by id, never edited.
- `apps`: published bundles. A row is written once, on Save, by copying a draft inside
  a single transaction; there is no UPDATE path. Re-publishing needs a new app id.
- `builds`: the build evidence for a draft (model calls, AO asks, checks), kept even
  when the build failed and no draft exists.
"""

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from forma.queries.definition import QueryDefinition

type JsonObject = dict[str, Any]

APP_ID = r"^[a-z0-9][a-z0-9-]{0,63}$"

SCHEMA = """
CREATE TABLE IF NOT EXISTS builds (
    build_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    evidence_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY,
    build_id TEXT NOT NULL REFERENCES builds(build_id),
    created_at TEXT NOT NULL,
    bundle_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS apps (
    app_id TEXT PRIMARY KEY,
    draft_id TEXT NOT NULL REFERENCES drafts(draft_id),
    published_at TEXT NOT NULL,
    bundle_json TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS apps_no_update BEFORE UPDATE ON apps
BEGIN SELECT RAISE(ABORT, 'apps are immutable'); END;
CREATE TRIGGER IF NOT EXISTS drafts_no_update BEFORE UPDATE ON drafts
BEGIN SELECT RAISE(ABORT, 'drafts are immutable'); END;
"""


class Bundle(BaseModel):
    """Everything an app needs at runtime. Definitions (with SQL) stay server-side."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    format: Literal["forma.bundle/v1"] = "forma.bundle/v1"
    app_id: Annotated[str, Field(pattern=APP_ID)]
    title: str
    description: str
    created_at: str
    dataset_id: str
    ui_source: str
    queries: list[QueryDefinition]
    openui_versions: dict[str, str]
    validation: JsonObject
    build_id: str

    @model_validator(mode="after")
    def _unique_queries(self) -> Bundle:
        ids = [q.id for q in self.queries]
        if len(set(ids)) != len(ids):
            raise ValueError(f"query ids must be unique within an app: {ids}")
        return self

    def query(self, query_id: str) -> QueryDefinition | None:
        return next((q for q in self.queries if q.id == query_id), None)

    def browser_view(self) -> JsonObject:
        """What the browser receives: the program and the contracts, never the SQL."""
        return {
            "format": self.format,
            "app_id": self.app_id,
            "title": self.title,
            "description": self.description,
            "created_at": self.created_at,
            "ui_source": self.ui_source,
            "queries": [q.contract() for q in self.queries],
            "openui_versions": self.openui_versions,
            "validation": self.validation,
        }


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        with self._connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, isolation_level=None)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            yield db
        finally:
            db.close()

    # -- build side ---------------------------------------------------------------------

    def record_build(self, status: str, evidence_json: str) -> str:
        build_id = f"build-{uuid.uuid4().hex[:12]}"
        with self._connect() as db:
            db.execute(
                "INSERT INTO builds VALUES (?, ?, ?, ?)", (build_id, now(), status, evidence_json)
            )
        return build_id

    def save_draft(self, bundle: Bundle) -> str:
        draft_id = bundle.app_id
        with self._connect() as db:
            db.execute(
                "INSERT INTO drafts VALUES (?, ?, ?, ?)",
                (draft_id, bundle.build_id, now(), bundle.model_dump_json()),
            )
        return draft_id

    def publish(self, draft_id: str, app_id: str) -> Bundle:
        """Save: copy a draft to a new, immutable app id in one transaction."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute(
                    "SELECT bundle_json FROM drafts WHERE draft_id = ?", (draft_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(f"no draft {draft_id!r}")
                draft = Bundle.model_validate_json(row[0])
                bundle = draft.model_copy(update={"app_id": app_id})
                Bundle.model_validate(bundle.model_dump())  # app id pattern
                db.execute(
                    "INSERT INTO apps VALUES (?, ?, ?, ?)",
                    (app_id, draft_id, now(), bundle.model_dump_json()),
                )
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return bundle

    # -- runtime side -------------------------------------------------------------------

    def get(self, app_id: str, include_drafts: bool) -> Bundle | None:
        with self._connect() as db:
            row = db.execute("SELECT bundle_json FROM apps WHERE app_id = ?", (app_id,)).fetchone()
            if row is None and include_drafts:
                row = db.execute(
                    "SELECT bundle_json FROM drafts WHERE draft_id = ?", (app_id,)
                ).fetchone()
        return Bundle.model_validate_json(row[0]) if row else None

    def list(self, include_drafts: bool) -> list[JsonObject]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT app_id, published_at, bundle_json, 'published' FROM apps "
                + (
                    "UNION ALL SELECT draft_id, created_at, bundle_json, 'draft' FROM drafts "
                    if include_drafts
                    else ""
                )
                + "ORDER BY 2 DESC"
            ).fetchall()
        out: list[JsonObject] = []
        for app_id, at, bundle_json, kind in rows:
            b = Bundle.model_validate_json(bundle_json)
            out.append(
                {"app_id": app_id, "title": b.title, "description": b.description,
                 "created_at": at, "dataset_id": b.dataset_id, "status": kind}
            )  # fmt: skip
        return out
