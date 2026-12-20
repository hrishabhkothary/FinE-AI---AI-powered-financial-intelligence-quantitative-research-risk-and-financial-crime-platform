"""Data-engineering models: source registry, ingestion jobs, market, macro and company data."""
from __future__ import annotations

from ..extensions import db
from .core import utcnow

# Allowed values for DataSource.data_nature (shown as badges in the UI).
DATA_NATURES = (
    "genuine_public",     # genuine data from a public/official provider
    "user_provided",      # uploaded by the user
    "licensed_external",  # requires the user's own licence / API key
    "demo_fixture",       # small bundled fixture for offline demos
    "synthetic",          # generated test data - never real observations
)


class DataSource(db.Model):
    __tablename__ = "data_sources"
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(60), unique=True, nullable=False)
    name = db.Column(db.String(160), nullable=False)
    provider = db.Column(db.String(160), nullable=False)
    category = db.Column(db.String(40), nullable=False)
    description = db.Column(db.Text)
    url = db.Column(db.String(400))
    license = db.Column(db.Text)
    access_method = db.Column(db.String(200))
    data_nature = db.Column(db.String(30), nullable=False, default="genuine_public")
    requires_key = db.Column(db.Boolean, default=False, nullable=False)
    key_env_var = db.Column(db.String(60))
    refresh_frequency = db.Column(db.String(120))
    coverage = db.Column(db.Text)
    dataset_size = db.Column(db.String(200))
    limitations = db.Column(db.Text)
    attribution = db.Column(db.Text)
    timeliness = db.Column(db.String(40), default="historical")  # live|delayed|end_of_day|historical|static
    last_success_at = db.Column(db.DateTime)
    last_attempt_at = db.Column(db.DateTime)
    last_status = db.Column(db.String(30))
    last_error = db.Column(db.Text)
    health_status = db.Column(db.String(30))
    health_checked_at = db.Column(db.DateTime)
    health_latency_ms = db.Column(db.Integer)
    health_message = db.Column(db.Text)
    record_count = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class DatasetVersion(db.Model):
    __tablename__ = "dataset_versions"
    __table_args__ = (db.UniqueConstraint("source_id", "sha256", name="uq_dataset_versions_source_sha"),)
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"), nullable=False, index=True)
    label = db.Column(db.String(120), nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    file_name = db.Column(db.String(255))
    size_bytes = db.Column(db.Integer)
    row_count = db.Column(db.Integer)
    retrieved_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    notes = db.Column(db.Text)


class IngestionJob(db.Model):
    __tablename__ = "ingestion_jobs"
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"), index=True)
    job_type = db.Column(db.String(60), nullable=False)
    target = db.Column(db.String(400))
    started_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    finished_at = db.Column(db.DateTime)
    status = db.Column(db.String(20), default="running", nullable=False)  # running|success|partial|failed|skipped
    rows_read = db.Column(db.Integer, default=0)
    rows_valid = db.Column(db.Integer, default=0)
    rows_inserted = db.Column(db.Integer, default=0)
    rows_duplicate = db.Column(db.Integer, default=0)
    rows_invalid = db.Column(db.Integer, default=0)
    message = db.Column(db.Text)
    quality_report = db.Column(db.JSON)
    dataset_version_id = db.Column(db.Integer, db.ForeignKey("dataset_versions.id"))
    triggered_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    source = db.relationship("DataSource")


class Asset(db.Model):
    __tablename__ = "assets"
    id = db.Column(db.Integer, primary_key=True)
    symbol = db.Column(db.String(32), unique=True, nullable=False, index=True)
    name = db.Column(db.String(160), nullable=False)
    asset_class = db.Column(db.String(30), nullable=False)  # equity|etf|equity_index|crypto|fx|commodity|volatility|rate
    sector = db.Column(db.String(60))
    region = db.Column(db.String(40))
    currency = db.Column(db.String(8), default="USD", nullable=False)
    exchange = db.Column(db.String(40))
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"))
    provider_symbol = db.Column(db.String(64))
    price_type = db.Column(db.String(10), default="ohlcv", nullable=False)  # ohlcv|close
    duration_years = db.Column(db.Float)       # interest-rate duration assumption (bond-like assets)
    fx_exposure = db.Column(db.Float, default=0.0)  # share of value exposed to non-USD currency
    investable = db.Column(db.Boolean, default=True, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    description = db.Column(db.Text)
    last_price_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    source = db.relationship("DataSource")


class PriceBar(db.Model):
    __tablename__ = "price_bars"
    __table_args__ = (db.UniqueConstraint("asset_id", "date", name="uq_price_bars_asset_date"),)
    id = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("assets.id"), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    open = db.Column(db.Float)
    high = db.Column(db.Float)
    low = db.Column(db.Float)
    close = db.Column(db.Float, nullable=False)
    adj_close = db.Column(db.Float)
    volume = db.Column(db.Float)
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"))
    ingestion_job_id = db.Column(db.Integer, db.ForeignKey("ingestion_jobs.id"))


class MacroSeries(db.Model):
    __tablename__ = "macro_series"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(60), unique=True, nullable=False)
    title = db.Column(db.String(200), nullable=False)
    units = db.Column(db.String(80))
    frequency = db.Column(db.String(20))
    category = db.Column(db.String(40))
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"))
    provider_series = db.Column(db.String(120))
    notes = db.Column(db.Text)
    last_observation_date = db.Column(db.Date)
    last_updated_at = db.Column(db.DateTime)
    source = db.relationship("DataSource")


class MacroObservation(db.Model):
    __tablename__ = "macro_observations"
    __table_args__ = (db.UniqueConstraint("series_id", "date", name="uq_macro_obs_series_date"),)
    id = db.Column(db.Integer, primary_key=True)
    series_id = db.Column(db.Integer, db.ForeignKey("macro_series.id"), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False)
    value = db.Column(db.Float, nullable=False)


class Company(db.Model):
    __tablename__ = "companies"
    id = db.Column(db.Integer, primary_key=True)
    cik = db.Column(db.String(10), unique=True, nullable=False)
    ticker = db.Column(db.String(16), index=True)
    name = db.Column(db.String(200), nullable=False)
    sic = db.Column(db.String(8))
    sic_description = db.Column(db.String(200))
    exchanges = db.Column(db.String(120))
    fiscal_year_end = db.Column(db.String(8))
    state_of_incorporation = db.Column(db.String(40))
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"))
    fetched_at = db.Column(db.DateTime)


class CompanyFact(db.Model):
    __tablename__ = "company_facts"
    __table_args__ = (db.UniqueConstraint("company_id", "concept", "unit", "frame", name="uq_company_fact_frame"),)
    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=False, index=True)
    concept = db.Column(db.String(120), nullable=False)
    label = db.Column(db.String(200))
    unit = db.Column(db.String(30), nullable=False)
    value = db.Column(db.Float, nullable=False)
    period_start = db.Column(db.Date)
    period_end = db.Column(db.Date, nullable=False)
    fiscal_year = db.Column(db.Integer)
    fiscal_period = db.Column(db.String(4))
    form = db.Column(db.String(20))
    filed = db.Column(db.Date)
    accession = db.Column(db.String(30))
    frame = db.Column(db.String(20), nullable=False)
