"""Small general-purpose helpers: reCAPTCHA verification, model serialization, and the current UTC time."""
import datetime
import logging

import requests

from app.config import RECAPTCHA_SECRET_KEY

logger = logging.getLogger(__name__)


def utcnow() -> datetime.datetime:
    """Current UTC time as a naive datetime (same value datetime.utcnow() gave, without the deprecation warning)."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def verify_recaptcha(recaptcha_response: str) -> bool:
    """Verifies the reCAPTCHA response with Google's servers. Returns False if Google can't be reached."""
    url = "https://www.google.com/recaptcha/api/siteverify"
    try:
        response = requests.post(
            url,
            data={"secret": RECAPTCHA_SECRET_KEY, "response": recaptcha_response},
            timeout=5,
        )
        data = response.json()
    except (requests.RequestException, ValueError):
        logger.exception("reCAPTCHA verification request failed")
        return False
    return isinstance(data, dict) and bool(data.get("success", False))


def model_to_dict(model, exclude=("password", "image_data")):
    """Converts a SQLAlchemy model instance to a dictionary, handling dates for JSON serialization.
    Sensitive/binary columns are left out by default."""
    data = {}
    for column in model.__table__.columns:
        if column.name in exclude:
            continue
        value = getattr(model, column.name)
        # Convert datetime objects to ISO format string
        if hasattr(value, 'isoformat'):
            data[column.name] = value.isoformat()
        else:
            data[column.name] = value
    return data
