"""Email sending: the HTML template renderer, the Azure sender, and every email type the site sends."""
import logging
import re
import threading
from functools import lru_cache
from html import escape
from pathlib import Path

from azure.communication.email import EmailClient

from app.config import AZURE_EMAIL_CONNECTION_STRING, AZURE_EMAIL_SENDER, CONTACT_EMAIL, SITE_HOST

logger = logging.getLogger(__name__)

TEMPLATE_PATH = 'static/email_template.html'
_PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")
_QUESTIONS_LINE = "If you have any questions or need assistance, please do not hesitate to contact us.\n\n"


@lru_cache(maxsize=8)
def _load_template(path: str) -> str:
    """Reads a template file once and keeps it in memory (restart the app after editing a template)."""
    return Path(path).read_text(encoding='utf-8')


def render_email_template(template_path: str, data: dict) -> str:
    """
    Loads an HTML template and replaces {{ placeholders }} with the provided data.
    Values are HTML-escaped (names, schools and email addresses come from users), and all placeholders
    are filled in a single pass, so a value that happens to contain "{{ something }}" is never expanded.
    """
    def fill(match):
        key = match.group(1)
        if key not in data:
            return match.group(0)  # unknown placeholder: leave it untouched, as before
        return escape(str(data[key]))

    return _PLACEHOLDER.sub(fill, _load_template(template_path))


_client = None
_client_lock = threading.Lock()


def _get_client() -> EmailClient:
    """One shared Azure client instead of building a new one for every email."""
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = EmailClient.from_connection_string(AZURE_EMAIL_CONNECTION_STRING)
    return _client


def send_email(recipient_email: str, subject: str, html_message: str, plain_message: str) -> bool: ###AZURE REPLACEMENT###
    """
    Sends an email using Azure Communication Services Email. Returns True on success, False on failure.
    """
    try:
        message = {
            "senderAddress": AZURE_EMAIL_SENDER,
            "recipients": {
                "to": [{"address": recipient_email}]
            },
            "content": {
                "subject": subject,
                "html": html_message,
                "plainText": plain_message
            }
        }

        poller = _get_client().begin_send(message)
        result = poller.result()

        logger.info("Azure email sent: %s", result)
        return True

    except Exception:
        logger.exception("Azure email error")
        return False


def send_templated_email(recipient_email: str, subject: str, recipient_name: str,
                         message_body: str, include_questions_line: bool = False) -> bool:
    """Renders the standard HTML template, builds the matching plain-text version, and sends both."""
    html_message = render_email_template(TEMPLATE_PATH, {
        'recipient_name': recipient_name,
        'message_body': message_body,
    })
    plain_message = (
        f"Dear {recipient_name},\n\n"
        f"{message_body}\n\n"
        f"{_QUESTIONS_LINE if include_questions_line else ''}"
        f"Best regards,\nHomeroom Heroes Team\n{CONTACT_EMAIL}"
    )
    return send_email(recipient_email, subject, html_message, plain_message)


def send_registration_email(recipient_email: str) -> bool:
    """Registration success email."""
    return send_templated_email(
        recipient_email,
        "Registration successful",
        recipient_email,
        "Thank you for registering with us! Once you are validated by a "
        "fellow teacher in your district or one of us here at Homeroom Heroes, "
        "you will be able to create your profile and start receiving support."
    )


def send_validation_email(recipient_email: str) -> bool:
    """Validation success email."""
    return send_templated_email(
        recipient_email,
        "Validation Notification",
        recipient_email,
        "We are pleased to inform you that your registration with us has been "
        "successfully validated! You may now log in and create your profile "
        "to start receiving support.",
        include_questions_line=True
    )


def send_teacher_of_the_day_email(recipient_email: str, recipient_name: str, url_id: str) -> bool:
    """The 'Teacher of the Day' notification email."""
    return send_templated_email(
        recipient_email,
        "🎉 You're Today's Homeroom Hero!",
        recipient_name,
        "Congratulations! You've been chosen as today's 'Teacher of the Day' at Homeroom Heroes! "
        "Your profile is now featured on our homepage, giving you extra visibility. "
        "Remember to share your unique page with your community. "
        f"{SITE_HOST}/teacher/{url_id}"
    )


def send_profile_reminder_email(recipient_email: str) -> bool:
    """Reminder to complete a profile."""
    return send_templated_email(
        recipient_email,
        "Reminder: Complete Your Homeroom Heroes Profile!",
        recipient_email,
        "You're almost there! Your registration with us has been "
        "successfully validated, but you haven't created your profile yet. "
        "Please log in and complete your profile to start receiving support from our community.\n"
        f"{SITE_HOST}/pages/login.html",
        include_questions_line=True
    )


def send_validation_reminder_email(recipient_email: str) -> bool:
    """Reminder to a new user to reach out for validation."""
    return send_templated_email(
        recipient_email,
        "Reminder: Complete Your Homeroom Heroes Validation!",
        recipient_email,
        "Thanks for signing up! We noticed you haven't been validated yet. "
        f"Please reach back out to us at {CONTACT_EMAIL} to complete your validation process."
    )
