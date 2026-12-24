from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

from conftest import PASSWORD
from core.config import settings


def new_user(name="new", role="USER", **extra):
    return {"full_name": name, "email": f"{name}@example.com", "password": "pw-123456", "role": role, **extra}


def make_request(actor, department, title="Printer"):
    response = actor.post(
        "/workflow/requests",
        json={"title": title, "description": "text", "department_id": department},
    )
    assert response.status_code == 200, response.text
    return response.json()["id"]


def attach(actor, request_id, content=b"hello", name="note.txt"):
    return actor.post(
        "/files/upload",
        files={"file": (name, content, "text/plain")},
        data={"entity_id": request_id, "entity_type": "request"},
    )


def login(client, email, password):
    return client.post("/access/token", data={"username": email, "password": password})


# --- accounts ---


def test_login(client, crm):
    response = login(client, crm.user.email, PASSWORD)
    assert response.status_code == 200
    token = response.json()["access_token"]
    me = client.get("/access/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == crm.user.email


def test_login_does_not_reveal_a_deactivated_account(client, crm):
    assert crm.admin.delete(f"/access/users/{crm.user.id}").status_code == 200
    assert login(client, crm.user.email, "wrong").status_code == 401
    assert login(client, crm.user.email, PASSWORD).status_code == 403


def test_created_user_response_has_no_password_hash(crm):
    response = crm.admin.post("/access/users", json=new_user(department_id=crm.sales))
    assert response.status_code == 200
    assert response.json()["email"] == "new@example.com"
    assert "password" not in response.text


@pytest.mark.parametrize("target", ["other_admin", "system_admin"])
def test_admin_cannot_change_or_deactivate_equal_or_higher_accounts(crm, target):
    user_id = getattr(crm, target).id
    body = {"new_role": "USER", "department_id": crm.sales}
    assert crm.admin.put(f"/access/users/{user_id}/role", json=body).status_code == 403
    assert crm.admin.delete(f"/access/users/{user_id}").status_code == 403


def test_admin_still_manages_ordinary_accounts(crm):
    body = {"new_role": "MANAGER", "department_id": crm.support}
    assert crm.admin.put(f"/access/users/{crm.user.id}/role", json=body).status_code == 200
    assert crm.admin.delete(f"/access/users/{crm.colleague.id}").status_code == 200
    assert crm.superadmin.delete(f"/access/users/{crm.admin.id}").status_code == 200


def test_department_of_another_workspace_is_rejected(crm):
    assert crm.admin.post("/access/users", json=new_user(department_id=crm.foreign)).status_code == 404
    path = f"/access/users/{crm.user.id}"
    assert crm.admin.put(path, json={"department_id": crm.foreign}).status_code == 404
    body = {"new_role": "MANAGER", "department_id": crm.foreign}
    assert crm.admin.put(f"{path}/role", json=body).status_code == 404


def test_manager_creates_users_only_in_own_department(crm):
    assert crm.admin.get("/access/me").status_code == 200
    denied = crm.manager.post("/access/users", json=new_user(department_id=crm.support))
    assert denied.status_code == 403


def test_nobody_promotes_themselves(crm):
    crm.user.put("/access/me", json={"full_name": "Renamed", "role": "SUPERADMIN"})
    me = crm.user.get("/access/me").json()
    assert (me["full_name"], me["role"]) == ("Renamed", "USER")


def test_custom_role_of_another_workspace_is_rejected(crm):
    theirs = crm.stranger.get("/access/me").json()["workspace_id"]
    role = crm.stranger.post(
        "/access/workspace-roles",
        json={"workspace_id": theirs, "name": "guest", "base_role": "USER", "permissions": {}},
    )
    assert role.status_code == 200, role.text
    response = crm.admin.put(f"/access/users/{crm.user.id}", json={"custom_role_id": role.json()["id"]})
    assert response.status_code == 404


# --- requests ---


def test_requests_stay_inside_the_workspace(crm):
    request_id = make_request(crm.user, crm.sales)
    assert crm.stranger.get(f"/workflow/requests/{request_id}").status_code == 404
    assert crm.stranger.get("/workflow/requests").json() == []
    assert crm.colleague.get(f"/workflow/requests/{request_id}").status_code == 403


def test_manager_opens_every_request_shown_in_the_list(crm):
    request_id = make_request(crm.manager, crm.support)
    assert [item["id"] for item in crm.manager.get("/workflow/requests").json()] == [request_id]
    assert crm.manager.get(f"/workflow/requests/{request_id}").status_code == 200


def test_manager_cannot_assign_a_request_of_another_department(crm):
    request_id = make_request(crm.admin, crm.support)
    response = crm.manager.post(
        f"/workflow/requests/{request_id}/assign", json={"assignee_id": crm.user.id}
    )
    assert response.status_code == 403


def test_done_time_is_saved_every_time(crm):
    request_id = make_request(crm.user, crm.sales)

    def set_status(status):
        path = f"/workflow/requests/{request_id}"
        assert crm.user.put(f"{path}/status", json={"status": status}).status_code == 200
        return (crm.user.get(path).json()["meta_data"] or {}).get("done_at")

    assert set_status("done")
    assert set_status("new") is None
    assert set_status("done")


# --- files ---


def test_files_of_a_request_are_visible_only_with_access_to_it(crm):
    request_id = make_request(crm.user, crm.sales)
    uploaded = attach(crm.user, request_id)
    assert uploaded.status_code == 200
    assert "physical_path" not in uploaded.json()

    by_request = f"/files?entity_type=request&entity_id={request_id}"
    assert len(crm.user.get(by_request).json()) == 1
    assert len(crm.manager.get(by_request).json()) == 1
    assert crm.colleague.get(by_request).status_code == 403
    # Without a request id: own uploads only.
    assert crm.colleague.get("/files?entity_type=request").json() == []
    assert len(crm.user.get("/files?entity_type=request").json()) == 1
    assert len(crm.admin.get("/files?entity_type=request").json()) == 1
    assert crm.colleague.get(f"/files/download/{uploaded.json()['id']}").status_code == 403


def test_oversized_upload_leaves_nothing_on_disk(crm):
    request_id = make_request(crm.user, crm.sales)
    response = attach(crm.user, request_id, b"x" * (settings.MAX_UPLOAD_MB * 1024 * 1024 + 1))
    assert response.status_code == 413
    stored = Path(settings.FILE_STORAGE_ROOT) / crm.user.get("/access/me").json()["workspace_id"]
    assert not stored.exists() or list(stored.iterdir()) == []


# --- exports ---


def test_export_does_not_turn_titles_into_formulas(crm):
    make_request(crm.user, crm.sales, title='=HYPERLINK("http://evil.example","open")')
    response = crm.admin.get("/reports/requests/excel")
    assert response.status_code == 200, response.text
    cell = load_workbook(BytesIO(response.content)).active["A2"]
    assert cell.data_type == "s"
    assert cell.value.startswith("'=HYPERLINK")


def test_api_works_without_a_token_only_for_login_and_status(client, crm):
    assert client.get("/").status_code == 200
    for path in ("/access/me", "/access/users", "/workflow/requests", "/files", "/superadmin/workspaces"):
        assert client.get(path).status_code in (401, 403)
