import os
import json
import threading

import gspread
from google.oauth2.service_account import Credentials


SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

_gc_lock      = threading.RLock()
_gc           = None
_users_ss     = None
_forecast_ss  = None
_orcamento_ss = None
_reporte_ss   = None
_sap_ss       = None
_heatmap_ss   = None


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
                    "Credenciais do Google não encontradas. "
                    "Defina GOOGLE_CREDENTIALS_PATH apontando para um arquivo JSON (local), "
                    "ou GOOGLE_SA_JSON com o JSON inline (produção)."
                )
            try:
                info = json.loads(sa_json)
            except json.JSONDecodeError as e:
                raise RuntimeError(f"GOOGLE_SA_JSON inválido: {e}")
            creds = Credentials.from_service_account_info(info, scopes=SCOPES)

        from google.auth.transport.requests import AuthorizedSession
        from requests.adapters import HTTPAdapter

        session = AuthorizedSession(creds)
        adapter = HTTPAdapter(
            pool_connections=30,
            pool_maxsize=30,
            max_retries=0,
        )
        session.mount("https://", adapter)
        session.mount("http://", adapter)

        _gc = gspread.Client(auth=creds, session=session)
        return _gc


# ==========================================
# USERS
# ==========================================
def get_users_spreadsheet():
    global _users_ss
    with _gc_lock:
        if _users_ss:
            return _users_ss
        ssid = os.environ.get("SPREADSHEET_USERS_ID")
        if not ssid:
            raise RuntimeError("SPREADSHEET_USERS_ID não definido no ambiente.")
        _users_ss = _get_gc().open_by_key(ssid)
        return _users_ss


def get_cluster_map():
    """Lê a aba MAPEAMENTO_CLUSTERS da planilha de usuários."""
    ss = get_users_spreadsheet()
    try:
        aba = ss.worksheet('MAPEAMENTO_CLUSTERS')
    except Exception:
        return None, None

    rows = aba.get_all_values()
    if not rows or len(rows) < 2:
        return None, None

    cluster_sheet_map = {}
    cad_to_cluster    = {}

    for row in rows[1:]:
        if len(row) < 2:
            continue
        cluster = str(row[0]).strip()
        cad     = str(row[1]).strip().upper()
        if not cluster or not cad:
            continue
        cluster_sheet_map[cluster] = cluster
        cad_to_cluster[cad]        = cluster

    return cluster_sheet_map, cad_to_cluster


def get_ws_users(name: str):
    return get_users_spreadsheet().worksheet(name)


# ==========================================
# FORECAST
# ==========================================
def get_forecast_spreadsheet():
    global _forecast_ss
    with _gc_lock:
        if _forecast_ss:
            return _forecast_ss
        ssid = os.environ.get("SPREADSHEET_FORECAST_ID")
        if not ssid:
            raise RuntimeError("SPREADSHEET_FORECAST_ID não definido no ambiente.")
        _forecast_ss = _get_gc().open_by_key(ssid)
        return _forecast_ss


def get_ws_forecast(name: str):
    return get_forecast_spreadsheet().worksheet(name)


# ==========================================
# ORÇAMENTO (4+8 — controladoria)
# Mantido para compatibilidade com funções legadas
# ==========================================
def get_orcamento_spreadsheet():
    global _orcamento_ss
    with _gc_lock:
        if _orcamento_ss:
            return _orcamento_ss
        ssid = os.environ.get("ORCAMENTO_SHEET_ID")
        if not ssid:
            raise RuntimeError(
                "ORCAMENTO_SHEET_ID não definido no ambiente. "
                "Adicione o ID da planilha 4+8 ao .env."
            )
        _orcamento_ss = _get_gc().open_by_key(ssid)
        return _orcamento_ss


def get_ws_orcamento(name: str):
    return get_orcamento_spreadsheet().worksheet(name)


