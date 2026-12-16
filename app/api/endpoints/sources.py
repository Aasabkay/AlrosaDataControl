from fastapi import APIRouter, Depends, HTTPException
from starlette import status

from app.api.dependencies import sessionDepends, roleDepends
from app.api.helpers import get_current_user
from app.api.schemas import SourceInputSchema, SourceOutputSchema
from app.database.models import Source
from app.database.repositories.imports import (count_source_batches,
                                               create_source, get_source,
                                               is_source_name_taken,
                                               list_sources)

sources_router = APIRouter(prefix="/sources",
    tags=["Загрузка, взаимодействие с источниками"])

@sources_router.post("/", summary="Загрузить источник", status_code=status.HTTP_201_CREATED,
                     response_model=SourceOutputSchema, dependencies=[roleDepends])
async def create_new_source(session: sessionDepends, input_source: SourceInputSchema):
    source = Source(name=input_source.name, description=input_source.description)
    await create_source(session, source)
    await session.commit()
    return source

@sources_router.get("/", response_model=list[SourceOutputSchema],
                    summary="Вывести все источники", status_code=status.HTTP_200_OK,
                    dependencies=[Depends(get_current_user)])
async def get_sources(session: sessionDepends):
    return await list_sources(session)


@sources_router.put("/{source_id}", response_model=SourceOutputSchema,
                    summary="Обновить источник", status_code=status.HTTP_200_OK,
                    dependencies=[roleDepends])
async def update_source(session: sessionDepends, source_id: int,
                        input_source: SourceInputSchema):
    source = await get_source(session, source_id)
    if source is None:
        raise HTTPException(status_code=404,
                            detail=f"Источника с ID: {source_id} не существует")

    if await is_source_name_taken(session, input_source.name, exclude_id=source_id):
        raise HTTPException(status_code=409,
                            detail=f"Источник с именем {input_source.name!r} уже существует")

    source.name = input_source.name
    source.description = input_source.description
    await session.commit()
    return source


@sources_router.delete("/{source_id}", summary="Удалить источник",
                       status_code=status.HTTP_204_NO_CONTENT,
                       dependencies=[roleDepends])
async def delete_source(session: sessionDepends, source_id: int):
    source = await get_source(session, source_id)
    if source is None:
        raise HTTPException(status_code=404,
                            detail=f"Источника с ID: {source_id} не существует")

    batches = await count_source_batches(session, source_id)
    if batches:
        raise HTTPException(
            status_code=409,
            detail=(f"Нельзя удалить источник: у него есть загрузки ({batches} шт.). "
                    "Сначала удалите их"))

    await session.delete(source)
    await session.commit()
