"""
Forecast SST: fábrica do app Flask.

    from forecast_sst import create_app
    app = create_app()
"""
from forecast_sst import config  # primeiro: carrega o .env e o modo demo

import secrets

from flask import Flask

from forecast_sst.extensions import logger, setup_logging, socketio


def create_app() -> Flask:
    setup_logging(config.LOG_DIR)
    logger.info(f"Async mode ativo: {config.ASYNC_MODE}")

    app = Flask(__name__, template_folder=config.TEMPLATE_DIR, static_folder=config.STATIC_DIR)

    # Acentos corretos no JSON
    app.config["JSON_AS_ASCII"] = False
    app.config["JSONIFY_PRETTYPRINT_REGULAR"] = False
    app.json.ensure_ascii = False

    secret = config.SECRET_KEY
    if not secret:
        secret = secrets.token_hex(32)
        logger.warning("SECRET_KEY não definida: usando chave efêmera (sessões resetam a cada restart).")
    app.secret_key = secret
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = config.SESSION_COOKIE_SECURE

    from forecast_sst.hooks import register_hooks
    from forecast_sst.blueprints.paginas import bp as paginas_bp
    from forecast_sst.blueprints.auth import bp as auth_bp
    from forecast_sst.blueprints.notificacoes import bp as notificacoes_bp
    from forecast_sst.blueprints.forecast import bp as forecast_bp
    from forecast_sst.blueprints.reporte import bp as reporte_bp
    from forecast_sst.blueprints.dev import bp as dev_bp

    register_hooks(app)
    app.register_blueprint(paginas_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(notificacoes_bp)
    app.register_blueprint(forecast_bp)
    app.register_blueprint(reporte_bp)
    app.register_blueprint(dev_bp)

    socketio.init_app(
        app,
        async_mode=config.ASYNC_MODE,
        cors_allowed_origins=config.CORS_ORIGINS,
        logger=False,
        engineio_logger=False,
        transports=["websocket", "polling"],
    )
    return app
