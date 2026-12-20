"""Command-line operations: setup, data refresh, demo pipeline, users, verification, backup."""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

import click
from flask import current_app
from flask.cli import AppGroup
from sqlalchemy import func, select

from .extensions import db

fine_cli = AppGroup("fine", help="FinE AI operations")


def _step(title: str, fn, *args, **kwargs):
    click.echo(f"  - {title} ...", nl=False)
    t0 = time.perf_counter()
    try:
        res = fn(*args, **kwargs)
        click.secho(f" OK ({time.perf_counter() - t0:.1f}s)", fg="green")
        return res
    except Exception as exc:  # setup continues; failures are reported, never hidden
        db.session.rollback()
        msg = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
        click.secho(f" FAILED - {msg}", fg="red")
        current_app.logger.error("setup step '%s' failed: %s", title, traceback.format_exc())
        return None


def _online() -> bool:
    import requests

    try:
        requests.head("https://eodhd.com", timeout=6)
        return True
    except requests.RequestException:
        return False


def _admin():
    from .models import Role, User

    return db.session.execute(select(User).join(Role).where(Role.name == "admin").order_by(User.id)).scalars().first()


@fine_cli.command("init-db")
def init_db():
    """Create / upgrade the database schema (Alembic migrations)."""
    from flask_migrate import upgrade

    upgrade()
    click.echo("Database schema is at the latest migration.")


@fine_cli.command("seed")
def seed():
    """Seed roles, data-source registry, instruments and default settings."""
    from .services.reference import seed_reference

    click.echo(json.dumps(seed_reference()))


@fine_cli.command("create-user")
@click.argument("username")
@click.option("--role", default="viewer", show_default=True)
@click.option("--password", default=None, help="Omit to generate a strong random password.")
def create_user(username, role, password):
    """Create a user account."""
    from .services.admin_service import create_user as cu

    out = cu(None, username, role, password)
    click.echo(f"Created {out['username']} ({out['role']})." + (f" Password: {out['initial_password']}" if "initial_password" in out else ""))


@fine_cli.command("reset-password")
@click.argument("username")
def reset_password(username):
    """Generate a new random password for a user."""
    from .models import User
    from .services.admin_service import generate_password

    u = db.session.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if u is None:
        raise click.ClickException("No such user.")
    pw = generate_password()
    u.set_password(pw)
    u.failed_logins, u.locked_until = 0, None
    db.session.commit()
    click.echo(f"New password for {username}: {pw}")


def create_demo_users() -> Path:
    """Create one local demo account per role with random strong passwords (written once to instance/)."""
    from .models import User
    from .services.admin_service import create_user as cu

    if current_app.config["FINE_ENV"] == "production" and not current_app.config["DEMO_MODE"]:
        raise click.ClickException("Demo users are disabled in production. Use 'create-user' instead.")
    accounts = [("demo_admin", "admin"), ("demo_research", "research_analyst"), ("demo_risk", "risk_analyst"),
                ("demo_compliance", "compliance_analyst"), ("demo_viewer", "viewer")]
    path = Path(current_app.config["INSTANCE_DIR"]) / "DEMO_CREDENTIALS.txt"
    created: dict[str, str] = {}
    for uname, role in accounts:
        if db.session.execute(select(User).where(User.username == uname)).first():
            continue
        out = cu(None, uname, role, None, full_name=uname.replace("_", " ").title())
        created[uname] = f"{uname:<17} role={role:<20} password={out['initial_password']}"
    if created:
        # keep lines of accounts that still exist; replace lines of accounts that were (re)created, so the file
        # never lists a stale password (for example after the database was deleted and setup ran again)
        kept = []
        if path.exists():
            for ln in path.read_text(encoding="utf-8").splitlines():
                name = ln.split(" ", 1)[0]
                if name.startswith("demo_") and "password=" in ln and name not in created:
                    kept.append(ln)
        header = ("FinE AI local demonstration accounts (updated " + datetime.now().strftime("%Y-%m-%d %H:%M") +
                  ")\nKeep this file private. Change or delete these accounts before any shared deployment.\n"
                  "Login page: http://127.0.0.1:5000/login\n\n")
        order = [u for u, _ in accounts]
        rows = sorted(kept + list(created.values()), key=lambda ln: order.index(ln.split(" ", 1)[0])
                      if ln.split(" ", 1)[0] in order else len(order))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(header + "\n".join(rows) + "\n", encoding="utf-8")
    return path


