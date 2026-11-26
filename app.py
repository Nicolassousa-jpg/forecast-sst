"""
Ponto de entrada local: python app.py

Em produção o servidor usa o wsgi.py. A aplicação em si mora no pacote forecast_sst/.
"""
# O monkey patch do gevent/eventlet precisa vir antes de qualquer import de rede.
import os

_ASYNC = os.environ.get("SOCKETIO_ASYNC_MODE", "gevent").strip().lower()
if _ASYNC == "gevent":
    from gevent import monkey
    monkey.patch_all()
elif _ASYNC == "eventlet":
    import eventlet
    eventlet.monkey_patch()

from forecast_sst import config, create_app  # noqa: E402
from forecast_sst.bootstrap import bootstrap  # noqa: E402
from forecast_sst.extensions import logger, socketio  # noqa: E402

app = create_app()


if __name__ == "__main__":
    bootstrap()
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("HOST", "0.0.0.0")
    logger.info(f"Iniciando em {host}:{port} (async_mode={config.ASYNC_MODE})")
    socketio.run(
        app,
        host=host,
        port=port,
        debug=config.DEBUG_MODE,
        use_reloader=False,
        allow_unsafe_werkzeug=True,
    )
