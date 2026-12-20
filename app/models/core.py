"""Platform models: users, roles, audit trail, settings, reports, AI conversations."""
from __future__ import annotations

from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from ..extensions import db


def utcnow() -> datetime:
    """Naive UTC timestamp (all timestamps are stored in UTC)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Role(db.Model):
    __tablename__ = "roles"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(40), unique=True, nullable=False)
    label = db.Column(db.String(80), nullable=False)
    description = db.Column(db.String(255))


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120))
    email = db.Column(db.String(255), unique=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey("roles.id"), nullable=False)
    active = db.Column(db.Boolean, default=True, nullable=False)
    failed_logins = db.Column(db.Integer, default=0, nullable=False)
    locked_until = db.Column(db.DateTime)
    last_login_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    role = db.relationship("Role", lazy="joined")

    @property
    def is_active(self) -> bool:  # Flask-Login hook
        return bool(self.active)

    @property
    def role_name(self) -> str:
        return self.role.name if self.role else "viewer"

    def set_password(self, password: str) -> None:
        # Werkzeug 3 defaults to scrypt with a random per-password salt.
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def has_permission(self, permission: str) -> bool:
        from ..security.rbac import role_has_permission

        return role_has_permission(self.role_name, permission)


class AuditEvent(db.Model):
    __tablename__ = "audit_events"
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    username = db.Column(db.String(64))
    action = db.Column(db.String(80), nullable=False, index=True)
    object_type = db.Column(db.String(60))
    object_id = db.Column(db.String(64))
    outcome = db.Column(db.String(20), default="success", nullable=False)
    ip_address = db.Column(db.String(64))
    details = db.Column(db.JSON)


class AppSetting(db.Model):
    __tablename__ = "app_settings"
    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.JSON)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    updated_by = db.Column(db.Integer, db.ForeignKey("users.id"))


class ReportArtifact(db.Model):
    __tablename__ = "report_artifacts"
    id = db.Column(db.Integer, primary_key=True)
    report_type = db.Column(db.String(60), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    file_format = db.Column(db.String(10), nullable=False)
    file_name = db.Column(db.String(200), nullable=False, unique=True)
    size_bytes = db.Column(db.Integer)
    sha256 = db.Column(db.String(64))
    parameters = db.Column(db.JSON)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)


class Conversation(db.Model):
    __tablename__ = "ai_conversations"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False, default="New conversation")
    model = db.Column(db.String(80))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    messages = db.relationship(
        "ConversationMessage", backref="conversation", cascade="all, delete-orphan",
        order_by="ConversationMessage.id", lazy="select",
    )


class ConversationMessage(db.Model):
    __tablename__ = "ai_conversation_messages"
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("ai_conversations.id"), nullable=False, index=True)
    role = db.Column(db.String(20), nullable=False)  # user | assistant | error
    content = db.Column(db.Text, nullable=False)
    tool_calls = db.Column(db.JSON)   # [{name, input, ok, source, as_of, page}]
    citations = db.Column(db.JSON)
    usage = db.Column(db.JSON)        # token usage reported by the API
    model = db.Column(db.String(80))
    stop_reason = db.Column(db.String(40))
    latency_ms = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
