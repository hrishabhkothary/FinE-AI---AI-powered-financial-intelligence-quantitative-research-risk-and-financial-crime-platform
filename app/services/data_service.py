"""Data engineering: provider refreshes, dataset loading, CSV imports, quality reports, health checks."""
from __future__ import annotations

import hashlib
import io
import logging
import secrets
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import current_app
from sqlalchemy import delete, func, insert, select, update

from ..engines.risk.credit import parse_german
from ..engines.screening.matching import normalize
from ..extensions import db
from ..integrations.base import ProviderError
from ..integrations.company_data.sec_edgar import SecEdgarProvider
from ..integrations.datasets import importers, public_datasets as pub, synthetic
from ..integrations.economic_data.providers import build_macro_providers
from ..integrations.market_data.providers import build_market_providers
from ..integrations.sanctions.ofac import OfacSdnProvider
from ..models import (Account, Asset, Company, CompanyFact, CreditExposure, Customer, DatasetVersion, DataSource,
                      IngestionJob, MacroObservation, MacroSeries, PriceBar, Transaction, WatchlistEntry, utcnow)
from ..utilities.http import ApiError
from .common import audit, http_client, set_setting, source
from .reference import SEC_TICKERS

log = logging.getLogger("fine.data")


# ------------------------------------------------------------------ job helpers
def start_job(source_key: str | None, job_type: str, target: str = "", user_id: int | None = None) -> IngestionJob:
    src = source(source_key) if source_key else None
    job = IngestionJob(source_id=src.id if src else None, job_type=job_type, target=target[:400], triggered_by=user_id)
    db.session.add(job)
    if src:
        src.last_attempt_at = utcnow()
    db.session.commit()
    return job


def finish_job(job: IngestionJob, status: str, message: str = "", report: dict | None = None, **counts) -> dict:
    job.status, job.message, job.finished_at = status, (message or "")[:4000], utcnow()
    for k, v in counts.items():
        if hasattr(job, k):
            setattr(job, k, v)
    if report is not None:
        job.quality_report = report
    if job.source_id:
        src = db.session.get(DataSource, job.source_id)
        src.last_status = status
        if status in ("success", "partial", "skipped"):
            src.last_success_at = utcnow()
            src.last_error = None if status != "partial" else message[:2000]
        else:
            src.last_error = message[:2000]
    db.session.commit()
    return job_dict(job)


def job_dict(j: IngestionJob) -> dict:
    return {"id": j.id, "source": j.source.name if j.source else None, "source_key": j.source.key if j.source else None,
            "job_type": j.job_type, "target": j.target, "status": j.status, "started_at": j.started_at,
            "finished_at": j.finished_at, "rows_read": j.rows_read, "rows_valid": j.rows_valid,
            "rows_inserted": j.rows_inserted, "rows_duplicate": j.rows_duplicate, "rows_invalid": j.rows_invalid,
            "message": j.message, "quality_report": j.quality_report}


def _register_version(src: DataSource, label: str, payload: bytes | str, file_name: str = "", rows: int = 0,
                      notes: str = "") -> tuple[DatasetVersion, bool]:
    data = payload.encode("utf-8", "ignore") if isinstance(payload, str) else payload
    sha = hashlib.sha256(data).hexdigest()
    existing = db.session.execute(select(DatasetVersion).where(DatasetVersion.source_id == src.id,
                                                               DatasetVersion.sha256 == sha)).scalar_one_or_none()
    if existing:
        return existing, False
    v = DatasetVersion(source_id=src.id, label=label, sha256=sha, file_name=file_name, size_bytes=len(data),
                       row_count=rows, notes=notes)
    db.session.add(v)
    db.session.flush()
    return v, True


# ------------------------------------------------------------------ market data
def _validate_bar(b: dict, report: dict) -> dict | None:
    c = b.get("close")
    if c is None or c <= 0:
        report["invalid"] += 1
        return None
    o, h, lo = b.get("open"), b.get("high"), b.get("low")
    if None not in (o, h, lo):
        if o <= 0 or h <= 0 or lo <= 0:
            b["open"] = b["high"] = b["low"] = None
            report["repaired"] += 1
        elif h < max(o, c, lo) - 1e-9 or lo > min(o, c, h) + 1e-9:
            b["high"], b["low"] = max(o, c, h, lo), min(o, c, h, lo)
            report["repaired"] += 1
    return b


