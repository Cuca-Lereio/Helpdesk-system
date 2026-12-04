"""REST endpoints for the HelpDesk."""
import csv
import io
import secrets
import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.responses import Response, JSONResponse, StreamingResponse
from sqlalchemy import select, update, delete, or_, exists, func, literal, cast, String
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session, aliased

from .db import User, Ticket, History, LoginSession, DisabledUser, NotificationRead, LoginAttempt, AdminAudit, now
from .security import (hash_password, verify_password, token_hash, current_user,
                       admin_user, write_user, write_admin, get_db, session_token, SESSION_COOKIE, SESSION_SECONDS)
from .schemas import Login, UserCreate, UserUpdate, TicketCreate, Assignment, AssignmentChange, StatusChange, Comment

router = APIRouter(prefix="/api")
DUMMY_HASH = "00" * 16 + ":" + "00" * 32
STATUSES = ("open", "in_progress", "resolved", "closed")
TRANSITIONS = {"in_progress": {"resolved"}, "resolved": {"closed", "in_progress"},
               "closed": set(), "open": set()}


def user_data(user):
    return {k: getattr(user, k) for k in ("id", "username", "name", "department", "role")}


def scope(user):
    if user.role == "admin":
        return True
    if user.role == "technician":
        return or_(Ticket.requester_id == user.id, Ticket.assignee_id == user.id,
                   (Ticket.assignee_id.is_(None) & (Ticket.status == "open")))
    return Ticket.requester_id == user.id


def get_ticket(db, user, ticket_id):
    ticket = db.scalar(select(Ticket).where(Ticket.id == ticket_id, scope(user)))
    if not ticket:
        raise HTTPException(404, "Chamado não encontrado.")
    return ticket


def ticket_data(db, t):
    requester = db.get(User, t.requester_id)
    assignee = db.get(User, t.assignee_id) if t.assignee_id else None
    return {**{k: getattr(t, k) for k in ("id", "title", "description", "category",
              "priority", "status", "requester_id", "assignee_id", "created_at", "updated_at")},
            "requester": requester.name, "department": requester.department,
            "assignee": assignee.name if assignee else None}


def ticket_rows(user):
    requester = aliased(User)
    assignee = aliased(User)
    return (select(Ticket, requester.name, requester.department, assignee.name)
            .join(requester, requester.id == Ticket.requester_id)
            .outerjoin(assignee, assignee.id == Ticket.assignee_id)
            .where(scope(user)))


def row_data(row):
    t, requester, department, assignee = row
    return {**{k: getattr(t, k) for k in ("id", "title", "description", "category",
              "priority", "status", "requester_id", "assignee_id", "created_at", "updated_at")},
            "requester": requester, "department": department, "assignee": assignee}


def record(db, ticket_id, user, kind, message):
    db.add(History(ticket_id=ticket_id, author_id=user.id, kind=kind, message=message))


def can_manage(user, ticket):
    return user.role == "admin" or (user.role == "technician" and ticket.assignee_id == user.id)


class LoginLimiter:
    """Small per-process IP rate limiter for local/single-worker deployment."""
    def __init__(self, limit=10, window=60):
        self.limit = limit
        self.window = window
        self.attempts = defaultdict(deque)
        self.lock = Lock()

    def check(self, ip):
        now_time = time.monotonic()
        with self.lock:
            for key in list(self.attempts):
                q = self.attempts[key]
                while q and now_time - q[0] >= self.window:
                    q.popleft()
                if not q:
                    del self.attempts[key]
            if ip not in self.attempts and len(self.attempts) >= 4096:
                raise HTTPException(429, "Tente novamente em instantes.")
            q = self.attempts[ip]
            if len(q) >= self.limit:
                raise HTTPException(429, "Muitas solicitações. Aguarde um minuto.", headers={"Retry-After": str(self.window)})
            q.append(now_time)


