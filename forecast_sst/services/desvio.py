"""Margens de desvio do orçamento (amarelo/vermelho) e o cálculo do desvio."""
import gspread

from cache import cached, sheets_retry
from sheets import get_forecast_spreadsheet

from forecast_sst.extensions import logger


# ==========================================
# 🎯 CONFIGURAÇÃO DE DESVIO DE ORÇAMENTO
# ==========================================

@sheets_retry(max_attempts=5)
@cached(ttl_seconds=60, key_prefix="config_desvio", stale_ttl_seconds=180)
def carregar_config_desvio():
    """
    Le a aba 'config_desvio' da planilha de forecast.
    Retorna dict: { margem_amarelo, margem_vermelho, atualizado_por, atualizado_em }
    """
    padrao = {
        "margem_amarelo": 3.0,
        "margem_vermelho": 10.0,
        "atualizado_por": "",
        "atualizado_em": "",
    }

    try:
        ss = get_forecast_spreadsheet()
        try:
            ws = ss.worksheet("config_desvio")
        except gspread.WorksheetNotFound:
            logger.warning("Aba 'config_desvio' nao encontrada. Usando valores padrao.")
            return padrao

        registros = ws.get_all_values()
        config = dict(padrao)
        for row in registros:
            if len(row) < 2:
                continue
            chave = str(row[0]).strip().lower()
            valor = str(row[1]).strip()
            if chave in ("margem_amarelo", "margem_vermelho"):
                try:
                    config[chave] = float(valor.replace(",", "."))
                except (ValueError, TypeError):
                    pass
            elif chave in ("atualizado_por", "atualizado_em"):
                config[chave] = valor
        return config

    except Exception as e:
        logger.error(f"Erro ao carregar config_desvio: {e}")
        return padrao


def calcular_desvio(forecast, orcamento, margens=None):
    """
    Calcula o desvio percentual entre forecast e orcamento.
    Retorna: { pct, faixa, diff, sem_orcamento? }
        faixa: 'verde' | 'amarelo' | 'vermelho'
    """
    if margens is None:
        margens = carregar_config_desvio()

    try:
        f = float(forecast or 0)
        o = float(orcamento or 0)
    except (ValueError, TypeError):
        return {"pct": 0.0, "faixa": "verde", "diff": 0.0}

    if o == 0:
        return {"pct": 0.0, "faixa": "verde", "diff": f, "sem_orcamento": True}

    diff = f - o
    pct = (diff / o) * 100.0
    abs_pct = abs(pct)

    margem_amarelo = margens.get("margem_amarelo", 3.0)
    margem_vermelho = margens.get("margem_vermelho", 10.0)

    if abs_pct <= margem_amarelo:
        faixa = "verde"
    elif abs_pct <= margem_vermelho:
        faixa = "amarelo"
    else:
        faixa = "vermelho"

    return {
        "pct": round(pct, 2),
        "faixa": faixa,
        "diff": round(diff, 2),
    }
