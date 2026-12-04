import pytest
import secrets
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.main import create_app
from backend.db import User, LoginSession
from backend.security import hash_password, token_hash

PASSWORD = secrets.token_urlsafe(24)
NEW_PASSWORD = secrets.token_urlsafe(24)


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "test.sqlite3")
    with TestClient(app) as c:
        with app.state.sessions() as db:
            for username, role in [("admin", "admin"), ("tecnico", "technician"),
                                   ("ana", "employee"), ("bruno", "employee"),
                                   ("outrotecnico", "technician")]:
                db.add(User(username=username, name=username, department="TI",
                            role=role, password_hash=hash_password(PASSWORD)))
            db.commit()
        yield c


def login(c, username):
    r = c.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert "password_hash" not in r.json()["user"]
    return {"Authorization": "Bearer " + r.json()["token"]}


def new_ticket(c, headers, title="Falha no computador"):
    r = c.post("/api/tickets", headers=headers, json={
        "title": title, "description": "O computador não inicia.",
        "category": "hardware", "priority": "high"
    })
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_login_logout_and_expiry(client):
    assert client.get("/api/tickets").status_code == 401
    assert client.post("/api/auth/login", json={"username": "ana", "password": "errada"}).status_code == 401
    headers = login(client, "ana")
    assert client.get("/api/me", headers=headers).json()["role"] == "employee"
    with client.app.state.sessions() as db:
        session = db.get(LoginSession, token_hash(headers["Authorization"].split()[1]))
        assert session is not None
        assert session.token_hash != headers["Authorization"].split()[1]
    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/me", headers=headers).status_code == 401
    headers = login(client, "ana")
    with client.app.state.sessions() as db:
        session = db.get(LoginSession, token_hash(headers["Authorization"].split()[1]))
        session.expires_at = 0
        db.commit()
    assert client.get("/api/me", headers=headers).status_code == 401


def test_employee_isolation_and_admin_permissions(client):
    ana = login(client, "ana")
    bruno = login(client, "bruno")
    ticket_id = new_ticket(client, ana)
    assert client.get("/api/tickets", headers=bruno).json() == []
    assert client.get(f"/api/tickets/{ticket_id}", headers=bruno).status_code == 404
    assert client.post(f"/api/tickets/{ticket_id}/comments", headers=bruno,
                       json={"message": "Acesso indevido"}).status_code == 404
    assert client.get("/api/users", headers=ana).status_code == 403
    assert client.post(f"/api/tickets/{ticket_id}/assign", headers=ana, json={}).status_code == 403
    assert client.patch(f"/api/tickets/{ticket_id}/status", headers=ana,
                        json={"status": "resolved"}).status_code == 403
    assert client.get("/api/dashboard", headers=bruno).json()["total"] == 0
    assert client.get("/api/dashboard", headers=ana).json()["total"] == 1


def test_ticket_lifecycle(client):
    ana = login(client, "ana")
    tech = login(client, "tecnico")
    other = login(client, "outrotecnico")
    admin = login(client, "admin")
    ticket_id = new_ticket(client, ana)
    base = f"/api/tickets/{ticket_id}"
    assert client.post(base+"/assign", headers=tech, json={}).json()["status"] == "in_progress"
    assert client.get(base, headers=other).status_code == 404
    assert client.post(base+"/assign", headers=admin, json={"technician_id": 2}).status_code == 409
    assert client.patch(base+"/status", headers=tech, json={"status": "closed"}).status_code == 409
    assert client.post(base+"/comments", headers=ana, json={"message": "Obrigado!"}).status_code == 201
    assert client.patch(base+"/status", headers=tech, json={"status": "resolved"}).json()["status"] == "resolved"
    assert client.patch(base+"/status", headers=admin, json={"status": "closed"}).json()["status"] == "closed"
    assert client.post(base+"/comments", headers=ana, json={"message": "Novo texto"}).status_code == 409
    history = client.get(base, headers=ana).json()["history"]
    assert [h["kind"] for h in history] == ["created","assigned","comment","status","status"]
    assert client.get("/api/dashboard", headers=ana).json()["counts"]["closed"] == 1


