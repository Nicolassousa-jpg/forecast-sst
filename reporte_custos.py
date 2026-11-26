# ===========================================================================
# reporte_custos.py — Módulo Reporte Mensal de Custos v2
# Novo layout: 9 subcategorias, 4 linhas cada (Proj/Real/Delta/HC)
# Espelho da planilha — lê tudo direto, sem recalcular
# ===========================================================================

import os
import json
import gspread
import threading
import time
import logging
import traceback

from google.oauth2.service_account import Credentials

logger = logging.getLogger(__name__)

REPORTE_SHEET_ID = os.environ.get("REPORTE_SHEET_ID", "")

MESES = ["JAN", "FEV", "MAR", "ABR", "MAI", "JUN",
         "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"]

COL_INICIO_MESES = 4  # Coluna E = índice 4 (base 0)

# ───────────────────────────────────────────────────────────────────────────
# Linhas fixas do novo layout (base 0)
# ───────────────────────────────────────────────────────────────────────────

LINHA_HC_PROJ      = 2   # L3  — HC PROJETADO
LINHA_HC_REAL      = 3   # L4  — HC REAL
LINHA_HC_DELTA     = 4   # L5  — HC DELTA

LINHA_VOL_PROJ     = 6   # L7  — VOLUME PROJETADO
LINHA_VOL_REAL     = 7   # L8  — VOLUME REAL
LINHA_VOL_DELTA    = 8   # L9  — VOLUME DELTA

LINHA_CPI_PROJ     = 10  # L11 — CPI PROJETADO
LINHA_CPI_REAL     = 11  # L12 — CPI REAL
LINHA_CPI_DELTA    = 12  # L13 — CPI DELTA

LINHA_CUSTO_PROJ   = 14  # L15 — CUSTO TOTAL PROJETADO
LINHA_CUSTO_REAL   = 15  # L16 — CUSTO TOTAL REAL
LINHA_CUSTO_DELTA  = 16  # L17 — CUSTO TOTAL DELTA
LINHA_CUSTO_HC     = 17  # L18 — CUSTO TOTAL POR HC

# ───────────────────────────────────────────────────────────────────────────
# Subcategorias — novo layout, 5 linhas cada (base 0)
# lProj / lReal / lDelta / lHC
# ───────────────────────────────────────────────────────────────────────────

SUBCATEGORIAS = [
    {
        "nome": "MÃO DE OBRA SAFETY",
        "area": "Mão de Obra",
        "lProj":  19,  # L20
        "lReal":  20,  # L21
        "lDelta": 21,  # L22
        "lHC":    22,  # L23
    },
    {
        "nome": "MÃO DE OBRA SAÚDE",
        "area": "Mão de Obra",
        "lProj":  24,  # L25
        "lReal":  25,  # L26
        "lDelta": 26,  # L27
        "lHC":    27,  # L28
    },
    {
        "nome": "EQUIPAMENTOS DE PROTEÇÃO",
        "area": "Equipamentos de Proteção",
        "lProj":  29,  # L30
        "lReal":  30,  # L31
        "lDelta": 31,  # L32
        "lHC":    32,  # L33
    },
    {
        "nome": "SAÚDE",
        "area": "Saúde",
        "lProj":  34,  # L35
        "lReal":  35,  # L36
        "lDelta": 36,  # L37
        "lHC":    37,  # L38
    },
    {
        "nome": "MEIO AMBIENTE",
        "area": "Meio Ambiente",
        "lProj":  39,  # L40
        "lReal":  40,  # L41
        "lDelta": 41,  # L42
        "lHC":    42,  # L43
    },
    {
        "nome": "PROTEÇÃO DE INCÊNDIO",
        "area": "Proteção de Incêndio",
        "lProj":  44,  # L45
        "lReal":  45,  # L46
        "lDelta": 46,  # L47
        "lHC":    47,  # L48
    },
    {
        "nome": "TREINAMENTOS",
        "area": "Treinamentos",
        "lProj":  49,  # L50
        "lReal":  50,  # L51
        "lDelta": 51,  # L52
        "lHC":    52,  # L53
    },
    {
        "nome": "CAMPANHAS",
        "area": "Campanhas",
        "lProj":  54,  # L55
        "lReal":  55,  # L56
        "lDelta": 56,  # L57
        "lHC":    57,  # L58
    },
    {
        "nome": "SEGURANÇA",
        "area": "Segurança",
        "lProj":  59,  # L60
        "lReal":  60,  # L61
        "lDelta": 61,  # L62
        "lHC":    62,  # L63
    },
]

