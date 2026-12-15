import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete
from starlette import status

from app.api.dependencies import roleDepends, sessionDepends
from app.database.models.dictionaries import FormatRule
from app.database.repositories.rules import load_format_patterns

rules_router = APIRouter(
    prefix="/rules",
    tags=["Справочники"],
    dependencies=[roleDepends],
)

KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")


class FormatsSchema(BaseModel):
    formats: dict[str, str] = Field(min_length=1, max_length=50)

    model_config = ConfigDict(extra="forbid")


@rules_router.get("/formats", response_model=FormatsSchema,
                  summary="Правила форматов")
async def get_formats(session: sessionDepends) -> FormatsSchema:
    return FormatsSchema(formats=await load_format_patterns(session))


@rules_router.put("/formats", response_model=FormatsSchema,
                  summary="Сохранить правила форматов")
async def update_formats(payload: FormatsSchema,
                         session: sessionDepends) -> FormatsSchema:
    known = set((await load_format_patterns(session)).keys())
    unknown = sorted(set(payload.formats) - known)
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Неизвестные правила форматов: {', '.join(unknown)}",
        )

    for key, pattern in payload.formats.items():
        if not KEY_PATTERN.fullmatch(key):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Недопустимое имя правила: {key!r}",
            )
        try:
            compiled = re.compile(pattern)
        except re.error as error:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Некорректное регулярное выражение для {key}: {error}",
            ) from None
        if compiled.fullmatch("") is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Правило {key} не должно совпадать с пустой строкой",
            )

    await session.execute(delete(FormatRule))
    for key, pattern in payload.formats.items():
        session.add(FormatRule(key=key, pattern=pattern))
    await session.commit()

    return FormatsSchema(formats=await load_format_patterns(session))
