from fastapi import APIRouter

from app.api.endpoints.imports import imports_router
from app.api.endpoints.reconciliations import reconciliations_router
from app.api.endpoints.sources import sources_router
from app.api.endpoints.users import users_router
from app.api.endpoints.rules import rules_router
from app.api.endpoints.auth import auth_router

main_router = APIRouter()

main_router.include_router(auth_router, prefix="/auth")
main_router.include_router(imports_router)
main_router.include_router(sources_router)
main_router.include_router(reconciliations_router)
main_router.include_router(users_router)
main_router.include_router(rules_router)