@fine_cli.command("create-demo-users")
def create_demo_users_cmd():
    """Create demo accounts for every role (random passwords saved to instance/DEMO_CREDENTIALS.txt)."""
    click.echo(f"Credentials file: {create_demo_users()}")


@fine_cli.command("refresh-data")
@click.option("--market/--no-market", default=True)
@click.option("--macro/--no-macro", default=True)
@click.option("--fundamentals/--no-fundamentals", default=True)
@click.option("--sanctions/--no-sanctions", default=True)
def refresh_data(market, macro, fundamentals, sanctions):
    """Refresh data from the configured providers."""
    from .services import data_service as ds

    if market:
        for r in _step("market data", ds.refresh_market) or []:
            click.echo(f"      {r['symbol']:<8} {r['status']:<8} {r['message']}")
    if macro:
        for r in _step("macro data", ds.refresh_macro) or []:
            click.echo(f"      {r['source_key']:<12} {r['status']:<8} {r['message']}")
    if fundamentals:
        r = _step("SEC fundamentals", ds.refresh_fundamentals)
        if r:
            click.echo(f"      {r['status']}: {r['message']}")
    if sanctions:
        r = _step("OFAC SDN list", ds.refresh_sanctions)
        if r:
            click.echo(f"      {r['status']}: {r['message']}")


@fine_cli.command("load-creditcard")
@click.option("--limit", type=int, default=None, help="Load only the first N rows.")
def load_creditcard(limit):
    """Download (151 MB, MD5-verified) and ingest the ULB credit-card fraud dataset from OpenML."""
    from .services import data_service as ds

    last = [0]

    def progress(n):
        if n - last[0] > 15_000_000:
            last[0] = n
            click.echo(f"      downloaded {n / 1e6:.0f} MB")

    r = ds.load_creditcard(limit, None, progress)
    click.echo(f"{r['status']}: {r['message']}")


