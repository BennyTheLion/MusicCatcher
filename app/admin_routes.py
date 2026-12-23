"""Admin-only page and API. The Basic gate is not an administrator role."""
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from app.account_routes import SESSION_COOKIE
from app.services import accounts, admin

router = APIRouter()
NO_STORE = {"Cache-Control":"private, no-store"}


def require_admin(request: Request):
    if not accounts.enabled():
        raise HTTPException(404, "Not found", headers=NO_STORE)
    try:
        user = accounts.current_user(request.cookies.get(SESSION_COOKIE))
    except Exception:
        raise HTTPException(503, "Account service unavailable", headers=NO_STORE)
    if not user:
        raise HTTPException(401, "Sign in to your account", headers=NO_STORE)
    if user.get("is_admin") is not True:
        raise HTTPException(403, "Administrator access required", headers=NO_STORE)
    return user


class CachePolicy(BaseModel):
    cache_ttl_hours: int = Field(strict=True, ge=1, le=720)


@router.get("/admin", include_in_schema=False)
def page(user=Depends(require_admin)):
    return FileResponse(Path(__file__).parent / "admin.html", headers=NO_STORE)


@router.get("/api/admin/dashboard")
def dashboard(response:Response, page:int=Query(1,ge=1,le=1000000),
              limit:int=Query(25,ge=1,le=100), user=Depends(require_admin)):
    response.headers.update(NO_STORE)
    return admin.dashboard(page,limit)


@router.put("/api/admin/settings/cache")
def update_cache(data:CachePolicy, request:Request, response:Response,
                 user=Depends(require_admin)):
    if request.headers.get("X-MusicCatcher-App") != "1":
        raise HTTPException(403,"Application request header required",headers=NO_STORE)
    response.headers.update(NO_STORE)
    try:
        return admin.set_cache_ttl(data.cache_ttl_hours,user["user_id"])
    except PermissionError:
        raise HTTPException(403,"Administrator access required",headers=NO_STORE)
