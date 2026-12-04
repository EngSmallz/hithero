"""Scheduled jobs (daily, Tuesday, Wednesday, Thursday) and the helpers they run."""
import logging
from sqlalchemy import String
from sqlalchemy.sql import select, cast, update

from app.database import SessionLocal
from app.models import NewUsers, RegisteredUsers, TeacherList
from app.services.emailer import (
    send_templated_email,
    send_teacher_of_the_day_email,
    send_profile_reminder_email,
    send_validation_reminder_email,
)
from app.services.teachers import fetch_teacher_for_tod
from app.utils import utcnow

logger = logging.getLogger(__name__)

def daily_job():
    db = SessionLocal()
    try:
        # Picks a teacher who hasn't been Teacher of the Day in the last 90 days
        chosen_teacher = fetch_teacher_for_tod()

        if chosen_teacher:
            teacher_id = chosen_teacher.id
            teacher_name = chosen_teacher.name
            url_id = chosen_teacher.url_id
            reg_user_id = chosen_teacher.regUserID

            # Stamp last_TOD on the chosen teacher so they're excluded from
            # selection for the next 90 days.
            update_query = (
                update(TeacherList)
                .where(TeacherList.id == teacher_id)
                .values(last_TOD=utcnow())
            )
            db.execute(update_query)
            db.commit()

            # Now, attempt to fetch the email and send the notification
            email_query = select(RegisteredUsers.email).where(RegisteredUsers.id == reg_user_id)
            teacher_email = db.execute(email_query).scalar_one_or_none()

            if teacher_email:
                # Send the email notification
                if not send_teacher_of_the_day_email(
                    recipient_email=teacher_email,
                    recipient_name=teacher_name,
                    url_id=url_id
                ):
                    logger.error("Teacher of the Day email failed for teacher id %s (last_TOD was already updated).", teacher_id)
            else:
                logger.warning("No email found for teacher id %s. last_TOD updated, but no email sent.", teacher_id)
        else:
            logger.info("No eligible teacher found.")
    except Exception:
        db.rollback()
        logger.exception("Error in daily_job")
    finally:
        db.close()

def wednesday_job():
    db = SessionLocal()
    try:
        # 1. Find all districts with pending teachers
        pending_groups = (
            db.query(
                cast(NewUsers.state, String),
                cast(NewUsers.county, String),
                cast(NewUsers.district, String)
            )
            .group_by(
                cast(NewUsers.state, String),
                cast(NewUsers.county, String),
                cast(NewUsers.district, String)
            )
            .all()
        )
        for state, county, district in pending_groups:
            # 2. Find validated teachers in this district (recipients)
            recipients = (
                db.query(RegisteredUsers.email)
                .join(TeacherList, TeacherList.regUserID == RegisteredUsers.id)
                .filter(
                    cast(TeacherList.state, String) == state,
                    cast(TeacherList.county, String) == county,
                    cast(TeacherList.district, String) == district
                )
                .all()
            )
            recipient_emails = [r.email for r in recipients]
            if not recipient_emails:
                logger.info("No validated teachers found for %s. Skipping.", district)
                continue
            # 3. Get pending teachers in this district
            pending_teachers = (
                db.query(NewUsers)
                .filter(
                    cast(NewUsers.state, String) == state,
                    cast(NewUsers.county, String) == county,
                    cast(NewUsers.district, String) == district
                )
                .all()
            )
            if not pending_teachers:
                continue
            # 4. Build email body
            teacher_lines = [
                f"- {t.name} ({t.school})"
                for t in pending_teachers
            ]
            email_body = (
                f"Hello,\n\n"
                f"The following teachers in {district} are waiting to be validated:\n\n"
                + "\n".join(teacher_lines)
                + "\n\nPlease log in to validate them.\n\n"
                "Thank you!"
            )
            # 5. Send the email (send_email never raises; it returns False on failure, so count the results)
            try:
                sent = failed = 0
                for email in recipient_emails:
                    if send_templated_email(
                        email,
                        f"Pending Teachers in {district} Need Validation",
                        email,
                        email_body
                    ):
                        sent += 1
                    else:
                        failed += 1
                logger.info("Validation emails for %s: %d sent, %d failed.", district, sent, failed)
            except Exception:
                logger.exception("Failed to send email for %s", district)
                continue
    except Exception:
        logger.exception("Error in wednesday_validation_job")
    finally:
        db.close()

def _send_all(label, addresses, sender):
    """Calls `sender` for each address and logs how many succeeded and failed."""
    sent = failed = 0
    for address in addresses:
        if sender(address):
            sent += 1
        else:
            failed += 1
    logger.info("%s: %d sent, %d failed.", label, sent, failed)

def send_profile_creation_reminders():
    """
    Checks the RegisteredUsers table and sends a profile creation reminder
    email to all non-admin users who have not yet created a profile.
    """
    db = SessionLocal()
    try:
        # Query for users with createCount equal to 0 (admins are created with 0 but don't need a profile)
        query = select(RegisteredUsers).where(
            (RegisteredUsers.createCount == 0) & (RegisteredUsers.role != 'admin')
        )
        users = db.execute(query).scalars().all()

        if users:
            logger.info("Found %d users who need a profile reminder.", len(users))
            _send_all("Profile creation reminders", [u.email for u in users], send_profile_reminder_email)
        else:
            logger.info("No users found with a createCount of 0.")
    except Exception:
        logger.exception("An error occurred while sending profile reminders")
    finally:
        db.close()

def tuesday_job():
    send_profile_creation_reminders()
    logger.info("Tuesday job to send profile creation reminders has completed.")

def send_validation_reminder_emails():
    """
    Checks the NewUsers table and sends a validation reminder email to every user still waiting
    to be validated.
    """
    db = SessionLocal()
    try:
        query = select(NewUsers)
        users = db.execute(query).scalars().all()

        if users:
            logger.info("Found %d new users who need a validation reminder.", len(users))
            _send_all("New user validation reminders", [u.email for u in users], send_validation_reminder_email)
        else:
            logger.info("No new users found who need a validation reminder.")
    except Exception:
        logger.exception("An error occurred while sending new user reminders")
    finally:
        db.close()

def thursday_job():
    send_validation_reminder_emails()
    logger.info("Thursday job to send new user validation reminders has completed.")
