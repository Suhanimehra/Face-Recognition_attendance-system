"""Application configuration shared by web and database entry points."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]

def load_environment():
    load_dotenv(ROOT / '.env')

def settings(database_url=None, secret=None, secure=None):
    load_environment()
    secret = secret or os.environ.get('SECRET_KEY', '')
    if len(secret) < 32:
        raise RuntimeError('Set SECRET_KEY to at least 32 random characters.')
    url = database_url or os.environ.get('DATABASE_URL')
    if not url:
        raise RuntimeError('Set DATABASE_URL; see .env.example.')
    return secret, url, os.environ.get('COOKIE_SECURE') == '1' if secure is None else secure
