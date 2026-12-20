"""Financial-crime models: customers, accounts, transactions, alerts, cases, screening."""
from __future__ import annotations

from ..extensions import db
from .core import utcnow


class Customer(db.Model):
    __tablename__ = "customers"
    __table_args__ = (db.UniqueConstraint("source_id", "external_ref", name="uq_customers_source_ref"),)
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"), nullable=False)
    external_ref = db.Column(db.String(60), nullable=False)
    name = db.Column(db.String(200), nullable=False)
    entity_type = db.Column(db.String(20), nullable=False, default="individual")  # individual | business
    country = db.Column(db.String(2))
    industry = db.Column(db.String(80))
    onboarding_date = db.Column(db.Date)
    declared_monthly_volume = db.Column(db.Float)
    pep = db.Column(db.Boolean, default=False, nullable=False)
    kyc_risk = db.Column(db.String(10), default="low", nullable=False)
    risk_score = db.Column(db.Float)
    risk_category = db.Column(db.String(12))
    risk_components = db.Column(db.JSON)
    last_scored_at = db.Column(db.DateTime)
    is_synthetic = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    accounts = db.relationship("Account", backref="customer", lazy="select")


class Account(db.Model):
    __tablename__ = "accounts"
    __table_args__ = (db.UniqueConstraint("source_id", "account_ref", name="uq_accounts_source_ref"),)
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), index=True)
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"), nullable=False)
    account_ref = db.Column(db.String(60), nullable=False)
    account_type = db.Column(db.String(30))
    currency = db.Column(db.String(8), default="USD")
    country = db.Column(db.String(2))
    opened_date = db.Column(db.Date)
    status = db.Column(db.String(20), default="active")
    is_synthetic = db.Column(db.Boolean, default=False, nullable=False)


class Transaction(db.Model):
    __tablename__ = "transactions"
    __table_args__ = (
        db.UniqueConstraint("source_id", "external_id", name="uq_transactions_source_ext"),
        db.Index("ix_tx_from_time", "from_account_id", "timestamp"),
        db.Index("ix_tx_to_time", "to_account_id", "timestamp"),
        db.Index("ix_tx_dataset_time", "dataset_key", "timestamp"),
    )
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"), nullable=False)
    dataset_key = db.Column(db.String(40), nullable=False)
    external_id = db.Column(db.String(64), nullable=False)
    timestamp = db.Column(db.DateTime, nullable=False)
    from_account_id = db.Column(db.Integer, db.ForeignKey("accounts.id"))
    to_account_id = db.Column(db.Integer, db.ForeignKey("accounts.id"))
    amount = db.Column(db.Float, nullable=False)
    currency = db.Column(db.String(8), default="USD")
    channel = db.Column(db.String(30))
    merchant_category = db.Column(db.String(60))
    counterparty_name = db.Column(db.String(200))
    counterparty_country = db.Column(db.String(2))
    origin_country = db.Column(db.String(2))
    description = db.Column(db.String(255))
    features = db.Column(db.JSON)          # dataset-specific numeric features (e.g. ULB V1..V28)
    label = db.Column(db.Integer)          # ground-truth label when the dataset provides one
    label_kind = db.Column(db.String(20))  # fraud | laundering
    typology = db.Column(db.String(40))    # injected typology (synthetic data) or dataset label name
    is_synthetic = db.Column(db.Boolean, default=False, nullable=False)
    ingestion_job_id = db.Column(db.Integer, db.ForeignKey("ingestion_jobs.id"))
    from_account = db.relationship("Account", foreign_keys=[from_account_id])
    to_account = db.relationship("Account", foreign_keys=[to_account_id])


class DetectionRun(db.Model):
    __tablename__ = "detection_runs"
    id = db.Column(db.Integer, primary_key=True)
    run_type = db.Column(db.String(20), nullable=False, index=True)  # fraud | aml | screening
    dataset_key = db.Column(db.String(40))
    started_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    finished_at = db.Column(db.DateTime)
    status = db.Column(db.String(20), default="running", nullable=False)
    parameters = db.Column(db.JSON)
    stats = db.Column(db.JSON)
    message = db.Column(db.Text)
    triggered_by = db.Column(db.Integer, db.ForeignKey("users.id"))


class FraudAlert(db.Model):
    __tablename__ = "fraud_alerts"
    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(db.Integer, db.ForeignKey("transactions.id"), nullable=False, unique=True)
    run_id = db.Column(db.Integer, db.ForeignKey("detection_runs.id"), index=True)
    score = db.Column(db.Float, nullable=False)
    priority = db.Column(db.String(10), nullable=False, index=True)
    rule_points = db.Column(db.Float)
    anomaly_score = db.Column(db.Float)
    model_probability = db.Column(db.Float)
    model_version_id = db.Column(db.Integer, db.ForeignKey("model_versions.id"))
    detection_methods = db.Column(db.JSON)
    indicators = db.Column(db.JSON)
    explanation = db.Column(db.Text)
    status = db.Column(db.String(30), default="new", nullable=False, index=True)
    assigned_to = db.Column(db.Integer, db.ForeignKey("users.id"))
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    review_note = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    transaction = db.relationship("Transaction")


