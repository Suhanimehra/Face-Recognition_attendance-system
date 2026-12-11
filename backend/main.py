import csv
import io
import logging
import hmac
import os
import secrets
from time import perf_counter
from pydantic import ValidationError
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path

import jwt
from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.security import HTTPBearer
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, delete, or_, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from starlette.middleware.sessions import SessionMiddleware
from starlette.concurrency import run_in_threadpool
from .schemas import Login, Registration, Refresh, SessionCreate
from .config import settings
from .routers.health import health_router
from .database import Base, User, AttendanceSession, Attendance, make_engine
from .accounts import allowed, revoke, audit
from .analytics import local_time, report_rows, summarize, by_subject
from .database import AccountAudit
from .security import password_hash, valid_password, issue_tokens, consume_refresh, digest
from .database import RefreshToken, ClassGroup, Subject, ClassMember, SessionMember, AttendanceAudit
from .attendance import active_sessions, roster_rows, effective_status
from vision import enroll, verify, VisionError, is_current, check_ready, embedding, VisionBusy
from .limits import RateLimiter
ROOT = Path(__file__).resolve().parents[1]
def now():
    return datetime.now(timezone.utc).isoformat()

def create_app(database_url=None, secret=None, *, init_schema=False, secure=None):
    secret, url, secure = settings(database_url, secret, secure)
    engine = make_engine(url)
    factory = sessionmaker(engine, expire_on_commit=False)
    @asynccontextmanager
    async def lifespan(app):
        if init_schema:
            Base.metadata.create_all(engine)
        yield
        engine.dispose()
    limiter = RateLimiter()
    logger = logging.getLogger('presence')
    if secure:
        check_ready()
    app = FastAPI(title='Face Attendance API', version='1.0.0', lifespan=lifespan)
    app.add_middleware(SessionMiddleware, secret_key=secret, https_only=secure, same_site='lax', max_age=900)
    app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
    templates = Jinja2Templates(directory=ROOT / 'templates')
    templates.env.filters['ist'] = local_time
    def db():
        with factory() as session:
            yield session
    def current(request: Request, session=Depends(db)):
        auth = request.headers.get('Authorization', '')
        if auth:
            try:
                if not auth.startswith('Bearer '): raise ValueError()
                claims = jwt.decode(auth[7:], secret, algorithms=['HS256'], issuer='face-attendance', options={'require':['exp','iat','sub','iss','typ']})
                if claims['typ'] != 'access': raise ValueError()
                user_id = int(claims['sub'])
            except (jwt.PyJWTError, ValueError, TypeError):
                raise HTTPException(401, 'Invalid access token')
        else:
            user_id = request.session.get('uid')
        user = session.get(User, user_id) if user_id else None
        if user is None: raise HTTPException(401, 'Sign in required')
        if not allowed(user): raise HTTPException(403, 'Account unavailable')
        version = claims.get('ver', -1) if auth else request.session.get('ver', -1)
        if version != user.auth_version: raise HTTPException(401, 'Sign in again')
        return user
    def admin(user=Depends(current)):
        if user.role != 'admin': raise HTTPException(403, 'Administrator required')
        return user
    def student(user=Depends(current)):
        if user.role != 'student': raise HTTPException(403, 'Student required')
        return user
    async def csrf(request: Request):
        # Browser routes always require CSRF, even if a bearer token is supplied.
        token = request.headers.get('X-CSRF-Token')
        if not token:
            token = (await request.form()).get('csrf_token', '')
        if not isinstance(token, str) or not request.session.get('csrf') or not hmac.compare_digest(request.session['csrf'], token):
            raise HTTPException(403, 'Invalid CSRF token')
    def api_bearer(request: Request, credentials=Depends(HTTPBearer(auto_error=False))):
        if credentials is None or not request.headers.get('Authorization', '').startswith('Bearer '):
            raise HTTPException(401, 'Bearer token required')
    def page(request, template, **context):
        return templates.TemplateResponse(request=request, name=template, context={
            'csrf_token': lambda: request.session.setdefault('csrf', secrets.token_hex(32)),
            'role': request.session.get('role') or ('admin' if request.url.path.startswith('/admin') else 'student'), 'get_flashed_messages': lambda: [request.session.pop('message')] if 'message' in request.session else [], **context})
    def redirect(path): return RedirectResponse(path, status_code=303)
    def login(session, enrollment, password):
        user = session.scalar(select(User).where(User.enrollment == enrollment.strip().upper()).with_for_update())
        if not user or not valid_password(user.password_hash, password):
            raise HTTPException(401, 'Invalid credentials')
        if not allowed(user): raise HTTPException(403, 'Account disabled')
        return user
    def register_account(session, data):
        if not data.consent: raise HTTPException(400, 'Please accept the biometric consent before registering.')
        if not data.name.strip(): raise HTTPException(400, 'Enter your full name.')
        if not data.enrollment.strip(): raise HTTPException(400, 'Enter your enrollment number.')
        email = data.email.strip()
        if email.count('@') != 1 or not all(email.split('@')) or any(c.isspace() for c in email):
            raise HTTPException(400, 'Enter a valid email address.')
        if data.branch not in ('CSE','ECE','ME','CE') or data.year not in ('1','2','3','4'):
            raise HTTPException(400, 'Select a valid branch and academic year.')
        user = User(name=data.name.strip(), enrollment=data.enrollment.strip().upper(), email=data.email.strip().lower(), branch=data.branch, year=data.year, password_hash=password_hash(data.password), consent_at=now(), role='student', auth_version=secrets.randbelow(2**30)+1)
        session.add(user)
        try: session.commit()
        except IntegrityError:
            session.rollback(); raise HTTPException(409, 'An account with these details already exists. Sign in or contact the administrator.')
        return user
    def profile(user):
        return {'id':user.id,'name':user.name,'enrollment':user.enrollment,'role':user.role,'enrolled':is_current(user.model),'active':user.active}
    @app.middleware('http')
    async def headers(request, call_next):
        # Reject oversized bodies before multipart parsing, including chunked requests.
        if request.method in ('POST','PUT','PATCH'):
            length = request.headers.get('content-length')
            if length is None: return JSONResponse({'error':'Content-Length required'},411)
            try:
                if int(length) < 0 or int(length) > 2*1024*1024: return JSONResponse({'error':'Payload too large'},413)
            except ValueError: return JSONResponse({'error':'Invalid Content-Length'},400)
        limits = {'/profile/password': 5, '/verify_user': 10, '/api/v1/auth/login': 10, '/register': 10, '/api/v1/auth/register': 10, '/api/v1/auth/refresh': 30, '/capture/sample': 30, '/save_image': 15, '/mark_attendance': 30, '/api/v1/student/enrollment': 15, '/api/v1/student/attendance': 30}
        limit = limits.get(request.url.path)
        rate_path = request.url.path
        if rate_path.startswith('/admin/students/'):
            rate_path = '/admin/students/:id'
            limit = 20
        if request.method == 'POST' and limit and not limiter.allow((request.client.host if request.client else 'unknown', rate_path), limit):
            return JSONResponse({'error':'Too many requests; try again shortly'}, 429, headers={'Retry-After':'60','Cache-Control':'no-store'})
        response = await call_next(request)
        response.headers.update({'X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Referrer-Policy':'no-referrer','Cache-Control':'no-store'})
        if request.url.path not in ('/docs', '/redoc', '/docs/oauth2-redirect'): response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        if request.url.path in ('/capture', '/attendance'):
            response.headers['Content-Security-Policy'] = response.headers['Content-Security-Policy'].replace("script-src 'self'", "script-src 'self' 'wasm-unsafe-eval' https://cdn.jsdelivr.net").replace("style-src 'self'", "connect-src 'self' https://cdn.jsdelivr.net https://storage.googleapis.com; style-src 'self'")
        response.headers['Permissions-Policy'] = 'camera=(self), microphone=(), geolocation=()'
        if secure:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000'
        return response
    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        path = request.url.path
        if request.method == 'POST' and exc.status_code in (400, 404, 409):
            if path == '/admin/classes' or path.startswith('/admin/classes/'):
                request.session['message'] = str(exc.detail)
                parts = path.split('/')
                return redirect('/admin/classes' + ('?class_id=' + parts[3] if len(parts)>3 and parts[3].isdigit() else ''))
            if path.startswith('/admin/sessions/') and '/records/' in path:
                request.session['message'] = str(exc.detail)
                return redirect(path.rsplit('/',1)[0])
            if path == '/admin/sessions':
                request.session['message'] = str(exc.detail)
                return redirect('/admin')
        if exc.status_code == 401 and request.method == 'GET' and 'text/html' in request.headers.get('accept', '') and not path.startswith('/api/') and not request.headers.get('Authorization'):
            request.session.clear()
            request.session['message'] = 'Please sign in again.'
            return redirect('/login')
        return JSONResponse({'error':exc.detail}, status_code=exc.status_code, headers=exc.headers)
    app.include_router(health_router(db, lambda: check_ready(), logger))
    @app.get('/', response_class=HTMLResponse)
    def front(request: Request): return page(request,'front.html')
    @app.get('/login', response_class=HTMLResponse)
    def login_page(request: Request): return page(request,'login.html')
    @app.get('/register', response_class=HTMLResponse)
    def register(request: Request): return page(request,'register.html')
    @app.post('/register', dependencies=[Depends(csrf)])
    async def register_form(request: Request, session=Depends(db)):
        form = dict(await request.form()); form['consent'] = form.get('consent') == 'yes'
        # Preserve non-secret fields only in the rendered response, not cookies or logs.
        values = {k: str(form.get(k, ''))[:200] for k in ('name','enrollment','email','branch','year')}
        try:
            data = Registration(**form)
            user = await run_in_threadpool(register_account, session, data)
        except ValidationError as exc:
            fields = {str(e['loc'][0]) for e in exc.errors() if e['loc']}
            message = ('Password must contain 8–128 characters.' if 'password' in fields else
                       'Check the required fields: ' + ', '.join(sorted(fields)) + '.')
            response = page(request, 'register.html', values=values, registration_error=message)
            response.status_code = 400
            return response
        except HTTPException as exc:
            response = page(request, 'register.html', values=values, registration_error=str(exc.detail))
            response.status_code = exc.status_code
            return response
        request.session.clear(); request.session['uid'] = user.id; request.session['ver'] = user.auth_version; request.session['role'] = user.role
        return redirect('/capture')
    @app.post('/verify_user', dependencies=[Depends(csrf)])
    async def verify_user(request: Request, session=Depends(db)):
        form = await request.form()
        try: user = await run_in_threadpool(login, session, str(form.get('enrollment','')), str(form.get('password','')))
        except HTTPException as exc:
            request.session['message'] = str(exc.detail); return redirect('/login')
        request.session.clear(); request.session['uid'] = user.id; request.session['ver'] = user.auth_version; request.session['role'] = user.role
        return redirect('/admin' if user.role=='admin' else '/attendance' if is_current(user.model) else '/capture')
    @app.post('/logout', dependencies=[Depends(csrf)])
    def logout(request: Request): request.session.clear(); return redirect('/')
    @app.get('/capture')
    def capture(request: Request, user=Depends(student)):
        return redirect('/attendance') if is_current(user.model) else page(request,'capture.html',username=user.name)
    @app.get('/attendance')
    def attendance(request: Request, user=Depends(student), session=Depends(db)):
        if not is_current(user.model): return redirect('/capture')
        available = session.scalars(active_sessions(session,user.id,now())).all()
        active = available[0] if available else None
        return page(request,'attendance.html',username=user.name,role='student',active=active,available=available,stats=summarize(report_rows(session,now(),user.id)))
    @app.get('/attendance/live')
    def attendance_live(user=Depends(student), session=Depends(db)):
        available = session.scalars(active_sessions(session,user.id,now())).all()
        completed = {r['session_id'] for r in get_attendance(user,session)}
        names = {s.id:(s.name,g.name) for s,g in session.execute(select(Subject,ClassGroup).join(ClassGroup,ClassGroup.id==Subject.class_id))}
        return {'sessions':[{'id':r.id,'title':r.title,'subject':names.get(r.subject_id,('General','General'))[0],'class_name':names.get(r.subject_id,('General','General'))[1],'deadline':local_time(r.ends_at)} for r in available if r.id not in completed]}
    @app.get('/attendance/history')
    def student_history(request:Request,user=Depends(student),session=Depends(db),status:str='',q:str=''):
        rows=report_rows(session,now(),user.id)
        visible=[r for r in rows if (not status or r['status']==status) and (not q or q.casefold() in (r['title']+' '+r['subject']+' '+r['group']).casefold())]
        legacy=[r for r in get_attendance(user,session) if r['session_id'] not in {v['session_id'] for v in rows}]
        return page(request,'history.html',username=user.name,role='student',rows=visible,stats=summarize(rows),subjects=by_subject(rows),legacy=legacy,status=status,q=q)
    @app.get('/admin/reports')
    def admin_reports(request:Request,user=Depends(admin),session=Depends(db),group:str='',subject:str='',start:str='',end:str=''):
        rows=report_rows(session,now())
        groups=sorted({r['group'] for r in rows}); subjects=sorted({r['subject'] for r in rows})
        def day(r): return datetime.fromisoformat(r['opened']).astimezone(timezone(timedelta(hours=5,minutes=30))).date().isoformat()
        rows=[r for r in rows if (not group or r['group']==group) and (not subject or r['subject']==subject) and (not start or day(r)>=start) and (not end or day(r)<=end)]
        return page(request,'reports.html',username=user.name,role='admin',stats=summarize(rows),subjects=by_subject(rows),groups=groups,subject_names=subjects,group=group,subject=subject,start=start,end=end)
    @app.get('/admin/sessions')
    def sessions_page(request:Request,user=Depends(admin),session=Depends(db)):
        return admin_page(request,user,session,True)
    @app.post('/capture/sample', dependencies=[Depends(csrf)])
    async def validate_sample(request: Request, user=Depends(student)):
        if is_current(user.model): raise HTTPException(409, 'Already enrolled')
        form = await request.form()
        image = form.get('image')
        if not hasattr(image, 'read'): raise HTTPException(400, 'Image required')
        try:
            await run_in_threadpool(embedding, await image.read(512001))
        except VisionBusy as exc: raise HTTPException(503, str(exc))
        except VisionError as exc: raise HTTPException(400, str(exc))
        return {'ok': True}

    @app.post('/save_image', dependencies=[Depends(csrf)])
    async def save_image(request: Request, user=Depends(student), session=Depends(db)):
        form = await request.form()
        if is_current(user.model): raise HTTPException(409,'Already enrolled')
        try:
            files = form.getlist('images')
            if len(files)!=3 or any(not hasattr(f,'read') for f in files): raise VisionError('Three images required')
            model = await run_in_threadpool(enroll,[await f.read(512001) for f in files])
        except VisionBusy as exc: raise HTTPException(503,str(exc))
        except VisionError as exc: raise HTTPException(400,str(exc))
        from sqlalchemy import update
        result = session.execute(update(User).where(User.id==user.id,User.model == user.model,User.auth_version==user.auth_version,User.active.is_(True)).values(model=model))
        session.commit()
        if not result.rowcount: raise HTTPException(409,'Already enrolled')
        return {'ok':True}
    @app.post('/mark_attendance', dependencies=[Depends(csrf)])
    async def mark_attendance(request: Request,user=Depends(student),session=Depends(db)):
        if not is_current(user.model): raise HTTPException(409,'Enroll first')
        form = await request.form(); image=form.get('image'); model=user.model
        started = perf_counter()
        try:
            if not hasattr(image,'read') or not await run_in_threadpool(verify,await image.read(512001),model): raise HTTPException(422,'Face did not match your enrollment. Center your face and retry.')
        except VisionBusy as exc: raise HTTPException(503,str(exc))
        except VisionError as exc: raise HTTPException(400,str(exc))
        finally:
            logging.getLogger('uvicorn.error').info('Attendance vision elapsed_ms=%.1f', (perf_counter()-started)*1000)
        expected = form.get('session_id')
        query = active_sessions(session,user.id,now())
        if expected is not None:
            try: selected = int(expected)
            except (TypeError, ValueError): raise HTTPException(400,'Invalid session')
            query = query.where(AttendanceSession.id == selected)
        candidates = session.scalars(query.with_for_update().execution_options(populate_existing=True)).all()
        if not candidates: raise HTTPException(409,'No eligible open attendance session')
        if expected is None and len(candidates)>1: raise HTTPException(409,'Select an attendance session')
        active = candidates[0]
        if active.closed_at or (active.ends_at and active.ends_at <= now()):
            raise HTTPException(409, 'Session has closed')
        member = session.get(SessionMember,(active.id,user.id))
        if member and member.status: raise HTTPException(409,'Attendance has been manually resolved')
        version=user.auth_version
        refreshed=session.scalar(select(User).where(User.id==user.id).with_for_update().execution_options(populate_existing=True))
        if not refreshed or not allowed(refreshed) or refreshed.auth_version != version or refreshed.model != model: raise HTTPException(409,'Enrollment changed')
        if active.ends_at and active.ends_at <= now(): raise HTTPException(409,'Session has closed')
        session.add(Attendance(user_id=user.id,session_id=active.id,marked_at=now()))
        try: session.commit(); created=True
        except IntegrityError: session.rollback(); created=False
        return {'ok':True,'created':created}
    @app.get('/get_attendance')
    def get_attendance(user=Depends(student),session=Depends(db)):
        result=[]
        query = (select(AttendanceSession, SessionMember, Attendance)
            .outerjoin(SessionMember, (SessionMember.session_id == AttendanceSession.id) & (SessionMember.user_id == user.id))
            .outerjoin(Attendance, (Attendance.session_id == AttendanceSession.id) & (Attendance.user_id == user.id))
            .where(or_(SessionMember.user_id.is_not(None), Attendance.user_id.is_not(None)))
            .order_by(AttendanceSession.id.desc()))
        timestamp = now()
        for row, member, record in session.execute(query):
            status=effective_status(member,record,row,timestamp)
            if status!='pending': result.append({'Name':user.name,'Time':record.marked_at if record else '', 'Session':row.title,'Status':status,'session_id':row.id})
        return result
    @app.post('/delete_enrollment', dependencies=[Depends(csrf)])
    def delete_enrollment(user=Depends(student),session=Depends(db)):
        user.model=None; session.commit(); return redirect('/capture')
    @app.get('/admin')
    def admin_page(request: Request,user=Depends(admin),session=Depends(db), sessions_only:bool=False):
        sessions = session.scalars(select(AttendanceSession).order_by(AttendanceSession.id.desc())).all()
        students = session.scalars(select(User).where(User.role=='student').order_by(User.name)).all()
        return page(request,'admin.html',sessions=sessions,students=[profile(u) for u in students],username=user.name, role='admin', sessions_only=sessions_only, stats=summarize(report_rows(session,now())), class_names={g.id:g.name for g in session.scalars(select(ClassGroup))}, subjects=session.scalars(select(Subject).order_by(Subject.name)).all(), timestamp=now(),open_count=sum(not r.closed_at and (not r.ends_at or r.ends_at>now()) for r in sessions))
    @app.get('/admin/sessions/{session_id}/records')
    def admin_session_records(request: Request,session_id:int,user=Depends(admin),session=Depends(db)):
        row=session.get(AttendanceSession,session_id)
        if not row: raise HTTPException(404,'Session not found')
        records=roster_rows(session,row,now())
        audit=session.scalars(select(AttendanceAudit).where(AttendanceAudit.session_id==row.id).order_by(AttendanceAudit.id.desc())).all()
        return page(request,'records.html',attendance_session=row,records=records,audit=audit,username=user.name)
    @app.get('/admin/sessions/{session_id}/export.csv')
    def export_csv(session_id:int,user=Depends(admin),session=Depends(db)):
        if not session.get(AttendanceSession,session_id):
            raise HTTPException(404,'Session not found')
        rows=roster_rows(session,session.get(AttendanceSession,session_id),now())
        def safe(value):
            value=str(value)
            return "'"+value if value.lstrip().startswith(('=', '+', '-', '@')) or value.startswith(('\t','\r','\n')) else value
        output=io.StringIO()
        writer=csv.writer(output)
        writer.writerow(['Student','Enrollment','Marked at (UTC)','Status'])
        writer.writerows([safe(u.name),safe(u.enrollment),safe(r.marked_at if r else ''),status] for u,r,status in rows)
        return Response(output.getvalue(), media_type='text/csv', headers={'Content-Disposition':f'attachment; filename=attendance-{session_id}.csv'})
    def open_session(session,title,subject_id=None,duration=60,late_minutes=10):
        title=title.strip()
        if not title or len(title)>200 or not 1<=duration<=480 or not 0<=late_minutes<=duration: raise HTTPException(400,'Invalid session settings')
        subject=session.get(Subject,subject_id) if subject_id is not None else None
        if subject_id is not None and subject is None: raise HTTPException(404,'Subject not found')
        query=select(User.id).where(User.role=='student', User.active.is_(True))
        if subject: query=query.join(ClassMember,ClassMember.user_id==User.id).where(ClassMember.class_id==subject.class_id)
        ids=session.scalars(query).all()
        if subject and not ids: raise HTTPException(400,'Assign students to the class first')
        start=datetime.now(timezone.utc)
        row=AttendanceSession(title=title,opened_at=start.isoformat(),subject_id=subject_id,ends_at=(start+timedelta(minutes=duration)).isoformat(),late_at=(start+timedelta(minutes=late_minutes)).isoformat(),roster_locked=True)
        session.add(row); session.flush()
        session.add_all(SessionMember(session_id=row.id,user_id=uid) for uid in ids)
        session.commit(); return row
    @app.get('/admin/classes')
    def classes(request:Request,class_id:int|None=None,user=Depends(admin),session=Depends(db)):
        groups=session.scalars(select(ClassGroup).order_by(ClassGroup.name)).all()
        selected=next((g for g in groups if g.id==class_id),None) if class_id is not None else (groups[0] if groups else None)
        subjects=session.scalars(select(Subject).where(Subject.class_id==selected.id).order_by(Subject.name)).all() if selected else []
        members={(m.class_id,m.user_id) for m in session.scalars(select(ClassMember).where(ClassMember.class_id==selected.id))} if selected else set()
        history_count=session.scalar(select(func.count(AttendanceSession.id)).where(AttendanceSession.subject_id.in_([s.id for s in subjects]))) if subjects else 0
        return page(request,'classes.html',username=user.name,groups=groups,selected=selected,subjects=subjects,members=members,history_count=history_count,students=session.scalars(select(User).where(User.role=='student').order_by(User.name)).all() if selected else [])
    def clean_name(value):
        value=str(value).strip()
        if not value or len(value)>200: raise HTTPException(400,'Invalid name')
        return value
    def commit_unique(session, message='Already exists'):
        try: session.commit()
        except IntegrityError: session.rollback(); raise HTTPException(409,message)
    @app.post('/admin/classes',dependencies=[Depends(csrf)])
    async def add_class(request:Request,user=Depends(admin),session=Depends(db)):
        group=ClassGroup(name=clean_name((await request.form()).get('name','')))
        session.add(group); commit_unique(session, 'A class with this name already exists.'); return redirect(f'/admin/classes?class_id={group.id}')
    @app.post('/admin/classes/{class_id}/subjects',dependencies=[Depends(csrf)])
    async def add_subject(class_id:int,request:Request,user=Depends(admin),session=Depends(db)):
        if not session.get(ClassGroup,class_id): raise HTTPException(404,'Class not found')
        session.add(Subject(class_id=class_id,name=clean_name((await request.form()).get('name','')))); commit_unique(session, 'A subject with this name already exists in this class.'); return redirect(f'/admin/classes?class_id={class_id}')
    def get_class(session, class_id):
        group = session.get(ClassGroup, class_id, with_for_update=True)
        if not group: raise HTTPException(404, 'Class not found.')
        return group
    def get_subject(session, class_id, subject_id):
        subject = session.get(Subject, subject_id, with_for_update=True)
        if not subject or subject.class_id != class_id:
            raise HTTPException(404, 'Subject not found in this class.')
        return subject
    @app.post('/admin/classes/{class_id}/edit', dependencies=[Depends(csrf)])
    async def edit_class(class_id:int, request:Request, user=Depends(admin), session=Depends(db)):
        group = get_class(session, class_id)
        group.name = clean_name((await request.form()).get('name',''))
        commit_unique(session, 'A class with this name already exists.')
        request.session['message'] = 'Class updated.'
        return redirect(f'/admin/classes?class_id={class_id}')
    @app.post('/admin/classes/{class_id}/subjects/{subject_id}/edit', dependencies=[Depends(csrf)])
    async def edit_subject(class_id:int, subject_id:int, request:Request, user=Depends(admin), session=Depends(db)):
        get_class(session, class_id)
        subject = get_subject(session, class_id, subject_id)
        subject.name = clean_name((await request.form()).get('name',''))
        commit_unique(session, 'A subject with this name already exists in this class.')
        request.session['message'] = 'Subject updated.'
        return redirect(f'/admin/classes?class_id={class_id}')
    @app.post('/admin/classes/{class_id}/subjects/{subject_id}/delete', dependencies=[Depends(csrf)])
    def delete_subject(class_id:int, subject_id:int, request:Request, user=Depends(admin), session=Depends(db)):
        get_class(session, class_id)
        subject = get_subject(session, class_id, subject_id)
        if session.scalar(select(AttendanceSession.id).where(AttendanceSession.subject_id == subject.id).limit(1)) is not None:
            raise HTTPException(409, 'Cannot delete this subject: attendance sessions reference it.')
        session.delete(subject)
        commit_unique(session, 'Cannot delete this subject because it is in use.')
        request.session['message'] = 'Subject deleted.'
        return redirect(f'/admin/classes?class_id={class_id}')
    @app.post('/admin/classes/{class_id}/delete', dependencies=[Depends(csrf)])
    async def delete_class(class_id:int, request:Request, user=Depends(admin), session=Depends(db)):
        form=await request.form()
        group=get_class(session,class_id)
        subjects=session.scalars(select(Subject).where(Subject.class_id==class_id).with_for_update()).all()
        subject_ids=[s.id for s in subjects]
        session_ids=session.scalars(select(AttendanceSession.id).where(AttendanceSession.subject_id.in_(subject_ids)).with_for_update()).all() if subject_ids else []
        if session_ids:
            if form.get('confirmation')!='DELETE':
                raise HTTPException(409,'Cannot delete this class without confirming deletion of its attendance history. Type DELETE and enter your administrator password.')
            if not await run_in_threadpool(valid_password,user.password_hash,str(form.get('admin_password',''))):
                raise HTTPException(400,'Incorrect administrator password.')
        try:
            # Delete dependent rows in foreign-key order, in one transaction.
            if session_ids:
                for table in (AttendanceAudit,Attendance,SessionMember):
                    session.execute(delete(table).where(table.session_id.in_(session_ids)))
                session.execute(delete(AttendanceSession).where(AttendanceSession.id.in_(session_ids)))
            session.execute(delete(ClassMember).where(ClassMember.class_id==class_id))
            session.execute(delete(Subject).where(Subject.class_id==class_id))
            session.delete(group)
            session.commit()
        except IntegrityError:
            session.rollback()
            raise HTTPException(409,'Cannot delete this class because related records changed. Refresh and retry.')
        request.session['message']='Class deleted. Student accounts were retained.'
        return redirect('/admin/classes')
    @app.post('/admin/classes/{class_id}/members',dependencies=[Depends(csrf)])
    async def set_member(class_id:int,request:Request,user=Depends(admin),session=Depends(db)):
        form=await request.form()
        try: uid=int(form.get('user_id',''))
        except (ValueError,TypeError): raise HTTPException(400,'Invalid student')
        target=session.get(User,uid)
        if not session.get(ClassGroup,class_id) or not target or target.role!='student': raise HTTPException(404,'Class or student not found')
        member=session.get(ClassMember,(class_id,uid))
        action=form.get('action')
        if action=='add' and not member: session.add(ClassMember(class_id=class_id,user_id=uid))
        elif action=='remove' and member: session.delete(member)
        elif action not in ('add','remove'): raise HTTPException(400,'Invalid action')
        commit_unique(session); return redirect(f'/admin/classes?class_id={class_id}')
    @app.post('/admin/sessions/{session_id}/records/{student_id}',dependencies=[Depends(csrf)])
    async def correct_record(session_id:int,student_id:int,request:Request,user=Depends(admin),session=Depends(db)):
        row=session.get(AttendanceSession,session_id,with_for_update=True)
        member=session.get(SessionMember,(session_id,student_id))
        if not row or not member: raise HTTPException(404,'Roster entry not found')
        form=await request.form(); status=str(form.get('status','')); reason=str(form.get('reason','')).strip()
        if status not in ('present','absent','late','excused') or not reason or len(reason)>500: raise HTTPException(400,'Status and reason required')
        record=session.scalar(select(Attendance).where(Attendance.session_id==session_id,Attendance.user_id==student_id))
        previous=effective_status(member,record,row,now())
        member.status=status
        session.add(AttendanceAudit(session_id=session_id,user_id=student_id,admin_id=user.id,previous=previous,status=status,reason=reason,changed_at=now()))
        session.commit(); return redirect(f'/admin/sessions/{session_id}/records')
    def close_session(session,session_id):
        row=session.get(AttendanceSession,session_id,with_for_update=True)
        if not row: raise HTTPException(404,'Session not found')
        if row.closed_at is None: row.closed_at=now(); session.commit()
        return row
    @app.post('/admin/sessions', dependencies=[Depends(csrf)])
    async def admin_open(request:Request,user=Depends(admin),session=Depends(db)):
        form=await request.form()
        try:
            data=SessionCreate(title=form.get('title',''),subject_id=form.get('subject_id') or None,duration=form.get('duration',60),late_minutes=form.get('late_minutes',10))
        except ValueError: raise HTTPException(400,'Invalid session settings')
        open_session(session,data.title,data.subject_id,data.duration,data.late_minutes); return redirect('/admin')
    @app.post('/admin/sessions/{session_id}/close', dependencies=[Depends(csrf)])
    def admin_close(session_id:int,user=Depends(admin),session=Depends(db)):
        close_session(session,session_id); return redirect('/admin')
    @app.post('/api/v1/auth/register',status_code=201)
    def api_register(data:Registration,session=Depends(db)): return profile(register_account(session,data))
    @app.post('/api/v1/auth/login')
    def api_login(data:Login,session=Depends(db)):
        a,r=issue_tokens(session,login(session,data.enrollment,data.password),secret); return {'access_token':a,'refresh_token':r,'token_type':'bearer'}
    @app.post('/api/v1/auth/refresh')
    def api_refresh(data:Refresh,session=Depends(db)):
        uid=session.scalar(select(RefreshToken.user_id).where(RefreshToken.digest==digest(data.refresh_token)))
        user=session.scalar(select(User).where(User.id==uid).with_for_update()) if uid else None
        if not user or not allowed(user) or consume_refresh(session,data.refresh_token,commit=False)!=uid: raise HTTPException(401,'Invalid refresh token')
        a,r=issue_tokens(session,user,secret); return {'access_token':a,'refresh_token':r,'token_type':'bearer'}
    @app.post('/api/v1/auth/logout')
    def api_logout(data:Refresh,session=Depends(db)):
        consume_refresh(session,data.refresh_token); return {'ok':True}
    @app.get('/api/v1/me',dependencies=[Depends(api_bearer)])
    def api_me(user=Depends(current)): return profile(user)
    @app.get('/api/v1/admin/students',dependencies=[Depends(api_bearer)])
    def api_students(user=Depends(admin),session=Depends(db)):
        return [profile(row) for row in session.scalars(select(User).where(User.role=='student'))]
    @app.post('/api/v1/admin/sessions',dependencies=[Depends(api_bearer)],status_code=201)
    def api_open(data:SessionCreate,user=Depends(admin),session=Depends(db)):
        row=open_session(session,data.title,data.subject_id,data.duration,data.late_minutes); return {'id':row.id,'title':row.title}
    @app.post('/api/v1/admin/sessions/{session_id}/close',dependencies=[Depends(api_bearer)])
    def api_close(session_id:int,user=Depends(admin),session=Depends(db)):
        return {'closed_at':close_session(session,session_id).closed_at}
    @app.get('/api/v1/admin/sessions/{session_id}/attendance',dependencies=[Depends(api_bearer)])
    def api_records(session_id:int,user=Depends(admin),session=Depends(db)):
        row=session.get(AttendanceSession,session_id)
        if not row: raise HTTPException(404,'Session not found')
        return [{'student':u.name,'enrollment':u.enrollment,'marked_at':r.marked_at if r else None,'status':status} for u,r,status in roster_rows(session,row,now())]
    # Optional API clients use bearer authentication.
    app.add_api_route('/api/v1/student/enrollment', save_image, methods=['POST'], dependencies=[Depends(api_bearer)])
    app.add_api_route('/api/v1/student/attendance', mark_attendance, methods=['POST'], dependencies=[Depends(api_bearer)])
    @app.delete('/api/v1/student/enrollment', dependencies=[Depends(api_bearer)])
    def api_delete_enrollment(user=Depends(student), session=Depends(db)):
        user.model = None
        session.commit()
        return {'ok': True}
    def session_info(row):
        return {'id': row.id, 'title': row.title, 'opened_at': row.opened_at, 'closed_at': row.closed_at,'subject_id':row.subject_id,'ends_at':row.ends_at,'late_at':row.late_at}
    @app.get('/api/v1/admin/sessions', dependencies=[Depends(api_bearer)])
    def api_sessions(user=Depends(admin), session=Depends(db)):
        return [session_info(row) for row in session.scalars(select(AttendanceSession).order_by(AttendanceSession.id.desc()))]
    @app.get('/api/v1/student/overview', dependencies=[Depends(api_bearer)])
    def api_overview(user=Depends(student), session=Depends(db)):
        available = session.scalars(active_sessions(session,user.id,now())).all()
        active = available[0] if available else None
        records=get_attendance(user,session)
        return {'active': session_info(active) if active else None, 'available':[session_info(r) for r in available], 'records': [{'session_id':r['session_id'],'title':r['Session'],'marked_at':r['Time'] or None,'status':r['Status']} for r in records]}
    @app.get('/profile')
    def my_profile(request:Request,user=Depends(current)):
        return page(request,'profile.html',username=user.name,account=user)
    @app.post('/profile',dependencies=[Depends(csrf)])
    async def edit_profile(request:Request,user=Depends(current),session=Depends(db)):
        form=await request.form(); name=str(form.get('name','')).strip()
        if not 1<=len(name)<=200: request.session['message']='Enter a valid name.'; return redirect('/profile')
        user.name=name; audit(session,user,user,'profile_updated'); session.commit()
        request.session['message']='Profile updated.'; return redirect('/profile')
    @app.post('/profile/password',dependencies=[Depends(csrf)])
    async def change_password(request:Request,user=Depends(current),session=Depends(db)):
        form=await request.form(); new=str(form.get('password',''))
        previous_version=user.auth_version
        user=session.scalar(select(User).where(User.id==user.id).with_for_update().execution_options(populate_existing=True))
        if not user or not allowed(user) or user.auth_version!=previous_version: raise HTTPException(401,'Sign in again')
        if not await run_in_threadpool(valid_password,user.password_hash,str(form.get('current_password',''))) or not 8<=len(new)<=128 or new!=form.get('confirm'):
            request.session['message']='Check current password and matching new passwords (8–128 characters).'; return redirect('/profile')
        user.password_hash=await run_in_threadpool(password_hash,new); revoke(session,user); audit(session,user,user,'password_changed'); session.commit()
        request.session.clear(); request.session['message']='Password changed. Sign in again.'; return redirect('/login')
    @app.get('/admin/students')
    def student_directory(request:Request,q:str='',offset:int=0,user=Depends(admin),session=Depends(db)):
        q=q[:200].strip(); offset=max(0,offset)
        query=select(User).where(User.role=='student')
        if q: query=query.where(or_(*[func.lower(c).contains(q.lower(),autoescape=True) for c in (User.name,User.enrollment,User.email,User.branch,User.year)]))
        rows=session.scalars(query.order_by(User.name,User.id).offset(offset).limit(51)).all()
        return page(request,'students.html',username=user.name,students=rows[:50],q=q,offset=offset,more=len(rows)>50)
    @app.get('/admin/students/{uid}')
    def student_detail(uid:int,request:Request,user=Depends(admin),session=Depends(db)):
        target=session.get(User,uid)
        if not target or target.role!='student': raise HTTPException(404,'Student not found')
        return page(request,'student_detail.html',username=user.name,account=target,records=get_attendance(target,session),events=session.scalars(select(AccountAudit).where(AccountAudit.user_id==uid).order_by(AccountAudit.id.desc()).limit(100)).all())
    @app.post('/admin/students/{uid}',dependencies=[Depends(csrf)])
    async def manage_student(uid:int,request:Request,user=Depends(admin),session=Depends(db)):
        target=session.scalar(select(User).where(User.id==uid,User.role=='student').with_for_update())
        if not target: raise HTTPException(404,'Student not found')
        form=await request.form(); action=form.get('action')
        if action in ('clear_attendance','delete_student'):
            if not await run_in_threadpool(valid_password,user.password_hash,str(form.get('admin_password',''))):
                request.session['message']='Incorrect administrator password.'; return redirect(f'/admin/students/{uid}')
            if form.get('confirmation') != ('DELETE' if action=='delete_student' else 'CLEAR'):
                request.session['message']='Type the confirmation word to proceed.'; return redirect(f'/admin/students/{uid}')
            try:
                marks = delete(Attendance).where(Attendance.user_id==uid)
                if action=='clear_attendance':
                    from sqlalchemy import update
                    overrides = update(SessionMember).where(SessionMember.user_id==uid)
                    selected = str(form.get('session_id','')).strip()
                    if selected:
                        try: sid = int(selected)
                        except ValueError:
                            request.session['message']='Invalid session.'; return redirect(f'/admin/students/{uid}')
                        marks = marks.where(Attendance.session_id==sid)
                        overrides = overrides.where(SessionMember.session_id==sid)
                    session.execute(marks)
                    session.execute(overrides.values(status=None))
                    audit(session,target,user,action)
                    session.commit()
                    request.session['message']='Selected attendance marks cleared. Historical rosters remain; affected closed sessions now count as absent.'
                    return redirect(f'/admin/students/{uid}')
                session.execute(marks)
                # Delete dependent personal records before deleting the student.
                for table in (AttendanceAudit, AccountAudit, ClassMember, SessionMember, RefreshToken):
                    session.execute(delete(table).where(table.user_id==uid))
                session.execute(delete(AccountAudit).where(AccountAudit.actor_id==uid))
                session.execute(delete(AttendanceAudit).where(AttendanceAudit.admin_id==uid))
                session.delete(target)
                session.commit()
            except IntegrityError:
                session.rollback()
                request.session['message']='Unable to complete the operation because related records changed. Please retry.'
                return redirect(f'/admin/students/{uid}')
            request.session['message']='Student and associated records permanently deleted.'
            return redirect('/admin/students')
        if action=='edit':
            name=str(form.get('name','')).strip(); branch=str(form.get('branch','')); year=str(form.get('year',''))
            if not 1<=len(name)<=200 or branch not in ('CSE','ECE','ME','CE') or year not in ('1','2','3','4'):
                request.session['message']='Invalid student details.'; return redirect(f'/admin/students/{uid}')
            target.name=name; target.branch=branch; target.year=year
        elif action=='reset_password':
            new = str(form.get('password',''))
            if not await run_in_threadpool(valid_password,user.password_hash,str(form.get('admin_password',''))):
                request.session['message']='Incorrect administrator password.'; return redirect(f'/admin/students/{uid}')
            if not 8<=len(new)<=128 or new!=form.get('confirm'):
                request.session['message']='Passwords must match and contain 8–128 characters.'; return redirect(f'/admin/students/{uid}')
            target.password_hash=await run_in_threadpool(password_hash,new)
            revoke(session,target)
        elif action=='deactivate': target.active=False; revoke(session,target)
        elif action=='activate': target.active=True
        elif action=='reset_face': target.model=None; revoke(session,target)
        elif action=='revoke_sessions': revoke(session,target)
        else:
            request.session['message']='Invalid action.'; return redirect(f'/admin/students/{uid}')
        audit(session,target,user,action); session.commit(); request.session['message']='Student account updated.'
        return redirect(f'/admin/students/{uid}')
    return app
