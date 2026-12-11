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
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.models import School
from app.routers import sgo as sgo_router
from app.sgo_models import SgoApplication, SgoDocument, SgoState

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


# --- 2. SGO applications can be submitted ----------------------------------------------------------

@pytest.fixture
def sgo_db(monkeypatch):
    """An in-memory SQLite database with one school in Texas and an active TX bucket.
    The schools table stores full state names, as it does on the live site (see /api/get_states/)."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for model in (School, SgoState, SgoApplication, SgoDocument):
        model.__table__.create(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(School(state="Texas", county="BEXAR", district="SAN ANTONIO ISD", school_name="ALAMO ELEMENTARY"))
        db.add(SgoState(code="TX", name="Texas", is_active=True, total_raised=0, total_spent=0))
        db.commit()
    monkeypatch.setattr(sgo_router, "SessionLocal", Session)
    monkeypatch.setattr(sgo_router, "verify_recaptcha", lambda token: True)
    return Session


def _choices_on_the_form(select_id):
    html = (ROOT / "pages" / "sgo_apply.html").read_text(encoding="utf-8")
    select = html.split(f'id="{select_id}"', 1)[1].split("</select>", 1)[0]
    return [part.split('"', 1)[0] for part in select.split('<option value="')[1:] if not part.startswith('"')]


def _hardware_choices_on_the_form():
    return _choices_on_the_form("hardware_type")


def _apply(hardware_type):
    form = {
        "parent_name": "Pat Parent", "email": "pat@example.com", "phone_number": "555 123 4567",
        "student_name": "Sam Student", "student_grade": "3", "state": "TX", "school": "Alamo Elementary",
        "shipping_street": "1 Main St", "shipping_city": "San Antonio", "shipping_zip": "78201",
        "household_size": "3", "annual_income": "30000", "hardware_type": hardware_type,
        "recaptcha_response": "test",
    }
    proof = {"verification_doc": ("proof.pdf", b"%PDF-1.4 test", "application/pdf")}
    return client.post("/api/sgo/apply/", data=form, files=proof)


def test_every_hardware_choice_on_the_form_is_accepted(sgo_db):
    """The form's choices changed on Dec 5 (Laptop, Tablet, Calculator) and the server's list didn't."""
    choices = _hardware_choices_on_the_form()
    assert choices, "no <option> values found on sgo_apply.html"
    for choice in choices:
        with sgo_db() as db:  # one application per student is allowed, so start each choice clean
            db.query(SgoDocument).delete()
            db.query(SgoApplication).delete()
            db.commit()
        response = _apply(choice)
        assert response.status_code == 200, (choice, response.json())


@pytest.mark.parametrize("select_id, enum_name", [("hardware_type", "HardwareType"), ("student_grade", "K12Grade")])
def test_form_choices_and_server_enum_are_the_same_list(select_id, enum_name):
    """Both directions: no option the server would refuse, and no allowed value missing from
    the form. Changing either one alone fails here, before it can reach the live site."""
    from app.services import sgo as rules

    assert _choices_on_the_form(select_id) == [member.value for member in getattr(rules, enum_name)]


def test_school_check_matches_the_full_state_name(sgo_db):
    """The form sends the state code (TX) but the schools table says "Texas"."""
    response = _apply(_hardware_choices_on_the_form()[0])
    assert response.status_code == 200, response.json()
    with sgo_db() as db:
        saved = db.query(SgoApplication).one()
        assert saved.state_code == "TX" and saved.school_name == "ALAMO ELEMENTARY"