def test_user_creation_validation_and_csv(client):
    admin = login(client, "admin")
    ana = login(client, "ana")
    payload = {"username":"novato","name":"Nova Pessoa","department":"RH","role":"employee","password":PASSWORD}
    assert client.post("/api/users", headers=ana, json=payload).status_code == 403
    r = client.post("/api/users", headers=admin, json=payload)
    assert r.status_code == 201 and "password_hash" not in r.json()
    assert client.post("/api/users", headers=admin, json=payload).status_code == 409
    with client.app.state.sessions() as db:
        u = db.scalar(select(User).where(User.username == "novato"))
        assert u.password_hash != PASSWORD
    invalid = client.post("/api/users", headers=admin, json={**payload,"password":"curta"})
    assert invalid.status_code == 422 and "curta" not in invalid.text
    new_ticket(client, ana, "=1+1")
    export = client.get("/api/tickets/export.csv", headers=ana)
    assert export.status_code == 200 and "'=1+1" in export.text
    assert "password" not in export.text.lower()
    assert client.get("/api/tickets/export.csv").status_code == 401


def test_static_interface(client):
    r = client.get("/")
    assert r.status_code == 200 and "HelpDesk" in r.text
    assert "Content-Security-Policy" in r.headers
    assert client.get("/assets/styles.css").status_code == 200
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert 'method="post" id="login-form"' in r.text
    assert 'method="post" id="user-form"' in r.text
    assert 'method="post" id="edit-user-form"' in r.text


def test_database_persistence(tmp_path):
    path = tmp_path / "persist.sqlite3"
    with TestClient(create_app(path)) as first:
        with first.app.state.sessions() as db:
            db.add(User(username="ana",name="Ana",department="RH",role="employee",password_hash=hash_password(PASSWORD)))
            db.commit()
        new_ticket(first, login(first, "ana"))
    with TestClient(create_app(path)) as second:
        assert len(second.get("/api/tickets", headers=login(second, "ana")).json()) == 1


def test_admin_can_transfer_and_remove_assignee(client):
    ana = login(client, "ana")
    admin = login(client, "admin")
    tech = login(client, "tecnico")
    other = login(client, "outrotecnico")
    users = {u["username"]: u["id"] for u in client.get("/api/users", headers=admin).json()}
    base = f"/api/tickets/{new_ticket(client, ana)}"
    assert client.post(base+"/assign", headers=tech, json={}).status_code == 200
    assert client.patch(base+"/assignment", headers=tech, json={"technician_id": None}).status_code == 403
    assert client.patch(base+"/assignment", headers=ana, json={"technician_id": None}).status_code == 403
    assert client.patch(base+"/assignment", headers=admin, json={}).status_code == 422
    assert client.patch(base+"/assignment", headers=admin, json={"technician_id": users["ana"]}).status_code == 400
    r = client.patch(base+"/assignment", headers=admin, json={"technician_id": users["outrotecnico"]})
    assert r.status_code == 200, r.text
    assert r.json()["assignee_id"] == users["outrotecnico"]
    assert r.json()["status"] == "in_progress"
    assert client.get(base, headers=tech).status_code == 404
    assert client.get(base, headers=other).status_code == 200
    assert client.patch(base+"/status", headers=other, json={"status": "resolved"}).status_code == 200
    r = client.patch(base+"/assignment", headers=admin, json={"technician_id": None})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "open" and r.json()["assignee_id"] is None
    assert client.post(base+"/assign", headers=tech, json={}).status_code == 200
    assert client.patch(base+"/status", headers=tech, json={"status": "resolved"}).status_code == 200
    assert client.patch(base+"/status", headers=admin, json={"status": "closed"}).status_code == 200
    assert client.patch(base+"/assignment", headers=admin, json={"technician_id": None}).status_code == 409
    kinds = [h["kind"] for h in client.get(base, headers=admin).json()["history"]]
    assert "reassigned" in kinds and "unassigned" in kinds


