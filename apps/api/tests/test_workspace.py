import asyncio
import time

import pytest
from aiosmtpd.controller import Controller
from conftest import make_token

from app.config import get_settings


async def test_tokens_are_verified(client, owner):
    async def status(token):
        return (await client.get("/me", headers={"Authorization": f"Bearer {token}"})).status_code

    assert (await client.get("/me")).status_code == 401
    assert await status(make_token(owner.id)) == 200
    assert await status(make_token(owner.id, exp=int(time.time()) - 60)) == 401
    assert await status(make_token(owner.id, aud="anon")) == 401
    assert await status(make_token(owner.id, iss="http://evil.test/auth/v1")) == 401
    assert await status(make_token(owner.id, key="another-secret-that-is-long-enough!!")) == 401
    assert await status("eyJhbGciOiJub25lIn0.eyJzdWIiOiJ4In0.") == 401


async def test_create_workspace(owner, person):
    view = await owner("GET", "~", 200)
    assert view["viewer"]["role"] == "owner" and "roles.manage" in view["viewer"]["permissions"]
    second = await person("Twin")
    twin = await second("POST", "/companies", 201, json={"name": "Acme Studio"})
    assert twin["slug"] != view["company"]["slug"]
    await second("POST", "/companies", 422, json={"name": "A"})
    await second("POST", "/companies", 422, json={"name": "Fine", "timezone": "Mars/Base"})


async def test_company_profile_and_policies(owner, join):
    updated = await owner("PATCH", "~", 200, json={"website": "acme.test", "about": "We make things"})
    assert updated["website"] == "https://acme.test"
    await owner("PATCH", "~", 422, json={"website": "javascript:alert(1)"})
    await owner("PATCH", "~", 422, json={"slug": "stolen"})
    policies = await owner("GET", "~/policies", 200)
    assert policies["commitment_detection"] == "suggest" and policies["external_messages"] == "ask"
    await owner("PUT", "~/policies", 422, json=policies | {"external_messages": "auto"})
    await owner("PUT", "~/policies", 200, json=policies | {"message_retention_days": 90})
    assert (await owner("GET", "~/policies", 200))["message_retention_days"] == 90
    bea = await join(owner, "Bea")
    await bea("PATCH", "~", 403, json={"name": "Bea Inc"})
    await bea("PUT", "~/policies", 403, json=policies)


async def test_invitation_lifecycle(client, owner, person):
    guest, wrong = await person("Gus"), await person("Wendy")
    [first, dup] = await owner(
        "POST", "~/invitations", 200, json={"emails": [guest.email, owner.email], "role": "manager"}
    )
    assert first["ok"] and first["email_status"] == "not_configured"
    assert dup == {"email": owner.email, "ok": False, "error": "Already in this workspace",
                   "link": None, "email_status": None}  # fmt: skip
    [again] = await owner("POST", "~/invitations", 200, json={"emails": [guest.email.upper()]})
    assert again["error"] == "Already invited"

    old = {"token": first["link"].rsplit("/", 1)[1]}
    preview = (await client.post("/invitations/preview", json=old)).json()
    assert preview["company_name"] == "Acme Studio" and preview["role"] == "manager"

    [pending] = await owner("GET", "~/invitations", 200)
    renewed = await owner("POST", f"~/invitations/{pending['id']}/renew", 200)
    token = {"token": renewed["link"].rsplit("/", 1)[1]}
    await guest("POST", "/invitations/accept", 404, json=old)
    await wrong("POST", "/invitations/accept", 403, json=token)
    guest.company = (await guest("POST", "/invitations/accept", 200, json=token))["company_id"]
    assert (await guest("GET", "~", 200))["viewer"]["role"] == "manager"
    await guest("POST", "/invitations/accept", 410, json=token)


async def test_expired_and_revoked_invitations(owner, person, sql):
    gus, rita = await person("Gus"), await person("Rita")
    links = await owner("POST", "~/invitations", 200, json={"emails": [gus.email, rita.email]})
    g, r = ({"token": i["link"].rsplit("/", 1)[1]} for i in links)
    await sql.execute(
        "update invitations set expires_at = now() - interval '1 minute' where email = $1", gus.email
    )
    await gus("POST", "/invitations/accept", 410, json=g)
    target = next(i for i in await owner("GET", "~/invitations", 200) if i["email"] == rita.email)
    await owner("DELETE", f"~/invitations/{target['id']}", 204)
    await rita("POST", "/invitations/accept", 404, json=r)


