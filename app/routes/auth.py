"""Authentication: login (CSRF-protected form, lockout, rate limit) and logout."""
from __future__ import annotations

from datetime import timedelta
from urllib.parse import urlparse

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from flask_wtf import FlaskForm
from sqlalchemy import func, select
from wtforms import BooleanField, PasswordField, StringField
from wtforms.validators import DataRequired, Length

from ..extensions import db
from ..models import User, utcnow
from ..security.guards import limiter
from ..services.common import audit

auth_bp = Blueprint("auth", __name__)


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(max=64)])
    password = PasswordField("Password", validators=[DataRequired(), Length(max=256)])
    remember = BooleanField("Keep me signed in on this device")


def _safe_next(target: str | None) -> str:
    if not target:
        return url_for("pages.executive")
    parsed = urlparse(target)
    if parsed.netloc or parsed.scheme or not target.startswith("/") or target.startswith("//"):
        return url_for("pages.executive")  # open-redirect protection
    return target


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("pages.executive"))
    form = LoginForm()
    if form.validate_on_submit():
        if current_app.config.get("RATELIMIT_ENABLED", True):
            ok, retry = limiter.hit(f"login:{request.remote_addr}", 10, 300)
            if not ok:
                flash(f"Too many login attempts from this address. Try again in {retry} seconds.", "danger")
                return render_template("login.html", form=form), 429
        uname = form.username.data.strip()
        user = db.session.execute(select(User).where(func.lower(User.username) == uname.lower())).scalar_one_or_none()
        now = utcnow()
        if user and user.locked_until and user.locked_until > now:
            audit("auth.login", "user", user.id, {"reason": "locked"}, outcome="denied", user=user, commit=True)
            flash("This account is temporarily locked after repeated failed attempts. Try again later.", "danger")
            return render_template("login.html", form=form), 423
        if user and user.active and user.check_password(form.password.data):
            user.failed_logins, user.locked_until, user.last_login_at = 0, None, now
            login_user(user, remember=form.remember.data, duration=timedelta(days=1))
            audit("auth.login", "user", user.id, {}, user=user, commit=True)
            return redirect(_safe_next(request.args.get("next")))
        if user:
            user.failed_logins = (user.failed_logins or 0) + 1
            if user.failed_logins >= current_app.config["LOGIN_MAX_FAILURES"]:
                user.locked_until = now + timedelta(minutes=current_app.config["LOGIN_LOCK_MINUTES"])
        audit("auth.login", "user", user.id if user else None, {"username": uname[:64]}, outcome="failure", user=user,
              commit=True)
        flash("Invalid username or password.", "danger")  # identical message for unknown users (no enumeration)
        return render_template("login.html", form=form), 401
    return render_template("login.html", form=form)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    audit("auth.logout", "user", current_user.id, {}, commit=True)
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))
