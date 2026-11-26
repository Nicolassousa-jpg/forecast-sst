"""Fluxos de ponta a ponta pelas rotas HTTP, com o Google Sheets simulado."""
from conftest import CONTAS


def _linha(client, cad, sub):
    dados = client.get("/api/forecast").get_json()["dados"]
    return next(d for d in dados if d["CAD"] == cad and d["SUB CATEGORIA"] == sub)


def test_login_com_senha_certa(app):
    r = app.test_client().post("/api/login", json={"email": CONTAS["validador"], "senha": "demo1234"})
    assert r.status_code == 200
    assert r.get_json()["user"]["cargo"] == "Validador"


def test_login_com_senha_errada(app):
    r = app.test_client().post("/api/login", json={"email": CONTAS["validador"], "senha": "errada123"})
    assert r.status_code == 401
    assert r.get_json()["success"] is False


def test_api_exige_login(app):
    r = app.test_client().get("/api/forecast")
    assert r.status_code in (302, 401)


def test_supervisor_nao_acessa_area_do_validador(entrar):
    sup = entrar("supervisor")
    assert sup.get("/api/approvals").status_code == 403
    pagina = sup.get("/validador")
    assert pagina.status_code == 302
    assert pagina.headers["Location"].endswith("/")


def test_supervisor_so_ve_os_proprios_cads(entrar):
    dados = entrar("supervisor").get("/api/forecast").get_json()["dados"]
    assert dados
    assert {linha["CAD"] for linha in dados} <= {"NP49", "NP11"}


def test_aprovacao_muda_o_forecast(entrar):
    sup, val = entrar("supervisor"), entrar("validador")

    r = sup.post("/api/forecast/update", json={
        "cad": "NP49", "categoria": "Mano de Obra", "sub_categoria": "Mano de Obra Salud",
        "valores": {"NOV": 51_000, "DEZ": 47_000},
        "comentario": "Reforço da equipe de saúde no pico."})
    assert r.status_code == 200, r.get_json()

    pedido = next(p for p in val.get("/api/approvals").get_json()
                  if p["CAD"] == "NP49" and "pico" in p["Justificativa"])
    r = val.post("/api/approvals/action", json={
        "id": pedido["ID"], "action": "APPROVE", "comentario": "De acordo com a diretriz."})
    assert r.status_code == 200, r.get_json()

    atual = _linha(sup, "NP49", "Mano de Obra Salud")
    assert atual["NOV"] == 51_000
    assert atual["DEZ"] == 47_000


def test_rejeicao_nao_muda_o_forecast(entrar):
    sup, val = entrar("supervisor"), entrar("validador")
    antes = _linha(sup, "NP49", "Psicólogo")["NOV"]

    sup.post("/api/forecast/update", json={
        "cad": "NP49", "categoria": "Mano de Obra", "sub_categoria": "Psicólogo",
        "valores": {"NOV": 99_999}, "comentario": "Pedido que será rejeitado."})
    pedido = next(p for p in val.get("/api/approvals").get_json() if "rejeitado" in p["Justificativa"])
    r = val.post("/api/approvals/action", json={
        "id": pedido["ID"], "action": "REJECT", "comentario": "Sem evidência do pedido."})
    assert r.status_code == 200, r.get_json()

    assert _linha(sup, "NP49", "Psicólogo")["NOV"] == antes


def test_download_da_base_no_demo_nao_sai_para_o_google(entrar):
    dev = entrar("desenvolvedor")
    for rota in ("/api/dev/download-db", "/api/dev/download-users-db"):
        r = dev.get(rota)
        assert r.status_code == 200, rota
        assert r.mimetype.endswith("spreadsheetml.sheet")
        assert r.data[:2] == b"PK"   # .xlsx é um zip