def limit_account(db, username):
    # Fixed window shared by all app processes using this SQLite database.
    timestamp = int(time.time())
    db.execute(delete(LoginAttempt).where(LoginAttempt.expires_at <= timestamp))
    key = token_hash(username.lower())
    result = db.execute(sqlite_insert(LoginAttempt).values(
        account_hash=key, attempts=1, expires_at=timestamp + 300
    ).on_conflict_do_update(
        index_elements=[LoginAttempt.account_hash],
        set_={"attempts": LoginAttempt.attempts + 1},
        where=LoginAttempt.attempts < 10))
    db.commit()
    if result.rowcount != 1:
        raise HTTPException(429, "Muitas tentativas. Tente novamente em alguns minutos.",
                            headers={"Retry-After": "300"})


def audit(db, actor, target, action):
    db.add(AdminAudit(actor_id=actor.id, target_id=target.id, action=action))


@router.post("/auth/login")
def login(payload: Login, request: Request, db: Session = Depends(get_db)):
    request.app.state.limiter.check(request.client.host if request.client else "local")
    limit_account(db, payload.username)
    user = db.scalar(select(User).where(User.username == payload.username.lower()))
    verified_hash = user.password_hash if user else DUMMY_HASH
    valid = verify_password(payload.password, verified_hash)
    if not user or not valid:
        raise HTTPException(401, "Usuário ou senha incorretos.")
    browser = request.headers.get("X-HelpDesk-Request") == "1"
    if browser and request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise HTTPException(403, "Origem da solicitação não autorizada.")
    token = secrets.token_urlsafe(32)
    timestamp = int(time.time())
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= timestamp))
    db.refresh(user)
    if user.password_hash != verified_hash or user.username != payload.username.lower() or db.get(DisabledUser, user.id) is not None:
        raise HTTPException(401, "Usuário ou senha incorretos.")
    db.add(LoginSession(token_hash=token_hash(token), user_id=user.id, expires_at=timestamp + SESSION_SECONDS))
    db.commit()
    if not browser:
        return {"token": token, "user": user_data(user)}
    response = JSONResponse({"user": user_data(user)})
    # Only the explicitly local HTTP origin may use a non-Secure cookie.
    local_http = request.url.scheme == "http" and request.url.hostname in ("127.0.0.1", "localhost", "::1")
    response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        secure=not local_http, samesite="strict", path="/api")
    return response


@router.post("/auth/logout", status_code=204)
def logout(token: str | None = Depends(session_token),
           db: Session = Depends(get_db), user: User = Depends(write_user)):
    db.execute(delete(LoginSession).where(LoginSession.token_hash == token_hash(token)))
    db.commit()
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/api", httponly=True, samesite="strict")
    return response


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_data(user)


@router.get("/users")
def users(db: Session = Depends(get_db), user: User = Depends(admin_user)):
    disabled = set(db.scalars(select(DisabledUser.user_id)))
    return [{**user_data(u), "active": u.id not in disabled} for u in db.scalars(select(User).order_by(User.name))]


@router.post("/users", status_code=201)
def create_user(payload: UserCreate, db: Session = Depends(get_db), user: User = Depends(write_admin)):
    new = User(username=payload.username.lower(), name=payload.name, department=payload.department,
               role=payload.role, password_hash=hash_password(payload.password))
    db.add(new)
    try:
        db.flush()
        audit(db, user, new, "user_created")
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Nome de usuário já utilizado.") from None
    return user_data(new)


@router.patch("/users/{user_id}")
def edit_user(user_id: int, payload: UserUpdate, db: Session = Depends(get_db),
              user: User = Depends(write_admin)):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "Usuário não encontrado.")
    if target.id == user.id and payload.role != target.role:
        raise HTTPException(409, "Você não pode alterar seu próprio perfil de acesso.")
    old_role = target.role
    username = payload.username.lower()
    revoke = (username != target.username or payload.role != old_role or payload.password is not None)
    changes = {"username": username, "name": payload.name, "department": payload.department,
               "role": payload.role}
    if payload.password is not None:
        changes["password_hash"] = hash_password(payload.password)
    actor = aliased(User)
    conditions = [User.id == user_id, User.role == old_role,
                  exists(select(actor.id).where(actor.id == user.id, actor.role == "admin")),
                  ~exists(select(DisabledUser.user_id).where(DisabledUser.user_id == user.id))]
    if old_role == "technician" and payload.role != "technician":
        conditions.append(~exists(select(Ticket.id).where(
            Ticket.assignee_id == user_id, Ticket.status != "closed")))
    try:
        changed = db.execute(update(User).where(*conditions).values(**changes)
                             .execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "Não foi possível alterar o perfil. Remova ou transfira os chamados não encerrados e tente novamente.")
        if revoke:
            db.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
        audit(db, user, target, "user_access_changed" if revoke else "user_profile_updated")
        db.commit()
        db.refresh(target)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Nome de usuário já utilizado.") from None
    return {"user": user_data(target), "sessions_revoked": revoke}


