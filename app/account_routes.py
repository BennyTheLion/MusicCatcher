"""Account pilot routes remain behind the existing Basic authentication gate."""
import os
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request, Response, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from app.services import accounts as a

router = APIRouter()
CHALLENGE_COOKIE = "mc_pilot_challenge"
SESSION_COOKIE = "mc_user_session"
SECURE = os.getenv("ACCOUNT_COOKIE_SECURE", "true") == "true"


def post_guard(request: Request):
    if request.headers.get("X-MusicCatcher-Account") != "1":
        raise HTTPException(403, "Account request header required")


def cookie(response, name, value, age):
    response.set_cookie(name, value, max_age=age, httponly=True, secure=SECURE,
                        samesite="strict", path="/" if name == SESSION_COOKIE else "/api/accounts")


class Start(BaseModel):
    method: str = Field(max_length=16)
    email: str = Field(default="", max_length=254)
    link: bool = False


class Verify(BaseModel):
    challenge: str = Field(max_length=43)
    code: str = Field(max_length=6)
    link: bool = False


@router.get("/account")
def page():
    return FileResponse(Path(__file__).parent / "static" / "account.html",
                        headers={"Cache-Control": "no-store"})


@router.get("/api/accounts/status")
def status(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"telegram": a.telegram_ready(), "email": a.email_ready(),
            "user": a.current_user(request.cookies.get(SESSION_COOKIE))}


@router.post("/api/accounts/start", dependencies=[Depends(post_guard)])
def start(data: Start, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    subject = None
    if data.method == "telegram" and a.telegram_ready():
        pass
    elif data.method == "email" and a.email_ready():
        try:
            subject = a.normalize_email(data.email)
        except ValueError:
            raise HTTPException(400, "Enter a valid email address")
    else:
        raise HTTPException(503, "This sign-in method is not configured")
    link_session = request.cookies.get(SESSION_COOKIE) if data.link else None
    if data.link and not link_session:
        raise HTTPException(401, "Sign in before linking.")
    try:
        challenge, browser = a.new_challenge(data.method, subject, link_session=link_session)
    except a.LinkRejected as exc:
        raise HTTPException(409, str(exc))
    except a.RateLimit:
        raise HTTPException(429, "Please wait before requesting another code")
    if data.method == "email":
        try:
            a.send_email(subject, a.otp(challenge, "email", subject))
        except Exception:
            a.cancel(challenge)
            raise HTTPException(503, "Email could not be sent. Try again later.")
    cookie(response, CHALLENGE_COOKIE, browser, a.CHALLENGE_SECONDS)
    return {"challenge": challenge, "expires_in": a.CHALLENGE_SECONDS,
            "bot_url": f"https://t.me/{os.environ['TELEGRAM_BOT_USERNAME']}?start={challenge}" if data.method == "telegram" else None}


@router.post("/api/accounts/verify", dependencies=[Depends(post_guard)])
def verify(data: Verify, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    link_session = request.cookies.get(SESSION_COOKIE) if data.link else None
    if data.link and not link_session:
        raise HTTPException(401, "Sign in before linking.")
    try:
        session = a.verify(data.challenge, request.cookies.get(CHALLENGE_COOKIE), data.code,
                           link_session=link_session)
    except a.LinkRejected as exc:
        raise HTTPException(409, str(exc))
    if not session:
        raise HTTPException(400, "Invalid or expired code. Request a new code if needed.")
    a.logout(request.cookies.get(SESSION_COOKIE))
    cookie(response, SESSION_COOKIE, session, a.SESSION_HOURS * 3600)
    response.delete_cookie(CHALLENGE_COOKIE, path="/api/accounts")
    return {"ok": True}


@router.post("/api/accounts/logout", dependencies=[Depends(post_guard)])
def logout(request: Request, response: Response):
    a.logout(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(SESSION_COOKIE, path="/", secure=SECURE, httponly=True, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    return {"ok": True}
