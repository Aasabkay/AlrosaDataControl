from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.exc import IntegrityError
from starlette import status

from app.api import rate_limit
from app.api.dependencies import sessionDepends
from app.api.helpers import (create_access_token, get_current_user,
                             hash_password, verify_password)
from app.api.schemas import Token, UserOut, UserRegister
from app.config import (ALLOW_SELF_REGISTRATION, LOGIN_MAX_LENGTH,
                       PASSWORD_MAX_LENGTH)
from app.database.models import Users
from app.database.models.users import UsersRoles
from app.database.repositories.users import check_user_exists, add_user, get_user

auth_router = APIRouter()
REGISTER_CONFLICT_DETAIL = "Не удалось создать пользователя"

@auth_router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_user(user_data: UserRegister, session: sessionDepends):
    if not ALLOW_SELF_REGISTRATION:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Самостоятельная регистрация отключена, пользователя создаёт администратор",
        )

    if await check_user_exists(session, user_data.login):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=REGISTER_CONFLICT_DETAIL) from None

    hashed_pass = hash_password(user_data.password)
    user = Users(login=user_data.login, hashed_password=hashed_pass, role=UsersRoles.USER.value)

    try:
        user_id, user_role = await add_user(session, user)
    except IntegrityError:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=REGISTER_CONFLICT_DETAIL) from None

    return {"user_id": user_id, "user_role": user_role}

@auth_router.get("/me", status_code=status.HTTP_200_OK, response_model=UserOut)
async def me(current_user: Users = Depends(get_current_user)):
    return current_user


@auth_router.post("/login", status_code=status.HTTP_200_OK, response_model=Token)
async def login(session: sessionDepends, form_data: OAuth2PasswordRequestForm = Depends()):
    login_value = (form_data.username or "").strip()
    password_value = form_data.password or ""

    if not login_value or not password_value.strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="Логин и пароль не должны быть пустыми")

    if len(login_value) > LOGIN_MAX_LENGTH or len(password_value) > PASSWORD_MAX_LENGTH:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail="Слишком длинный логин или пароль")

    if rate_limit.is_blocked(login_value):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Слишком много попыток входа, повторите позже",
            headers={"Retry-After": str(rate_limit.retry_after(login_value))},
        )

    user = await get_user(session=session, login=login_value)
    if not user or not verify_password(password_value, user.hashed_password):
        rate_limit.register_failure(login_value)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Incorrect login or password")

    if not user.is_active:
        rate_limit.register_failure(login_value)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Пользователь заблокирован")

    rate_limit.reset(login_value)
    access_token = create_access_token(user.id, user.role)

    return Token(access_token=access_token, token_type="bearer")