@router.delete("/users/{user_id}")
def deactivate_user(user_id: int, db: Session = Depends(get_db), user: User = Depends(write_admin)):
    if user_id == user.id:
        raise HTTPException(409, "Você não pode desativar sua própria conta.")
    # Acquire the SQLite writer lock and recheck the acting administrator.
    locked = db.execute(update(User).where(User.id == user.id, User.role == "admin",
        ~exists(select(DisabledUser.user_id).where(DisabledUser.user_id == user.id)))
        .values(role="admin"))
    if locked.rowcount != 1:
        raise HTTPException(403, "Acesso restrito à administração.")
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(404, "Usuário não encontrado.")
    if db.get(DisabledUser, user_id) is not None:
        raise HTTPException(409, "Usuário já desativado.")
    db.add(DisabledUser(user_id=user_id))
    db.execute(delete(LoginSession).where(LoginSession.user_id == user_id))
    assigned = list(db.scalars(select(Ticket).where(
        Ticket.assignee_id == user_id, Ticket.status != "closed")))
    for t in assigned:
        t.assignee_id = None
        t.status = "open"
        t.updated_at = now()
        record(db, t.id, user, "unassigned", "Responsável desativado: " + target.name + ". Chamado devolvido à fila de abertos.")
    audit(db, user, target, "user_deactivated")
    db.commit()
    return {"released": len(assigned)}


@router.post("/users/{user_id}/reactivate")
def reactivate_user(user_id: int, db: Session = Depends(get_db), user: User = Depends(write_admin)):
    locked = db.execute(update(User).where(User.id == user.id, User.role == "admin",
        ~exists(select(DisabledUser.user_id).where(DisabledUser.user_id == user.id)))
        .values(role="admin"))
    if locked.rowcount != 1:
        raise HTTPException(403, "Acesso restrito à administração.")
    disabled = db.get(DisabledUser, user_id)
    if disabled is None:
        raise HTTPException(404, "Conta desativada não encontrada.")
    db.delete(disabled)
    audit(db, user, db.get(User, user_id), "user_reactivated")
    db.commit()
    return {"message": "Usuário reativado."}


@router.get("/admin/audit")
def admin_audit(before_id: int | None = Query(default=None, gt=0),
                limit: int = Query(default=50, ge=1, le=100),
                db: Session = Depends(get_db), user: User = Depends(admin_user)):
    stmt = select(AdminAudit)
    if before_id is not None:
        stmt = stmt.where(AdminAudit.id < before_id)
    return [{k: getattr(entry, k) for k in ("id", "actor_id", "target_id", "action", "created_at")}
            for entry in db.scalars(stmt.order_by(AdminAudit.id.desc()).limit(limit))]


def notification_scope(user):
    # Only comments from someone else, on tickets currently relevant to this user.
    if user.role == "admin":
        return True
    if user.role == "technician":
        return or_(Ticket.requester_id == user.id, Ticket.assignee_id == user.id)
    return Ticket.requester_id == user.id


def notification_conditions(user):
    return (History.kind == "comment", History.author_id != user.id, notification_scope(user))


def unread_condition(user):
    return ~exists(select(NotificationRead.history_id).where(
        NotificationRead.user_id == user.id, NotificationRead.history_id == History.id))