async def test_double_accept_race(owner, person):
    gus = await person("Gus")
    [inv] = await owner("POST", "~/invitations", 200, json={"emails": [gus.email]})
    token = {"token": inv["link"].rsplit("/", 1)[1]}
    results = await asyncio.gather(*(gus("POST", "/invitations/accept", json=token) for _ in range(5)))
    assert sum("company_id" in r for r in results) == 1


async def test_rank_rules(owner, join):
    admin, admin2 = await join(owner, "Ada", "admin"), await join(owner, "Abe", "admin")
    manager, bea = await join(owner, "Max", "manager"), await join(owner, "Bea")
    await admin("PATCH", f"~/members/{bea.member}", 200, json={"role": "manager"})
    await admin("PATCH", f"~/members/{bea.member}", 403, json={"role": "admin"})
    await admin("PATCH", f"~/members/{admin2.member}", 403, json={"job_title": "Demoted"})
    await admin("PATCH", f"~/members/{admin.member}", 403, json={"role": "employee"})
    await admin("DELETE", f"~/members/{owner.member}", 403)
    await admin("POST", "~/invitations", 403, json={"emails": ["x@example.com"], "role": "admin"})
    await manager("PATCH", f"~/members/{bea.member}", 403, json={"job_title": "x"})
    await manager("POST", "~/invitations", 403, json={"emails": ["x@example.com"], "role": "manager"})
    await manager("POST", "~/invitations", 200, json={"emails": ["x@example.com"]})


async def test_suspend_remove_and_return(owner, join):
    bea = await join(owner, "Bea")
    await owner("PATCH", f"~/members/{bea.member}", 200, json={"status": "suspended"})
    await bea("GET", "~", 404)
    assert (await bea("GET", "/me", 200))["memberships"] == []
    await owner("PATCH", f"~/members/{bea.member}", 200, json={"status": "active"})
    await bea("GET", "~", 200)
    await owner("DELETE", f"~/members/{bea.member}", 204)
    await bea("GET", "~", 404)
    [inv] = await owner("POST", "~/invitations", 200, json={"emails": [bea.email], "role": "manager"})
    await bea("POST", "/invitations/accept", 200, json={"token": inv["link"].rsplit("/", 1)[1]})
    assert (await bea("GET", "~", 200))["viewer"]["member_id"] == bea.member


async def test_reporting_line_cannot_loop(owner, join):
    a, b = await join(owner, "Ann"), await join(owner, "Bob")
    await owner("PATCH", f"~/members/{a.member}", 200, json={"manager_id": b.member})
    await owner("PATCH", f"~/members/{b.member}", 409, json={"manager_id": a.member})
    await owner("PATCH", f"~/members/{a.member}", 409, json={"manager_id": a.member})


async def test_ownership_transfer(owner, join):
    ada = await join(owner, "Ada", "admin")
    await ada("POST", f"~/members/{ada.member}/make-owner", 403)
    await owner("POST", f"~/members/{ada.member}/make-owner", 204)
    assert (await ada("GET", "~", 200))["viewer"]["role"] == "owner"
    assert (await owner("GET", "~", 200))["viewer"]["role"] == "admin"


async def test_role_permissions_are_configurable(owner, join):
    bea, ada = await join(owner, "Bea"), await join(owner, "Ada", "admin")
    await bea("GET", "~/audit-log", 403)
    await owner("PUT", "~/roles/employee", 200, json={"permissions": ["audit.view"]})
    await bea("GET", "~/audit-log", 200)
    await owner("PUT", "~/roles/employee", 422, json={"permissions": ["root"]})
    # An admin given role management still can't hand out power they lack, or edit their own role.
    await ada("PUT", "~/roles/employee", 403, json={"permissions": []})
    grants = (await owner("GET", "~/roles", 200))["grants"]["admin"]
    await owner(
        "PUT", "~/roles/admin", 200, json={"permissions": [*set(grants) - {"audit.view"}, "roles.manage"]}
    )
    await ada("PUT", "~/roles/admin", 403, json={"permissions": grants})
    await ada("PUT", "~/roles/employee", 403, json={"permissions": []})
    await ada("PUT", "~/roles/employee", 200, json={"permissions": ["audit.view", "members.invite"]})