class AMLAlert(db.Model):
    __tablename__ = "aml_alerts"
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("detection_runs.id"), index=True)
    rule_code = db.Column(db.String(30), nullable=False, index=True)
    rule_name = db.Column(db.String(120), nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), index=True)
    account_id = db.Column(db.Integer, db.ForeignKey("accounts.id"), index=True)
    score = db.Column(db.Float, nullable=False)
    priority = db.Column(db.String(10), nullable=False, index=True)
    window_start = db.Column(db.DateTime)
    window_end = db.Column(db.DateTime)
    total_amount = db.Column(db.Float)
    transaction_count = db.Column(db.Integer)
    transaction_ids = db.Column(db.JSON)
    evidence = db.Column(db.JSON)
    explanation = db.Column(db.Text)
    status = db.Column(db.String(30), default="new", nullable=False, index=True)
    dedupe_key = db.Column(db.String(160), unique=True, nullable=False)
    assigned_to = db.Column(db.Integer, db.ForeignKey("users.id"))
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    review_note = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    customer = db.relationship("Customer")
    account = db.relationship("Account")


class InvestigationCase(db.Model):
    __tablename__ = "investigation_cases"
    id = db.Column(db.Integer, primary_key=True)
    case_ref = db.Column(db.String(30), unique=True, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    case_type = db.Column(db.String(20), nullable=False)  # fraud | aml | sanctions | other
    priority = db.Column(db.String(10), nullable=False, default="medium")
    status = db.Column(db.String(20), nullable=False, default="open", index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"))
    assigned_to = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    summary = db.Column(db.Text)
    decision = db.Column(db.String(40))
    decision_rationale = db.Column(db.Text)
    decided_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    decided_at = db.Column(db.DateTime)
    due_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    closed_at = db.Column(db.DateTime)
    customer = db.relationship("Customer")
    assignee = db.relationship("User", foreign_keys=[assigned_to])
    notes = db.relationship("CaseNote", backref="case", cascade="all, delete-orphan", order_by="CaseNote.id")
    links = db.relationship("CaseLink", backref="case", cascade="all, delete-orphan", order_by="CaseLink.id")
    events = db.relationship("CaseEvent", backref="case", cascade="all, delete-orphan", order_by="CaseEvent.id")


class CaseNote(db.Model):
    __tablename__ = "case_notes"
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey("investigation_cases.id"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    author = db.relationship("User")


class CaseLink(db.Model):
    __tablename__ = "case_links"
    __table_args__ = (db.UniqueConstraint("case_id", "object_type", "object_id", name="uq_case_links_obj"),)
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey("investigation_cases.id"), nullable=False, index=True)
    object_type = db.Column(db.String(30), nullable=False)
    object_id = db.Column(db.Integer, nullable=False)
    note = db.Column(db.String(300))
    added_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    added_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class CaseEvent(db.Model):
    __tablename__ = "case_events"
    id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey("investigation_cases.id"), nullable=False, index=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    event_type = db.Column(db.String(40), nullable=False)
    from_value = db.Column(db.String(120))
    to_value = db.Column(db.String(120))
    details = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    actor = db.relationship("User")


class WatchlistEntry(db.Model):
    __tablename__ = "watchlist_entries"
    __table_args__ = (db.UniqueConstraint("source_key", "uid", name="uq_watchlist_source_uid"),)
    id = db.Column(db.Integer, primary_key=True)
    source_key = db.Column(db.String(30), nullable=False, index=True)
    uid = db.Column(db.String(40), nullable=False)
    name = db.Column(db.String(400), nullable=False)
    entry_type = db.Column(db.String(30))
    programs = db.Column(db.String(400))
    remarks = db.Column(db.Text)
    aliases = db.Column(db.JSON)
    normalized_names = db.Column(db.JSON)
    list_version = db.Column(db.String(80))
    loaded_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class ScreeningResult(db.Model):
    __tablename__ = "screening_results"
    id = db.Column(db.Integer, primary_key=True)
    query_name = db.Column(db.String(300), nullable=False)
    query_type = db.Column(db.String(20))
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), index=True)
    source_key = db.Column(db.String(30))
    list_version = db.Column(db.String(80))
    list_loaded_at = db.Column(db.DateTime)
    threshold = db.Column(db.Float)
    status = db.Column(db.String(30), nullable=False, index=True)  # potential_match|no_potential_match|screening_error|source_unavailable
    top_score = db.Column(db.Float)
    matches = db.Column(db.JSON)
    disposition = db.Column(db.String(30))  # unresolved | confirmed_match | reviewed_non_match
    disposition_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    disposition_at = db.Column(db.DateTime)
    disposition_note = db.Column(db.Text)
    error_message = db.Column(db.Text)
    screened_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    screened_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    customer = db.relationship("Customer")