def upsert_price_bars(asset: Asset, bars: list[dict], src: DataSource, job: IngestionJob | None) -> dict:
    report = {"received": len(bars), "inserted": 0, "updated": 0, "unchanged": 0, "invalid": 0, "repaired": 0}
    existing = {r.date: r for r in db.session.execute(
        select(PriceBar.id, PriceBar.date, PriceBar.close, PriceBar.adj_close, PriceBar.open, PriceBar.high,
               PriceBar.low, PriceBar.volume).where(PriceBar.asset_id == asset.id)).all()}
    inserts, updates = [], []
    for b in bars:
        b = _validate_bar(dict(b), report)
        if b is None:
            continue
        cur = existing.get(b["date"])
        row = {"close": b["close"], "adj_close": b.get("adj_close") or b["close"], "open": b.get("open"),
               "high": b.get("high"), "low": b.get("low"), "volume": b.get("volume")}
        if cur is None:
            inserts.append({"asset_id": asset.id, "date": b["date"], "source_id": src.id,
                            "ingestion_job_id": job.id if job else None, **row})
        elif any((getattr(cur, k) is None) != (row[k] is None) or
                 (row[k] is not None and abs(getattr(cur, k) - row[k]) > 1e-9 * max(1.0, abs(row[k]))) for k in row):
            updates.append({"id": cur.id, "source_id": src.id, **row})
        else:
            report["unchanged"] += 1
    batch = current_app.config["INGEST_BATCH_SIZE"]
    for i in range(0, len(inserts), batch):
        db.session.execute(insert(PriceBar), inserts[i:i + batch])
    for i in range(0, len(updates), batch):
        db.session.execute(update(PriceBar), updates[i:i + batch])
    report["inserted"], report["updated"] = len(inserts), len(updates)
    dates = sorted(set(existing) | {b["date"] for b in bars if b.get("close")})
    if dates:
        asset.last_price_date = dates[-1]
        report["date_range"] = [dates[0].isoformat(), dates[-1].isoformat()]
        if asset.asset_class in ("equity", "etf", "equity_index", "volatility"):
            expected = sum(1 for k in range((dates[-1] - dates[0]).days + 1)
                           if (dates[0] + timedelta(days=k)).weekday() < 5)
            report["missing_weekdays"] = max(0, expected - len(dates))
            report["note"] = "missing weekdays include exchange holidays (~9-10 per year)"
    db.session.commit()
    return report


def refresh_market(symbols: list[str] | None = None, user_id: int | None = None) -> list[dict]:
    cfg = current_app.config
    providers = build_market_providers(http_client(), cfg)
    q = select(Asset).where(Asset.is_active.is_(True))
    if symbols:
        q = q.where(Asset.symbol.in_([s.upper() for s in symbols]))
    results = []
    for a in db.session.execute(q.order_by(Asset.symbol)).scalars().all():
        src = a.source
        if src is None or src.key not in providers:
            continue
        job = start_job(src.key, "market_refresh", a.symbol, user_id)
        t0 = time.perf_counter()
        try:
            bars = providers[src.key].fetch_daily(a.provider_symbol, cfg["MARKET_HISTORY_START"])
            if not bars:
                raise ProviderError("provider returned no bars", src.key)
            rep = upsert_price_bars(a, bars, src, job)
            src.record_count = db.session.scalar(select(func.count(PriceBar.id)).where(PriceBar.source_id == src.id))
            res = finish_job(job, "success", f"{a.symbol}: {rep['inserted']} new, {rep['updated']} revised bars",
                             rep, rows_read=rep["received"], rows_valid=rep["received"] - rep["invalid"],
                             rows_inserted=rep["inserted"], rows_duplicate=rep["unchanged"], rows_invalid=rep["invalid"])
        except ProviderError as exc:
            db.session.rollback()
            res = finish_job(job, "failed", f"{a.symbol}: {exc.message}", {"error": exc.to_dict()})
        res["symbol"], res["seconds"] = a.symbol, round(time.perf_counter() - t0, 2)
        results.append(res)
    from .common import get_setting
    from .market_service import symbols_with_data

    if str(get_setting("benchmark_symbol", "VTI")).startswith("SYN-") and "VTI" in symbols_with_data(investable_only=False):
        set_setting("benchmark_symbol", "VTI")  # real benchmark data now exists (offline setup followed by a refresh)
    audit("data.refresh_market", "assets", ",".join(r["symbol"] for r in results),
          {"ok": sum(r["status"] == "success" for r in results), "failed": sum(r["status"] == "failed" for r in results)},
          commit=True)
    return results


