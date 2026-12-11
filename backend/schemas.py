"""Validated API request payloads."""
from pydantic import BaseModel, Field

class Login(BaseModel):
    enrollment: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=128)

class Registration(Login):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=200)
    branch: str
    year: str
    consent: bool

class Refresh(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=200)

class SessionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    subject_id: int | None = None
    duration: int = Field(default=60, ge=1, le=480)
    late_minutes: int = Field(default=10, ge=0, le=480)


