"""Create the read-only roles on the business database (idempotent).

- ao_reader: Auto Ontology's ingestion and question answering.
- forma_runtime: Forma's query executor.

Both get SELECT on the WWI schemas, except credential-shaped columns in
application.people(_archive), which are granted column by column. Neither role
can write, create objects, create temp tables or connect to other databases.

Run from the repo root:  uv run python infra/seed/roles.py
"""

from dataclasses import dataclass

import psycopg
from psycopg import sql

from forma.settings import get_settings

SCHEMAS = ("application", "purchasing", "sales", "warehouse", "website")
RESTRICTED_TABLES = ("people", "people_archive")
EXCLUDED_COLUMNS = frozenset(
    {"hashedpassword", "logonname", "isexternallogonprovider", "ispermittedtologon"}
)


@dataclass(frozen=True)
class RoleSpec:
    name: str
    password: str
    statement_timeout: str
    connection_limit: int


def _role_specs() -> list[RoleSpec]:
    s = get_settings()
    if s.wwi_ao_reader_password is None or s.wwi_runtime_password is None:
        raise SystemExit("Set WWI_AO_READER_PASSWORD and WWI_RUNTIME_PASSWORD in .env")
    return [
        RoleSpec("ao_reader", s.wwi_ao_reader_password.get_secret_value(), "60s", 20),
        RoleSpec("forma_runtime", s.wwi_runtime_password.get_secret_value(), "5s", 10),
    ]


def _ensure_role(cur: psycopg.Cursor, spec: RoleSpec, database: str) -> None:
    role = sql.Identifier(spec.name)
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (spec.name,))
    verb = sql.SQL("ALTER") if cur.fetchone() else sql.SQL("CREATE")
    cur.execute(
        sql.SQL(
            "{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS "
            "NOINHERIT CONNECTION LIMIT {} PASSWORD {}"
        ).format(verb, role, sql.Literal(spec.connection_limit), sql.Literal(spec.password))
    )
    for setting, value in (
        ("default_transaction_read_only", "on"),
        ("statement_timeout", spec.statement_timeout),
        ("idle_in_transaction_session_timeout", "30s"),
        ("search_path", "pg_catalog"),
    ):
        cur.execute(
            sql.SQL("ALTER ROLE {} IN DATABASE {} SET {} = {}").format(
                role, sql.Identifier(database), sql.Identifier(setting), sql.Literal(value)
            )
        )
    cur.execute(
        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(database), role)
    )


def _grant_reads(cur: psycopg.Cursor, role_name: str) -> None:
    role = sql.Identifier(role_name)
    for schema in SCHEMAS:
        ident = sql.Identifier(schema)
        cur.execute(sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA {} FROM {}").format(ident, role))
        cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(ident, role))
        cur.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relkind IN ('r', 'v', 'm', 'p') ORDER BY 1",
            (schema,),
        )
        tables = [str(row[0]) for row in cur.fetchall()]
        for table in tables:
            qualified = sql.Identifier(schema, table)
            if schema == "application" and table in RESTRICTED_TABLES:
                cur.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
                    (schema, table),
                )
                allowed = [str(r[0]) for r in cur.fetchall() if r[0] not in EXCLUDED_COLUMNS]
                cur.execute(
                    sql.SQL("GRANT SELECT ({}) ON {} TO {}").format(
                        sql.SQL(", ").join(map(sql.Identifier, allowed)), qualified, role
                    )
                )
            else:
                cur.execute(sql.SQL("GRANT SELECT ON {} TO {}").format(qualified, role))


def main() -> None:
    s = get_settings()
    database = s.wwi_db_name
    with psycopg.connect(
        s.wwi_conninfo("postgres", s.wwi_db_admin_password), autocommit=True
    ) as conn:
        cur = conn.cursor()
        # Lock down defaults: no temp tables, no connecting to other databases.
        cur.execute(
            sql.SQL("REVOKE TEMPORARY, CONNECT ON DATABASE {} FROM PUBLIC").format(
                sql.Identifier(database)
            )
        )
        cur.execute("REVOKE CONNECT ON DATABASE postgres FROM PUBLIC")
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        for spec in _role_specs():
            _ensure_role(cur, spec, database)
            _grant_reads(cur, spec.name)
            print(f"role {spec.name}: ready")


if __name__ == "__main__":
    main()