def refresh_macro(user_id: int | None = None) -> list[dict]:
    start = current_app.config["MARKET_HISTORY_START"]
    out = []
    series = {m.code: m for m in db.session.execute(select(MacroSeries)).scalars()}
    for key, prov in build_macro_providers(http_client()).items():
        job = start_job(key, "macro_refresh", key, user_id)
        try:
            data = prov.fetch(start)
            ins = upd = 0
            for code, obs in data.items():
                m = series.get(code)
                if m is None:
                    continue
                existing = {r.date: r for r in db.session.execute(select(MacroObservation.id, MacroObservation.date,
                            MacroObservation.value).where(MacroObservation.series_id == m.id)).all()}
                new_rows, upd_rows = [], []
                for d, v in obs:
                    cur = existing.get(d)
                    if cur is None:
                        new_rows.append({"series_id": m.id, "date": d, "value": v})
                    elif abs(cur.value - v) > 1e-12:
                        upd_rows.append({"id": cur.id, "value": v})
                if new_rows:
                    db.session.execute(insert(MacroObservation), new_rows)
                if upd_rows:
                    db.session.execute(update(MacroObservation), upd_rows)
                ins, upd = ins + len(new_rows), upd + len(upd_rows)
                if obs:
                    m.last_observation_date = max(d for d, _ in obs)
                m.last_updated_at = utcnow()
            src = source(key)
            src.record_count = sum(len(v) for v in data.values())
            res = finish_job(job, "success", f"{ins} new, {upd} revised observations",
                             {"series": {k: len(v) for k, v in data.items()}}, rows_read=src.record_count,
                             rows_valid=src.record_count, rows_inserted=ins, rows_duplicate=src.record_count - ins - upd)
        except ProviderError as exc:
            db.session.rollback()
            res = finish_job(job, "failed", exc.message, {"error": exc.to_dict()})
        out.append(res)
    audit("data.refresh_macro", "macro", None, {"jobs": [r["status"] for r in out]}, commit=True)
    return out


def refresh_fundamentals(tickers: list[str] | None = None, user_id: int | None = None) -> dict:
    tickers = [t.upper() for t in (tickers or SEC_TICKERS)]
    prov = SecEdgarProvider(http_client(), current_app.config["SEC_USER_AGENT"])
    job = start_job("sec_edgar", "fundamentals_refresh", ",".join(tickers), user_id)
    src = source("sec_edgar")
    done, errors, ins_total = [], [], 0
    try:
        tmap = prov.ticker_map()
    except ProviderError as exc:
        db.session.rollback()
        return finish_job(job, "failed", exc.message, {"error": exc.to_dict()})
    for t in tickers:
        cik = tmap.get(t)
        if not cik:
            errors.append(f"{t}: not in SEC ticker map")
            continue
        try:
            prof = prov.profile(cik)
            facts = prov.facts(cik)
        except ProviderError as exc:
            errors.append(f"{t}: {exc.message}")
            continue
        c = db.session.execute(select(Company).where(Company.cik == cik)).scalar_one_or_none() or Company(cik=cik)
        c.ticker, c.name, c.sic, c.sic_description = t, prof["name"], prof["sic"], prof["sic_description"]
        c.exchanges, c.fiscal_year_end, c.state_of_incorporation = prof["exchanges"], prof["fiscal_year_end"], prof["state_of_incorporation"]
        c.source_id, c.fetched_at = src.id, utcnow()
        db.session.add(c)
        db.session.flush()
        existing = {(f.concept, f.unit, f.frame): f for f in
                    db.session.execute(select(CompanyFact).where(CompanyFact.company_id == c.id)).scalars()}
        new_rows = []
        for f in facts:
            k = (f["concept"], f["unit"], f["frame"])
            if k in existing:
                existing[k].value = f["value"]
                continue
            existing[k] = True
            new_rows.append({"company_id": c.id, **f})
        if new_rows:
            db.session.execute(insert(CompanyFact), new_rows)
        ins_total += len(new_rows)
        db.session.commit()
        done.append(t)
    src.record_count = db.session.scalar(select(func.count(CompanyFact.id)))
    status = "success" if not errors else ("partial" if done else "failed")
    return finish_job(job, status, f"{len(done)} companies refreshed; {ins_total} new facts"
                      + (f"; issues: {'; '.join(errors)}" if errors else ""),
                      {"companies": done, "errors": errors}, rows_inserted=ins_total, rows_read=len(tickers),
                      rows_valid=len(done), rows_invalid=len(errors))


