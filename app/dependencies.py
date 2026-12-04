"""Shared request helpers: session getters, the DB-session dependency, role checks, and the cronjob secret check."""
import logging
from typing import Iterator

from fastapi import HTTPException, Request, Depends
from sqlalchemy.orm import Session
from sqlalchemy.sql import select

from app.config import INTERNAL_JOB_SECRET
from app.database import SessionLocal
from app.models import TeacherList
from app.security import secrets_equal

logger = logging.getLogger(__name__)


def get_db() -> Iterator[Session]:
    """Gives a route its own database session and always closes it afterwards."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_id(request: Request):
    return request.session.get("user_id", None)

def get_current_role(request: Request):
    return request.session.get("user_role", None)

def get_current_email(request: Request):
    return request.session.get("user_email", None)

def get_index_cookie(index: str, request: Request):
    return request.session.get(index, None)


def require_login(request: Request) -> int:
    """Dependency: returns the logged-in user's id, or answers 401."""
    user_id = request.session.get("user_id", None)
    if user_id is None:
        raise HTTPException(status_code=401, detail="You must be logged in.")
    return user_id


def require_role(*roles: str, detail: str = "Forbidden"):
    """Builds a dependency that answers 403 unless the session role is one of `roles`.
    (The role is read from the session, exactly as the existing routes do.)"""
    def checker(role=Depends(get_current_role)):
        if role not in roles:
            raise HTTPException(status_code=403, detail=detail)
        return role
    return checker


require_admin = require_role("admin", detail="Admin access required")


def store_my_cookies(request: Request, id: int = Depends(get_current_id)):
    if id is None:
        # Without this, "regUserID IS NULL" would match an unclaimed listing for a logged-out visitor.
        raise HTTPException(status_code=404, detail="Your account does not have a database listing")
    db = SessionLocal()
    try:
        query = select(TeacherList).where(TeacherList.regUserID == id)
        result = db.execute(query)
        teacher_data = result.fetchone()
        if teacher_data:
            name, state, county, district, school = teacher_data[0].name, teacher_data[0].state, teacher_data[0].county, teacher_data[0].district, teacher_data[0].school
            request.session["state"] = state
            request.session["county"] = county
            request.session["district"] = district
            request.session["school"] = school
            request.session["teacher"] = name
        else:
            raise HTTPException(status_code=404, detail="Your account does not have a database listing")
    except HTTPException:
        raise  # keep the 404 instead of turning it into a 500
    except Exception:
        logger.exception("Internal Server Error in store_my_cookies")
        raise HTTPException(status_code=500, detail="Internal Server Error")
    finally:
        db.close()


def verify_cronjob_request(request: Request):
    secret = request.headers.get("x-secret-key")
    if not secret or not INTERNAL_JOB_SECRET or not secrets_equal(secret, INTERNAL_JOB_SECRET):
        raise HTTPException(status_code=403, detail="Forbidden")
