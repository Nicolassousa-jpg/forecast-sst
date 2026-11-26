"""
Fixtures dos testes.

Tudo roda em modo demonstração (DEMO_MODE=1): o Google Sheets é simulado em
memória a partir de demo_data/, então os testes não precisam de internet nem
de credencial.
"""
import os
import sys
import tempfile

# O ambiente precisa estar pronto ANTES de importar o app (config lê no import).
os.environ.update({
    "DEMO_MODE": "1",
    "SECRET_KEY": "chave-de-teste",
    "FLASK_DEBUG": "false",
    "SOCKETIO_ASYNC_MODE": "threading",
    "LOG_DIR": os.path.join(tempfile.gettempdir(), "forecast_sst_test_logs"),
})
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir)))

import pytest  # noqa: E402

# O pacote vem primeiro: forecast_sst.config preenche os IDs de planilha da demo,
# que o auth_sheet lê no momento do import.
from forecast_sst import create_app  # noqa: E402
from forecast_sst.services import janela  # noqa: E402

import auth_sheet  # noqa: E402
import cache  # noqa: E402
import rate_limit  # noqa: E402
import sheets  # noqa: E402
from demo_sheets import DemoClient  # noqa: E402

SENHA_DEMO = "demo1234"
CONTAS = {
    "supervisor": "wagner.leme@acme.example",   # CADs NP49 e NP11
    "gerente": "debora.pacheco@acme.example",
    "validador": "tiago.pinheiro@acme.example",
    "desenvolvedor": "diego.brandao@acme.example",
}


@pytest.fixture(scope="session")
def app():
    app = create_app()
    app.config["TESTING"] = True
    return app


@pytest.fixture(autouse=True)
def dados_limpos():
    """Cada teste começa com as planilhas de demo recém-carregadas e caches vazios."""
    DemoClient._cache.clear()
    for nome in ("_users_ss", "_forecast_ss", "_orcamento_ss", "_reporte_ss", "_sap_ss", "_heatmap_ss"):
        setattr(sheets, nome, None)   # sheets.py guarda a planilha aberta
    cache.invalidate()
    auth_sheet.invalidate_cache()
    auth_sheet.invalidate_users_cache()
    janela._janela_cache["data"] = None
    janela._janela_cache["ts"] = 0
    rate_limit._attempts.clear()
    yield


@pytest.fixture
def entrar(app):
    """entrar("validador") devolve um test_client já autenticado com esse perfil."""
    def _entrar(perfil):
        client = app.test_client()
        r = client.post("/api/login", json={"email": CONTAS[perfil], "senha": SENHA_DEMO})
        assert r.status_code == 200, r.get_json()
        return client
    return _entrar