# ───────────────────────────────────────────────────────────────────────────
# Subcategorias Real Only — sem Projetado (gastos não planejados)
# ───────────────────────────────────────────────────────────────────────────

SUBCATEGORIAS_REAL_ONLY = [
    {
        "nome":   "OUTROS 710007",
        "area":   "Outros",
        "lReal":  65,  # L66
        "lDelta": 66,  # L67
        "lHC":    67,  # L68
    },
    {
        "nome":   "OUTROS 710013",
        "area":   "Outros",
        "lReal":  70,  # L71
        "lDelta": 71,  # L72
        "lHC":    72,  # L73
    },
]


# ───────────────────────────────────────────────────────────────────────────
# Mapa de-para: categoria BUDGET → subcategoria do Reporte
# ───────────────────────────────────────────────────────────────────────────

BUDGET_DEPARA = {
    "1. Profisionales de Safety":  "MÃO DE OBRA SAFETY",
    "1. Profisionales de Salud":   "MÃO DE OBRA SAÚDE",
    "2. Equipo de proteccion":     "EQUIPAMENTOS DE PROTEÇÃO",
    "3. Salud":                    "SAÚDE",
    "4. Medio Ambiente":           "MEIO AMBIENTE",
    "5. Proteccion de Incendios":  "PROTEÇÃO DE INCÊNDIO",
    "6 .Entrenamientos":           "TREINAMENTOS",
    "7. Eventos / Campañas":       "CAMPANHAS",
    "8. Seguridad":                "SEGURANÇA",
}

# Cache simples com TTL
_cache_reporte = {}
_cache_lock    = threading.Lock()
_CACHE_TTL     = 120  # 2 minutos

_cache_budget    = {}
_cache_budget_ts = 0
_CACHE_BUDGET_TTL = 300  # 5 minutos

_gc      = None
_gc_lock = threading.Lock()

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


# ───────────────────────────────────────────────────────────────────────────
# Conexão Google Sheets
# ───────────────────────────────────────────────────────────────────────────

def _get_gc():
    from demo_sheets import is_demo, get_demo_client
    if is_demo():
        return get_demo_client()
    global _gc
    with _gc_lock:
        if _gc:
            return _gc

        creds = None

        cred_path = os.environ.get("GOOGLE_CREDENTIALS_PATH", "credentials.json")
        if cred_path and os.path.exists(cred_path):
            creds = Credentials.from_service_account_file(cred_path, scopes=SCOPES)

        if creds is None:
            sa_json = os.environ.get("GOOGLE_SA_JSON", "").strip()
            if not sa_json:
                raise RuntimeError(
                    "[REPORTE] Credenciais não encontradas. "
                    "Configure GOOGLE_SA_JSON ou GOOGLE_CREDENTIALS_PATH."
                )
            try:
                info = json.loads(sa_json)
            except json.JSONDecodeError as e:
                raise RuntimeError(f"[REPORTE] GOOGLE_SA_JSON inválido: {e}")
            creds = Credentials.from_service_account_info(info, scopes=SCOPES)

        _gc = gspread.authorize(creds)
        logger.info("[REPORTE] Cliente gspread autenticado com sucesso")
        return _gc


# ───────────────────────────────────────────────────────────────────────────
# Helpers
# ───────────────────────────────────────────────────────────────────────────