@router.get("/notifications")
def notifications(db: Session = Depends(get_db), user: User = Depends(current_user)):
    conditions = notification_conditions(user)
    unread = db.scalar(select(func.count(History.id)).join(Ticket, Ticket.id == History.ticket_id)
                       .where(*conditions, unread_condition(user)))
    rows = db.execute(select(History, Ticket.title, User.name, unread_condition(user).label("unread"))
                      .join(Ticket, Ticket.id == History.ticket_id).join(User, User.id == History.author_id)
                      .where(*conditions).order_by(History.id.desc()).limit(50))
    return {"unread": unread, "items": [
        {"id": h.id, "ticket_id": h.ticket_id, "title": title, "author": author,
         "message": h.message[:200], "created_at": h.created_at, "unread": is_unread}
        for h, title, author, is_unread in rows]}


@router.post("/notifications/read-all", status_code=204)
def read_notifications(db: Session = Depends(get_db), user: User = Depends(write_user)):
    rows = select(literal(user.id), History.id).join(Ticket, Ticket.id == History.ticket_id).where(
        *notification_conditions(user), unread_condition(user))
    db.execute(sqlite_insert(NotificationRead).from_select(["user_id", "history_id"], rows)
               .on_conflict_do_nothing())
    db.commit()
    return Response(status_code=204)


@router.post("/notifications/{history_id}/read", status_code=204)
def read_notification(history_id: int, db: Session = Depends(get_db), user: User = Depends(write_user)):
    rows = select(literal(user.id), History.id).join(Ticket, Ticket.id == History.ticket_id).where(
        History.id == history_id, *notification_conditions(user))
    db.execute(sqlite_insert(NotificationRead).from_select(["user_id", "history_id"], rows)
               .on_conflict_do_nothing())
    db.commit()
    return Response(status_code=204)


@router.post("/tickets/{ticket_id}/notifications/read", status_code=204)
def read_ticket_notifications(ticket_id: int, through_id: int, db: Session = Depends(get_db),
                              user: User = Depends(write_user)):
    get_ticket(db, user, ticket_id)
    # Acknowledge only history already fetched by this browser, not later replies.
    rows = select(literal(user.id), History.id).join(Ticket, Ticket.id == History.ticket_id).where(
        History.ticket_id == ticket_id, History.id <= through_id,
        *notification_conditions(user), unread_condition(user))
    db.execute(sqlite_insert(NotificationRead).from_select(["user_id", "history_id"], rows)
               .on_conflict_do_nothing())
    db.commit()
    return Response(status_code=204)


@router.get("/tickets")
def tickets(status: str | None = Query(default=None, max_length=20),
            priority: str | None = Query(default=None, max_length=20),
            q: str | None = Query(default=None, max_length=120),
            limit: int = Query(default=100, ge=1, le=100),
            offset: int = Query(default=0, ge=0, le=1000000),
            db: Session = Depends(get_db), user: User = Depends(current_user)):
    stmt = ticket_rows(user)
    if status:
        stmt = stmt.where(Ticket.status == status)
    if priority:
        stmt = stmt.where(Ticket.priority == priority)
    if q and q.strip():
        term = q.strip().lower()
        stmt = stmt.where(or_(func.lower(Ticket.title).contains(term, autoescape=True),
                              cast(Ticket.id, String).contains(term, autoescape=True)))
    return [row_data(row) for row in db.execute(stmt.order_by(Ticket.id.desc()).limit(limit).offset(offset))]


@router.post("/tickets", status_code=201)
def create_ticket(payload: TicketCreate, db: Session = Depends(get_db), user: User = Depends(write_user)):
    t = Ticket(**payload.model_dump(), requester_id=user.id, status="open")
    db.add(t)
    db.flush()
    record(db, t.id, user, "created", "Chamado aberto.")
    db.commit()
    return ticket_data(db, t)


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), user: User = Depends(current_user)):
    counts = dict.fromkeys(STATUSES, 0)
    categories = dict.fromkeys(("software", "hardware", "network", "access", "other"), 0)
    stmt = (select(Ticket.status, Ticket.category, func.count(Ticket.id))
            .where(scope(user)).group_by(Ticket.status, Ticket.category))
    for status, category, amount in db.execute(stmt):
        counts[status] += amount
        categories[category] += amount
    recent = [row_data(row) for row in db.execute(ticket_rows(user).order_by(Ticket.id.desc()).limit(5))]
    return {"counts": counts, "categories": categories, "total": sum(counts.values()), "recent": recent}


def csv_cell(value):
    # Prevent spreadsheet formulas from being evaluated when opening the export.
    value = "" if value is None else str(value)
    if value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