def demo_pipeline() -> dict:
    """Exercise every module through its real services so the demo opens with populated pages."""
    from .models import AMLAlert, Portfolio
    from .services import (aml_service, backtest_service, case_service, fraud_service, market_service, ml_service,
                           portfolio_service, report_service, risk_service, screening_service)

    admin = _admin()
    if admin is None:
        raise click.ClickException("Create the demo users first.")
    summary = {}
    syms = [s for s in ["VTI", "AAPL", "AMZN", "TSLA", "BTC-USD", "EURUSD"] if s in market_service.symbols_with_data()]
    if not syms:
        syms = [s for s in market_service.symbols_with_data() if s.startswith("SYN-")]
    if len(syms) >= 2:
        existing = db.session.execute(select(Portfolio).where(Portfolio.owner_id == admin.id,
                                                              Portfolio.name == "Global Multi-Asset (demo)")).scalar_one_or_none()
        if existing is None:
            weights = {"VTI": 0.35, "AAPL": 0.20, "AMZN": 0.15, "TSLA": 0.10, "BTC-USD": 0.10, "EURUSD": 0.10}
            weights = {s: weights.get(s, 1.0 / len(syms)) for s in syms}
            tot = sum(weights.values())
            p = portfolio_service.create_portfolio(admin, "Global Multi-Asset (demo)",
                                                   "Demonstration model portfolio built from real end-of-day prices.", "model")
            start = date.today() - timedelta(days=730)
            for s, w in weights.items():
                h = market_service.history(s, start)
                px, d0 = h["close"][0], h["dates"][0]
                portfolio_service.add_trade(p.id, admin, s, "BUY", round(1_000_000 * w / tot / px, 6), d0, px, 25.0,
                                            "Initial allocation (demo)")
            h = market_service.history(syms[0], date.today() - timedelta(days=200))
            portfolio_service.add_trade(p.id, admin, syms[0], "SELL", 100.0 if syms[0] == "VTI" else 1.0, h["dates"][0],
                                        h["close"][0], 10.0, "Rebalance (demo)")
            summary["portfolio_id"] = p.id
            paper = portfolio_service.create_portfolio(admin, "Paper Trading (demo)", "Simulated orders only.", "paper",
                                                       None, 100_000)
            portfolio_service.add_trade(paper.id, admin, syms[0], "BUY", 50, paper=True)
            if len(syms) > 1:
                portfolio_service.add_trade(paper.id, admin, syms[1], "BUY", 40, paper=True)
        else:
            summary["portfolio_id"] = existing.id
        _step("risk report", risk_service.generate_report, summary["portfolio_id"], admin)
        _step("stress test", risk_service.stress, summary["portfolio_id"], admin)
    runs = [("sma_crossover", [syms[0]], {"fast": 50, "slow": 200}, {}),
            ("rsi", [syms[1] if len(syms) > 1 else syms[0]], {}, {"stop_loss_pct": 0.08}),
            ("volatility_target", [syms[0]], {}, {}),
            ("momentum", [syms[2] if len(syms) > 2 else syms[0]], {"lookback": 126}, {}),
            ("bollinger", [syms[4] if len(syms) > 4 else syms[0]], {}, {"take_profit_pct": 0.15}),
            ("mean_reversion", [syms[-1]], {"window": 20, "entry_z": 1.5}, {}),
            ("multi_factor", syms, {"top_n": 2}, {})] if syms else []
    for key, s, params, extra in runs:
        _step(f"backtest {key} on {','.join(s)}", backtest_service.run, admin,
              {"strategy": key, "symbols": s, "parameters": params, **extra})
    sk = ml_service.sklearn_status()["available"]
    trainings = [{"task": "return_forecast", "symbol": syms[1] if len(syms) > 1 else syms[0], "algorithm": "ridge", "horizon": 5},
                 {"task": "volatility_forecast", "symbol": syms[0], "algorithm": "har", "horizon": 10},
                 {"task": "trend_classification", "symbol": syms[0], "algorithm": "gradient_boosting" if sk else "logistic", "horizon": 21},
                 {"task": "regime_detection", "symbol": syms[0], "algorithm": "kmeans"},
                 {"task": "asset_risk_clustering", "algorithm": "kmeans"},
                 {"task": "credit_pd", "algorithm": "logistic"},
                 {"task": "fraud_classification", "dataset": "synthetic_aml", "algorithm": "gradient_boosting" if sk else "logistic"},
                 {"task": "anomaly_detection", "dataset": "synthetic_aml", "algorithm": "isolation_forest" if sk else "robust_z"}] if syms else []
    for t in trainings:
        _step(f"train {t['task']} ({t['algorithm']})", ml_service.train, admin, t)
    from .models import Transaction

    if db.session.scalar(select(func.count(Transaction.id)).where(Transaction.dataset_key == "synthetic_aml")):
        _step("fraud detection run (synthetic)", fraud_service.run_detection, admin, "synthetic_aml")
        _step("AML monitoring run (synthetic)", aml_service.run_monitoring, admin, "synthetic_aml")
    if screening_service.status()["loaded"]:
        for name, typ in [("Bank Melli Iran", "business"), ("Alex Morgan", "individual")]:
            _step(f"screen '{name}'", screening_service.screen, admin, name, typ)
    top = db.session.execute(select(AMLAlert).order_by(AMLAlert.score.desc())).scalars().first()
    if top and not case_service.list_cases(1, 1)[0]:
        c = _step("open investigation case", case_service.create_from_alert, admin, "aml_alert", top.id)
        if c:
            case_service.add_note(c["id"], admin, "Initial review: pattern matches the rule description; requesting "
                                                  "source-of-funds documentation (demo note).")
    _step("executive report (PDF)", report_service.generate, "executive", "pdf", {}, admin)
    return summary