def _parse_valor(val):
    """Parse valor da planilha → float. Suporta R$, formato BR, fórmulas com erro."""
    if val is None or val == "":
        return 0.0
    s = str(val).strip()
    if any(x in s for x in ["#REF!", "#DIV/0!", "#N/A", "#VALOR!", "#NAME?", "#"]):
        return 0.0
    s = s.replace("R$", "").replace(" ", "").strip()
    if s in ("", "-"):
        return 0.0
    s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0

_parse_valor_br = _parse_valor  # alias


def _safe_get(data, row, col):
    """Lê célula com segurança — retorna '' se fora dos limites."""
    try:
        return data[row][col]
    except (IndexError, TypeError):
        return ""


def _abrir_planilha():
    gc = _get_gc()
    return gc.open_by_key(REPORTE_SHEET_ID)


def _cache_key(cad):
    return f"reporte_{cad}"


def _get_from_cache(cad):
    key = _cache_key(cad)
    with _cache_lock:
        entry = _cache_reporte.get(key)
        if entry and (time.time() - entry["ts"]) < _CACHE_TTL:
            return entry["data"]
    return None


def _set_cache(cad, data):
    key = _cache_key(cad)
    with _cache_lock:
        _cache_reporte[key] = {"data": data, "ts": time.time()}


def invalidar_cache_reporte(cad=None):
    with _cache_lock:
        if cad:
            _cache_reporte.pop(_cache_key(cad), None)
        else:
            _cache_reporte.clear()


def invalidar_cache_budget():
    """Invalida o cache da aba BUDGET."""
    global _cache_budget, _cache_budget_ts
    with _cache_lock:
        _cache_budget    = {}
        _cache_budget_ts = 0


# ───────────────────────────────────────────────────────────────────────────
# Leitura — aba BUDGET (uma aba com todos os CADs)
# ───────────────────────────────────────────────────────────────────────────

def ler_budget(cad: str) -> dict:
    """
    Retorna o budget do CAD somando os valores projetados
    diretamente da aba do CAD no Reporte (linha 15 + subcategorias).
    Reutiliza o cache do ler_reporte_cad.
    """
    dados = _get_from_cache(cad)

    if dados is None:
        try:
            wb = _abrir_planilha()
            sh = wb.worksheet(cad)
            all_data = sh.get_all_values()
        except Exception as e:
            logger.error(f"[BUDGET] Erro ao ler aba {cad}: {e}")
            return {}

        def _ler_linha(linha_idx):
            return [
                _parse_valor(_safe_get(all_data, linha_idx, COL_INICIO_MESES + i))
                for i in range(12)
            ]

        total  = _ler_linha(LINHA_CUSTO_PROJ)
        subcats = {}
        for sub in SUBCATEGORIAS:
            valores = _ler_linha(sub["lProj"])
            if any(v > 0 for v in valores):
                subcats[sub["nome"]] = valores

        return { "total": total, "subcats": subcats }

    # ── Usa dados já em cache ──────────────────────────────
    total  = dados["custo_total"]["projetado"]
    subcats = {}
    for sub in dados["subcategorias"]:
        if sub["real_only"]:
            continue
        if any(v > 0 for v in sub["projetado"]):
            subcats[sub["nome"]] = sub["projetado"]

    return { "total": total, "subcats": subcats }

# ───────────────────────────────────────────────────────────────────────────
# Leitura — espelho da planilha
# ───────────────────────────────────────────────────────────────────────────