async def test_departments(owner, join):
    d = await owner("POST", "~/departments", 201, json={"name": "Design"})
    await owner("POST", "~/departments", 409, json={"name": "design"})
    await owner("PATCH", f"~/departments/{d['id']}", 200, json={"name": "Product design"})
    bea = await join(owner, "Bea", "employee", d["id"])
    assert (await owner("GET", "~/departments", 200))[0]["member_count"] == 1
    await bea("DELETE", f"~/departments/{d['id']}", 403)
    await owner("DELETE", f"~/departments/{d['id']}", 204)
    member = next(m for m in await owner("GET", "~/members", 200) if m["id"] == bea.member)
    assert member["department_id"] is None


async def test_audit_log_pages(owner):
    for i in range(5):
        await owner("POST", "~/departments", 201, json={"name": f"Team {i}"})
    first = await owner("GET", "~/audit-log?limit=4", 200)
    rest = await owner("GET", f"~/audit-log?limit=4&before={first['next_before']}", 200)
    ids = [e["id"] for e in first["entries"] + rest["entries"]]
    assert len(ids) == len(set(ids)) == 6 and rest["next_before"] is None
    assert rest["entries"][-1]["action"] == "workspace.created"


async def test_dashboard_counts(owner, join, sql):
    bea = await join(owner, "Bea")
    empty = await owner("GET", "~/dashboard", 200)
    assert empty["counts"]["open"] == 0 and {s["key"]: s["done"] for s in empty["setup"]}["people"]
    await sql.executemany(
        """insert into commitments (company_id, title, responsible_id, requested_by_id, status, due_at, completed_at)
           values ($1, $2, $3, $4, $5::commitment_status, now() + $6::text::interval,
                   case when $5 = 'completed' then now() end)""",
        [
            (owner.company, "Late", bea.member, owner.member, "confirmed", "-1 day"),
            (owner.company, "Next", bea.member, owner.member, "in_progress", "3 days"),
            (owner.company, "Maybe", bea.member, owner.member, "pending_confirmation", "2 days"),
            (owner.company, "Done", bea.member, owner.member, "completed", "-2 days"),
        ],
    )
    mine = await bea("GET", "~/dashboard", 200)
    assert mine["counts"] | {"due_today": 0} == {
        "open": 2, "due_today": 0, "overdue": 1, "needs_confirmation": 1, "completed_this_week": 1
    }  # fmt: skip
    assert [c["title"] for c in mine["overdue"]] == ["Late"] and mine["overdue"][0]["status"] == "overdue"
    assert mine["team"] is None and mine["setup"] is None
    boss = await owner("GET", "~/dashboard", 200)
    assert {c["title"] for c in boss["waiting_on"]} == {"Late", "Next", "Maybe"}
    assert boss["team"] == [{"member_id": bea.member, "name": "Bea", "open": 2, "overdue": 1}]


async def test_rate_limit(client):
    codes = [
        (await client.post("/invitations/preview", json={"token": "x" * 30})).status_code for _ in range(31)
    ]
    assert codes[0] == 404 and codes[-1] == 429


@pytest.fixture
def smtp(monkeypatch):
    class Inbox:
        messages: list = []

        async def handle_DATA(self, server, session, envelope):
            self.messages.append(envelope)
            return "250 OK"

    inbox = Inbox()
    controller = Controller(inbox, hostname="127.0.0.1", port=8025)
    controller.start()
    s = get_settings()
    for k, v in {"smtp_host": "127.0.0.1", "smtp_port": 8025, "smtp_starttls": False,
                 "email_from": "Punct. <hello@punct.test>"}.items():  # fmt: skip
        monkeypatch.setattr(s, k, v)
    yield inbox
    controller.stop()


async def test_invitation_email(owner, smtp, monkeypatch):
    [res] = await owner("POST", "~/invitations", 200, json={"emails": ["new@example.com"]})
    assert res["email_status"] == "sent"
    assert smtp.messages[0].rcpt_tos == ["new@example.com"]
    monkeypatch.setattr(get_settings(), "smtp_port", 1)
    [res] = await owner("POST", "~/invitations", 200, json={"emails": ["other@example.com"]})
    assert res["ok"] and res["email_status"] == "failed" and res["link"]


async def test_people_edit_only_their_own_title(owner, join):
    bea = await join(owner, "Bea")
    await bea("PATCH", "~/members/me", 204, json={"job_title": "Designer"})
    assert (await bea("GET", "~", 200))["viewer"]["job_title"] == "Designer"
    await bea("PATCH", "~/members/me", 422, json={"job_title": "x", "role": "admin"})
