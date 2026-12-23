"""Personal preference API behind existing authenticated account middleware."""
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from app.services import accounts, preferences

router = APIRouter()
NO_STORE = {"Cache-Control": "private, no-store"}


def owner(request):
    if not accounts.enabled():
        raise HTTPException(404,"Not found",headers=NO_STORE)
    user = getattr(request.state,"musiccatcher_user",None)
    if not user or type(user.get("user_id")) is not int or user["user_id"] <= 0:
        raise HTTPException(401,"Sign in to your account",headers=NO_STORE)
    return user["user_id"]


class PreferencePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_download: bool | None = Field(default=None,strict=True)
    download_delay: int | None = Field(default=None,strict=True,ge=3,le=30)
    filename_format: Literal["artist_title","title_artist","title"] | None = None


@router.get("/api/preferences")
def read(request:Request,response:Response):
    uid = owner(request)
    response.headers.update(NO_STORE)
    return preferences.get_preferences(uid)


@router.patch("/api/preferences")
def update(data:PreferencePatch,request:Request,response:Response):
    uid = owner(request)
    if request.headers.get("X-MusicCatcher-App") != "1":
        raise HTTPException(403,"Application request header required",headers=NO_STORE)
    changes=data.model_dump(exclude_unset=True)
    if not changes or any(value is None for value in changes.values()):
        raise HTTPException(422,"Submit valid preferences",headers=NO_STORE)
    response.headers.update(NO_STORE)
    return preferences.update_preferences(uid,changes)