def ler_reporte_cad(cad):
    """
    Lê todos os dados de um CAD como espelho da planilha.
    Não recalcula nada — lê Proj, Real, Delta e Custo/HC direto.
    """
    cached = _get_from_cache(cad)
    if cached:
        return cached

    try:
        wb = _abrir_planilha()
        sh = wb.worksheet(cad)
    except gspread.exceptions.WorksheetNotFound:
        logger.warning(f"[REPORTE] Aba '{cad}' não encontrada")
        return None
    except Exception as e:
        logger.error(f"[REPORTE] Erro ao abrir aba '{cad}': {e}\n{traceback.format_exc()}")
        return None

    try:
        all_data = sh.get_all_values()
    except Exception as e:
        logger.error(f"[REPORTE] Erro ao ler dados de '{cad}': {e}\n{traceback.format_exc()}")
        return None

    def _ler_linha(linha_idx):
        return [
            _parse_valor(_safe_get(all_data, linha_idx, COL_INICIO_MESES + i))
            for i in range(12)
        ]

    # ─── HC ──────────────────────────────────────────────
    hc = {
        "projetado": _ler_linha(LINHA_HC_PROJ),
        "real":      _ler_linha(LINHA_HC_REAL),
        "delta":     _ler_linha(LINHA_HC_DELTA),
    }

    # ─── Volume ───────────────────────────────────────────
    volume = {
        "projetado": _ler_linha(LINHA_VOL_PROJ),
        "real":      _ler_linha(LINHA_VOL_REAL),
        "delta":     _ler_linha(LINHA_VOL_DELTA),
    }

    # ─── CPI ──────────────────────────────────────────────
    cpi = {
        "projetado": _ler_linha(LINHA_CPI_PROJ),
        "real":      _ler_linha(LINHA_CPI_REAL),
        "delta":     _ler_linha(LINHA_CPI_DELTA),
    }

    # ─── Custo Total ──────────────────────────────────────
    custo_total = {
        "projetado": _ler_linha(LINHA_CUSTO_PROJ),
        "real":      _ler_linha(LINHA_CUSTO_REAL),
        "delta":     _ler_linha(LINHA_CUSTO_DELTA),
        "custo_hc":  _ler_linha(LINHA_CUSTO_HC),
    }

    # ─── Subcategorias normais ────────────────────────────
    subcategorias = []
    for sub in SUBCATEGORIAS:
        item = {
            "nome":      sub["nome"],
            "area":      sub["area"],
            "real_only": False,
            "projetado": _ler_linha(sub["lProj"]),
            "realizado": _ler_linha(sub["lReal"]),
            "delta":     _ler_linha(sub["lDelta"]),
            "custo_hc":  _ler_linha(sub["lHC"]),
        }
        subcategorias.append(item)

    # ─── Subcategorias Real Only (Outros 710007/013) ──────
    for sub in SUBCATEGORIAS_REAL_ONLY:
        item = {
            "nome":      sub["nome"],
            "area":      sub["area"],
            "real_only": True,
            "projetado": [0.0] * 12,
            "realizado": _ler_linha(sub["lReal"]),
            "delta":     _ler_linha(sub["lDelta"]),
            "custo_hc":  _ler_linha(sub["lHC"]),
        }
        subcategorias.append(item)

    # ─── Agrupa por área ──────────────────────────────────
    areas = {}
    for subcat in subcategorias:
        area = subcat["area"]
        if area not in areas:
            areas[area] = {
                "nome":          area,
                "subcategorias": [],
                "totais": {
                    "projetado": [0.0] * 12,
                    "real":      [0.0] * 12,
                    "delta":     [0.0] * 12,
                    "custo_hc":  [0.0] * 12,
                }
            }
        areas[area]["subcategorias"].append(subcat)

        for i in range(12):
            areas[area]["totais"]["projetado"][i] += subcat["projetado"][i]
            areas[area]["totais"]["real"][i]      += subcat["realizado"][i]
            areas[area]["totais"]["delta"][i]     += subcat["delta"][i]
            areas[area]["totais"]["custo_hc"][i]  += subcat["custo_hc"][i]

    for area_data in areas.values():
        for key in ("projetado", "real", "delta", "custo_hc"):
            area_data["totais"][key] = [round(v, 2) for v in area_data["totais"][key]]

    # ─── Resultado final ──────────────────────────────────
    # Recalcula projetado somando subcategorias (planilha pode estar errada)
    proj_somado = [0.0] * 12
    for sub in subcategorias:
        if sub.get("real_only"):
            continue
        for i in range(12):
            proj_somado[i] += sub["projetado"][i]
    custo_total["projetado"] = [round(v, 2) for v in proj_somado]

    resultado = {
        "cad":           cad,
        "hc":            hc,
        "volume":        volume,
        "cpi":           cpi,
        "custo_total":   custo_total,
        "subcategorias": subcategorias,
        "areas":         areas,
        "meses":         MESES,
    }

    _set_cache(cad, resultado)
    return resultado


