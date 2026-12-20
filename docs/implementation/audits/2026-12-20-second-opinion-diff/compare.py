"""Table-by-table comparison of two schemas applied to scratch PostgreSQL databases.

Usage: python compare.py <dsn-a> <dsn-b>   (A = second opinion, B = docs/spec derived)
Reads information_schema / pg_catalog only; writes Markdown to stdout.
"""

from __future__ import annotations

import subprocess
import sys

COLS = """select table_name, column_name,
  data_type || case when is_nullable='NO' then ' NOT NULL' else '' end
from information_schema.columns where table_schema='continuum' order by 1,2"""
FKS = """select conrelid::regclass::text, pg_get_constraintdef(oid) from pg_constraint
where contype='f' and connamespace='continuum'::regnamespace order by 1,2"""
POL = """select tablename, policyname, cmd, coalesce(qual,'') from pg_policies
where schemaname='continuum' order by 1,2"""


def q(dsn: str, sql: str) -> list[list[str]]:
    out = subprocess.run(
        ["psql", dsn, "-At", "-F", "\t", "-c", sql], check=True, capture_output=True, text=True
    ).stdout
    return [line.split("\t") for line in out.splitlines() if line]


def cols(dsn: str) -> dict[str, dict[str, str]]:
    d: dict[str, dict[str, str]] = {}
    for t, c, ty in q(dsn, COLS):
        d.setdefault(t, {})[c] = ty
    return d


def main(a: str, b: str) -> None:
    ca, cb = cols(a), cols(b)
    print("# Column comparison (A = second opinion, B = derived)\n")
    for t in sorted(set(ca) | set(cb)):
        A, B = ca.get(t, {}), cb.get(t, {})
        print(f"## `{t}`  (A {len(A)} cols, B {len(B)} cols)")
        if not A or not B:
            print(f"- present only in {'B' if not A else 'A'}\n")
            continue
        oa, ob = sorted(set(A) - set(B)), sorted(set(B) - set(A))
        td = sorted(c for c in set(A) & set(B) if A[c] != B[c])
        print(f"- only in A: {', '.join(oa) or '—'}")
        print(f"- only in B: {', '.join(ob) or '—'}")
        print(
            "- type/nullability differs: "
            + (", ".join(f"{c} (A {A[c]} / B {B[c]})" for c in td) or "—")
        )
        print()
    print("# Foreign-key delete rules\n")
    for name, dsn in (("A", a), ("B", b)):
        rows = q(dsn, FKS)
        cas = sum("ON DELETE CASCADE" in r[1] for r in rows)
        print(f"- {name}: {len(rows)} foreign keys, {cas} with ON DELETE CASCADE")
        ev = [r for r in rows if r[0].endswith("events") and "ON DELETE CASCADE" in r[1]]
        print(f"  - cascading FKs declared on `events`: {len(ev)}")
    print("\n# Policies on `models`\n")
    for name, dsn in (("A", a), ("B", b)):
        for r in q(dsn, POL):
            if r[0] == "models":
                print(f"- {name}: `{r[1]}` {r[2]} USING `{r[3]}`")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