def refresh_sanctions(user_id: int | None = None) -> dict:
    job = start_job("ofac_sdn", "sanctions_refresh", "SDN.CSV + ALT.CSV", user_id)
    src = source("ofac_sdn")
    try:
        data = OfacSdnProvider(http_client()).fetch()
    except ProviderError as exc:
        db.session.rollback()
        return finish_job(job, "failed", exc.message, {"error": exc.to_dict()})
    version_label = f"OFAC SDN {date.today().isoformat()} ({data['version']})"
    _register_version(src, version_label, data["version"], "SDN.CSV/ALT.CSV", len(data["entries"]))
    db.session.execute(delete(WatchlistEntry).where(WatchlistEntry.source_key == "ofac_sdn"))
    rows = []
    for e in data["entries"]:
        names = [normalize(e["name"])] + [normalize(a) for a in e["aliases"]]
        rows.append({"source_key": "ofac_sdn", "uid": e["uid"], "name": e["name"][:400], "entry_type": e["entry_type"],
                     "programs": (e["programs"] or "")[:400], "remarks": e["remarks"], "aliases": e["aliases"],
                     "normalized_names": [n for n in dict.fromkeys(names) if n], "list_version": version_label,
                     "loaded_at": utcnow()})
    for i in range(0, len(rows), 2000):
        db.session.execute(insert(WatchlistEntry), rows[i:i + 2000])
    src.record_count = len(rows)
    set_setting("watchlist_version", {"ofac_sdn": version_label, "loaded_at": utcnow().isoformat() + "Z"}, user_id)
    from .screening_service import invalidate_index

    invalidate_index()
    return finish_job(job, "success", f"{len(rows):,} SDN records and {data['alias_count']:,} aliases loaded",
                      {"entries": len(rows), "aliases": data["alias_count"], "version": version_label},
                      rows_read=len(rows), rows_valid=len(rows), rows_inserted=len(rows))


def load_german_credit(user_id: int | None = None) -> dict:
    job = start_job("uci_german_credit", "dataset_load", "german.data", user_id)
    src = source("uci_german_credit")
    try:
        text, prov = pub.load_german_text(current_app.config["DATA_DIR"], http_client())
        rows = parse_german(text)
    except (ProviderError, ValueError) as exc:
        db.session.rollback()
        return finish_job(job, "failed", str(exc))
    ver, _ = _register_version(src, "UCI Statlog German Credit (1994)", text, "german.data", len(rows), prov)
    existing = set(db.session.execute(select(CreditExposure.external_id).where(CreditExposure.source_id == src.id)).scalars())
    new = []
    for i, r in enumerate(rows, 1):
        ext = f"GC-{i:04d}"
        if ext in existing:
            continue
        attrs = {k: v for k, v in r.items() if k != "default_flag"}
        new.append({"source_id": src.id, "external_id": ext, "attributes": attrs, "exposure_amount": float(r["credit_amount"]),
                    "currency": "DEM", "duration_months": int(r["duration_months"]), "default_flag": r["default_flag"]})
    if new:
        db.session.execute(insert(CreditExposure), new)
    src.record_count = len(rows)
    job.dataset_version_id = ver.id
    return finish_job(job, "success", f"{len(new)} new exposures ({len(rows) - len(new)} already present); {prov}",
                      {"rows": len(rows), "default_rate": round(sum(r['default_flag'] for r in rows) / len(rows), 4)},
                      rows_read=len(rows), rows_valid=len(rows), rows_inserted=len(new), rows_duplicate=len(rows) - len(new))


