"""Internal endpoints that a cron service calls to trigger the scheduled jobs."""
import logging
import threading
from fastapi import APIRouter, Depends

from app.dependencies import verify_cronjob_request
from app.services.jobs import wednesday_job, tuesday_job, thursday_job, daily_job

logger = logging.getLogger(__name__)

# Every route here needs the cron secret (applied once, on the router).
router = APIRouter(dependencies=[Depends(verify_cronjob_request)])


def _start(job):
    """Runs a job in a background thread and logs the traceback if it crashes (instead of dying silently)."""
    def runner():
        try:
            job()
        except Exception:
            logger.exception("Scheduled job %s crashed", job.__name__)
    threading.Thread(target=runner, daemon=True).start()


@router.post("/internal/run-wednesday-job")
async def run_wednesday_job():
    _start(wednesday_job)
    return {"status": "wednesday job started"}

@router.post("/internal/run-tuesday-job")
async def run_tuesday_job():
    _start(tuesday_job)
    return {"status": "tuesday job started"}

@router.post("/internal/run-thursday-job")
async def run_thursday_job():
    _start(thursday_job)
    return {"status": "thursday job started"}

@router.post("/internal/run-daily-job")
async def run_daily_job():
    _start(daily_job)
    return {"status": "daily job started"}
