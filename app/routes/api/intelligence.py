"""Predictive-intelligence and AI Copilot endpoints."""
from __future__ import annotations

from flask import request
from flask_login import current_user

from ...security.guards import api_permission, rate_limit
from ...services import copilot_service as cs
from ...services import ml_service as ml
from ...services import tasks
from ...utilities.http import body_json, ok, v_num, v_str
from . import api_bp, want_sync


@api_bp.get("/ml/catalog")
@api_permission("ml:read")
def ml_catalog():
    """Tasks, algorithms (with availability), symbols, datasets and scikit-learn status."""
    return ok(ml.catalog())


@api_bp.post("/ml/train")
@api_permission("ml:train")
@rate_limit("train", 10)
def ml_train():
    """Train a model: {task, algorithm, symbol | dataset, horizon, lgd, ccf}. Runs as a background task."""
    b = body_json()
    return ok(tasks.submit("ml_train", ml.train, current_user, b, user=current_user, sync=want_sync()), 202)


@api_bp.get("/ml/models")
@api_permission("ml:read")
def ml_models():
    """Model registry (?task=&status=)."""
    return ok(ml.list_models(request.args.get("task"), request.args.get("status")))


@api_bp.get("/ml/models/<int:mid>")
@api_permission("ml:read")
def ml_model(mid):
    """Model card: metrics, baselines, walk-forward results, importance, limitations, predictions."""
    return ok(ml.get_model(mid))


@api_bp.patch("/ml/models/<int:mid>")
@api_permission("ml:train")
def ml_model_status(mid):
    """Activate or archive a model version: {status}."""
    return ok(ml.set_status(mid, v_str(body_json(), "status", True, choices=("active", "archived"))))


@api_bp.post("/ml/models/<int:mid>/predict")
@api_permission("ml:train")
def ml_predict(mid):
    """Run a stored price model on the newest data and store the prediction."""
    return ok(ml.predict_latest(mid), 201)


@api_bp.get("/ml/models/<int:mid>/drift")
@api_permission("ml:read")
def ml_drift(mid):
    """Feature drift (PSI) between the training window and recent data."""
    return ok(ml.drift(mid))


@api_bp.get("/ml/predictions")
@api_permission("ml:read")
def ml_predictions():
    """Prediction history (?subject=)."""
    return ok(ml.list_predictions(request.args.get("subject"), int(v_num(request.args, "limit", default=100, lo=1, hi=500,
                                                                           integer=True))))


@api_bp.post("/ml/monitoring/refresh")
@api_permission("ml:read")
def ml_monitoring():
    """Fill realised outcomes for matured predictions and summarise live accuracy."""
    return ok(ml.refresh_monitoring())


# ------------------------------------------------------------------ copilot
@api_bp.get("/copilot/status")
@api_permission("copilot:use")
def copilot_status():
    """Whether the Copilot is configured (never returns the key)."""
    return ok(cs.status())


@api_bp.post("/copilot/chat")
@api_permission("copilot:use")
@rate_limit("copilot", 20)
def copilot_chat():
    """Ask the Copilot: {message, conversation_id}. Uses server-side Anthropic API calls and allowlisted tools."""
    b = body_json()
    return ok(cs.chat(current_user, b.get("message", ""), b.get("conversation_id")))


@api_bp.get("/copilot/conversations")
@api_permission("copilot:use")
def copilot_conversations():
    """The user's conversations."""
    return ok(cs.list_conversations(current_user))


@api_bp.get("/copilot/conversations/<int:cid>")
@api_permission("copilot:use")
def copilot_conversation(cid):
    """Conversation with messages, tool calls, citations and usage."""
    return ok(cs.get_conversation(cid, current_user))


@api_bp.delete("/copilot/conversations/<int:cid>")
@api_permission("copilot:use")
def copilot_delete(cid):
    """Delete a conversation."""
    cs.delete_conversation(cid, current_user)
    return ok({"deleted": cid})
