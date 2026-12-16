from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from starlette import status

from app.api.dependencies import roleDepends, sessionDepends
from app.api.helpers import hash_password
from app.api.schemas import PasswordReset, UserCreate, UserOut, UserUpdate
from app.database.models import Users
from app.database.models.users import UsersRoles
from app.database.repositories.users import add_user, check_user_exists, get_user

users_router = APIRouter(
    prefix="/users",
    tags=["Пользователи"],
    dependencies=[roleDepends],
)

ROLES = {role.value for role in UsersRoles}


async def _active_admins(session) -> int:
    query = select(func.count()).select_from(Users).where(
        Users.role == UsersRoles.ADMIN.value, Users.is_active.is_(True)
    )
    return await session.scalar(query) or 0


@users_router.get("/", response_model=list[UserOut], summary="Список пользователей")
async def list_users(session: sessionDepends) -> list[Users]:
    rows = await session.execute(select(Users).order_by(Users.id))
    return list(rows.scalars().all())


@users_router.post("/", response_model=UserOut, status_code=status.HTTP_201_CREATED,
                   summary="Создать пользователя")
async def create_user(payload: UserCreate, session: sessionDepends) -> Users:
    if payload.role not in ROLES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Неизвестная роль: {payload.role!r}")
    if await check_user_exists(session, payload.login):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="User already exists")

    user = Users(login=payload.login, role=payload.role,
                 hashed_password=hash_password(payload.password), is_active=True)
    try:
        user.id, _ = await add_user(session, user)
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="User already exists") from None
    await session.refresh(user)
    return user


@users_router.patch("/{user_id}", response_model=UserOut,
                    summary="Изменить роль или доступ пользователя")
async def update_user(user_id: int, payload: UserUpdate,
                      session: sessionDepends) -> Users:
    user = await get_user(session=session, user_id=user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Пользователь не найден")

    if payload.role is not None and payload.role not in ROLES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Неизвестная роль: {payload.role!r}")

    new_role = payload.role or user.role
    new_active = payload.is_active if payload.is_active is not None else user.is_active
    was_admin = user.role == UsersRoles.ADMIN.value and user.is_active
    stays_admin = new_role == UsersRoles.ADMIN.value and new_active
    if was_admin and not stays_admin and await _active_admins(session) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя заблокировать или понизить последнего администратора",
        )

    user.role = new_role
    user.is_active = new_active
    await session.commit()
    await session.refresh(user)
    return user


@users_router.post("/{user_id}/password", response_model=UserOut,
                   summary="Сбросить пароль пользователя")
async def reset_password(user_id: int, payload: PasswordReset,
                         session: sessionDepends) -> Users:
    user = await get_user(session=session, user_id=user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Пользователь не найден")

    user.hashed_password = hash_password(payload.password)
    await session.commit()
    await session.refresh(user)
    return user
