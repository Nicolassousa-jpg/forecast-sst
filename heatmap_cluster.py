# ===========================================================================
# heatmap_cluster.py — Heatmap de Performance por Cluster
# Budget: planilha por cluster | Realizado: planilha por CAD
# ===========================================================================

import os
import json
import time
import logging
import threading
import gspread
from google.oauth2.service_account import Credentials

logger = logging.getLogger(__name__)

# ── IDs das planilhas ────────────────────────────────────────────────────────
HEATMAP_BUDGET_ID    = os.environ.get('HEATMAP_BUDGET_ID') or os.environ.get('SPREADSHEET_FORECAST_ID', '')
HEATMAP_REALIZADO_ID = os.environ.get('REPORTE_SHEET_ID', '')

# ── Mapeamento de abas do Budget ─────────────────────────────────────────────
CLUSTERS = {
    'Capital + Leste':          'Capital + Leste',
    'Capital + Sul':          'Capital + Sul',
    'Cluster Especialidades': 'Cluster Especialidades',
    'Cluster Litoral':  'Cluster Litoral',
    'Centro-Oeste':                  'Centro-Oeste',
}

# ── CADs por cluster (com prefixo BR — igual ao nome das abas na planilha) ───
CADS_POR_CLUSTER = {
    'Capital + Leste':          ['BRRX01','BRNP18','BRNP38','BRNP56','BRNP54','BRNP45'],
    'Capital + Sul':          ['BRPX04','BRSZ03','BRNP44','BRNP51','BRNP07','BRNP28'],
    'Cluster Especialidades': ['BRDV01','BRDV04','BRDV05','BRNP55','BRNP33','BRNP49','BRNP11'],
    'Cluster Litoral':  ['BRVB04','BRVB03','BRPQ03'],
    'Centro-Oeste':                  ['BRMZ09','BRMZ07','BRMZ06','BRMZ03'],
}

MESES_ORDEM = ['JAN','FEV','MAR','ABR','MAI','JUN','JUL','AGO','SET','OUT','NOV','DEZ']

SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
    'https://www.googleapis.com/auth/drive',
]

# ── Cache ────────────────────────────────────────────────────────────────────
_cache      = {}
_cache_lock = threading.Lock()
_CACHE_TTL  = 300  # 5 minutos

_gc      = None
_gc_lock = threading.Lock()


# ── Auth ─────────────────────────────────────────────────────────────────────
def _get_gc():
    from demo_sheets import is_demo, get_demo_client
    if is_demo():
        return get_demo_client()
    global _gc
    with _gc_lock:
        if _gc:
            return _gc
        creds    = None
        cred_path = os.environ.get('GOOGLE_CREDENTIALS_PATH', 'credentials.json')
        if cred_path and os.path.exists(cred_path):
            creds = Credentials.from_service_account_file(cred_path, scopes=SCOPES)
        if creds is None:
            sa_json = os.environ.get('GOOGLE_SA_JSON', '').strip()
            if not sa_json:
                raise RuntimeError('[HEATMAP] Credenciais não encontradas.')
            creds = Credentials.from_service_account_info(
                json.loads(sa_json), scopes=SCOPES
            )
        _gc = gspread.authorize(creds)
        return _gc


# ── Parse valor ──────────────────────────────────────────────────────────────
def _parse(val):
    if val is None or val == '':
        return 0.0
    s = str(val).strip()
    if '#' in s:
        return 0.0
    s = s.replace('R$', '').replace(' ', '').replace('.', '').replace(',', '.')
    try:
        return float(s)
    except ValueError:
        return 0.0