def test_admin_edit_user_and_session_revocation(client):
    admin = login(client, "admin")
    ana = login(client, "ana")
    bruno = login(client, "bruno")
    users = {u["username"]: u for u in client.get("/api/users", headers=admin).json()}
    base = f"/api/users/{users['ana']['id']}"
    payload = {"username": "ana", "name": "Ana Silva", "department": "RH", "role": "employee"}
    assert client.patch(base, headers=ana, json=payload).status_code == 403
    assert client.patch(base, headers=admin, json={**payload, "username": "bruno"}).status_code == 409
    r = client.patch(base, headers=admin, json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["user"]["name"] == "Ana Silva"
    assert r.json()["sessions_revoked"] is False
    assert client.get("/api/me", headers=ana).json()["department"] == "RH"
    assert client.patch(base, headers=admin, json={**payload, "password": "curta"}).status_code == 422
    r = client.patch(base, headers=admin, json={**payload, "username": "ana.nova", "password": NEW_PASSWORD})
    assert r.status_code == 200, r.text
    assert r.json()["sessions_revoked"] is True
    assert "password_hash" not in r.json()["user"]
    assert client.get("/api/me", headers=ana).status_code == 401
    assert client.get("/api/me", headers=bruno).status_code == 200
    assert client.post("/api/auth/login", json={"username": "ana.nova", "password": PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "ana.nova", "password": NEW_PASSWORD}).status_code == 200


def test_role_change_preserves_admin_and_active_tickets(client):
    admin = login(client, "admin")
    tech = login(client, "tecnico")
    ana = login(client, "ana")
    users = {u["username"]: u for u in client.get("/api/users", headers=admin).json()}
    admin_payload = {"username": "admin", "name": "Administrador", "department": "TI", "role": "employee"}
    assert client.patch(f"/api/users/{users['admin']['id']}", headers=admin, json=admin_payload).status_code == 409
    base = f"/api/tickets/{new_ticket(client, ana)}"
    assert client.post(base+"/assign", headers=tech, json={}).status_code == 200
    endpoint = f"/api/users/{users['tecnico']['id']}"
    payload = {"username": "tecnico", "name": "Técnico", "department": "TI", "role": "employee"}
    assert client.patch(endpoint, headers=admin, json=payload).status_code == 409
    assert client.patch(base+"/assignment", headers=admin, json={"technician_id": None}).status_code == 200
    r = client.patch(endpoint, headers=admin, json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["sessions_revoked"] is True
    assert client.get("/api/me", headers=tech).status_code == 401
    assert client.get("/api/me", headers=login(client, "tecnico")).json()["role"] == "employee"
    assert client.get(base, headers=admin).json()["history"][1]["kind"] == "assigned"


def test_browser_cookie_session_and_csrf(client):
    headers = {"X-HelpDesk-Request": "1"}
    r = client.post("/api/auth/login", headers=headers, json={"username": "ana", "password": PASSWORD})
    assert r.status_code == 200, r.text
    assert "token" not in r.json()
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "max-age=28800" in cookie
    assert "secure" in cookie  # testserver is not an explicitly local HTTP origin
    session = client.cookies.get("helpdesk_session")
    # TestClient uses HTTP by default; use HTTPS for the secure cookie.
    url = "https://testserver"
    assert client.get(url+"/api/me").json()["username"] == "ana"
    payload = {"title":"Teste de sessão","description":"Teste de acesso ao sistema","category":"network","priority":"low"}
    assert client.post(url+"/api/tickets", json=payload).status_code == 403
    assert client.post(url+"/api/tickets", headers={**headers,"Sec-Fetch-Site":"cross-site"}, json=payload).status_code == 403
    assert client.post(url+"/api/tickets", headers=headers, json=payload).status_code == 201
    assert client.post(url+"/api/auth/logout", headers=headers).status_code == 204
    assert client.get(url+"/api/me").status_code == 401
    with client.app.state.sessions() as db:
        assert db.get(LoginSession, token_hash(session)) is None


def test_local_http_cookie(client):
    url = "http://127.0.0.1"
    r = client.post(url+"/api/auth/login", headers={"X-HelpDesk-Request":"1"},
                    json={"username":"ana","password":PASSWORD})
    assert r.status_code == 200
    assert "; Secure" not in r.headers["set-cookie"]
    assert client.get(url+"/api/me").json()["username"] == "ana"


def test_deactivate_and_reactivate_user(client):
    admin = login(client, "admin")
    tech = login(client, "tecnico")
    ana = login(client, "ana")
    users = {u["username"]: u for u in client.get("/api/users", headers=admin).json()}
    endpoint = f"/api/users/{users['tecnico']['id']}"
    base = f"/api/tickets/{new_ticket(client, ana)}"
    assert client.post(base+"/assign", headers=tech, json={}).status_code == 200
    assert client.delete(endpoint, headers=ana).status_code == 403
    assert client.delete(f"/api/users/{users['admin']['id']}", headers=admin).status_code == 409
    r = client.delete(endpoint, headers=admin)
    assert r.status_code == 200 and r.json()["released"] == 1, r.text
    assert client.get("/api/me", headers=tech).status_code == 401
    assert client.post("/api/auth/login", json={"username":"tecnico","password":PASSWORD}).status_code == 401
    detail = client.get(base, headers=admin).json()
    assert detail["status"] == "open" and detail["assignee_id"] is None
    assert detail["history"][-1]["kind"] == "unassigned"
    assert client.post(base+"/assign", headers=admin, json={"technician_id":users["tecnico"]["id"]}).status_code == 400
    assert client.post(endpoint+"/reactivate", headers=admin).status_code == 200
    assert client.get("/api/me", headers=tech).status_code == 401
    assert client.get("/api/me", headers=login(client,"tecnico")).status_code == 200


def test_notifications_are_scoped_and_read_per_user(client):
    admin = login(client, "admin")
    tech = login(client, "tecnico")
    ana = login(client, "ana")
    bruno = login(client, "bruno")
    base = f"/api/tickets/{new_ticket(client, ana)}"
    assert client.post(base+"/assign", headers=tech, json={}).status_code == 200
    assert client.post(base+"/comments", headers=ana, json={"message":"Ainda não funciona."}).status_code == 201
    assert client.get("/api/notifications", headers=ana).json()["unread"] == 0
    assert client.get("/api/notifications", headers=bruno).json()["items"] == []
    result = client.get("/api/notifications", headers=tech).json()
    assert result["unread"] == 1 and result["items"][0]["message"] == "Ainda não funciona."
    notification_id = result["items"][0]["id"]
    assert client.post(f"/api/notifications/{notification_id}/read", headers=tech).status_code == 204
    assert client.get("/api/notifications", headers=tech).json()["unread"] == 0
    assert client.get("/api/notifications", headers=admin).json()["unread"] == 1
    assert client.post("/api/notifications/read-all", headers=admin).status_code == 204
    assert client.get("/api/notifications", headers=admin).json()["unread"] == 0
    assert client.post(base+"/comments", headers=tech, json={"message":"Verificando."}).status_code == 201
    assert client.get("/api/notifications", headers=ana).json()["unread"] == 1
    assert client.get("/api/notifications", headers=admin).json()["unread"] == 1


def test_ticket_read_acknowledges_only_loaded_history(client):
    admin = login(client, "admin")
    tech = login(client, "tecnico")
    ana = login(client, "ana")
    bruno = login(client, "bruno")
    ticket = new_ticket(client, ana)
    other = new_ticket(client, ana)
    base = f"/api/tickets/{ticket}"
    other_base = f"/api/tickets/{other}"
    assert client.post(base+"/assign", headers=tech, json={}).status_code == 200
    assert client.post(base+"/comments", headers=ana, json={"message":"Primeira resposta"}).status_code == 201
    history = client.get(base, headers=admin).json()["history"]
    through = max(h["id"] for h in history)
    assert client.post(base+"/comments", headers=ana, json={"message":"Resposta posterior"}).status_code == 201
    assert client.post(other_base+"/comments", headers=ana, json={"message":"Outro chamado"}).status_code == 201
    endpoint = base+f"/notifications/read?through_id={through}"
    assert client.post(endpoint, headers=bruno).status_code == 404
    assert client.post(endpoint, headers=admin).status_code == 204
    assert client.post(endpoint, headers=admin).status_code == 204
    remaining = client.get("/api/notifications", headers=admin).json()
    assert remaining["unread"] == 2
    assert {n["message"] for n in remaining["items"] if n["unread"]} == {"Resposta posterior", "Outro chamado"}
    assert client.get("/api/notifications", headers=tech).json()["unread"] == 2
    latest = max(h["id"] for h in client.get(base, headers=admin).json()["history"])
    assert client.post(base+f"/notifications/read?through_id={latest}", headers=admin).status_code == 204
    assert client.get("/api/notifications", headers=admin).json()["unread"] == 1


def test_security_request_bounds(client):
    assert client.post("/api/auth/login", content=b"x" * (65536 + 1),
                       headers={"Content-Type": "application/json"}).status_code == 413
    response = client.post("/api/auth/login", data={"username": "ana", "password": PASSWORD})
    assert response.status_code == 422 and PASSWORD not in response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert client.get("/").headers["Cache-Control"] == "no-store"


def test_account_limit_survives_app_restart(tmp_path):
    from backend.db import LoginAttempt
    path = tmp_path / "limiter.sqlite3"
    with TestClient(create_app(path)) as first:
        with first.app.state.sessions() as db:
            db.add(User(username="ana", name="Ana", department="TI", role="employee",
                        password_hash=hash_password(PASSWORD)))
            db.commit()
        for _ in range(10):
            assert first.post("/api/auth/login", json={"username":"ana","password":"errada"}).status_code == 401
    with TestClient(create_app(path)) as second:
        assert second.post("/api/auth/login", json={"username":"ANA","password":PASSWORD}).status_code == 429
        with second.app.state.sessions() as db:
            attempt = db.get(LoginAttempt, token_hash("ana"))
            attempt.expires_at = 0
            db.commit()
        assert second.post("/api/auth/login", json={"username":"ana","password":PASSWORD}).status_code == 200


def test_admin_audit_is_private(client):
    admin = login(client, "admin")
    ana = login(client, "ana")
    assert client.get("/api/admin/audit").status_code == 401
    assert client.get("/api/admin/audit", headers=ana).status_code == 403
    payload = {"username":"auditado","name":"Auditado","department":"TI","role":"employee","password":PASSWORD}
    created = client.post("/api/users", headers=admin, json=payload)
    assert created.status_code == 201, created.text
    target = created.json()["id"]
    assert client.delete(f"/api/users/{target}", headers=admin).status_code == 200
    assert client.post(f"/api/users/{target}/reactivate", headers=admin).status_code == 200
    result = client.get("/api/admin/audit?limit=2", headers=admin)
    assert result.status_code == 200 and PASSWORD not in result.text
    assert [r["action"] for r in result.json()] == ["user_reactivated", "user_deactivated"]
    previous = result.json()[-1]["id"]
    page = client.get(f"/api/admin/audit?before_id={previous}", headers=admin).json()
    assert page[0]["action"] == "user_created"


def test_docs_explicit_opt_in(tmp_path):
    with TestClient(create_app(tmp_path / "docs.sqlite3", enable_docs=True)) as c:
        assert c.get("/docs").status_code == 200
        assert c.get("/openapi.json").status_code == 200


def test_ticket_pages_filters_and_dashboard(client):
    from backend.db import Ticket
    ana = login(client, "ana")
    bruno = login(client, "bruno")
    with client.app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.username == "ana"))
        db.add_all([Ticket(title=f"Item {i}", description="Teste de paginação",
                           category="hardware", priority="low", requester_id=owner.id)
                    for i in range(55)])
        db.commit()
    first = client.get("/api/tickets?limit=50", headers=ana).json()
    second = client.get("/api/tickets?limit=50&offset=50", headers=ana).json()
    assert len(first) == 50 and len(second) == 5
    assert first[-1]["id"] > second[0]["id"]
    assert client.get("/api/tickets?limit=101", headers=ana).status_code == 422
    assert len(client.get("/api/tickets?q=Item%2054", headers=ana).json()) == 1
    assert client.get("/api/tickets?q=Item%2054", headers=bruno).json() == []
    dashboard = client.get("/api/dashboard", headers=ana).json()
    assert dashboard["total"] == 55 and len(dashboard["recent"]) == 5
    assert len(client.get("/api/tickets/export.csv", headers=ana).text.splitlines()) == 56


