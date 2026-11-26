"""Entrada do servidor de produção (gunicorn wsgi:application)."""
import os

# Mesmo monkey patch do app.py: precisa vir antes de qualquer import de rede.
_ASYNC = os.environ.get("SOCKETIO_ASYNC_MODE", "gevent").strip().lower()
if _ASYNC == "gevent":
    from gevent import monkey
    monkey.patch_all()
elif _ASYNC == "eventlet":
    import eventlet
    eventlet.monkey_patch()

from forecast_sst import create_app  # noqa: E402
from forecast_sst.bootstrap import bootstrap  # noqa: E402

app = create_app()
bootstrap()
application = app