@fine_cli.command("demo-pipeline")
def demo_pipeline_cmd():
    """Populate the demo: portfolios, backtests, models, fraud/AML runs, screening, a case, a report."""
    click.echo(json.dumps(demo_pipeline(), default=str))


@fine_cli.command("setup")
@click.option("--offline", is_flag=True, help="Do not contact any data provider.")
@click.option("--skip-demo", is_flag=True, help="Skip the demonstration pipeline.")
def setup(offline, skip_demo):
    """One-shot local setup: database, reference data, demo users, data, demo pipeline."""
    from flask_migrate import upgrade

    from .services import data_service as ds
    from .services.reference import seed_reference

    click.secho("FinE AI setup", bold=True)
    _step("apply database migrations", upgrade)
    _step("seed reference data", seed_reference)
    cred = _step("create demo users", create_demo_users)
    online = (not offline) and _online()
    click.echo(f"  - internet connection: {'available' if online else 'not available - offline mode'}")
    _step("load UCI German Credit (bundled, CC BY 4.0)", ds.load_german_credit)
    _step("generate SYNTHETIC AML/fraud transactions (labelled)", ds.generate_synthetic_transactions)
    if online:
        for r in _step("refresh market data (EODHD demo token, Cboe, EIA, FRED)", ds.refresh_market) or []:
            click.echo(f"      {r['symbol']:<8} {r['status']:<8} {r['message'][:90]}")
        for r in _step("refresh macro data (Treasury, Fed H.10, BLS, World Bank)", ds.refresh_macro) or []:
            click.echo(f"      {r['source_key']:<12} {r['status']:<8} {r['message'][:90]}")
        r = _step("refresh SEC EDGAR fundamentals", ds.refresh_fundamentals)
        if r:
            click.echo(f"      {r['status']}: {r['message'][:120]}")
        r = _step("load OFAC SDN sanctions list", ds.refresh_sanctions)
        if r:
            click.echo(f"      {r['status']}: {r['message'][:120]}")
    from .services.market_service import symbols_with_data

    if not symbols_with_data():
        click.secho("  ! No real market data could be loaded - generating clearly labelled SYNTHETIC offline price "
                    "series (SYN-*). Re-run 'python manage.py refresh-data' when online.", fg="yellow")
        _step("generate offline synthetic prices", ds.load_synthetic_market)
        if "SYN-ETF" in symbols_with_data(investable_only=False):
            from .services.common import set_setting

            set_setting("benchmark_symbol", "SYN-ETF")
            db.session.commit()
            click.echo("  - default benchmark set to SYN-ETF (synthetic) until real VTI prices are loaded")
    if not skip_demo:
        click.echo("  Demo pipeline:")
        _step("demo pipeline", demo_pipeline)
    click.secho("Setup finished.", fg="green", bold=True)
    if cred:
        click.echo(f"Demo login credentials: {cred}")


@fine_cli.command("preflight")
def preflight():
    """Fast start-up check used by run.bat: database reachable, schema current (auto-upgrade), users present."""
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from flask_migrate import upgrade

    from .models import User

    cfg = current_app.config
    if not cfg.get("SECRET_KEY") or len(cfg["SECRET_KEY"]) < 32:
        raise click.ClickException("SECRET_KEY is missing or too short in .env - run setup.bat again.")
    try:
        with db.engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
    except Exception as exc:
        raise click.ClickException(f"Database not reachable: {type(exc).__name__}: {exc}")
    script = ScriptDirectory.from_config(current_app.extensions["migrate"].migrate.get_config())
    head = script.get_current_head()
    if current != head:
        click.echo(f"  - database schema {current or 'empty'} -> {head}: applying migrations ...")
        upgrade()
    if not db.session.scalar(select(func.count(User.id))):
        raise click.ClickException("No user accounts exist - run setup.bat (or 'python manage.py create-demo-users').")
    click.echo("  - preflight OK (database, schema and accounts ready)")


