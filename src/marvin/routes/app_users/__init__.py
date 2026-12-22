from fastapi import APIRouter

from .admin import router as admin_router
from .admin_records import router as admin_records_router
from .admin_view import router as admin_view_router
from .records import router as records_router
from .site import router as site_router

# /api/app-users/{workspace_slug}/...: what a site's server calls (API client + session). Not /handoff: that is for the hosted pages only
# (a site's server spends the code it is sent at /exchange), so it is not offered, or documented, here.
_client_site = APIRouter()
_client_site.routes.extend(route for route in site_router.routes if route.path != "/{workspace_slug}/handoff")
router = APIRouter(prefix="/app-users")
router.include_router(_client_site)
router.include_router(records_router)

# /api/app-users-hosted/{workspace_slug}/...: only what the sign-in pages Marvin hosts need (called by Marvin's own frontend, no API client).
# An explicit list: the person's records and files, /refresh, /claim and /exchange are for a site's own server and stay off it, so a session
# token alone (a person with curl, or one lifted from a cookie) cannot be used to write to a site's records without the site's API client.
HOSTED_ROUTES = frozenset(
    {
        ("GET", "/{workspace_slug}/about"),
        ("POST", "/{workspace_slug}/accept-invite"),
        ("POST", "/{workspace_slug}/sign-in"),
        ("POST", "/{workspace_slug}/sign-out"),
        ("GET", "/{workspace_slug}/me"),
        ("PATCH", "/{workspace_slug}/me"),
        ("DELETE", "/{workspace_slug}/me"),
        ("POST", "/{workspace_slug}/me/password"),
        ("POST", "/{workspace_slug}/handoff"),
        ("POST", "/{workspace_slug}/forgot-password"),
        ("POST", "/{workspace_slug}/reset-password"),
        ("GET", "/{workspace_slug}/my/privacy"),
        ("GET", "/{workspace_slug}/my/export"),
    }
)
_hosted_site = APIRouter()
_hosted_site.routes.extend(
    route for r in (site_router, records_router) for route in r.routes if any((m, route.path) in HOSTED_ROUTES for m in getattr(route, "methods", ()))
)
hosted_router = APIRouter(prefix="/app-users-hosted")
hosted_router.include_router(_hosted_site)

# /api/groups/app-users/...: what a workspace Admin or Owner manages
admin_prefix_router = APIRouter(prefix="/groups/app-users")
admin_prefix_router.include_router(admin_router)
admin_prefix_router.include_router(admin_records_router)
admin_prefix_router.include_router(admin_view_router)

__all__ = ["admin_prefix_router", "hosted_router", "router"]