# ── Lê Budget por cluster ────────────────────────────────────────────────────
def _ler_budget_cluster(gc, nome_cluster, nome_aba):
    """
    Lê a aba do cluster na planilha de Budget.
    Retorna dict: { mes: total_R$ }
    """
    try:
        wb  = gc.open_by_key(HEATMAP_BUDGET_ID)
        aba = wb.worksheet(nome_aba)
    except Exception as e:
        logger.error(f'[HEATMAP] Aba Budget "{nome_aba}" não encontrada: {e}')
        return {}

    rows = aba.get_all_values()
    if len(rows) < 2:
        return {}

    # Header na linha 2 (índice 1)
    header = [str(h).strip().upper() for h in rows[1]]

    # Detecta colunas dos meses
    col_meses = {}
    for idx, h in enumerate(header):
        # Aceita tanto 'JAN' quanto '202601' etc
        h_clean = h[:3]
        if h_clean in MESES_ORDEM:
            col_meses[h_clean] = idx

    if not col_meses:
        logger.warning(f'[HEATMAP] Nenhum mês encontrado no header de "{nome_aba}". Header: {header[:15]}')
        return {}

    totais = {m: 0.0 for m in MESES_ORDEM}

    for row in rows[2:]:  # pula linha 1 (título) e linha 2 (header)
        if not row or len(row) < 4:
            continue
        for mes, idx in col_meses.items():
            if idx < len(row):
                totais[mes] += _parse(row[idx])

    return totais


# ── Lê Realizado por CAD (planilha de Reporte) ───────────────────────────────
def _ler_realizado_cad(gc, cad):
    """
    Lê o Custo Total Real (linha 16, base 1) de cada mês para um CAD.
    Tenta com prefixo BR e sem prefixo BR automaticamente.
    Retorna dict: { mes: valor_R$ }
    """
    try:
        wb = gc.open_by_key(HEATMAP_REALIZADO_ID)
    except Exception as e:
        logger.error(f'[HEATMAP] Erro ao abrir planilha Realizado: {e}')
        return {}

    # ── Tenta nomes possíveis: com BR, sem BR, uppercase ──────────────────
    cad_upper = cad.strip().upper()
    if cad_upper.startswith('BR'):
        nomes_tentar = [cad_upper, cad_upper[2:]]       # ex: BRNP18, NP18
    else:
        nomes_tentar = [f'BR{cad_upper}', cad_upper]    # ex: BRNP18, NP18

    aba = None
    nome_encontrado = None
    for nome in nomes_tentar:
        try:
            aba = wb.worksheet(nome)
            nome_encontrado = nome
            break
        except Exception:
            continue

    if aba is None:
        logger.warning(f'[HEATMAP] Aba "{cad}" não encontrada (tentou: {nomes_tentar})')
        return {}

    try:
        # Linha 16 = Custo Total Real
        # Colunas E→P = índices 4→15 = meses JAN→DEZ
        linha = aba.row_values(16)
        totais = {}
        for i, mes in enumerate(MESES_ORDEM):
            col_idx = 4 + i
            val = linha[col_idx] if col_idx < len(linha) else 0
            totais[mes] = _parse(val)
        logger.debug(f'[HEATMAP] Realizado "{nome_encontrado}": {totais}')
        return totais
    except Exception as e:
        logger.error(f'[HEATMAP] Erro ao ler realizado de "{cad}": {e}')
        return {}


