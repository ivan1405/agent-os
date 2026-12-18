import time
from collections.abc import Iterable
from dataclasses import dataclass

import psycopg
from psycopg import sql


@dataclass(frozen=True)
class DatabaseGrant:
    name: str
    password: str


def connect_admin(
    host: str, port: int, password: str, *, timeout_seconds: float = 60.0
) -> psycopg.Connection[tuple[object, ...]]:
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            return psycopg.connect(
                host=host,
                port=port,
                user="postgres",
                password=password,
                dbname="postgres",
                autocommit=True,
                connect_timeout=5,
            )
        except psycopg.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)


def provision_databases(
    conn: psycopg.Connection[tuple[object, ...]], grants: Iterable[DatabaseGrant]
) -> list[str]:
    """One role and one database per stateful module; no other role may connect to it."""
    for shared in ("postgres", "template1"):
        conn.execute(
            sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(shared))
        )
    provisioned: list[str] = []
    for grant in grants:
        role = sql.Identifier(grant.name)
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (grant.name,)).fetchone()
        conn.execute(
            sql.SQL(
                "{} ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}"
            ).format(sql.SQL("ALTER" if exists else "CREATE"), role, sql.Literal(grant.password))
        )
        has_database = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (grant.name,)
        ).fetchone()
        if not has_database:
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(role, role))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(role))
        conn.execute(sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO {}").format(role, role))
        provisioned.append(grant.name)
    return provisioned
