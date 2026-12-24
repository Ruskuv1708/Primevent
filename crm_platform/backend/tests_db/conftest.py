"""Access rules checked through the API on a real PostgreSQL (the models use JSONB and UUID).

Set TEST_DATABASE_URL to an empty throwaway database: every table is dropped and recreated.
"""

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

if not os.environ.get("TEST_DATABASE_URL"):
    pytest.exit("Set TEST_DATABASE_URL to a throwaway PostgreSQL database", returncode=2)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# These win over .env, so a developer's real database is never touched.
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ["SECRET_KEY"] = "test-only-secret-key-of-sufficient-length"
os.environ["FILE_STORAGE_ROOT"] = tempfile.mkdtemp(prefix="crm-files-")
os.environ["MAX_UPLOAD_MB"] = "1"
os.environ["ALLOWED_HOSTS"] = ""

from fastapi.testclient import TestClient

from app.main import crm_core_app
from core.database_connector import Base, SessionLocal, engine
from core.security import create_access_token
from modules.access_control.enums import UserRole
from modules.access_control.models import User, Workspace
from modules.access_control.service import pwd_context
from modules.workflow.models import Department

PASSWORD = "correct horse battery"
PASSWORD_HASH = pwd_context.using(bcrypt__rounds=4).hash(PASSWORD)


class Actor:
    """An API client that is signed in as one user."""

    def __init__(self, client, user):
        self.id = str(user.id)
        self.email = user.email
        self._client = client
        token = create_access_token(self.id, user.role.value)
        self._headers = {"Authorization": f"Bearer {token}"}

    def __getattr__(self, method):
        def call(url, **kwargs):
            return getattr(self._client, method)(url, headers=self._headers, **kwargs)

        return call


@pytest.fixture(scope="session")
def client():
    with TestClient(crm_core_app) as test_client:
        yield test_client


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def crm(client, db):
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)

    def workspace(name):
        item = Workspace(
            name=name, subdomain_prefix=name, admin_email=f"{name}@example.com", admin_full_name=name
        )
        db.add(item)
        db.flush()
        return item

    def department(owner, name):
        item = Department(name=name, workspace_id=owner.id)
        db.add(item)
        db.flush()
        return item

    def actor(name, role, owner=None, unit=None):
        user = User(
            email=f"{name}@example.com", full_name=name, hashed_password=PASSWORD_HASH, role=role,
            workspace_id=owner.id if owner else None, department_id=unit.id if unit else None,
        )
        db.add(user)
        db.flush()
        return Actor(client, user)

    ours, theirs = workspace("ours"), workspace("theirs")
    sales, support = department(ours, "sales"), department(ours, "support")
    foreign = department(theirs, "foreign")
    result = SimpleNamespace(
        sales=str(sales.id), support=str(support.id), foreign=str(foreign.id),
        superadmin=actor("superadmin", UserRole.SUPERADMIN),
        system_admin=actor("system_admin", UserRole.SYSTEM_ADMIN, ours),
        admin=actor("admin", UserRole.ADMIN, ours),
        other_admin=actor("other_admin", UserRole.ADMIN, ours),
        manager=actor("manager", UserRole.MANAGER, ours, sales),
        user=actor("user", UserRole.USER, ours, sales),
        colleague=actor("colleague", UserRole.USER, ours, sales),
        viewer=actor("viewer", UserRole.VIEWER, ours),
        stranger=actor("stranger", UserRole.ADMIN, theirs),
    )
    db.commit()
    return result
