import hmac
import os
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .database import engine, Base, get_db
from .models import Lead

# Create tables
Base.metadata.create_all(bind=engine)

app = FastAPI(title="Party Show API")

# CORS
cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=bool(cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)

class LeadCreate(BaseModel):
    # Limits match the column sizes, so oversized input is a 422 and not a database error.
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Optional[str] = Field(default=None, max_length=255)
    contact: str = Field(min_length=3, max_length=255)
    message: Optional[str] = Field(default=None, max_length=5000)

@app.get("/health")
def health_check():
    return {"status": "ok", "service": "party_show"}

@app.get("/ready")
def readiness_check(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database is unavailable")
    return {"status": "ok"}

@app.post("/api/leads")
def create_lead(lead: LeadCreate, db: Session = Depends(get_db)):
    db_lead = Lead(name=lead.name, contact=lead.contact, message=lead.message)
    db.add(db_lead)
    db.commit()
    db.refresh(db_lead)
    return {"status": "ok", "id": db_lead.id}

@app.get("/api/leads")
def list_leads(
    db: Session = Depends(get_db),
    x_admin_key: Optional[str] = Header(None),
    limit: int = Query(default=500, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    admin_key = os.getenv("BACKEND_ADMIN_KEY")
    if not admin_key or not hmac.compare_digest(
        (x_admin_key or "").encode(), admin_key.encode()
    ):
        raise HTTPException(status_code=403, detail="Not authorized")

    return (
        db.query(Lead)
        .order_by(Lead.created_at.desc(), Lead.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
