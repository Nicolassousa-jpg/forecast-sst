"""Quem pode editar o forecast em cada estado da janela (services.janela)."""
from datetime import datetime, timedelta

import pytest

from forecast_sst.services.janela import janela_aberta_para, salvar_janela_edicao

FMT = "%Y-%m-%d %H:%M"


def _janela(inicio_em_dias, fim_em_dias):
    agora = datetime.now()
    return salvar_janela_edicao(
        (agora + timedelta(days=inicio_em_dias)).strftime(FMT),
        (agora + timedelta(days=fim_em_dias)).strftime(FMT),
        "teste",
        "validador@acme.example",
    )


@pytest.mark.parametrize("inicio, fim, supervisor_pode, status", [
    (-1, 1, True, "ABERTA"),
    (-10, -1, False, "FECHADA"),
    (1, 10, False, "AGENDADA"),
])
def test_supervisor_depende_da_janela(inicio, fim, supervisor_pode, status):
    assert _janela(inicio, fim)["status"] == status
    assert janela_aberta_para("Supervisor") is supervisor_pode


@pytest.mark.parametrize("perfil", ["Validador", "Desenvolvedor"])
def test_validador_e_dev_sempre_podem(perfil):
    _janela(-10, -1)  # janela fechada
    assert janela_aberta_para(perfil) is True


def test_status_exposto_pela_api(entrar):
    _janela(1, 10)
    dados = entrar("supervisor").get("/api/janela-edicao").get_json()
    assert dados["status"] == "AGENDADA"
    assert dados["aberta"] is False


def test_supervisor_nao_envia_proposta_com_janela_fechada(entrar):
    _janela(-10, -1)
    r = entrar("supervisor").post("/api/forecast/update", json={
        "cad": "NP49", "categoria": "Mano de Obra", "sub_categoria": "Psicólogo",
        "valores": {"NOV": 1000}, "comentario": "Fora da janela."})
    assert r.status_code == 403