def load_creditcard(limit: int | None = None, user_id: int | None = None, progress=None) -> dict:
    """Download (MD5-verified) and ingest the ULB/OpenML credit-card fraud data in batches."""
    job = start_job("openml_creditcard", "dataset_load", f"OpenML 1597 (limit={limit or 'all'})", user_id)
    src = source("openml_creditcard")
    cfg = current_app.config
    try:
        info = pub.ensure_creditcard_file(http_client(), cfg["RAW_DATA_DIR"], progress)
    except ProviderError as exc:
        db.session.rollback()
        return finish_job(job, "failed", exc.message)
    sha = info.get("sha256") or "local-file"
    _register_version(src, "OpenML 1597 creditcard v1", sha, pub.CREDITCARD_FILE, 284807, "ARFF; MD5 verified on download")
    existing = set(db.session.execute(select(Transaction.external_id).where(Transaction.source_id == src.id)).scalars())
    report = importers.QualityReport(["features"])
    batch, inserted, batch_size = [], 0, cfg["INGEST_BATCH_SIZE"]
    for rec in pub.iter_creditcard_rows(info["path"], limit):
        report.rows_read += 1
        if "_error" in rec:
            report.invalid(report.rows_read, rec["_error"])
            continue
        ext = f"ULB-{rec['row']:06d}"
        if ext in existing:
            report.duplicates_in_file += 1
            continue
        report.rows_valid += 1
        ts = pub.ulb_timestamp(rec["Time"])
        report.seen_date(ts.date())
        batch.append({"source_id": src.id, "dataset_key": "ulb_creditcard", "external_id": ext, "timestamp": ts,
                      "amount": rec["Amount"], "currency": "N/A", "channel": "card",
                      "features": [round(v, 6) for v in rec["features"]], "label": rec["Class"], "label_kind": "fraud",
                      "is_synthetic": False, "ingestion_job_id": job.id})
        if len(batch) >= batch_size:
            db.session.execute(insert(Transaction), batch)
            db.session.commit()
            inserted += len(batch)
            batch = []
    if batch:
        db.session.execute(insert(Transaction), batch)
        inserted += len(batch)
    src.record_count = db.session.scalar(select(func.count(Transaction.id)).where(Transaction.source_id == src.id))
    rep = report.to_dict()
    rep["note"] = "Timestamps = 2013-09-01 + elapsed seconds (calendar anchor assumed; only relative time is meaningful)."
    return finish_job(job, "success", f"{inserted:,} transactions ingested ({src.record_count:,} total)", rep,
                      rows_read=report.rows_read, rows_valid=report.rows_valid, rows_inserted=inserted,
                      rows_duplicate=report.duplicates_in_file, rows_invalid=report.rows_invalid)