def test_history_pages_keep_access_scope(client):
    from backend.db import History
    ana = login(client, "ana")
    bruno = login(client, "bruno")
    ticket_id = new_ticket(client, ana)
    base = f"/api/tickets/{ticket_id}"
    with client.app.state.sessions() as db:
        owner = db.scalar(select(User).where(User.username == "ana"))
        db.add_all([History(ticket_id=ticket_id, author_id=owner.id, kind="comment", message=f"Mensagem {i}")
                    for i in range(105)])
        db.commit()
    detail = client.get(base, headers=ana).json()
    assert len(detail["history"]) == 100 and detail["history_has_more"]
    before = detail["history"][0]["id"]
    page = client.get(base+f"/history?before_id={before}", headers=ana).json()
    assert len(page["items"]) == 6 and not page["has_more"]
    assert page["items"][-1]["id"] < before
    assert client.get(base+"/history", headers=bruno).status_code == 404
    assert client.get(base+"/history?limit=101", headers=ana).status_code == 422


def test_direct_admin_closure_requires_reason_and_preserves_history(client):
    admin = login(client, "admin")
    ana = login(client, "ana")
    tech = login(client, "tecnico")
    base = f"/api/tickets/{new_ticket(client, ana)}"
    status = base + "/status"
    payload = {"status": "closed", "reason": "Chamado duplicado.", "expected_status": "open"}
    assert client.patch(status, json=payload).status_code == 401
    assert client.patch(status, headers=ana, json=payload).status_code == 403
    assert client.patch(status, headers=tech, json=payload).status_code == 403
    assert client.patch(status, headers=admin, json={"status": "closed"}).status_code == 422
    assert client.patch(status, headers=admin, json={**payload, "reason": "   "}).status_code == 422
    assert client.patch(status, headers=admin, json={**payload, "reason": "a" * 1001}).status_code == 422
    assert client.patch(status, headers=admin, json={**payload, "expected_status": "resolved"}).status_code == 409
    assert client.get(base, headers=admin).json()["status"] == "open"
    result = client.patch(status, headers=admin, json=payload)
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "closed" and result.json()["assignee_id"] is None
    history = client.get(base, headers=ana).json()["history"]
    assert len(history) == 2 and history[-1]["author"] == "admin"
    assert history[-1]["message"] == "Status: Encerrado. Justificativa: Chamado duplicado."
    assert client.get(base, headers=tech).status_code == 404
    assert client.get("/api/tickets", headers=tech).json() == []
    assert client.patch(status, headers=admin, json=payload).status_code == 409