# ───────────────────────────────────────────────────────────────────────────
# Gravação — CUSTO REAL
# ───────────────────────────────────────────────────────────────────────────

def gravar_realizado(cad, subcategoria_nome, mes_idx, valor):
    """Grava o Custo Real de uma subcategoria/mês na planilha."""
    # Busca primeiro nas normais, depois nas real_only
    sub = next((s for s in SUBCATEGORIAS if s["nome"] == subcategoria_nome), None)
    if not sub:
        sub = next((s for s in SUBCATEGORIAS_REAL_ONLY if s["nome"] == subcategoria_nome), None)
    if not sub:
        return {"error": f"Subcategoria '{subcategoria_nome}' não encontrada"}

    if not (0 <= mes_idx <= 11):
        return {"error": f"mes_idx inválido: {mes_idx}"}

    try:
        wb = _abrir_planilha()
        sh = wb.worksheet(cad)
    except gspread.exceptions.WorksheetNotFound:
        return {"error": f"Aba '{cad}' não encontrada"}
    except Exception as e:
        return {"error": f"Erro ao abrir planilha: {str(e)}"}

    row = sub["lReal"] + 1
    col = COL_INICIO_MESES + mes_idx + 1

    try:
        sh.update_cell(row, col, valor)
        invalidar_cache_reporte(cad)
        logger.info(
            f"[REPORTE] ✅ Custo Real gravado: {cad} | {subcategoria_nome} | "
            f"{MESES[mes_idx]} | L{row} C{col} | valor={valor}"
        )
        return {
            "ok":           True,
            "cad":          cad,
            "subcategoria": subcategoria_nome,
            "mes":          MESES[mes_idx],
            "valor":        valor,
        }
    except Exception as e:
        logger.error(f"[REPORTE] Erro ao gravar Custo Real: {e}")
        return {"error": f"Erro ao gravar: {str(e)}"}


# ───────────────────────────────────────────────────────────────────────────
# Gravação — HC REAL
# ───────────────────────────────────────────────────────────────────────────

def gravar_hc_real(cad, mes_idx, valor):
    """Grava o HC Real de um mês na planilha."""
    if not (0 <= mes_idx <= 11):
        return {"error": f"mes_idx inválido: {mes_idx}"}

    try:
        wb = _abrir_planilha()
        sh = wb.worksheet(cad)
    except gspread.exceptions.WorksheetNotFound:
        return {"error": f"Aba '{cad}' não encontrada"}
    except Exception as e:
        return {"error": f"Erro ao abrir planilha: {str(e)}"}

    row = LINHA_HC_REAL + 1
    col = COL_INICIO_MESES + mes_idx + 1

    try:
        sh.update_cell(row, col, valor)
        invalidar_cache_reporte(cad)
        logger.info(f"[REPORTE] ✅ HC Real gravado: {cad} | {MESES[mes_idx]} | valor={valor}")
        return {"ok": True, "cad": cad, "mes": MESES[mes_idx], "valor": valor}
    except Exception as e:
        logger.error(f"[REPORTE] Erro ao gravar HC Real: {e}")
        return {"error": f"Erro ao gravar HC Real: {str(e)}"}


# ───────────────────────────────────────────────────────────────────────────
# Gravação — VOLUME REAL
# ───────────────────────────────────────────────────────────────────────────