@router.get("/tickets/export.csv")
def export_tickets(request: Request, user: User = Depends(current_user)):
    # A separate session belongs to the streaming generator, not the request dependency.
    stmt = ticket_rows(user).order_by(Ticket.id).execution_options(yield_per=100)
    sessions = request.app.state.sessions

    def generate():
        output = io.StringIO()
        writer = csv.writer(output, delimiter=";")

        def line(values):
            output.seek(0)
            output.truncate()
            writer.writerow(values)
            return output.getvalue()

        yield "\ufeff" + line(["ID", "Título", "Categoria", "Prioridade", "Status", "Solicitante", "Setor", "Técnico", "Abertura"])
        with sessions() as db:
            for result in db.execute(stmt):
                row = row_data(result)
                yield line([csv_cell(row[k]) for k in ("id", "title", "category", "priority", "status",
                           "requester", "department", "assignee", "created_at")])

    return StreamingResponse(generate(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="chamados.csv"'})


def history_page(db, ticket_id, before_id=None, limit=100):
    stmt = (select(History, User.name, User.role).join(User, User.id == History.author_id)
            .where(History.ticket_id == ticket_id))
    if before_id is not None:
        stmt = stmt.where(History.id < before_id)
    rows = list(db.execute(stmt.order_by(History.id.desc()).limit(limit + 1)))
    return {"items": [{"id": h.id, "author": author, "author_role": role, "kind": h.kind,
                       "message": h.message, "created_at": h.created_at}
                      for h, author, role in reversed(rows[:limit])],
            "has_more": len(rows) > limit}


@router.get("/tickets/{ticket_id}")
def detail(ticket_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    t = get_ticket(db, user, ticket_id)
    result = ticket_data(db, t)
    page = history_page(db, t.id)
    result["history"] = page["items"]
    result["history_has_more"] = page["has_more"]
    return result


@router.get("/tickets/{ticket_id}/history")
def ticket_history(ticket_id: int, before_id: int | None = Query(default=None, gt=0),
                   limit: int = Query(default=100, ge=1, le=100),
                   db: Session = Depends(get_db), user: User = Depends(current_user)):
    t = get_ticket(db, user, ticket_id)
    return history_page(db, t.id, before_id, limit)


@router.post("/tickets/{ticket_id}/assign")
def assign(ticket_id: int, payload: Assignment, db: Session = Depends(get_db), user: User = Depends(write_user)):
    if user.role not in ("admin", "technician"):
        raise HTTPException(403, "Somente a equipe técnica pode assumir chamados.")
    t = get_ticket(db, user, ticket_id)
    if user.role == "technician" and payload.technician_id not in (None, user.id):
        raise HTTPException(403, "Você só pode assumir chamados para si.")
    target_id = payload.technician_id if user.role == "admin" else user.id
    target = db.get(User, target_id) if target_id else None
    if not target or target.role != "technician" or db.get(DisabledUser, target.id) is not None:
        raise HTTPException(400, "Selecione um técnico válido.")
    changed = db.execute(update(Ticket).where(Ticket.id == t.id, Ticket.status == "open",
                         Ticket.assignee_id.is_(None), exists(select(User.id).where(User.id == target.id, User.role == "technician")), ~exists(select(DisabledUser.user_id).where(DisabledUser.user_id == target.id))).values(assignee_id=target.id,
                         status="in_progress", updated_at=now()))
    if changed.rowcount != 1:
        raise HTTPException(409, "O chamado já foi atribuído ou não está aberto.")
    record(db, t.id, user, "assigned", "Atendimento atribuído a " + target.name + ".")
    db.commit()
    db.refresh(t)
    return ticket_data(db, t)


@router.patch("/tickets/{ticket_id}/assignment")
def change_assignment(ticket_id: int, payload: AssignmentChange,
                      db: Session = Depends(get_db), user: User = Depends(write_admin)):
    t = get_ticket(db, user, ticket_id)
    if t.status == "closed":
        raise HTTPException(409, "Chamados encerrados não podem ser reatribuídos.")
    previous = t.assignee_id
    if previous == payload.technician_id:
        raise HTTPException(409, "O responsável permanece o mesmo.")
    former = db.get(User, previous) if previous else None
    target = db.get(User, payload.technician_id) if payload.technician_id else None
    if payload.technician_id is not None and (not target or target.role != "technician" or db.get(DisabledUser, target.id) is not None):
        raise HTTPException(400, "Selecione um técnico válido.")
    # Removing the assignee returns the ticket to the open queue.
    # Transferring preserves the current status except when assigning an open ticket.
    next_status = "open" if target is None else ("in_progress" if t.status == "open" else t.status)
    conditions = [Ticket.id == t.id, Ticket.status == t.status, Ticket.assignee_id == previous]
    if target:
        conditions.append(exists(select(User.id).where(User.id == target.id, User.role == "technician")))
        conditions.append(~exists(select(DisabledUser.user_id).where(DisabledUser.user_id == target.id)))
    changed = db.execute(update(Ticket).where(*conditions)
                         .values(assignee_id=target.id if target else None, status=next_status, updated_at=now()))
    if changed.rowcount != 1:
        raise HTTPException(409, "O chamado foi atualizado. Tente novamente.")
    if target is None:
        message = "Responsável removido: " + former.name + ". Chamado devolvido à fila de abertos."
        kind = "unassigned"
    elif former is None:
        message = "Atendimento atribuído a " + target.name + "."
        kind = "assigned"
    else:
        message = "Responsável alterado de " + former.name + " para " + target.name + "."
        kind = "reassigned"
    record(db, t.id, user, kind, message)
    db.commit()
    db.refresh(t)
    return ticket_data(db, t)


@router.patch("/tickets/{ticket_id}/status")
def change_status(ticket_id: int, payload: StatusChange, db: Session = Depends(get_db),
                  user: User = Depends(write_user)):
    t = get_ticket(db, user, ticket_id)
    if not can_manage(user, t):
        raise HTTPException(403, "Sem permissão para alterar o status.")
    previous = t.status
    if payload.expected_status is not None and payload.expected_status != previous:
        raise HTTPException(409, "O chamado foi atualizado. Recarregue antes de continuar.")
    administrative_close = (user.role == "admin" and payload.status == "closed"
                            and previous in ("open", "in_progress"))
    if not administrative_close and payload.status not in TRANSITIONS[previous]:
        raise HTTPException(409, "Transição de status inválida.")
    if administrative_close and not payload.reason:
        raise HTTPException(422, "Informe a justificativa do encerramento.")
    if payload.reason is not None and payload.status != "closed":
        raise HTTPException(422, "A justificativa é exclusiva do encerramento.")
    changed = db.execute(update(Ticket).where(Ticket.id == t.id, Ticket.status == previous,
                         Ticket.assignee_id == t.assignee_id)
                         .values(status=payload.status, updated_at=now()))
    if changed.rowcount != 1:
        raise HTTPException(409, "O chamado foi atualizado. Recarregue.")
    labels = {"in_progress": "Em atendimento", "resolved": "Resolvido", "closed": "Encerrado"}
    message = "Status: " + labels[payload.status] + "."
    if payload.reason:
        message += " Justificativa: " + payload.reason
    record(db, t.id, user, "status", message)
    db.commit()
    db.refresh(t)
    return ticket_data(db, t)


@router.post("/tickets/{ticket_id}/comments", status_code=201)
def comment(ticket_id: int, payload: Comment, db: Session = Depends(get_db),
            user: User = Depends(write_user)):
    t = get_ticket(db, user, ticket_id)
    if t.requester_id != user.id and not can_manage(user, t):
        raise HTTPException(403, "Sem permissão para comentar neste chamado.")
    if t.status == "closed":
        raise HTTPException(409, "Chamado encerrado.")
    changed = db.execute(update(Ticket).where(Ticket.id == t.id, Ticket.status != "closed",
                         Ticket.assignee_id == t.assignee_id)
                         .values(updated_at=now()))
    if changed.rowcount != 1:
        raise HTTPException(409, "O chamado foi atualizado ou encerrado. Tente novamente.")
    record(db, t.id, user, "comment", payload.message)
    db.commit()
    return {"message": "Comentário registrado."}