# ==========================================
# REPORTE / ORÇAMENTO DETALHADO
# Fonte de verdade para:
#   - ler_orcamento_detalhado()
#   - ler_aba_orcamento()
#   - ler_orcamento_anual_oficial()
# ==========================================
def get_reporte_spreadsheet():
    global _reporte_ss
    with _gc_lock:
        if _reporte_ss:
            return _reporte_ss
        ssid = os.environ.get("REPORTE_DETALHADO_ID") or os.environ.get("ORCAMENTO_SHEET_ID")
        if not ssid:
            raise RuntimeError("REPORTE_DETALHADO_ID não definido no ambiente.")
        _reporte_ss = _get_gc().open_by_key(ssid)
        return _reporte_ss


def get_ws_reporte(name: str):
    return get_reporte_spreadsheet().worksheet(name)


# ==========================================
# SAP BRUTA
# ==========================================
def get_sap_spreadsheet():
    global _sap_ss
    with _gc_lock:
        if _sap_ss:
            return _sap_ss
        ssid = os.environ.get("SAP_SHEET_ID")
        if not ssid:
            raise RuntimeError("SAP_SHEET_ID não definido no ambiente.")
        _sap_ss = _get_gc().open_by_key(ssid)
        return _sap_ss


def get_ws_sap(name: str):
    return get_sap_spreadsheet().worksheet(name)


# ==========================================
# HEATMAP / CONFIG_ATUALIZACAO
# Usado para mapeamento de clusters e config_atualizacao
# ==========================================
def get_heatmap_spreadsheet():
    global _heatmap_ss
    with _gc_lock:
        if _heatmap_ss:
            return _heatmap_ss
        ssid = os.environ.get("HEATMAP_BUDGET_ID") or os.environ.get("SPREADSHEET_FORECAST_ID")
        if not ssid:
            raise RuntimeError("HEATMAP_BUDGET_ID não definido no ambiente.")
        _heatmap_ss = _get_gc().open_by_key(ssid)
        return _heatmap_ss


def get_ws_heatmap(name: str):
    return get_heatmap_spreadsheet().worksheet(name)


# ==========================================
# HELPERS GERAIS
# ==========================================
def ws_get_all_values(ws):
    """Wrapper simples. Retry vive no sheets_retry (app.py)."""
    return ws.get_all_values()


def ws_get_all_records(ws):
    """
    Retorna list[dict] usando a linha 1 como header.
    Remove chaves vazias e ignora linhas totalmente vazias.
    """
    rows = ws.get_all_values()
    if not rows:
        return []

    header = [h.strip() for h in rows[0]]
    out = []
    for r in rows[1:]:
        if not any(str(x).strip() for x in r):
            continue
        d = {}
        for i, key in enumerate(header):
            if not key:
                continue
            val = r[i] if i < len(r) else ""
            d[key] = val.strip() if isinstance(val, str) else val
        out.append(d)
    return out


# ==========================================
# SYSTEM SHEETS
# ==========================================
SYSTEM_SHEETS_SCHEMAS = {
    "Solicitacoes_Pendentes": [
        "ID", "Data_Hora", "Operador", "Email_Operador", "Cluster",
        "CAD", "Categoria", "Sub_Categoria", "Valores_JSON",
        "Justificativa", "Status"
    ],
    "Logs_Auditoria": [
        "Data_Hora", "Operador", "CAD", "Categoria_Sub", "Alteracao", "Justificativa"
    ],
    "Notificacoes": [
        "ID", "Data_Hora", "Destinatario", "Mensagem", "Status"
    ],
    "Gastos_Reais": [
        "ID", "Data_Hora", "Operador", "CAD", "Categoria",
        "Sub_Categoria", "Mes", "Amount", "Descricao"
    ],
}


def ensure_system_sheets():
    """
    Garante que as abas de sistema existam na planilha FORECAST.
    Se não existirem, cria e escreve cabeçalho na primeira linha.
    """
    ss = get_forecast_spreadsheet()
    existing = {ws.title for ws in ss.worksheets()}

    for sheet_name, header in SYSTEM_SHEETS_SCHEMAS.items():
        if sheet_name not in existing:
            ws = ss.add_worksheet(
                title=sheet_name,
                rows=2000,
                cols=max(12, len(header) + 3),
            )
            ws.update(values=[header], range_name="A1")
        else:
            ws = ss.worksheet(sheet_name)
            if not ws.row_values(1):
                ws.update(values=[header], range_name="A1")