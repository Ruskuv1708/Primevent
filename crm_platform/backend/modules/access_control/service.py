from __future__ import annotations

from sqlalchemy.orm import Session
from passlib.context import CryptContext
from fastapi import HTTPException
from uuid import UUID

from modules.access_control.models import User
from modules.access_control.enums import UserRole
from modules.workflow.models import Department

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def _normalize_language(language: str | None) -> str:
    normalized = (language or "ru").strip().lower()
    if normalized not in {"ru", "en"}:
        raise HTTPException(status_code=400, detail="Unsupported language")
    return normalized

class AccessService:
    """User account management service"""

    @staticmethod
    def require_department(db: Session, department_id: UUID, workspace_id: UUID | None):
        """A user may belong only to a department of their own workspace."""
        found = (
            db.query(Department.id)
            .filter(Department.id == department_id, Department.workspace_id == workspace_id)
            .first()
        )
        if not found:
            raise HTTPException(status_code=404, detail="Department not found")

    @staticmethod
    def create_user(
        db: Session,
        full_name: str,
        email: str,
        password: str,
        role: UserRole,
        workspace_id: UUID,
        department_id: UUID | None = None,
        language: str = "ru",
        custom_role_id: UUID | None = None,
    ):
        """Create a new user account"""
        # Check if email already exists
        existing = db.query(User).filter(User.email == email).first()
        
        if existing:
            raise HTTPException(status_code=400, detail="Email already exists")

        # Superadmin is not tied to a workspace
        if role == UserRole.SUPERADMIN:
            workspace_id = None
            department_id = None
            custom_role_id = None
        else:
            if not workspace_id:
                raise HTTPException(status_code=400, detail="Workspace is required for non-superadmin users")
            if role in (UserRole.MANAGER, UserRole.USER) and not department_id:
                raise HTTPException(status_code=400, detail="Department is required for manager and user roles")
            if department_id:
                AccessService.require_department(db, department_id, workspace_id)

        user = User(
            full_name=full_name,
            email=email,
            hashed_password=pwd_context.hash(password),
            role=role,
            is_active=True,
            workspace_id=workspace_id,
            department_id=department_id,
            language=_normalize_language(language),
            custom_role_id=custom_role_id,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def update_user(db: Session, user_id: UUID, data, workspace_id: UUID):
        """Update user account"""
        query = db.query(User).filter(User.id == user_id)
        if workspace_id:
            query = query.filter(User.workspace_id == workspace_id)
        user = query.first()
        
        if not user:
            raise HTTPException(status_code=404, detail="User account not found")

        # ✅ Only update these fields if provided
        if data.full_name:
            user.full_name = data.full_name
        
        if data.email:
            # Check if new email is taken
            existing_query = db.query(User).filter(
                User.email == data.email,
                User.id != user_id,
            )
            existing = existing_query.first()
            if existing:
                raise HTTPException(status_code=400, detail="Email already in use")
            user.email = data.email

        if getattr(data, "language", None):
            user.language = _normalize_language(data.language)

        if getattr(data, "model_fields_set", None) is not None:
            if "custom_role_id" in data.model_fields_set:
                user.custom_role_id = data.custom_role_id

        if getattr(data, "model_fields_set", None) is not None:
            if "department_id" in data.model_fields_set:
                if data.department_id is not None:
                    AccessService.require_department(db, data.department_id, user.workspace_id)
                user.department_id = data.department_id
        elif data.department_id is not None:
            user.department_id = data.department_id

        if data.is_active is not None:
            user.is_active = data.is_active
        
        # ✅ SECURITY: These fields can only be changed by admin, not self-service
        # if data.role:
        #     user.role = data.role
        # if data.is_active is not None:
        #     user.is_active = data.is_active

        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def delete_user(db: Session, user_id: UUID, workspace_id: UUID):
        """Deactivate user account (soft delete)"""
        query = db.query(User).filter(User.id == user_id)
        if workspace_id:
            query = query.filter(User.workspace_id == workspace_id)
        user = query.first()
        
        if not user:
            raise HTTPException(status_code=404, detail="User account not found")

        user.is_active = False
        db.commit()
        return {"message": f"User account '{user.full_name}' deactivated"}
