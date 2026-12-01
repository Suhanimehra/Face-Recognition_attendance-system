"""Consent-based attendance demo. Run locally or behind HTTPS."""
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from functools import wraps
from contextlib import contextmanager

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=os.environ.get('SECRET_KEY'),
                      DATA_DIR=os.environ.get('DATA_DIR', 'private_data'),
                      MAX_CONTENT_LENGTH=2 * 1024 * 1024,
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      SESSION_COOKIE_SECURE=os.environ.get('COOKIE_SECURE', '0') == '1')
    if config:
        app.config.update(config)
    if not app.secret_key or len(app.secret_key) < 32:
        raise RuntimeError('Set SECRET_KEY to at least 32 random characters.')
    root = Path(app.config['DATA_DIR']).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    db_path = root / 'attendance.sqlite3'

    @contextmanager
    def db():
        conn = sqlite3.connect(db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    with db() as conn:
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, enrollment TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE, branch TEXT NOT NULL, year TEXT NOT NULL,
            password_hash TEXT NOT NULL, consent_at TEXT NOT NULL, model BLOB
        );
        CREATE TABLE IF NOT EXISTS attendance (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            day TEXT NOT NULL, marked_at TEXT NOT NULL, PRIMARY KEY(user_id, day)
        );
        ''')

    def csrf_token():
        return session.setdefault('csrf', secrets.token_hex(32))

    app.jinja_env.globals['csrf_token'] = csrf_token

    @app.before_request
    def csrf_check():
        if request.method == 'POST':
            token = request.form.get('csrf_token') or request.headers.get('X-CSRF-Token', '')
            if not session.get('csrf') or not hmac.compare_digest(session['csrf'], token):
                abort(403)

    @app.after_request
    def security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        return response

    def login_required(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            if not session.get('user_id'):
                abort(401)
            return fn(*args, **kwargs)
        return wrapped

    def current_user():
        with db() as conn:
            row = conn.execute('SELECT * FROM users WHERE id=?', (session['user_id'],)).fetchone()
        if row is None:
            session.clear()
            abort(401)
        return row

    @app.get('/')
    def front():
        return render_template('front.html')

    @app.post('/verify_user')
    def verify_user():
        enrollment = request.form.get('enrollment', '').strip().upper()
        password = request.form.get('password', '')
        with db() as conn:
            user = conn.execute('SELECT * FROM users WHERE enrollment=?', (enrollment,)).fetchone()
        if not user or len(password) > 128 or not check_password_hash(user['password_hash'], password):
            flash('Invalid enrollment number or password.')
            return redirect(url_for('front'))
        session.clear()
        session['user_id'] = user['id']
        return redirect(url_for('attendance' if user['model'] else 'capture'))

    @app.route('/register', methods=['GET', 'POST'])
    def register():
        if request.method == 'GET':
            return render_template('register.html')
        fields = {k: request.form.get(k, '').strip() for k in ('name', 'enrollment', 'email', 'branch', 'year')}
        fields['enrollment'] = fields['enrollment'].upper()
        fields['email'] = fields['email'].lower()
        password = request.form.get('password', '')
        if (not all(fields.values()) or any(len(v) > 200 for v in fields.values())
                or '@' not in fields['email'] or fields['branch'] not in ('CSE','ECE','ME','CE')
                or fields['year'] not in ('1','2','3','4') or not 12 <= len(password) <= 128
                or request.form.get('consent') != 'yes'):
            flash('Complete all fields, consent and a password of 12–128 characters.')
            return redirect(url_for('register'))
        try:
            with db() as conn:
                cur = conn.execute('INSERT INTO users(name,enrollment,email,branch,year,password_hash,consent_at) VALUES(?,?,?,?,?,?,?)',
                                   (*fields.values(), generate_password_hash(password), datetime.now(timezone.utc).isoformat()))
                user_id = cur.lastrowid
        except sqlite3.IntegrityError:
            flash('An account with those details already exists.')
            return redirect(url_for('register'))
        session.clear()
        session['user_id'] = user_id
        return redirect(url_for('capture'))

    @app.get('/capture')
    @login_required
    def capture():
        user = current_user()
        if user['model']:
            return redirect(url_for('attendance'))
        return render_template('capture.html', username=user['name'])

    @app.post('/save_image')
    @login_required
    def save_image():
        user = current_user()
        if user['model']:
            return jsonify(error='Already enrolled'), 409
        from vision import enroll, VisionError
        try:
            images = request.files.getlist('images')
            model = enroll([f.read() for f in images])
        except VisionError as exc:
            return jsonify(error=str(exc)), 400
        with db() as conn:
            cur = conn.execute('UPDATE users SET model=? WHERE id=? AND model IS NULL', (model, user['id']))
            if not cur.rowcount:
                return jsonify(error='Already enrolled'), 409
        return jsonify(ok=True)

    @app.get('/attendance')
    @login_required
    def attendance():
        user = current_user()
        if not user['model']:
            return redirect(url_for('capture'))
        return render_template('attendance.html', username=user['name'])

    @app.post('/mark_attendance')
    @login_required
    def mark_attendance():
        user = current_user()
        if not user['model']:
            return jsonify(error='Enroll first'), 409
        from vision import verify, VisionError
        try:
            image = request.files.get('image')
            if image is None or not verify(image.read(), user['model']):
                return jsonify(error='Verification failed'), 422
        except VisionError as exc:
            return jsonify(error=str(exc)), 400
        now = datetime.now(timezone.utc)
        with db() as conn:
            cur = conn.execute('INSERT OR IGNORE INTO attendance SELECT ?,?,? WHERE EXISTS (SELECT 1 FROM users WHERE id=? AND model=?)',
                               (user['id'], now.date().isoformat(), now.isoformat(), user['id'], user['model']))
            created = bool(cur.rowcount)
        return jsonify(ok=True, created=created)

    @app.get('/get_attendance')
    @login_required
    def get_attendance():
        user = current_user()
        with db() as conn:
            records = conn.execute('SELECT marked_at FROM attendance WHERE user_id=? ORDER BY day DESC', (user['id'],)).fetchall()
        return jsonify([{'Name': user['name'], 'Time': r['marked_at']} for r in records])

    @app.post('/delete_enrollment')
    @login_required
    def delete_enrollment():
        with db() as conn:
            conn.execute('UPDATE users SET model=NULL WHERE id=?', (current_user()['id'],))
        return redirect(url_for('capture'))

    @app.post('/logout')
    def logout():
        session.clear()
        return redirect(url_for('front'))

    @app.get('/health')
    def health():
        return jsonify(status='ok')

    return app


if __name__ == '__main__':
    create_app().run(host='127.0.0.1', port=int(os.environ.get('PORT', '5000')), debug=False)
