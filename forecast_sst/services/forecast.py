"""Leitura das abas de forecast por cluster, logs de auditoria e gastos reais."""
from cache import cached, sheets_retry
from sheets import get_forecast_spreadsheet, get_ws_forecast, ws_get_all_records, ws_get_all_values

from forecast_sst.extensions import logger
from forecast_sst.services.comum import get_cluster_sheet_map, normalizar_cad, parse_float_secure


# ?? stale_ttl alto: a lista de abas muda muito raramente ??????????????????????
@sheets_retry(max_attempts=5)
@cached(ttl_seconds=300, key_prefix="aba_real", stale_ttl_seconds=600)
def encontrar_nome_real_da_aba(cluster_usuario: str):
    ss = get_forecast_spreadsheet()
    abas_reais = [ws.title for ws in ss.worksheets()]

    def _normalizar(s: str) -> str:
        return (
            str(s).strip().lower()
            .replace(" ", "")
            .replace("cluster", "")
            .replace("+", "")
            .replace("á", "a").replace("ã", "a").replace("é", "e")
            .replace("í", "i").replace("ó", "o")
        )

    nome_conceitual = get_cluster_sheet_map().get(cluster_usuario, cluster_usuario)
    norm_procurado = _normalizar(nome_conceitual)

    for aba in abas_reais:
        if _normalizar(aba) == norm_procurado:
            return aba
    for aba in abas_reais:
        norm_aba = _normalizar(aba)
        if norm_procurado in norm_aba or norm_aba in norm_procurado:
            return aba
    return None


def _detect_header_idx(values_2d):
    for i, row in enumerate(values_2d):
        up = [str(x).strip().upper() for x in row]
        if "CAD" in up and ("CATEGORIA" in up or "SUB CATEGORIA" in up):
            return i
    return 0

# ?? stale_ttl: serve dado vencido em background enquanto atualiza ?????????????
@sheets_retry(max_attempts=5)
@cached(ttl_seconds=60, key_prefix="forecast_aba", stale_ttl_seconds=120)
def ler_planilha_forecast_por_aba(nome_aba: str):
    ws = get_ws_forecast(nome_aba)
    values = ws_get_all_values(ws)
    if not values:
        return [], [], []

    header_idx = _detect_header_idx(values)
    headers = [str(h).strip() for h in values[header_idx]]
    data_rows = values[header_idx + 1:]

    def idx_col_exact(name_upper: str):
        for idx, h in enumerate(headers):
            if str(h).strip().upper() == name_upper:
                return idx
        return None

    idx_cad = idx_col_exact("CAD")
    if idx_cad is None:
        return [], [], headers

    idx_sub = None
    for idx, h in enumerate(headers):
        hu = str(h).upper()
        if "SUB" in hu and "CATEG" in hu:
            idx_sub = idx
            break
    if idx_sub is None:
        return [], [], headers

    idx_end = len(headers)
    for idx, h in enumerate(headers):
        if "COMENT" in str(h).upper():
            idx_end = idx
            break

    colunas_meses = [
        h for h in headers[idx_sub + 1: idx_end]
        if h and not str(h).startswith("Unnamed")
    ]

    out = []
    for r in data_rows:
        if len(r) <= idx_cad:
            continue
        cad = str(r[idx_cad]).strip()
        if not cad:
            continue

        d = {}
        for i, h in enumerate(headers):
            if not h:
                continue
            d[h] = r[i] if i < len(r) else ""

        for m in colunas_meses:
            d[m] = parse_float_secure(d.get(m))

        out.append(d)

    return out, colunas_meses, headers
    

# ==========================================================================
# Helpers cacheados pra atividade recente
# ==========================================================================

@sheets_retry(max_attempts=5)
@cached(ttl_seconds=60, key_prefix="logs_auditoria_full", stale_ttl_seconds=120)
def _ler_logs_auditoria_full():
    """Lê toda a aba Logs_Auditoria. Cache de 60s + stale 120s."""
    try:
        ws = get_ws_forecast("Logs_Auditoria")
        return ws_get_all_records(ws)
    except Exception as e:
        logger.warning(f"Falha ao ler Logs_Auditoria (cache): {e}")
        return []


@sheets_retry(max_attempts=5)
@cached(ttl_seconds=60, key_prefix="gastos_reais_full", stale_ttl_seconds=120)
def _ler_gastos_reais_full():
    """Lê toda a aba Gastos_Reais. Cache de 60s + stale 120s."""
    try:
        ws = get_ws_forecast("Gastos_Reais")
        return ws_get_all_records(ws)
    except Exception as e:
        logger.warning(f"Falha ao ler Gastos_Reais (cache): {e}")
        return []

def _filtrar_orc_det(orc_det: dict, cads_visiveis: set) -> dict:
    resultado = {}
    logger.info(f"[ORC_DET_FILTRO] cads_visiveis={cads_visiveis}")
    logger.info(f"[ORC_DET_FILTRO] chaves em orc_det={list(orc_det.keys())}")
    for cad, cats in orc_det.items():
        norm = normalizar_cad(cad)
        passou = norm in cads_visiveis
        logger.info(f"[ORC_DET_FILTRO] cad={cad!r} → norm={norm!r} → passou={passou}")
        if passou:
            resultado[cad] = cats
    logger.info(f"[ORC_DET_FILTRO] resultado final={list(resultado.keys())}")
    return resultado

def _normalizar_id_para_comparacao(raw):
    if raw is None:
        return ""
    s = str(raw).strip()
    if not s:
        return ""

    if s.upper().startswith("ID-"):
        s = s[3:].strip()

    if "E+" in s.upper() or "e+" in s:
        try:
            s_norm = s.replace(",", ".")
            valor = float(s_norm)
            return str(int(valor))
        except (ValueError, OverflowError):
            pass

    return s


def _find_row_index_by_id(ws, target_id):
    values = ws_get_all_values(ws)
    if not values:
        return None, None
    header = values[0]
    try:
        id_col = [h.strip().upper() for h in header].index("ID")
    except ValueError:
        id_col = 0

    target_norm = _normalizar_id_para_comparacao(target_id)
    if not target_norm:
        return None, None

    for i, r in enumerate(values[1:], start=2):
        if id_col < len(r):
            row_id_norm = _normalizar_id_para_comparacao(r[id_col])
            if row_id_norm == target_norm:
                d = {}
                for cidx, h in enumerate(header):
                    if not h:
                        continue
                    d[h.strip()] = r[cidx] if cidx < len(r) else ""
                return i, d

    return None, None

def _update_cells_by_header(ws, row_index_1based: int, updates: dict):
    header = ws.row_values(1)
    header_up = [h.strip() for h in header]
    cells = []
    for k, v in updates.items():
        if k not in header_up:
            continue
        col = header_up.index(k) + 1
        cells.append((row_index_1based, col, v))
    if not cells:
        return
    cell_list = ws.range(
        min(r for r, c, v in cells), min(c for r, c, v in cells),
        max(r for r, c, v in cells), max(c for r, c, v in cells)
    )
    lookup = {(r, c): v for r, c, v in cells}
    for cell in cell_list:
        key = (cell.row, cell.col)
        if key in lookup:
            cell.value = lookup[key]
    ws.update_cells(cell_list, value_input_option="USER_ENTERED")
