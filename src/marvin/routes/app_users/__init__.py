from fastapi import APIRouter

from .admin import router as admin_router
from .admin_records import router as admin_records_router
from .admin_view import router as admin_view_router
from .records import router as records_router
from .site import router as site_router

# /api/app-users/{workspace_slug}/...: what a site's server calls (API client + session)
router = APIRouter(prefix="/app-users")
router.include_router(site_router)
router.include_router(records_router)

# /api/app-users-hosted/{workspace_slug}/...: the same, for the sign-in pages Marvin hosts (called by Marvin's own frontend, no API client)
hosted_router = APIRouter(prefix="/app-users-hosted")
hosted_router.include_router(site_router)
hosted_router.include_router(records_router)

# /api/groups/app-users/...: what a workspace Admin or Owner manages
admin_prefix_router = APIRouter(prefix="/groups/app-users")
admin_prefix_router.include_router(admin_router)
admin_prefix_router.include_router(admin_records_router)
admin_prefix_router.include_router(admin_view_router)

__all__ = ["admin_prefix_router", "hosted_router", "router"]