# ── Calcula heatmap ───────────────────────────────────────────────────────────
def calcular_heatmap():
    """
    Retorna lista de clusters com performance por mês:
    [
        {
            cluster:     str,
            cads:        [str],
            n_cads:      int,
            budget:      { JAN: R$, ... },
            realizado:   { JAN: R$, ... },
            performance: {
                JAN: { budget, realizado, pct, status, delta },
                ...
            },
            total_budget:    float,
            total_realizado: float,
        }
    ]
    """
    # ── Verifica cache ────────────────────────────────────────────────────
    with _cache_lock:
        entry = _cache.get('heatmap')
        if entry and (time.time() - entry['ts']) < _CACHE_TTL:
            logger.debug('[HEATMAP] Retornando do cache')
            return entry['data']

    # ── Autentica ─────────────────────────────────────────────────────────
    try:
        gc = _get_gc()
    except Exception as e:
        logger.error(f'[HEATMAP] Erro de autenticação: {e}')
        return []

    resultado = []

    for nome_cluster, nome_aba in CLUSTERS.items():
        cads = CADS_POR_CLUSTER.get(nome_cluster, [])

        logger.info(f'[HEATMAP] Processando cluster "{nome_cluster}" '
                    f'({len(cads)} CADs esperados)')

        # ── Budget do cluster ──────────────────────────────────────────────
        budget_cluster = _ler_budget_cluster(gc, nome_cluster, nome_aba)
        if not budget_cluster:
            logger.warning(f'[HEATMAP] Budget vazio para "{nome_cluster}"')
            budget_cluster = {m: 0.0 for m in MESES_ORDEM}

        # ── Realizado = soma dos CADs do cluster ───────────────────────────
        realizado_cluster = {m: 0.0 for m in MESES_ORDEM}
        cads_encontrados  = []

        for cad in cads:
            real_cad = _ler_realizado_cad(gc, cad)
            if real_cad:
                cads_encontrados.append(cad)
                for mes in MESES_ORDEM:
                    realizado_cluster[mes] += real_cad.get(mes, 0.0)
            else:
                logger.warning(f'[HEATMAP] CAD "{cad}" sem dados de realizado')

        logger.info(f'[HEATMAP] "{nome_cluster}": '
                    f'{len(cads_encontrados)}/{len(cads)} CADs encontrados')

        # ── Performance por mês ────────────────────────────────────────────
        mes_atual = __import__('datetime').date.today().month - 1  # 0-indexed

        performance = {}
        for i, mes in enumerate(MESES_ORDEM):
            bud  = budget_cluster.get(mes, 0.0)
            real = realizado_cluster.get(mes, 0.0)
            eh_futuro = i > mes_atual

            if bud == 0 and real == 0:
                status = 'vazio'
                pct    = None
            elif bud == 0:
                status = 'sem_budget'
                pct    = None
            elif real == 0 and eh_futuro:
                # Mês futuro sem realizado — não é problema, só não tem dado
                status = 'vazio'
                pct    = None
            elif real == 0:
                status = 'sem_realizado'
                pct    = round((real / bud) * 100, 1)
            else:
                pct = round((real / bud) * 100, 1)
                if pct <= 80:
                    status = 'ótimo'        # Verde escuro
                elif pct <= 95:
                    status = 'bom'          # Verde claro
                elif pct <= 105:
                    status = 'ok'           # Amarelo
                elif pct <= 120:
                    status = 'atenção'      # Laranja
                else:
                    status = 'crítico'      # Vermelho

            performance[mes] = {
                'budget':    round(bud,        2),
                'realizado': round(real,       2),
                'delta':     round(real - bud, 2),
                'pct':       pct,
                'status':    status,
                'futuro':    eh_futuro,
            }

        resultado.append({
            'cluster':         nome_cluster,
            'cads':            cads_encontrados,
            'n_cads':          len(cads_encontrados),
            'budget':          {m: round(budget_cluster.get(m, 0),    2) for m in MESES_ORDEM},
            'realizado':       {m: round(realizado_cluster.get(m, 0), 2) for m in MESES_ORDEM},
            'performance':     performance,
            'total_budget':    round(sum(budget_cluster.values()),    2),
            'total_realizado': round(sum(realizado_cluster.values()), 2),
        })

    # ── Salva cache ───────────────────────────────────────────────────────
    with _cache_lock:
        _cache['heatmap'] = {'data': resultado, 'ts': time.time()}

    logger.info(f'[HEATMAP] Calculado com sucesso: {len(resultado)} clusters')
    return resultado


# ── Invalida cache ────────────────────────────────────────────────────────────
def invalidar_cache_heatmap():
    with _cache_lock:
        _cache.pop('heatmap', None)
    logger.info('[HEATMAP] Cache invalidado')