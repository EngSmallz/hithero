"""Location lookup routes: state/county/district/school dropdown data and the teacher index."""
from fastapi import APIRouter, Form, HTTPException, Response
from sqlalchemy import String
from sqlalchemy.orm import Session
from sqlalchemy.sql import select, cast

from app.database import SessionLocal
from app.models import School, TeacherList

router = APIRouter()

# The school tables change rarely, so browsers may reuse these answers for a few minutes.
# (The index_* lists follow teacher sign-ups, so they are not cached.)
SCHOOL_DATA_CACHE = "max-age=300"


def _sorted_names(rows):
    """Sorts the first column of each row, skipping NULLs (sorted() raises TypeError if a None is mixed in)."""
    return sorted(row[0] for row in rows if row[0] is not None)


#api gets a list of states from statecoutny table
@router.get("/api/get_states/")
def get_states(response: Response):
    db = SessionLocal()
    try:
        states = db.query(School.state).distinct().all()
        response.headers["Cache-Control"] = SCHOOL_DATA_CACHE
        return _sorted_names(states)
    finally:
        db.close()

#api gets the names of the counties in the desired state
@router.get("/api/get_counties/{state}")
def get_counties(state: str, response: Response):
    db = SessionLocal()
    try:
        query = select(School.county).distinct().where(School.state == state)
        result = db.execute(query)
        county_names = _sorted_names(result.fetchall())
        if county_names:
            response.headers["Cache-Control"] = SCHOOL_DATA_CACHE
            return county_names
        else:
            return {"message": f"No counties found for state: {state}"}
    finally:
        db.close()

#api gets the names of the school districts in the desired county and state
@router.get("/api/get_districts/{state}/{county}")
def get_districts(state: str, county: str, response: Response):
    db = SessionLocal()
    try:
        query = select(School.district).distinct().where((School.state == state) & (School.county == county))
        result = db.execute(query)
        district_names = _sorted_names(result.fetchall())
        if district_names:
            response.headers["Cache-Control"] = SCHOOL_DATA_CACHE
            return district_names
        else:
            return {"message": f"No districts found for state: {state} and county: {county}"}
    finally:
        db.close()

#api gets the names of the school in the desired district, coutny, and state
@router.get("/api/get_schools/{state}/{county}/{district}")
def get_schools(state: str, county: str, district: str, response: Response):
    db = SessionLocal()
    try:
        query = select(School.school_name).distinct().where((School.state == state) & (School.county == county) & (School.district == district))
        result = db.execute(query)
        school_names = _sorted_names(result.fetchall())
        if school_names:
            response.headers["Cache-Control"] = SCHOOL_DATA_CACHE
            return school_names
        else:
            return {"message": f"No schools found for state: {state}, county: {county}, and district: {district}"}
    finally:
        db.close()

#api gets a list of states from statecoutny table
@router.get("/api/index_states/")
def index_states():
    db = SessionLocal()
    try:
        states = db.query(cast(TeacherList.state, String)).distinct().all()
        return _sorted_names(states)
    finally:
        db.close()

#api gets the names of the counties in the desired state
@router.get("/api/index_counties/{state}")
def index_counties(state: str):
    db = SessionLocal()
    try:
        query = select(cast(TeacherList.county, String)).distinct().where(cast(TeacherList.state, String) == state)
        result = db.execute(query)
        county_names = _sorted_names(result.fetchall())
        if county_names:
            return county_names
        else:
            return {"message": f"No counties found for state: {state}"}
    finally:
        db.close()

#api gets the names of the school districts in the desired county and state
@router.get("/api/index_districts/{state}/{county}")
def index_districts(state: str, county: str):
    db = SessionLocal()
    try:
        query = select(cast(TeacherList.district, String)).distinct().where((cast(TeacherList.state, String) == state) & (cast(TeacherList.county, String) == county))
        result = db.execute(query)
        district_names = _sorted_names(result.fetchall())
        if district_names:
            return district_names
        else:
            return {"message": f"No districts found for state: {state} and county: {county}"}
    finally:
        db.close()

#api gets the names of the school in the desired district, coutny, and state
@router.get("/api/index_schools/{state}/{county}/{district}")
def index_schools(state: str, county: str, district: str):
    db = SessionLocal()
    try:
        query = select(cast(TeacherList.school, String)).distinct().where((cast(TeacherList.state, String) == state) & (cast(TeacherList.county, String) == county) & (cast(TeacherList.district, String) == district))
        result = db.execute(query)
        school_names = _sorted_names(result.fetchall())
        if school_names:
            return school_names
        else:
            return {"message": f"No schools found for state: {state}, county: {county}, and district: {district}"}
    finally:
        db.close()

###api gets the teachers and their url_id for the index
@router.post("/api/index_teachers/")
def index_teachers(state: str = Form(...),county: str = Form(None),district: str = Form(None),school: str = Form(None)):
    db: Session = SessionLocal()
    try:
        query = select(TeacherList.name, TeacherList.url_id).where(
            (cast(TeacherList.state, String) == state)
        )

        if county:
            query = query.where(cast(TeacherList.county, String) == county)
        if district:
            query = query.where(cast(TeacherList.district, String) == district)
        if school:
            query = query.where(cast(TeacherList.school, String) == school)

        result = db.execute(query)
        teachers = result.fetchall()

        if teachers:
            return [{"name": teacher.name, "url_id": teacher.url_id} for teacher in teachers]
        else:
            raise HTTPException(
                status_code=404,
                detail="No teachers found with the given criteria."
            )
    finally:
        db.close()
