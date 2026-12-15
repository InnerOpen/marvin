"""The router the AI controller's route modules register on."""

from fastapi import APIRouter

from marvin.routes._base import MarvinCrudRoute

router = APIRouter(prefix="/ai", route_class=MarvinCrudRoute)
