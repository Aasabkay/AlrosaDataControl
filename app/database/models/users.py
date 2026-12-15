import enum

from sqlalchemy import Boolean, text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.models.base import Base


class UsersRoles(enum.StrEnum):
    ADMIN = 'admin'
    USER = 'user'


class Users(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(unique=True)
    hashed_password: Mapped[str]
    role: Mapped[str]
    is_active: Mapped[bool] = mapped_column(Boolean, default=True,
                                            server_default=text("true"), nullable=False)
