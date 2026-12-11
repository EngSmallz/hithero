"""Tests for the security hotfix. Each one fails on main as of 14b7777 and passes with the fix.

Run them from the repository root:

    pip install -r requirements.txt -r requirements-dev.txt
    python -m playwright install chromium      # only for the homepage test
    pytest -v

No database server or .env file is needed.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

ROOT = Path(__file__).resolve().parent.parent

# The lifespan (create_all on the real database) is skipped: the client is not used as a context manager.
client = TestClient(app, base_url="https://www.helpteachers.net")


# --- 1. The login cookie is SameSite=Lax ----------------------------------------------------------

def test_session_cookie_is_samesite_lax():
    """With SameSite=None, other websites could send POSTs with the visitor's login (CSRF).
    /seattlewolf is a partner link: it writes to the session, so the response sets the cookie."""
    response = client.get("/seattlewolf", follow_redirects=False)
    cookie = response.headers["set-cookie"].lower()
    assert "samesite=lax" in cookie
    assert "secure" in cookie and "httponly" in cookie


@pytest.mark.parametrize("headers, refused", [
    ({"origin": "https://evil.example"}, True),
    ({"sec-fetch-site": "cross-site"}, True),
    ({"origin": "https://www.helpteachers.net", "sec-fetch-site": "same-origin"}, False),
    ({"origin": "https://www.helpstudents.net"}, False),
    ({}, False),  # cron jobs and curl send neither header
])
def test_writes_started_by_another_website_are_refused(headers, refused):
    """A second lock behind SameSite=Lax (refuse_cross_site_writes in app/main.py). /seattlewolf
    only answers GET, so a request that gets past the lock is answered 405."""
    response = client.post("/seattlewolf", headers=headers)
    assert response.status_code == (403 if refused else 405)
    if refused:
        assert response.json() == {"detail": "Cross-site request refused."}


def test_sgo_pages_call_the_api_on_their_own_domain():
    """With a Lax cookie, helpstudents.net can't send the helpteachers.net login cookie,
    so the SGO pages must not call https://www.helpteachers.net from helpstudents.net."""
    for page in ("sgo_admin", "sgo_apply", "sgo_donate", "sgo_validation"):
        html = (ROOT / "pages" / f"{page}.html").read_text(encoding="utf-8")
        assert "TEACHER_API_BASE" not in html and "helpteachers.net/api" not in html, page
        assert "fetch(`/api/sgo/" in html or "fetch(\"/api/sgo/" in html, page
