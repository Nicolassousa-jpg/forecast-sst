"""Janela de edição do forecast e modo manutenção."""
import os
import time
from datetime import datetime as _dt

from sheets import get_ws_forecast, ws_get_all_values

from forecast_sst.extensions import logger


# ============================================================
# JANELA DE EDICAO DO FORECAST
# Movido pra DEPOIS de login_required/role_required (forward ref)
# ============================================================
CONFIG_SISTEMA_ABA ="CONFIG_SISTEMA"

_janela_cache = {"data": None, "ts": 0}
_JANELA_TTL = 30 #segundos 

# ==========================================================================
# Y> MODO MANUTENCAO
# ==========================================================================
def is_maintenance_mode() -> bool:
    """Retorna True se o sistema está em modo manutenção."""
    if os.environ.get("MAINTENANCE_MODE", "0") == "1":
        return True
    if os.path.exists(".maintenance"):
        return True
    return False


_MAINTENANCE_WHITELIST_PREFIXES = (
    "/static",
    "/favicon.ico",
    "/api/dev/maintenance",
)


def _get_ws_config():
    """Pega a aba CONFIG_SISTEMA da planilha principal."""
    return get_ws_forecast(CONFIG_SISTEMA_ABA)  # reusa o helper do sheets.py


def ler_janela_edicao(force_refresh=False) -> dict:
    """
    Lê o estado da janela de edição.
    Retorna:
      {
        "aberta": bool,           # True se está liberado pra editar agora
        "inicio": str|None,       # ISO datetime
        "fim": str|None,
        "mensagem": str,
        "atualizado_por": str,
        "atualizado_em": str,
        "status": "ABERTA"|"FECHADA"|"AGENDADA",
        "motivo": str             # explicação humana
      }
    """
    import time
    now_ts = time.time()
    if not force_refresh and _janela_cache["data"] and (now_ts - _janela_cache["ts"]) < _JANELA_TTL:
        return _janela_cache["data"]

    try:
        ws = _get_ws_config()
        values = ws_get_all_values(ws)
    except Exception as e:
        logger.warning(f"[janela] Aba CONFIG_SISTEMA não encontrada: {e}")
        return {"aberta": True, "inicio": None, "fim": None, "mensagem": "",
                "atualizado_por": "", "atualizado_em": "", "status": "ABERTA",
                "motivo": "Sem configuração -- janela aberta por padrão"}

    cfg = {}
    for row in values:
        if len(row) >= 2:
            cfg[str(row[0]).strip()] = str(row[1]).strip()

    inicio = cfg.get("janela_inicio", "")
    fim = cfg.get("janela_fim", "")
    mensagem = cfg.get("janela_mensagem", "")
    atualizado_por = cfg.get("janela_atualizado_por", "")
    atualizado_em = cfg.get("janela_atualizado_em", "")

    # Sem configuração -> aberta
    if not inicio and not fim:
        result = {"aberta": True, "inicio": None, "fim": None, "mensagem": mensagem,
                  "atualizado_por": atualizado_por, "atualizado_em": atualizado_em,
                  "status": "ABERTA", "motivo": "Janela aberta (sem datas configuradas)"}
        _janela_cache["data"] = result
        _janela_cache["ts"] = now_ts
        return result

    try:
        dt_inicio = _dt.fromisoformat(inicio) if inicio else None
        dt_fim = _dt.fromisoformat(fim) if fim else None
    except Exception as e:
        logger.error(f"[janela] datas inválidas: inicio={inicio!r} fim={fim!r}: {e}")
        result = {"aberta": True, "inicio": inicio, "fim": fim, "mensagem": mensagem,
                  "atualizado_por": atualizado_por, "atualizado_em": atualizado_em,
                  "status": "ABERTA", "motivo": "Datas inválidas -- fallback aberto"}
        _janela_cache["data"] = result
        _janela_cache["ts"] = now_ts
        return result

    agora = _dt.now()
    if dt_inicio and agora < dt_inicio:
        status, aberta, motivo = "AGENDADA", False, f"Janela abre em {dt_inicio.strftime('%d/%m/%Y %H:%M')}"
    elif dt_fim and agora > dt_fim:
        status, aberta, motivo = "FECHADA", False, f"Janela fechou em {dt_fim.strftime('%d/%m/%Y %H:%M')}"
    else:
        status, aberta, motivo = "ABERTA", True, "Janela aberta"

    result = {
        "aberta": aberta, "inicio": inicio, "fim": fim, "mensagem": mensagem,
        "atualizado_por": atualizado_por, "atualizado_em": atualizado_em,
        "status": status, "motivo": motivo,
    }
    _janela_cache["data"] = result
    _janela_cache["ts"] = now_ts
    return result


def salvar_janela_edicao(inicio: str, fim: str, mensagem: str, usuario_email: str) -> dict:
    """Salva a configuração da janela na aba CONFIG_SISTEMA."""
    ws = _get_ws_config()
    values = ws_get_all_values(ws)

    cfg = {}
    for i, row in enumerate(values):
        if len(row) >= 1:
            cfg[str(row[0]).strip()] = i  # guarda índice (0-based)

    agora_iso = _dt.now().isoformat(timespec="seconds")

    def _upsert(chave, valor):
        valor = str(valor or "")
        if chave in cfg:
            ws.update_cell(cfg[chave] + 1, 2, valor)
        else:
            ws.append_row([chave, valor])

    _upsert("janela_inicio", inicio or "")
    _upsert("janela_fim", fim or "")
    _upsert("janela_mensagem", mensagem or "")
    _upsert("janela_atualizado_por", usuario_email)
    _upsert("janela_atualizado_em", agora_iso)

    _janela_cache["data"] = None  # invalida cache
    _janela_cache["ts"] = 0
    return ler_janela_edicao(force_refresh=True)


def janela_aberta_para(role: str) -> bool:
    """Validador e Desenvolvedor SEMPRE podem editar. Supervisor só com janela aberta."""
    role = (role or "").strip()
    if role in ("Validador", "Desenvolvedor"):
        return True
    return ler_janela_edicao().get("aberta", True)
