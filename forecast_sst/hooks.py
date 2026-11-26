"""Ganchos do app: modo manutenção, páginas de erro e variáveis globais dos templates."""
from flask import jsonify, redirect, render_template, request, session, url_for

from demo_sheets import is_demo

from forecast_sst.extensions import logger
from forecast_sst.services.janela import _MAINTENANCE_WHITELIST_PREFIXES, is_maintenance_mode
from forecast_sst.services.usuarios import DEMO_ACCOUNTS


def _maintenance_gate():
    """Bloqueia TUDO se MAINTENANCE_MODE estiver ativo, exceto whitelist."""
    if not is_maintenance_mode():
        return

    path = request.path or ""

    for allowed in _MAINTENANCE_WHITELIST_PREFIXES:
        if path.startswith(allowed):
            return

    if "user" in session:
        session.clear()

    if path.startswith("/api/") or request.is_json:
        return jsonify({
            "success": False,
            "error": "maintenance_mode",
            "message": "Y> Sistema fora do ar temporariamente para manutenção. Tente novamente em alguns minutos.",
        }), 503

    return render_template("maintenance.html"), 503


def _inject_demo():
    return {"demo_mode": is_demo(), "demo_accounts": DEMO_ACCOUNTS if is_demo() else []}


# ==========================================
# ERROR HANDLERS
# ==========================================
def not_found(e):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Endpoint não encontrado"}), 404
    return redirect(url_for("paginas.home"))


def server_error(e):
    logger.error(f"Erro 500: {e}")
    if request.path.startswith("/api/"):
        return jsonify({"error": "Erro interno do servidor"}), 500
    return "Erro interno", 500


def too_large(e):
    return jsonify({"error": "Arquivo muito grande (máx 16MB)"}), 413

def register_hooks(app):
    """Liga os ganchos acima ao app criado pelo create_app()."""
    app.before_request(_maintenance_gate)
    app.context_processor(_inject_demo)
    app.register_error_handler(404, not_found)
    app.register_error_handler(500, server_error)
    app.register_error_handler(413, too_large)