def generate_synthetic_transactions(n_customers: int = 220, days: int = 150, seed: int = 42,
                                    user_id: int | None = None) -> dict:
    src = source("synthetic_aml")
    if db.session.scalar(select(func.count(Customer.id)).where(Customer.source_id == src.id)):
        return {"status": "skipped", "message": "Synthetic dataset already present (generation is idempotent)."}
    job = start_job("synthetic_aml", "synthetic_generate", f"customers={n_customers}, days={days}, seed={seed}", user_id)
    data = synthetic.generate_transactions(n_customers, days, seed)
    cust_rows = [{"source_id": src.id, "is_synthetic": True, **c} for c in data["customers"]]
    db.session.execute(insert(Customer), cust_rows)
    cid = {r.external_ref: r.id for r in db.session.execute(select(Customer.id, Customer.external_ref)
                                                            .where(Customer.source_id == src.id)).all()}
    acc_rows = [{"source_id": src.id, "is_synthetic": True, "customer_id": cid[a["customer_ref"]], "account_ref": a["account_ref"],
                 "account_type": a["account_type"], "country": a["country"], "opened_date": a["opened_date"], "currency": "USD"}
                for a in data["accounts"]]
    db.session.execute(insert(Account), acc_rows)
    aid = {r.account_ref: r.id for r in db.session.execute(select(Account.id, Account.account_ref)
                                                           .where(Account.source_id == src.id)).all()}
    tx_rows = []
    for t in data["transactions"]:
        tx_rows.append({"source_id": src.id, "dataset_key": "synthetic_aml", "external_id": t["external_id"],
                        "timestamp": t["timestamp"], "from_account_id": aid.get(t["from_account"]),
                        "to_account_id": aid.get(t["to_account"]), "amount": t["amount"], "currency": "USD",
                        "channel": t["channel"], "merchant_category": t["merchant_category"],
                        "counterparty_name": t["counterparty_name"], "counterparty_country": t["counterparty_country"],
                        "origin_country": t["origin_country"], "label": t["label"], "label_kind": t["label_kind"],
                        "typology": t["typology"], "is_synthetic": True, "ingestion_job_id": job.id})
    for i in range(0, len(tx_rows), 5000):
        db.session.execute(insert(Transaction), tx_rows[i:i + 5000])
    src.record_count = len(tx_rows)
    labelled = sum(1 for t in tx_rows if t["label"])
    return finish_job(job, "success", f"{len(cust_rows)} customers, {len(acc_rows)} accounts, {len(tx_rows):,} transactions "
                      f"({labelled} labelled typology transactions) - SYNTHETIC", {"period": data["period"], "seed": seed},
                      rows_read=len(tx_rows), rows_valid=len(tx_rows), rows_inserted=len(tx_rows))


def load_synthetic_market(user_id: int | None = None) -> dict:
    """Offline fallback only: synthetic OHLCV clearly labelled SYN-*."""
    src = source("synthetic_market")
    job = start_job("synthetic_market", "synthetic_generate", "SYN-* OHLCV", user_id)
    total = 0
    for sym, bars in synthetic.generate_market().items():
        a = db.session.execute(select(Asset).where(Asset.symbol == sym)).scalar_one_or_none()
        if a is None:
            a = Asset(symbol=sym, name=f"Synthetic series {sym} (NOT real data)", asset_class="equity" if "EQ" in sym else
                      ("etf" if "ETF" in sym else "crypto"), sector="Synthetic", region="N/A", currency="USD",
                      source_id=src.id, provider_symbol=sym, price_type="ohlcv", investable=True,
                      description="Synthetic geometric Brownian motion - generated because no internet connection was available.")
            db.session.add(a)
            db.session.flush()
        total += upsert_price_bars(a, bars, src, job)["inserted"]
    src.record_count = db.session.scalar(select(func.count(PriceBar.id)).where(PriceBar.source_id == src.id))
    return finish_job(job, "success", f"{total} synthetic bars generated (offline fallback)", rows_inserted=total)


# ------------------------------------------------------------------ uploads
def _save_upload(file_storage, allowed=(".csv",)) -> tuple[Path, bytes]:
    name = (file_storage.filename or "").lower()
    if not name.endswith(allowed):
        raise ApiError("Only .csv files are accepted.", 415, "unsupported_file")
    raw = file_storage.read()
    if not raw:
        raise ApiError("The uploaded file is empty.", 422, "empty_file")
    if b"\x00" in raw[:4096]:
        raise ApiError("The uploaded file looks binary, not CSV.", 415, "unsupported_file")
    up = Path(current_app.config["UPLOAD_DIR"])
    up.mkdir(parents=True, exist_ok=True)
    path = up / f"{datetime.now():%Y%m%d%H%M%S}_{secrets.token_hex(6)}.csv"  # never trust the client file name
    path.write_bytes(raw)
    return path, raw


