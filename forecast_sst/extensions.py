"""Objetos compartilhados entre os módulos, criados sem depender do app."""
import logging
import os
from logging.handlers import RotatingFileHandler

from flask_socketio import SocketIO

socketio = SocketIO()
logger = logging.getLogger("forecast_sst")


def setup_logging(log_dir: str) -> None:
    """Log no console e em logs/app.log (rotativo). Chamado uma vez pelo create_app()."""
    if getattr(setup_logging, "_feito", False):
        return
    os.makedirs(log_dir, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            RotatingFileHandler(
                os.path.join(log_dir, "app.log"),
                maxBytes=2_000_000,
                backupCount=5,
                encoding="utf-8",
            ),
        ],
    )
    setup_logging._feito = True
