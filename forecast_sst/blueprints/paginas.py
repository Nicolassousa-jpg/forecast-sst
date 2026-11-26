"""Páginas HTML: login, dashboard, validador e painel do desenvolvedor."""
from flask import Blueprint, redirect, render_template, session, url_for

bp = Blueprint("paginas", __name__)


@bp.route("/")
def home():
    if "user" in session:
        nivel = session["user"].get("nivel")
        if nivel == "Desenvolvedor":
            return redirect(url_for("paginas.desenvolvedor_view"))
        elif nivel == "Validador":
            return redirect(url_for("paginas.validador_view"))
        return redirect(url_for("paginas.dashboard_view"))
    return render_template("index.html")


@bp.route("/dashboard")
def dashboard_view():
    if "user" not in session:
        return redirect(url_for("paginas.home"))
    return render_template("dashboard.html")


@bp.route("/validador")
def validador_view():
    if "user" not in session or session["user"].get("nivel") != "Validador":
        return redirect(url_for("paginas.home"))
    return render_template("validador.html")


@bp.route("/desenvolvedor")
def desenvolvedor_view():
    if "user" not in session or session["user"].get("nivel") != "Desenvolvedor":
        return redirect(url_for("paginas.home"))
    return render_template("desenvolvedor.html")