def gravar_volume_real(cad, mes_idx, valor):
    """Grava o Volume Real de um mês na planilha."""
    if not (0 <= mes_idx <= 11):
        return {"error": f"mes_idx inválido: {mes_idx}"}

    try:
        wb = _abrir_planilha()
        sh = wb.worksheet(cad)
    except gspread.exceptions.WorksheetNotFound:
        return {"error": f"Aba '{cad}' não encontrada"}
    except Exception as e:
        return {"error": f"Erro ao abrir planilha: {str(e)}"}

    row = LINHA_VOL_REAL + 1
    col = COL_INICIO_MESES + mes_idx + 1

    try:
        sh.update_cell(row, col, valor)
        invalidar_cache_reporte(cad)
        logger.info(f"[REPORTE] ✅ Volume Real gravado: {cad} | {MESES[mes_idx]} | valor={valor}")
        return {"ok": True, "cad": cad, "mes": MESES[mes_idx], "valor": valor}
    except Exception as e:
        logger.error(f"[REPORTE] Erro ao gravar Volume Real: {e}")
        return {"error": f"Erro ao gravar Volume Real: {str(e)}"}


# ───────────────────────────────────────────────────────────────────────────
# Listagem de abas
# ───────────────────────────────────────────────────────────────────────────


_CACHE_PROJETADO = {"data": None, "ts": 0}

def ler_projetado_nacional() -> dict:
    """
    Lê o CUSTO TOTAL PROJETADO (linha 15, colunas E:P) de TODAS as abas
    do Reporte em UM ÚNICO batch request ao Google Sheets.
    Cache interno de 5 minutos.
    Retorna: { "NP44": 1234567.89, "VB04": 987654.32, ... }
    """
    import time
    agora = time.time()
    if _CACHE_PROJETADO["data"] is not None and agora - _CACHE_PROJETADO["ts"] < 300:
        return _CACHE_PROJETADO["data"]

    try:
        wb    = _abrir_planilha()
        abas  = [ws.title for ws in wb.worksheets() if ws.title not in ("MODELO", "CONFIG", "RESUMO")]
        if not abas:
            return {}

        # Monta ranges: linha 15 (idx 14), colunas E:P = E15:P15
        ranges = [f"'{aba}'!E15:P15" for aba in abas]

        # 1 único request para todas as abas
        resultado_batch = wb.values_batch_get(
            ranges,
            params={"valueRenderOption": "UNFORMATTED_VALUE", "majorDimension": "ROWS"}
        )

        por_cad = {}
        for aba, vr in zip(abas, resultado_batch.get("valueRanges", [])):
            valores = (vr.get("values") or [[]])[0]
            total   = sum(float(v or 0) for v in valores[:12])
            if total != 0:
                por_cad[aba] = round(total, 2)

        logger.info(f"[PROJETADO_NACIONAL] Batch lido: {len(por_cad)} CADs com valor.")
        _CACHE_PROJETADO["data"] = por_cad
        _CACHE_PROJETADO["ts"]   = time.time()
        return por_cad

    except Exception as e:
        logger.error(f"[PROJETADO_NACIONAL] Falha: {e}")
        return _CACHE_PROJETADO["data"] or {}


def listar_abas_disponiveis():
    """Retorna lista de CADs disponíveis na planilha."""
    try:
        wb = _abrir_planilha()
        return [
            sh.title for sh in wb.worksheets()
            if len(sh.title) <= 6 and sh.title[:2].isalpha()
        ]
    except Exception as e:
        logger.error(f"[REPORTE] Erro ao listar abas: {e}\n{traceback.format_exc()}")
        return []


# ───────────────────────────────────────────────────────────────────────────
# Utilitário
# ───────────────────────────────────────────────────────────────────────────

def listar_subcategorias():
    """Retorna lista de todas as subcategorias mapeadas."""
    resultado = []
    for s in SUBCATEGORIAS:
        resultado.append({
            "nome":      s["nome"],
            "area":      s["area"],
            "real_only": False,
            "lProj":     s["lProj"] + 1,
            "lReal":     s["lReal"] + 1,
            "lDelta":    s["lDelta"] + 1,
            "lHC":       s["lHC"] + 1,
        })
    for s in SUBCATEGORIAS_REAL_ONLY:
        resultado.append({
            "nome":      s["nome"],
            "area":      s["area"],
            "real_only": True,
            "lProj":     None,
            "lReal":     s["lReal"] + 1,
            "lDelta":    s["lDelta"] + 1,
            "lHC":       s["lHC"] + 1,
        })
    return resultado