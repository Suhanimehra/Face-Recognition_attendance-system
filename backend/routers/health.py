"""Liveness and dependency readiness routes."""
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from ..database import User, AttendanceSession, SessionMember
from vision import VisionError

def health_router(db, check_ready, logger):
    router = APIRouter()
    @router.get('/health')
    def health(session=Depends(db)):
        try: session.execute(text('SELECT 1'))
        except SQLAlchemyError: return JSONResponse({'status':'unavailable'},503)
        return {'status':'ok'}
    @router.get('/ready')
    def ready(session=Depends(db)):
        try:
            session.execute(text('SELECT 1'))
            session.execute(select(User.auth_version).limit(1))
            session.execute(select(AttendanceSession.roster_locked).limit(1))
            session.execute(select(SessionMember.user_id).limit(1))
            check_ready()
        except (SQLAlchemyError, VisionError):
            logger.warning('Readiness check failed')
            return JSONResponse({'status':'unavailable'},503)
        return {'status':'ready'}
    return router
