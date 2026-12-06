"""Site-level routes: ads.txt, sitemap.xml, the homepage redirect, and the contact form."""
import logging
from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from app.config import ADS_TXT_PATH, CONTACT_EMAIL, SITEMAP_STUDENTS_XML_PATH, SITEMAP_XML_PATH
from app.services.emailer import render_email_template, send_email
from app.utils import verify_recaptcha

logger = logging.getLogger(__name__)
router = APIRouter()

# 1. Route for ads.txt (media_type='text/plain')
@router.get("/ads.txt", include_in_schema=False)
async def get_ads_txt():
    """Serves ads.txt from the static folder at the root URL."""
    return FileResponse(ADS_TXT_PATH, media_type='text/plain')

def _requested_host(request: Request) -> str:
    """The site the visitor asked for (behind a proxy the original host is in X-Forwarded-Host), lower-cased, no port."""
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    return host.split(",")[0].split(":")[0].strip().lower()

# 2. Route for sitemap.xml (media_type='application/xml')
# Google only accepts a sitemap whose URLs are on the same site it was submitted for, so each domain
# gets its own file: helpstudents.net -> sitemap_students.xml, everything else -> sitemap.xml (helpteachers.net).
@router.get("/sitemap.xml", include_in_schema=False)
async def get_sitemap_xml(request: Request):
    """Serves the sitemap that belongs to the domain being requested."""
    path = SITEMAP_STUDENTS_XML_PATH if _requested_host(request).endswith("helpstudents.net") else SITEMAP_XML_PATH
    return FileResponse(path, media_type='application/xml')

## api used to send contact us email from /contact.html
@router.post('/api/contact_us/')
async def contact_us(name: str = Form(...), email: str = Form(...), subject: str = Form(...), message: str = Form(...), recaptcha_response: str = Form(...)):

    # reCAPTCHA verification
    is_valid = verify_recaptcha(recaptcha_response)
    if not is_valid:
        raise HTTPException(status_code=400, detail="Invalid reCAPTCHA")

    # The HTML version is escaped by render_email_template, and the plain-text version needs no escaping.
    # (bleach is no longer used here: it turned "&" into "&amp;" in the plain-text email, and the renderer
    #  would then have escaped it a second time.) The subject is collapsed to one line.
    clean_name = name.strip()
    clean_email = email.strip()
    clean_message = message.strip()
    clean_subject = " ".join(subject.split())

    template_data = {
        'recipient_name': 'Homeroom Heroes Team',
        'message_body': f"Message from {clean_name} ({clean_email}):\n\n{clean_message}"
    }

    # 1. Generate the HTML message from the template
    # The path is correctly specified relative to the project root
    html_message = render_email_template('static/email_template.html', template_data)

    # 2. Create a plain text fallback version
    plain_message = (
        f"Subject: {clean_subject}\n"
        f"Message from {clean_name} ({clean_email}):\n\n"
        f"{clean_message}"
    )

    recipient_email = CONTACT_EMAIL
    try:
        send_email(recipient_email, clean_subject, html_message, plain_message)
        return {"message": "Email sent successfully!"}
    except Exception as e:
        logger.error(f"Internal Server Error: {str(e)}") 
        raise HTTPException(status_code=500, detail="Internal Server Error")

#homepage get
@router.get("/")
def read_root():
    return RedirectResponse("/pages/homepage.html")