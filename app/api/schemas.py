from datetime import datetime

from pydantic import BaseModel, Field, ConfigDict, field_validator

from app.config import LOGIN_MAX_LENGTH, PASSWORD_MAX_LENGTH


class SourceInputSchema(BaseModel):
    name: str = Field(min_length=4, max_length=100)
    description: str | None = Field(default=None, min_length=4, max_length=500)

    model_config = ConfigDict(extra="forbid")

class SourceOutputSchema(BaseModel):
    id: int
    name: str
    description: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class ImportOutputSchema(BaseModel):
    batch_id: int
    filename: str
    rows_total: int
    records_accepted: int
    issues_count: int
    created_by_id: int | None = None
    created_by_login: str | None = None

class GetImportsBatchSchema(BaseModel):
    id: int
    source_id: int
    filename: str
    file_uuid: str
    uploaded_at: datetime
    rows_total: int
    accepted: int
    rejected: int
    created_by_id: int | None = None
    created_by_login: str | None = None

    model_config = ConfigDict(from_attributes=True)

class GetImportsLogsSchema(BaseModel):
    row_number: int
    cells: list[str]
    status: str
    reject_reason: str | None

    model_config = ConfigDict(from_attributes=True)

class IssueRefSchema(BaseModel):
    batch_id: int
    row_number: int

    model_config = ConfigDict(from_attributes=True)

class GetImportsIssuesSchema(BaseModel):
    code: str
    severity: str
    message: str
    refs: list[IssueRefSchema]

    model_config = ConfigDict(from_attributes=True)


class ReconciliationInputSchema(BaseModel):
    batch_ids: list[int] = Field(min_length=1)

    model_config = ConfigDict(extra="forbid")


class ReconciliationOutputSchema(BaseModel):
    run_id: int
    status: str
    assets_total: int
    issues_total: int

class UserRegister(BaseModel):
    login: str = Field(min_length=1, max_length=LOGIN_MAX_LENGTH)
    password: str = Field(min_length=8, max_length=PASSWORD_MAX_LENGTH)

    @field_validator("login", "password")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Логин и пароль не должны быть пустыми")
        return value

    @field_validator("login")
    @classmethod
    def no_spaces(cls, value: str) -> str:
        if any(char.isspace() for char in value):
            raise ValueError("Логин не должен содержать пробелов")
        return value

class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    id: int
    login: str
    role: str
    is_active: bool

    model_config = ConfigDict(from_attributes=True)


class UserCreate(UserRegister):
    role: str = "user"


class UserUpdate(BaseModel):
    role: str | None = None
    is_active: bool | None = None

    model_config = ConfigDict(extra="forbid")


class PasswordReset(BaseModel):
    password: str = Field(min_length=8, max_length=128)

    @field_validator("password")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Пароль не должен быть пустым")
        return value


class ReconciliationAcceptedSchema(BaseModel):
    run_id: int
    status: str
    created_by_id: int | None = None
    created_by_login: str | None = None


class ReconciliationStatusSchema(BaseModel):
    run_id: int
    status: str
    created_by_id: int | None = None
    created_by_login: str | None = None