def import_transactions(file_storage, fmt: str | None, user_id: int | None) -> dict:
    path, raw = _save_upload(file_storage)
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        header = next(iter(importers.csv.reader(io.StringIO(text))))
        fmt = fmt or importers.detect_format(header)
    except (StopIteration, importers.ImportFormatError) as exc:
        raise ApiError(str(exc) or "Empty file.", 422, "invalid_format")
    src_key = {"fine_standard": "user_transactions", "ibm_amlworld": "ibm_amlworld", "paysim": "paysim"}[fmt]
    src = source(src_key)
    ver, is_new = _register_version(src, f"upload {path.name}", raw, path.name)
    job = start_job(src_key, "csv_import", f"{file_storage.filename} ({fmt})", user_id)
    if not is_new:
        return finish_job(job, "skipped", "This exact file was already imported (same SHA-256).")
    job.dataset_version_id = ver.id
    acct_ids = {r.account_ref: r.id for r in db.session.execute(select(Account.id, Account.account_ref)
                                                               .where(Account.source_id == src.id)).all()}
    existing = set(db.session.execute(select(Transaction.external_id).where(Transaction.source_id == src.id)).scalars())
    inserted, dup_db, report = 0, 0, None

    def acct(ref):
        if not ref:
            return None
        ref = ref[:60]
        if ref not in acct_ids:
            db.session.execute(insert(Account), [{"source_id": src.id, "account_ref": ref, "is_synthetic": src.data_nature == "synthetic"}])
            acct_ids[ref] = db.session.execute(select(Account.id).where(Account.source_id == src.id,
                                                                        Account.account_ref == ref)).scalar_one()
        return acct_ids[ref]

    try:
        for batch, report in importers.iter_transactions(io.StringIO(text), fmt, ver.sha256[:10],
                                                         current_app.config["INGEST_BATCH_SIZE"],
                                                         current_app.config["MAX_IMPORT_ROWS"]):
            rows = []
            for r in batch:
                if r["external_id"] in existing:
                    dup_db += 1
                    continue
                existing.add(r["external_id"])
                rows.append({"source_id": src.id, "dataset_key": src_key, "external_id": r["external_id"],
                             "timestamp": r["timestamp"], "from_account_id": acct(r["from_account"]),
                             "to_account_id": acct(r["to_account"]), "amount": r["amount"], "currency": r["currency"],
                             "channel": r["channel"], "merchant_category": r["merchant_category"],
                             "counterparty_name": r["counterparty_name"], "counterparty_country": r["counterparty_country"],
                             "origin_country": r["origin_country"], "description": r["description"], "label": r["label"],
                             "label_kind": r["label_kind"], "is_synthetic": src.data_nature == "synthetic",
                             "ingestion_job_id": job.id})
            if rows:
                db.session.execute(insert(Transaction), rows)
                db.session.commit()
                inserted += len(rows)
    except importers.ImportFormatError as exc:
        db.session.rollback()
        return finish_job(job, "failed", str(exc))
    rep = report.to_dict() if report else {}
    rep["duplicates_already_in_database"] = dup_db
    src.record_count = db.session.scalar(select(func.count(Transaction.id)).where(Transaction.source_id == src.id))
    status = "success" if rep.get("rows_invalid", 0) == 0 else "partial"
    audit("data.import_transactions", "data_source", src_key, {"inserted": inserted, "format": fmt})
    return finish_job(job, status, f"{inserted:,} transactions imported ({fmt})", rep, rows_read=rep.get("rows_read", 0),
                      rows_valid=rep.get("rows_valid", 0), rows_inserted=inserted,
                      rows_duplicate=rep.get("duplicates_in_file", 0) + dup_db, rows_invalid=rep.get("rows_invalid", 0))


def import_prices(file_storage, symbol: str, name: str, asset_class: str, user_id: int | None) -> dict:
    path, raw = _save_upload(file_storage)
    src = source("user_prices")
    job = start_job("user_prices", "csv_import", f"{symbol} <- {file_storage.filename}", user_id)
    try:
        rows, rep = importers.iter_prices(io.StringIO(raw.decode("utf-8-sig", errors="replace")))
    except importers.ImportFormatError as exc:
        return finish_job(job, "failed", str(exc))
    if not rows:
        return finish_job(job, "failed", "No valid rows found.", rep, rows_read=rep["rows_read"], rows_invalid=rep["rows_invalid"])
    a = db.session.execute(select(Asset).where(Asset.symbol == symbol)).scalar_one_or_none()
    if a is not None and a.source_id != src.id:
        return finish_job(job, "failed", f"Symbol {symbol} belongs to provider '{a.source.name}'; choose another symbol.")
    if a is None:
        has_ohlc = all(r["open"] and r["high"] and r["low"] for r in rows)
        a = Asset(symbol=symbol, name=name or f"{symbol} (user upload)", asset_class=asset_class, sector="User data",
                  currency="USD", source_id=src.id, provider_symbol=symbol, price_type="ohlcv" if has_ohlc else "close",
                  investable=True, description="User-provided price history")
        db.session.add(a)
        db.session.flush()
    _register_version(src, f"{symbol} upload", raw, path.name, len(rows))
    up = upsert_price_bars(a, rows, src, job)
    rep.update({"inserted": up["inserted"], "updated": up["updated"], "unchanged": up["unchanged"]})
    audit("data.import_prices", "asset", symbol, {"rows": len(rows)})
    return finish_job(job, "success" if not rep["rows_invalid"] else "partial", f"{symbol}: {up['inserted']} bars imported", rep,
                      rows_read=rep["rows_read"], rows_valid=rep["rows_valid"], rows_inserted=up["inserted"],
                      rows_duplicate=rep["duplicates_in_file"] + up["unchanged"], rows_invalid=rep["rows_invalid"])


