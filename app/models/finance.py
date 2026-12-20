"""Investment-analytics models: portfolios, strategies, backtests, ML models, risk, credit."""
from __future__ import annotations

from ..extensions import db
from .core import utcnow


class Portfolio(db.Model):
    __tablename__ = "portfolios"
    __table_args__ = (db.UniqueConstraint("owner_id", "name", name="uq_portfolios_owner_name"),)
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text)
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    portfolio_type = db.Column(db.String(20), default="model", nullable=False)  # model | paper
    base_currency = db.Column(db.String(8), default="USD", nullable=False)
    benchmark_asset_id = db.Column(db.Integer, db.ForeignKey("assets.id"))
    initial_cash = db.Column(db.Float, default=0.0, nullable=False)
    cash_balance = db.Column(db.Float, default=0.0, nullable=False)
    is_archived = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    benchmark = db.relationship("Asset", foreign_keys=[benchmark_asset_id])
    trades = db.relationship("PortfolioTrade", backref="portfolio", cascade="all, delete-orphan", lazy="select")
    holdings = db.relationship("PortfolioHolding", backref="portfolio", cascade="all, delete-orphan", lazy="select")


class PortfolioTrade(db.Model):
    __tablename__ = "portfolio_trades"
    id = db.Column(db.Integer, primary_key=True)
    portfolio_id = db.Column(db.Integer, db.ForeignKey("portfolios.id"), nullable=False, index=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("assets.id"), nullable=False, index=True)
    side = db.Column(db.String(4), nullable=False)  # BUY | SELL
    quantity = db.Column(db.Float, nullable=False)
    price = db.Column(db.Float, nullable=False)
    fees = db.Column(db.Float, default=0.0, nullable=False)
    trade_date = db.Column(db.Date, nullable=False, index=True)
    is_paper = db.Column(db.Boolean, default=False, nullable=False)
    price_source = db.Column(db.String(200))
    notes = db.Column(db.String(400))
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    asset = db.relationship("Asset")


class PortfolioHolding(db.Model):
    """Materialised position snapshot, recomputed from trades after every change."""
    __tablename__ = "portfolio_holdings"
    __table_args__ = (db.UniqueConstraint("portfolio_id", "asset_id", name="uq_holdings_portfolio_asset"),)
    id = db.Column(db.Integer, primary_key=True)
    portfolio_id = db.Column(db.Integer, db.ForeignKey("portfolios.id"), nullable=False, index=True)
    asset_id = db.Column(db.Integer, db.ForeignKey("assets.id"), nullable=False)
    quantity = db.Column(db.Float, nullable=False, default=0.0)
    avg_cost = db.Column(db.Float, nullable=False, default=0.0)
    realized_pnl = db.Column(db.Float, nullable=False, default=0.0)
    total_fees = db.Column(db.Float, nullable=False, default=0.0)
    first_trade_date = db.Column(db.Date)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    asset = db.relationship("Asset")


class Strategy(db.Model):
    __tablename__ = "strategies"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    strategy_type = db.Column(db.String(40), nullable=False)
    parameters = db.Column(db.JSON, nullable=False)
    description = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class BacktestRun(db.Model):
    __tablename__ = "backtest_runs"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    strategy_id = db.Column(db.Integer, db.ForeignKey("strategies.id"))
    strategy_type = db.Column(db.String(40), nullable=False, index=True)
    parameters = db.Column(db.JSON, nullable=False)
    symbols = db.Column(db.JSON, nullable=False)
    benchmark_symbol = db.Column(db.String(32))
    start_date = db.Column(db.Date)
    end_date = db.Column(db.Date)
    initial_capital = db.Column(db.Float, nullable=False)
    commission_bps = db.Column(db.Float, nullable=False)
    slippage_bps = db.Column(db.Float, nullable=False)
    stop_loss_pct = db.Column(db.Float)
    take_profit_pct = db.Column(db.Float)
    config = db.Column(db.JSON)
    metrics = db.Column(db.JSON)
    benchmark_metrics = db.Column(db.JSON)
    equity_curve = db.Column(db.JSON)   # [[date, equity, benchmark_equity, drawdown, exposure], ...]
    assumptions = db.Column(db.JSON)
    warnings = db.Column(db.JSON)
    data_provenance = db.Column(db.JSON)
    status = db.Column(db.String(20), default="completed", nullable=False)
    runtime_ms = db.Column(db.Integer)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    trades = db.relationship("BacktestTrade", backref="run", cascade="all, delete-orphan", lazy="select")


class BacktestTrade(db.Model):
    __tablename__ = "backtest_trades"
    id = db.Column(db.Integer, primary_key=True)
    run_id = db.Column(db.Integer, db.ForeignKey("backtest_runs.id"), nullable=False, index=True)
    symbol = db.Column(db.String(32), nullable=False)
    side = db.Column(db.String(5), nullable=False, default="LONG")
    entry_date = db.Column(db.Date, nullable=False)
    entry_price = db.Column(db.Float, nullable=False)
    exit_date = db.Column(db.Date)
    exit_price = db.Column(db.Float)
    quantity = db.Column(db.Float, nullable=False)
    pnl = db.Column(db.Float)
    return_pct = db.Column(db.Float)
    fees = db.Column(db.Float, default=0.0)
    exit_reason = db.Column(db.String(30))
    bars_held = db.Column(db.Integer)


