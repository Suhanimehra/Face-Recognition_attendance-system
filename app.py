"""Compatibility launcher for the FastAPI application."""
import os
from backend.main import create_app

if __name__ == '__main__':
    import uvicorn
    uvicorn.run(create_app(), host='127.0.0.1', port=int(os.environ.get('PORT','5000')))
