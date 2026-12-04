"""Teacher selection logic: random teacher and Teacher of the Day."""
import datetime
import logging
from sqlalchemy import func, or_
from sqlalchemy.orm import defer
from sqlalchemy.sql import select

from app.database import SessionLocal
from app.models import TeacherList
from app.utils import utcnow

logger = logging.getLogger(__name__)

# Function to fetch a random teacher from the database
def fetch_random_teacher():
    db = SessionLocal()
    try:
        # The scalar_one_or_none() method directly returns the TeacherList object,
        # or None if no teacher is found.
        query = select(TeacherList).order_by(func.newid()).limit(1)
        random_teacher_record = db.execute(query).scalar_one_or_none()
        return random_teacher_record
    except Exception:
        logger.exception("Error fetching random teacher")
        return None
    finally:
        db.close()

def fetch_teacher_for_tod():
    """
    Picks the next Teacher of the Day: a random teacher who has never been featured, or who wasn't
    featured in the last 90 days. The database does the filtering in one query (the old version looped
    forever once every teacher had been featured recently). If *everyone* was featured in the last
    90 days, the least recently featured teacher is chosen instead.

    Does not mutate any data - the caller is responsible for stamping last_TOD once the pick is final.
    The image column is not loaded; the caller doesn't need it.
    """
    cutoff = utcnow() - datetime.timedelta(days=90)
    with SessionLocal() as db:
        base = select(TeacherList).options(defer(TeacherList.image_data))
        eligible = base.where(or_(TeacherList.last_TOD.is_(None), TeacherList.last_TOD < cutoff))
        pick = db.execute(eligible.order_by(func.newid()).limit(1)).scalar_one_or_none()
        if pick is None:
            pick = db.execute(base.order_by(TeacherList.last_TOD).limit(1)).scalar_one_or_none()
        return pick