class ModelVersion(db.Model):
    __tablename__ = "model_versions"
    __table_args__ = (db.UniqueConstraint("name", "version", name="uq_model_versions_name_version"),)
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False, default=1)
    task = db.Column(db.String(40), nullable=False, index=True)
    algorithm = db.Column(db.String(60), nullable=False)
    backend = db.Column(db.String(30), nullable=False)  # scikit-learn | pure-python
    subject = db.Column(db.String(80))                 # symbol / dataset the model was trained on
    target = db.Column(db.String(200))
    horizon_days = db.Column(db.Integer)
    features = db.Column(db.JSON)
    params = db.Column(db.JSON)
    train_start = db.Column(db.String(30))
    train_end = db.Column(db.String(30))
    test_start = db.Column(db.String(30))
    test_end = db.Column(db.String(30))
    n_train = db.Column(db.Integer)
    n_test = db.Column(db.Integer)
    metrics = db.Column(db.JSON)
    baseline_metrics = db.Column(db.JSON)
    walk_forward = db.Column(db.JSON)
    feature_importance = db.Column(db.JSON)
    extra = db.Column(db.JSON)          # confusion matrix, calibration, residual quantiles, regimes...
    artifact_path = db.Column(db.String(300))
    status = db.Column(db.String(20), default="active", nullable=False)
    data_provenance = db.Column(db.JSON)
    library_versions = db.Column(db.JSON)
    limitations = db.Column(db.Text)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    training_seconds = db.Column(db.Float)


class Prediction(db.Model):
    __tablename__ = "predictions"
    id = db.Column(db.Integer, primary_key=True)
    model_version_id = db.Column(db.Integer, db.ForeignKey("model_versions.id"), nullable=False, index=True)
    subject = db.Column(db.String(80), nullable=False, index=True)
    as_of = db.Column(db.Date, nullable=False)          # timestamp of the input data
    horizon_days = db.Column(db.Integer)
    target_date = db.Column(db.Date)
    predicted_value = db.Column(db.Float)
    predicted_label = db.Column(db.String(40))
    probability = db.Column(db.Float)
    lower = db.Column(db.Float)
    upper = db.Column(db.Float)
    realized_value = db.Column(db.Float)
    realized_label = db.Column(db.String(40))
    realized_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    model = db.relationship("ModelVersion")


class RiskReport(db.Model):
    __tablename__ = "risk_reports"
    id = db.Column(db.Integer, primary_key=True)
    portfolio_id = db.Column(db.Integer, db.ForeignKey("portfolios.id"), nullable=False, index=True)
    as_of_date = db.Column(db.Date)
    confidence = db.Column(db.Float, nullable=False)
    horizon_days = db.Column(db.Integer, nullable=False)
    lookback_days = db.Column(db.Integer, nullable=False)
    portfolio_value = db.Column(db.Float)
    metrics = db.Column(db.JSON)
    contributions = db.Column(db.JSON)
    concentration = db.Column(db.JSON)
    stress_results = db.Column(db.JSON)
    assumptions = db.Column(db.JSON)
    data_freshness = db.Column(db.JSON)
    recommendations = db.Column(db.JSON)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    portfolio = db.relationship("Portfolio")


class StressTestRun(db.Model):
    __tablename__ = "stress_test_runs"
    id = db.Column(db.Integer, primary_key=True)
    portfolio_id = db.Column(db.Integer, db.ForeignKey("portfolios.id"), nullable=False, index=True)
    scenarios = db.Column(db.JSON, nullable=False)
    results = db.Column(db.JSON, nullable=False)
    portfolio_value = db.Column(db.Float)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class CreditExposure(db.Model):
    """A loan / credit exposure (default dataset: UCI Statlog German Credit, CC BY 4.0)."""
    __tablename__ = "credit_exposures"
    __table_args__ = (db.UniqueConstraint("source_id", "external_id", name="uq_credit_exposure_source_ext"),)
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey("data_sources.id"), nullable=False)
    external_id = db.Column(db.String(40), nullable=False)
    attributes = db.Column(db.JSON, nullable=False)
    exposure_amount = db.Column(db.Float, nullable=False)
    currency = db.Column(db.String(8), default="DEM")
    duration_months = db.Column(db.Integer)
    default_flag = db.Column(db.Integer)          # observed label (1 = bad credit risk)
    pd = db.Column(db.Float)
    lgd = db.Column(db.Float)
    ead = db.Column(db.Float)
    ecl = db.Column(db.Float)
    risk_grade = db.Column(db.String(8))
    model_version_id = db.Column(db.Integer, db.ForeignKey("model_versions.id"))
    scored_at = db.Column(db.DateTime)
