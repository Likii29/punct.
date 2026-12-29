from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from ..auth import User
from ..context import Role, UserConn
from ..errors import ApiError
from ..validation import Input, PersonName, Timezone

router = APIRouter(tags=["me"])


class Membership(BaseModel):
    company_id: UUID
    company_name: str
    slug: str
    role: Role


class Me(BaseModel):
    id: UUID
    email: str
    full_name: str
    avatar_url: str | None
    timezone: str
    memberships: list[Membership]


class MeUpdate(Input):
    full_name: PersonName | None = None
    timezone: Timezone | None = None


@router.get("/me")
async def get_me(user: User, conn: UserConn) -> Me:
    row = await conn.fetchrow("select * from users where id = $1", user.id)
    if row is None:
        raise ApiError(401, "unauthorized", "This account no longer exists.")
    memberships = await conn.fetch(
        """select c.id as company_id, c.name as company_name, c.slug, m.role::text
             from company_members m join companies c on c.id = m.company_id
            where m.user_id = $1 and m.status = 'active' order by m.joined_at""",
        user.id,
    )
    return Me(**dict(row), memberships=[dict(m) for m in memberships])


@router.patch("/me")
async def update_me(data: MeUpdate, user: User, conn: UserConn) -> Me:
    await conn.execute(
        """update users set full_name = coalesce($2, full_name), timezone = coalesce($3, timezone)
            where id = $1""",
        user.id,
        data.full_name,
        data.timezone,
    )
    return await get_me(user, conn)
