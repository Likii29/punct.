"""One company must never reach another's data: not through the API, not through SQL."""

import json

import asyncpg
import pytest


async def test_outsider_gets_404_everywhere(owner, person):
    outsider = await person("Mallory")
    outsider.company = owner.company
    mid, dep = owner.member, "00000000-0000-0000-0000-000000000001"
    calls = [
        ("GET", "~"), ("PATCH", "~"), ("GET", "~/policies"), ("GET", "~/members"), ("GET", "~/departments"),
        ("POST", "~/departments"), ("PATCH", f"~/departments/{dep}"), ("DELETE", f"~/departments/{dep}"),
        ("PATCH", f"~/members/{mid}"), ("DELETE", f"~/members/{mid}"), ("POST", f"~/members/{mid}/make-owner"),
        ("GET", "~/invitations"), ("GET", "~/roles"), ("GET", "~/audit-log"), ("GET", "~/dashboard"),
    ]  # fmt: skip
    for method, path in calls:
        payload = {"json": {"name": "Hijack"} if "dep" in path else {}} if method in ("POST", "PATCH") else {}
        await outsider(method, path, 404, **payload)


async def test_foreign_ids_are_rejected(owner, person):
    other = await person("Rival")
    other.company = (await other("POST", "/companies", 201, json={"name": "Rival"}))["id"]
    theirs = (await other("POST", "~/departments", 201, json={"name": "Secret"}))["id"]
    await owner("PATCH", f"~/departments/{theirs}", 404, json={"name": "Mine"})
    await owner("PATCH", f"~/members/{owner.member}", 422, json={"department_id": theirs})
    await owner("POST", "~/invitations", 422, json={"emails": ["a@example.com"], "department_id": theirs})


NO_ACCESS = ("integration_secrets", "oauth_states", "jobs")  # not even readable by the API acting for a user


async def as_role(sql, role, user_id):
    await sql.execute("select set_config('request.jwt.claims', $1, true)", json.dumps({"sub": str(user_id)}))
    await sql.execute(f"set local role {role}")


@pytest.mark.parametrize("role", ["authenticated", "punct_api"])
async def test_rls_hides_every_table_from_outsiders(owner, join, person, sql, role):
    """Queries with no WHERE clause at all, as a buggy endpoint or a direct Supabase client would."""
    await join(owner, "Bea")
    await sql.execute(
        "insert into commitments (company_id, title, responsible_id, status) values ($1, 'Ship', $2, 'confirmed')",
        owner.company,
        owner.member,
    )
    outsider = await person("Mallory")
    tables = [r[0] for r in await sql.fetch("select tablename from pg_tables where schemaname = 'public'")]
    async with sql.transaction():
        await as_role(sql, role, outsider.id)
        for table in tables:
            if table in ("permissions", *NO_ACCESS):
                continue
            key = "user_id" if table == "company_members" else "id" if table == "users" else None
            col = "id" if table in ("invitations", "extension_tokens") else "*"
            rows = await sql.fetch(f"select {col} from {table}")
            if key:
                rows = [r for r in rows if r[key] != outsider.id]
            assert rows == [], f"{table} leaks to outsiders"


async def test_every_table_has_rls(client, sql):
    bare = await sql.fetch(
        """select relname from pg_class where relnamespace = 'public'::regnamespace
            and relkind = 'r' and not relrowsecurity"""
    )
    assert bare == []


async def test_browser_role_cannot_write_or_read_secrets(owner, sql):
    attempts = [
        "update company_members set role = 'admin'",
        "insert into audit_logs (company_id, action, entity_type, summary) select id, 'x', 'x', 'x' from companies",
        "delete from companies",
        "select token_hash from invitations",
        "select token_hash from extension_tokens",
        "insert into messages (company_id, conversation_id, body) select company_id, id, 'x' from conversations",
        "update commitments set status = 'cancelled'",
        "update proposals set status = 'accepted'",
        *(f"select * from {t}" for t in NO_ACCESS),
    ]
    for role in ("authenticated", "anon"):
        for statement in attempts:
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                async with sql.transaction():
                    await as_role(sql, role, owner.id)
                    await sql.execute(statement)


async def test_audit_log_is_append_only_even_for_the_api(owner, sql):
    for statement in ("delete from audit_logs", "update audit_logs set summary = 'nothing happened'"):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with sql.transaction():
                await as_role(sql, "punct_api", owner.id)
                await sql.execute(statement)


async def test_database_blocks_self_promotion_and_department_hopping(owner, join, sql):
    dep = (await owner("POST", "~/departments", 201, json={"name": "Finance"}))["id"]
    bea = await join(owner, "Bea", "manager")
    for change in ("role = 'admin'", f"department_id = '{dep}'"):
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            async with sql.transaction():
                await as_role(sql, "punct_api", bea.id)
                await sql.execute(f"update company_members set {change} where user_id = $1", bea.id)


async def test_cross_company_references_are_impossible(owner, person, sql):
    other = await person("Rival")
    cid = (await other("POST", "/companies", 201, json={"name": "Rival"}))["id"]
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await sql.execute(
            "insert into commitments (company_id, title, responsible_id) values ($1, 'Leak', $2)",
            cid,
            owner.member,
        )


async def test_commitment_visibility(owner, join, sql):
    sales = (await owner("POST", "~/departments", 201, json={"name": "Sales"}))["id"]
    ops = (await owner("POST", "~/departments", 201, json={"name": "Ops"}))["id"]
    manager = await join(owner, "Max", "manager", sales)
    rep = await join(owner, "Rae", "employee", sales)
    peer = await join(owner, "Pia", "employee", sales)
    outsider = await join(owner, "Otto", "manager", ops)
    await sql.execute(
        "insert into commitments (company_id, title, responsible_id, status) values ($1, 'Quote', $2, 'confirmed')",
        owner.company,
        rep.member,
    )
    seen = {}
    for p in (owner, manager, rep, peer, outsider):
        async with sql.transaction():
            await as_role(sql, "authenticated", p.id)
            seen[p.id] = await sql.fetchval("select count(*) from commitments")
    assert [seen[p.id] for p in (owner, manager, rep, peer, outsider)] == [1, 1, 1, 0, 0]


async def test_commitment_history_writes_itself(owner, sql):
    cid = await sql.fetchval(
        """insert into commitments (company_id, title, responsible_id, status)
           values ($1, 'Ship', $2, 'confirmed') returning id""",
        owner.company,
        owner.member,
    )
    await sql.execute("update commitments set status = 'completed', completed_at = now() where id = $1", cid)
    events = await sql.fetch(
        "select kind, from_value, to_value from commitment_events where commitment_id = $1 order by created_at",
        cid,
    )
    assert [tuple(e) for e in events] == [("created", None, "confirmed"), ("status", "confirmed", "completed")]


async def test_department_directory(owner, join):
    sales = (await owner("POST", "~/departments", 201, json={"name": "Sales"}))["id"]
    rae = await join(owner, "Rae", "employee", sales)
    await join(owner, "Otto")
    assert {m["full_name"] for m in await rae("GET", "~/members", 200)} == {"Olive", "Rae", "Otto"}
    policies = await owner("GET", "~/policies", 200) | {"directory_visibility": "department"}
    await owner("PUT", "~/policies", 200, json=policies)
    assert {m["full_name"] for m in await rae("GET", "~/members", 200)} == {"Olive", "Rae"}
