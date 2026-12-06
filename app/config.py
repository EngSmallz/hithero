"""Central configuration: environment variables and constants shared across the app."""
import logging
import os
from dotenv import load_dotenv

# Must run before any os.getenv() call below
load_dotenv()

logger = logging.getLogger(__name__)


def _require(name: str) -> str:
    """Returns the environment variable, or stops startup with a clear message if it is missing."""
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


# --- Required: the app cannot run safely (or at all) without these ---
# (A missing SECRET_KEY used to silently become the string "None" as the session signing key.)
SECRET_KEY = _require("SECRET_KEY")
DATABASE_SERVER = _require("DATABASE_SERVER")
DATABASE_NAME = _require("DATABASE_NAME")
DATABASE_UID = _require("DATABASE_UID")
DATABASE_PASSWORD = _require("DATABASE_PASSWORD")
DATABASE_PORT = _require("DATABASE_PORT")

# --- Optional: features that depend on these fail on their own if missing, so only warn ---
RECAPTCHA_SECRET_KEY = os.getenv("SERVER_KEY_CAPTCHA")
INTERNAL_JOB_SECRET = os.getenv("INTERNAL_JOB_SECRET")
ADMIN_SECRET = os.getenv("admin_secret")  # note: lowercase name, kept exactly as it was
AZURE_EMAIL_CONNECTION_STRING = os.getenv("AZURE_EMAIL_CONNECTION_STRING")
AZURE_EMAIL_SENDER = os.getenv("AZURE_EMAIL_SENDER")

for _name in ("SERVER_KEY_CAPTCHA", "INTERNAL_JOB_SECRET", "admin_secret",
              "AZURE_EMAIL_CONNECTION_STRING", "AZURE_EMAIL_SENDER"):
    if not os.getenv(_name):
        logger.warning("Environment variable %s is not set; the feature that uses it will not work.", _name)

# Affiliate tag appended to teachers' wishlist links (can be overridden with the AFFILIATE_TAG env var)
AFFILIATE_TAG = os.getenv("AFFILIATE_TAG", "h0mer00mher0-20")
AFFILIATE_SUFFIX = f"&tag={AFFILIATE_TAG}"

# Contact details and site address used in emails
CONTACT_EMAIL = "homeroom.heroes.contact@gmail.com"
SITE_HOST = "www.HelpTeachers.net"
SITE_BASE_URL = "https://www.helpteachers.net"

###content cleanup and formatting for forum
ALLOWED_TAGS = ["b", "i", "em", "strong", "a", "p", "br"]
ALLOWED_ATTRS = {"a": ["href"]}

BASE_STATIC_DIR = "static"

ADS_TXT_PATH = f"{BASE_STATIC_DIR}/ads.txt"
SITEMAP_XML_PATH = f"{BASE_STATIC_DIR}/sitemap.xml"                      # helpteachers.net
SITEMAP_STUDENTS_XML_PATH = f"{BASE_STATIC_DIR}/sitemap_students.xml"    # helpstudents.net

# --- Configuration for Promotional Images Mapping ---
PROMO_IMAGE_MAPPING = {
    "seattlewolf": "images/partners/1007TheWolf.png",
    "livefree": "images/partners/965CountryColor.png",
    "basecamp": "images/partners/BaseCamp.png",
    "coastal": "images/partners/Coastal.png"
}

###cronjob ip white list (not enforced anywhere yet; left as-is pending your decision)
CRONJOB_ALLOWED_IPS = {
    "116.203.129.16",
    "116.203.134.67",
    "23.88.105.37",
    "128.140.8.200",
    "91.99.23.109",
}

# Construct SQLAlchemy database URL
SQLALCHEMY_DATABASE_URL = f"mssql+pyodbc://{DATABASE_UID}:{DATABASE_PASSWORD}@{DATABASE_SERVER}:{DATABASE_PORT}/{DATABASE_NAME}?driver=ODBC+Driver+18+for+SQL+Server"

# Maximum allowed file size in bytes (e.g., 1MB)
MAX_FILE_SIZE = 1 * 1024 * 1024
