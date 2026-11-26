"""
Configuração lida do ambiente (.env).

Este módulo é importado antes de tudo pelo pacote: ele carrega o .env e,
no modo demonstração, preenche os IDs de planilha que os outros módulos
(auth_sheet, sheets, ...) leem no momento do import.
"""
import os

from dotenv import load_dotenv

load_dotenv()

from demo_sheets import is_demo, apply_demo_env  # noqa: E402

if is_demo():
    apply_demo_env()

# Servidor assíncrono do Socket.IO (gevent, eventlet ou threading)
ASYNC_MODE = os.environ.get("SOCKETIO_ASYNC_MODE", "gevent").strip().lower()
_ASYNC_MODE = ASYNC_MODE  # nome antigo, ainda usado no status do socket

DEBUG_MODE = os.environ.get("FLASK_DEBUG", "false").lower() in ("true", "1", "yes")

# Raiz do projeto (pasta acima do pacote)
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
LOG_DIR = os.environ.get("LOG_DIR", os.path.join(BASE_DIR, "logs"))
TEMPLATE_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")

SECRET_KEY = os.environ.get("SECRET_KEY", "")
DEFAULT_PASSWORD = os.environ.get("DEFAULT_PASSWORD", "")

# HTTPS em produção; no modo demo local (http://localhost) o cookie precisa funcionar sem HTTPS.
_cookie_secure_env = os.environ.get("SESSION_COOKIE_SECURE", "").strip().lower()
SESSION_COOKIE_SECURE = (
    _cookie_secure_env in ("1", "true", "yes") if _cookie_secure_env
    else not (DEBUG_MODE or is_demo())
)

# Origens aceitas pelo Socket.IO
SOCKETIO_CORS = os.environ.get("SOCKETIO_CORS", "http://127.0.0.1:5000,http://localhost:5000")
CORS_ORIGINS = "*" if SOCKETIO_CORS.strip() == "*" else [
    o.strip() for o in SOCKETIO_CORS.split(",") if o.strip()
]

MESES_ORDEM = ['JAN', 'FEV', 'MAR', 'ABR', 'MAI', 'JUN', 'JUL', 'AGO', 'SET', 'OUT', 'NOV', 'DEZ']