# ------------------------------------------------------------------ registry & health
def registry() -> list[dict]:
    jobs_last = {}
    for j in db.session.execute(select(IngestionJob).order_by(IngestionJob.id.desc()).limit(300)).scalars():
        jobs_last.setdefault(j.source_id, j)
    cfg = current_app.config
    out = []
    for s in db.session.execute(select(DataSource).order_by(DataSource.category, DataSource.name)).scalars():
        configured = None
        if s.key_env_var:
            configured = bool(cfg.get(s.key_env_var)) if s.key_env_var != "SEC_USER_AGENT" else "@" in cfg.get("SEC_USER_AGENT", "")
        last_job = jobs_last.get(s.id)
        out.append({"key": s.key, "name": s.name, "provider": s.provider, "category": s.category, "description": s.description,
                    "url": s.url, "license": s.license, "access_method": s.access_method, "data_nature": s.data_nature,
                    "requires_key": s.requires_key, "key_env_var": s.key_env_var, "key_configured": configured,
                    "refresh_frequency": s.refresh_frequency, "coverage": s.coverage, "dataset_size": s.dataset_size,
                    "limitations": s.limitations, "attribution": s.attribution, "timeliness": s.timeliness,
                    "last_success_at": s.last_success_at, "last_attempt_at": s.last_attempt_at, "last_status": s.last_status,
                    "last_error": s.last_error, "health_status": s.health_status, "health_checked_at": s.health_checked_at,
                    "health_latency_ms": s.health_latency_ms, "health_message": s.health_message,
                    "record_count": s.record_count, "last_job_id": last_job.id if last_job else None})
    return out


def health_check(source_key: str) -> dict:
    cfg = current_app.config
    client = http_client()
    checks = {**build_market_providers(client, cfg), **build_macro_providers(client),
              "sec_edgar": SecEdgarProvider(client, cfg["SEC_USER_AGENT"]), "ofac_sdn": OfacSdnProvider(client)}
    src = source(source_key)
    prov = checks.get(source_key)
    if prov is None:
        src.health_status, src.health_message = "not_applicable", "Static / local dataset - no remote endpoint to check."
    else:
        t0 = time.perf_counter()
        try:
            msg = prov.health_check()
            src.health_status, src.health_message = "healthy", msg
        except ProviderError as exc:
            src.health_status, src.health_message = exc.kind, exc.message
        except Exception as exc:  # unexpected adapter failure must not crash the page
            src.health_status, src.health_message = "error", f"{type(exc).__name__}: {exc}"
        src.health_latency_ms = int((time.perf_counter() - t0) * 1000)
    src.health_checked_at = utcnow()
    db.session.commit()
    return {"key": source_key, "status": src.health_status, "message": src.health_message,
            "latency_ms": src.health_latency_ms, "checked_at": src.health_checked_at}


def list_jobs(page: int, per_page: int, source_key: str | None = None):
    q = select(IngestionJob).order_by(IngestionJob.id.desc())
    if source_key:
        q = q.join(DataSource).where(DataSource.key == source_key)
    p = db.paginate(q, page=page, per_page=per_page, error_out=False)
    return [job_dict(j) for j in p.items], p