def test_admin_can_close_in_progress_but_technician_must_resolve(client):
    admin = login(client, "admin")
    ana = login(client, "ana")
    tech = login(client, "tecnico")
    base = f"/api/tickets/{new_ticket(client, ana)}"
    assert client.post(base+"/assign", headers=tech, json={}).status_code == 200
    payload = {"status":"closed", "reason":"Solicitação cancelada.", "expected_status":"in_progress"}
    assert client.patch(base+"/status", headers=tech, json=payload).status_code == 409
    assert client.patch(base+"/status", headers=admin, json={"status":"closed"}).status_code == 422
    assert client.patch(base+"/status", headers=admin, json=payload).status_code == 200
    assert client.get(base, headers=tech).json()["history"][-1]["message"].endswith("Solicitação cancelada.")
    other = f"/api/tickets/{new_ticket(client, ana)}"
    assert client.post(other+"/assign", headers=tech, json={}).status_code == 200
    assert client.patch(other+"/status", headers=tech, json={"status":"resolved"}).status_code == 200
    assert client.patch(other+"/status", headers=tech, json={"status":"closed"}).status_code == 200


def test_history_exposes_only_author_display_fields_and_current_role(client):
    ana = login(client, "ana")
    admin = login(client, "admin")
    tech = login(client, "tecnico")
    base = f"/api/tickets/{new_ticket(client, ana)}"
    assert client.post(base + "/assign", headers=tech, json={}).status_code == 200
    assert client.post(base + "/comments", headers=admin, json={"message": "<b>Texto literal</b>"}).status_code == 201
    entries = client.get(base, headers=ana).json()["history"]
    assert [item["author_role"] for item in entries] == ["employee", "technician", "admin"]
    assert entries[-1]["message"] == "<b>Texto literal</b>"
    assert all(set(item) == {"id", "author", "author_role", "kind", "message", "created_at"} for item in entries)
    paged = client.get(base + "/history?limit=2", headers=ana).json()
    assert paged["items"] == entries[-2:]
    bruno = login(client, "bruno")
    assert client.get(base + "/history", headers=bruno).status_code == 404
