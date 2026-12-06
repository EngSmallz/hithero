"""Admin routes: teacher PDF report, deleting any user account, creating admin accounts, and adding school/district records."""
import io
import logging
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import StreamingResponse
from passlib.hash import sha256_crypt
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from sqlalchemy import String
from sqlalchemy.orm import Session
from sqlalchemy.sql import select, cast, delete

from app.config import ADMIN_SECRET
from app.database import SessionLocal
from app.dependencies import get_current_role
from app.limiter import limiter
from app.models import NewUsers, RegisteredUsers, School, TeacherList
from app.security import secrets_equal

logger = logging.getLogger(__name__)
router = APIRouter()


def _admin_secret_ok(supplied: str) -> bool:
    """Constant-time check of the admin secret the caller typed in."""
    return bool(ADMIN_SECRET) and secrets_equal(supplied, ADMIN_SECRET)


def _format_state_name(value: str) -> str:
    """Normalize whitespace and apply title case when input is all-upper or all-lower."""
    cleaned = " ".join(value.strip().split())
    if not cleaned:
        return ""
    if cleaned.isupper() or cleaned.islower():
        return cleaned.title()
    return cleaned


@router.post("/admin/generate_teacher_report/")
async def generate_teacher_report(state: str = Form(...), county: str = Form(None), district: str = Form(None), school: str = Form(None), role: str = Depends(get_current_role)):
    if role != 'admin':
        raise HTTPException(status_code=403, detail="Access denied: Only administrators can generate reports.")
    db: Session = SessionLocal()
    try:
        # Steps 1-3: one query joins each teacher to their account's email and phone
        # (the old version passed every id to an IN (...) list, which SQL Server rejects past ~2,100 values).
        query = (
            select(TeacherList.name, TeacherList.school, RegisteredUsers.email, RegisteredUsers.phone_number)
            .select_from(TeacherList)
            .outerjoin(RegisteredUsers, RegisteredUsers.id == TeacherList.regUserID)
            .where(cast(TeacherList.state, String) == state)
        )

        if county:
            query = query.where(cast(TeacherList.county, String) == county)
        if district:
            query = query.where(cast(TeacherList.district, String) == district)
        if school:
            query = query.where(cast(TeacherList.school, String) == school)

        teachers = db.execute(query).fetchall()

        if not teachers:
            raise HTTPException(status_code=404, detail="No teachers found with the specified criteria.")

        table_data = [["Name", "School", "Email", "Phone"]]
        for teacher in teachers:
            table_data.append([
                teacher.name or "",
                teacher.school or "",
                teacher.email or 'N/A',
                teacher.phone_number or 'N/A',
            ])

        # Step 4: Build the PDF in memory
        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter)
        styles = getSampleStyleSheet()
        story = [Paragraph("Teacher Report", styles['Title']), Spacer(1, 12)]

        table = Table(table_data, repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#2c3e50")),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f2f2")]),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ]))
        story.append(table)
        doc.build(story)
        buffer.seek(0)

        # Step 5: Stream the PDF back to the browser as a download
        return StreamingResponse(
            buffer,
            media_type="application/pdf",
            headers={"Content-Disposition": "attachment; filename=teacher_report.pdf"}
        )

    except HTTPException:
        raise
    except Exception:
        logger.exception("Report generation error")
        raise HTTPException(status_code=500, detail="Internal Server Error")

    finally:
        db.close()


@router.post("/profile/delete/")
async def admin_delete_user_account(target_email: str = Form(...), admin_secret_input: str = Form(...), current_role: str = Depends(get_current_role)):
    """
    Allows an authenticated 'admin' user to delete *any* user account
    by providing the target user's email and a secret key via form submission.
    Deletes the associated teacher entry and the registered user account.
    """
    # 1. ROLE CHECK: Ensure the current user is an admin
    if not current_role or current_role != 'admin':
        raise HTTPException(status_code=403, detail="Forbidden. Only administrators can delete user accounts.")

    # 2. SECRET CHECK: Ensure the provided secret matches the server configuration
    if not _admin_secret_ok(admin_secret_input):
        raise HTTPException(status_code=403, detail="Invalid administrator secret provided.")

    # The session is opened only after both checks pass (a rejected request no longer leaves one open)
    db: Session = SessionLocal()
    try:
        # 3. FIND THE TARGET USER ID
        # Select the ID of the user to be deleted based on the target email.
        user_id_query = select(RegisteredUsers.id).where(
            cast(RegisteredUsers.email, String) == cast(target_email, String)
        )
        user_id_result = db.execute(user_id_query).fetchone()

        if not user_id_result:
            raise HTTPException(status_code=404, detail=f"User account linked to '{target_email}' not found.")

        target_user_id = user_id_result[0]

        # 4. DELETE FROM teacher_list
        # Delete the entry in the teacher_list linked to this user ID (regUserID).
        delete_teacher_query = delete(TeacherList).where(
            TeacherList.regUserID == target_user_id
        )
        db.execute(delete_teacher_query)

        # 5. DELETE FROM registered_users
        # Delete the user account itself using the email.
        delete_user_query = delete(RegisteredUsers).where(
            cast(RegisteredUsers.email, String) == cast(target_email, String)
        )
        db.execute(delete_user_query)
        db.commit()
        return {"message": f"Successfully deleted account and associated data for target user: {target_email}."}

    except HTTPException as h:
        raise h
    except Exception:
        db.rollback()
        logger.exception("Error during administrative account deletion for %s", target_email)
        raise HTTPException(status_code=500, detail="Internal Server Error")
    finally:
        db.close()


@router.post("/admin/create_admin/")
@limiter.limit("5/minute")
async def create_admin_account(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    admin_secret_input: str = Form(...),
    current_role: str = Depends(get_current_role)
):
    """
    Allows an authenticated 'admin' user, who also supplies the server's admin
    secret, to create a brand new admin account directly in registered_users.
    Only email, password, and role are stored; id is auto-assigned by the DB.
    """
    # 1. ROLE CHECK: Only an existing admin may create another admin
    if not current_role or current_role != 'admin':
        raise HTTPException(status_code=403, detail="Forbidden. Only administrators can create admin accounts.")

    # 2. SECRET CHECK: Same server secret used for other sensitive admin actions
    if not _admin_secret_ok(admin_secret_input):
        raise HTTPException(status_code=403, detail="Invalid administrator secret provided.")

    # 3. BASIC VALIDATION
    if password != confirm_password:
        raise HTTPException(status_code=400, detail="Passwords do not match.")
    if len(password) < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters long.")

    db: Session = SessionLocal()
    try:
        # 4. Make sure this email isn't already in use, in either table
        existing_registered = db.execute(
            select(RegisteredUsers.id).where(cast(RegisteredUsers.email, String) == cast(email, String))
        ).fetchone()
        existing_pending = db.execute(
            select(NewUsers.id).where(cast(NewUsers.email, String) == cast(email, String))
        ).fetchone()
        if existing_registered or existing_pending:
            raise HTTPException(status_code=400, detail="An account with this email already exists.")

        # 5. Create the admin account directly in registered_users (id auto-assigned by the DB)
        hashed_password = sha256_crypt.hash(password)
        new_admin = RegisteredUsers(
            email=email,
            password=hashed_password,
            role='admin',
            createCount=0
        )
        db.add(new_admin)
        db.commit()
        return {"message": f"Admin account created successfully for {email}."}

    except HTTPException:
        raise
    except Exception:
        db.rollback()
        logger.exception("Error creating admin account")
        raise HTTPException(status_code=500, detail="Internal Server Error")
    finally:
        db.close()


@router.post("/admin/add_school/")
async def admin_add_school(
    state: str = Form(...),
    county: str = Form(...),
    district: str = Form(...),
    school_name: str = Form(...),
    current_role: str = Depends(get_current_role),
):
    """
    Allows an authenticated 'admin' user to insert a new school/district record
    into the `schools` table.
    """
    if not current_role or current_role != "admin":
        raise HTTPException(status_code=403, detail="Forbidden. Only administrators can add school districts.")
           
    clean_state = _format_state_name(state)
    clean_county = " ".join(county.strip().split()).upper()
    clean_district = " ".join(district.strip().split()).upper()
    clean_school = " ".join(school_name.strip().split()).upper()

    if not all([clean_state, clean_county, clean_district, clean_school]):
        raise HTTPException(status_code=400, detail="State, county, district, and school name are all required.")

    db: Session = SessionLocal()
    try:
        # Prevent duplicate exact rows in `schools`
        existing = db.execute(
            select(School.id).where(
                cast(School.state, String) == clean_state,
                cast(School.county, String) == clean_county,
                cast(School.district, String) == clean_district,
                cast(School.school_name, String) == clean_school,
            )
        ).fetchone()

        if existing:
            raise HTTPException(
                status_code=400,
                detail=f"'{clean_school}' under '{clean_district}' ({clean_county}, {clean_state}) already exists.",
            )

        new_school = School(
            state=clean_state,
            county=clean_county,
            district=clean_district,
            school_name=clean_school,
        )
        db.add(new_school)
        db.commit()
        return {
            "message": f"Added '{clean_school}' under '{clean_district}' ({clean_county}, {clean_state})."
        }

    except HTTPException:
        raise
    except Exception:
        db.rollback()
        logger.exception("Error adding school district")
        raise HTTPException(status_code=500, detail="Internal Server Error")
    finally:
        db.close()