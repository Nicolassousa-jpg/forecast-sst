"""Faixas de desvio entre forecast e orçamento (services.desvio.calcular_desvio)."""
import pytest

from forecast_sst.services.desvio import calcular_desvio

MARGENS = {"margem_amarelo": 3.0, "margem_vermelho": 10.0}


@pytest.mark.parametrize("forecast, orcamento, faixa", [
    (102_000, 100_000, "verde"),      # +2%: dentro da margem
    (97_000, 100_000, "verde"),       # -3%: no limite da margem
    (105_000, 100_000, "amarelo"),    # +5%: atenção
    (112_000, 100_000, "vermelho"),   # +12%: acima
    (85_000, 100_000, "vermelho"),    # -15%: abaixo também é crítico
])
def test_faixas(forecast, orcamento, faixa):
    assert calcular_desvio(forecast, orcamento, MARGENS)["faixa"] == faixa


def test_percentual_e_diferenca():
    r = calcular_desvio(110_000, 100_000, MARGENS)
    assert r["pct"] == 10.0
    assert r["diff"] == 10_000


def test_orcamento_zero_nao_divide_por_zero():
    r = calcular_desvio(5_000, 0, MARGENS)
    assert r["sem_orcamento"] is True
    assert r["faixa"] == "verde"
    assert r["diff"] == 5_000


def test_valor_invalido_vira_zero():
    assert calcular_desvio("abc", 100, MARGENS) == {"pct": 0.0, "faixa": "verde", "diff": 0.0}