@fine_cli.command("verify")
def verify():
    """Check the installation: imports, database, data, configuration (no secrets printed)."""
    from .engines.prediction.models import sklearn_status
    from .models import Asset, PriceBar, Transaction, User

    ok = True

    def line(label, good, detail=""):
        nonlocal ok
        ok &= bool(good)
        click.echo(f"  [{'OK' if good else '!!'}] {label} {detail}")

    import platform

    line("Python", platform.python_version().startswith("3.14"), platform.python_version())
    try:
        db.session.execute(select(func.count(User.id)))
        line("Database reachable", True, current_app.config["SQLALCHEMY_DATABASE_URI"].split(":")[0])
    except Exception as exc:
        line("Database reachable", False, str(exc)[:120])
        raise SystemExit(1)
    line("Users present", db.session.scalar(select(func.count(User.id))) > 0)
    n_assets = db.session.scalar(select(func.count(func.distinct(PriceBar.asset_id))))
    line("Instruments with prices", n_assets > 0, f"({n_assets})")
    line("Transactions loaded", db.session.scalar(select(func.count(Transaction.id))) > 0)
    sk = sklearn_status()
    click.echo(f"  [--] scikit-learn: {'available ' + sk['version'] if sk['available'] else 'NOT available - pure-Python models in use'}")
    click.echo(f"  [--] Anthropic Copilot: {'configured' if current_app.config['ANTHROPIC_API_KEY'] else 'not configured (optional)'}")
    raise SystemExit(0 if ok else 1)


@fine_cli.command("backup-db")
@click.option("--dest", default=None, help="Destination folder (default instance/backups).")
def backup_db(dest):
    """Consistent online backup of the SQLite database (sqlite3 backup API)."""
    uri = current_app.config["SQLALCHEMY_DATABASE_URI"]
    if not uri.startswith("sqlite:///"):
        raise click.ClickException("backup-db supports SQLite; use pg_dump for PostgreSQL (see docs/deployment).")
    src = uri.replace("sqlite:///", "", 1)
    out_dir = Path(dest or Path(current_app.config["INSTANCE_DIR"]) / "backups")
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"fine_ai_{datetime.now():%Y%m%d_%H%M%S}.db"
    with sqlite3.connect(src) as s, sqlite3.connect(target) as t:
        s.backup(t)
    click.echo(f"Backup written: {target}")


@fine_cli.command("restore-db")
@click.argument("backup_file")
@click.option("--yes", is_flag=True, help="Confirm overwriting the current database.")
def restore_db(backup_file, yes):
    """Restore the SQLite database from a backup file (stop the server first)."""
    uri = current_app.config["SQLALCHEMY_DATABASE_URI"]
    if not uri.startswith("sqlite:///"):
        raise click.ClickException("restore-db supports SQLite only.")
    if not yes:
        raise click.ClickException("Add --yes to confirm. The current database will be replaced.")
    src = Path(backup_file)
    with sqlite3.connect(src) as test:
        if test.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise click.ClickException("Backup failed the integrity check.")
    target = Path(uri.replace("sqlite:///", "", 1))
    db.engine.dispose()
    if target.exists():
        shutil.copy2(target, target.with_suffix(".db.before_restore"))
    with sqlite3.connect(src) as s, sqlite3.connect(target) as t:
        s.backup(t)
    click.echo(f"Restored {target} from {src} (previous copy kept as .before_restore).")


@fine_cli.command("openapi")
@click.option("--out", default="docs/api/openapi.json", show_default=True)
def openapi_cmd(out):
    """Write the OpenAPI specification generated from the route table."""
    from .routes.api import build_openapi

    path = Path(current_app.config["BASE_DIR"]) / out
    path.parent.mkdir(parents=True, exist_ok=True)
    spec = build_openapi(current_app)
    path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    click.echo(f"Wrote {path} ({len(spec['paths'])} paths)")


def register_cli(app) -> None:
    app.cli.add_command(fine_cli)
