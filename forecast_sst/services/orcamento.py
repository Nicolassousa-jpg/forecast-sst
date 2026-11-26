"""Leitura do orçamento (SHE), do realizado e do orçamento anual oficial."""
from cache import cached, sheets_retry
from sheets import get_orcamento_spreadsheet, get_ws_heatmap, get_ws_orcamento, ws_get_all_values

from forecast_sst.extensions import logger
from forecast_sst.services.comum import (
    CATEGORIAS_VALIDAS,
    MES_NUM_TO_ABR,
    normalizar_cad,
    parse_float_secure,
    parse_float_she,
)


@sheets_retry(max_attempts=5)
@cached(ttl_seconds=60, key_prefix="realizado", stale_ttl_seconds=120)
def ler_aba_realizado() -> dict:
    """
    Lê a aba 'SHE' da planilha ORCAMENTO_SHEET_ID (orçamento 4+8).

    Estrutura (linha 3 = header):
      Col E  (idx 4)  = Site          → CAD (ex: NP44)
      Col O  (idx 14) = Dados         → Categoria
      Col P  (idx 15) = Classificação → só 'Absoluto'
      Col AO (idx 40) = 202601        → JAN
      ...
      Col AZ (idx 51) = 202608        → AGO

    Retorna apenas meses fechados (JAN → AGO).
    """
    COL_MESES = {
        '202601': 'JAN', '202602': 'FEV', '202603': 'MAR', '202604': 'ABR',
        '202605': 'MAI', '202606': 'JUN', '202607': 'JUL', '202608': 'AGO',
    }
    IGNORAR_DADOS = {'-', 'HC TOTAL', 'SLS OUT', 'TOTAL', ''}
    IDX_SITE    = 4   # col E
    IDX_DADOS   = 14  # col O
    IDX_CLASSIF = 15  # col P

    try:
        ss = get_orcamento_spreadsheet()
        ws = ss.worksheet("SHE")
        linhas = ws_get_all_values(ws)

        if not linhas or len(linhas) < 4:
            logger.warning("[REALIZADO] Aba SHE vazia ou sem dados.")
            return {}

        # Linha 3 (índice 2) = header
        header = [str(c or '').strip() for c in linhas[2]]

        # Detecta índices dos meses pelo header
        col_mes_idx = {}
        for i, h in enumerate(header):
            if h.strip() in COL_MESES:
                mes = COL_MESES[h.strip()]
                if mes not in col_mes_idx:  # ✅ só pega a primeira ocorrência
                    col_mes_idx[mes] = i

        if not col_mes_idx:
            logger.error("[REALIZADO] Nenhuma coluna de mês detectada no header.")
            return {}

        logger.info(f"[REALIZADO] Meses detectados: {sorted(col_mes_idx.keys())}")

        realizado = {}
        processadas = 0
        ignoradas = 0

        for i, row in enumerate(linhas[3:], start=4):
            try:
                site_raw  = str(row[IDX_SITE]    if IDX_SITE    < len(row) else '').strip()
                dados_raw = str(row[IDX_DADOS]   if IDX_DADOS   < len(row) else '').strip()
                classif   = str(row[IDX_CLASSIF] if IDX_CLASSIF < len(row) else '').strip()

                if not site_raw or not dados_raw:
                    ignoradas += 1
                    continue

                if classif.strip().capitalize() != 'Absoluto':
                    ignoradas += 1
                    continue

                if dados_raw.upper() in IGNORAR_DADOS:
                    ignoradas += 1
                    continue

                cad = normalizar_cad(site_raw)

                valores_mes = {
                    mes: parse_float_secure(row[idx]) if idx < len(row) else 0.0
                    for mes, idx in col_mes_idx.items()
                }

                chave = f"{cad}__{dados_raw}"
                if chave in realizado:
                    for mes, val in valores_mes.items():
                        realizado[chave][mes] = realizado[chave].get(mes, 0.0) + val
                else:
                    realizado[chave] = valores_mes

                processadas += 1

            except Exception as e:
                ignoradas += 1
                if ignoradas <= 5:
                    logger.warning(f"[REALIZADO] Linha {i}: {e}")

        logger.info(
            f"[REALIZADO] SHE lida: {processadas} linhas válidas, "
            f"{ignoradas} ignoradas. "
            f"CADs: {sorted({k.split('__')[0] for k in realizado})}"
        )
        return realizado

    except Exception as e:
        logger.error(f"[REALIZADO] Erro ao ler aba SHE: {e}")
        return {}

    
# ==============================================================================
# Y?. LEITURA DETALHADA DO ORCAMENTO (SHE) -- sem fazer soma
# ==============================================================================

SHE_MES_HEADERS_FY2026 = {
    "202601": "JAN", "202602": "FEV", "202603": "MAR",
    "202604": "ABR", "202605": "MAI", "202606": "JUN",
    "202607": "JUL", "202608": "AGO", "202609": "SET",
    "202610": "OUT", "202611": "NOV", "202612": "DEZ",
}

SHE_LINHAS_TOTALIZADORAS = {
    "TOTAL", "HC TOTAL", "SIS OUT", "SISOUT",
}


@sheets_retry(max_attempts=3)
@cached(ttl_seconds=60, key_prefix="ultima_atualizacao_orcamento", stale_ttl_seconds=120)
def ler_ultima_atualizacao_orcamento() -> dict:
    """
    Lê datas de atualização da aba config_atualizacao
    na planilha HEATMAP_BUDGET_ID.

    Estrutura esperada na aba:
      A                              | B
      ultima_atualizacao_orcamento   | 03/09/2026 16:00
      ultima_atualizacao_forecast    | 03/09/2026 14:30
      ultima_atualizacao_realizado   | 01/09/2026 09:00
    """
    try:
        ws   = get_ws_heatmap("config_atualizacao")
        rows = ws.get_all_values()
        resultado = {}
        for row in rows:
            if len(row) < 2:
                continue
            chave = str(row[0]).strip()
            valor = str(row[1]).strip()
            if chave and valor:
                resultado[chave] = valor
        logger.info(f"[ULTIMA_ATUALIZACAO] Lido: {resultado}")
        return resultado
    except Exception as e:
        logger.warning(f"[ULTIMA_ATUALIZACAO] Falha ao ler config_atualizacao: {e}")
        return {}
    

@sheets_retry(max_attempts=5)
@cached(ttl_seconds=120, key_prefix="orcamento_detalhado", stale_ttl_seconds=300)
def ler_orcamento_detalhado() -> dict:
    """
    YZ Lê a SHE linha-por-linha (por CAD + Categoria) sem fazer NENHUMA soma.
    """
    try:
        ws = get_ws_orcamento("SHE")
    except Exception as e:
        logger.warning(f"Aba 'SHE' não encontrada para orçamento detalhado: {e}")
        return {}

    values = ws_get_all_values(ws)
    if not values or len(values) < 3:
        return {}

    header_idx = None
    for i, row in enumerate(values):
        up = [str(x).strip().upper() for x in row]
        if "SITE" in up and "DADOS" in up:
            header_idx = i
            break

    if header_idx is None:
        logger.error("SHE detalhada: header (Site + Dados) não encontrado")
        return {}

    headers = [str(h).strip() for h in values[header_idx]]

    try:
        idx_site = next(i for i, h in enumerate(headers) if h.upper() == "SITE")
        idx_dados = next(i for i, h in enumerate(headers) if h.upper() == "DADOS")
    except StopIteration:
        logger.error("SHE detalhada: colunas 'Site' ou 'Dados' não encontradas")
        return {}

    mes_cols: dict = {}
    for i, h in enumerate(headers):
        h_clean = str(h).strip()
        if h_clean in SHE_MES_HEADERS_FY2026 and SHE_MES_HEADERS_FY2026[h_clean] not in mes_cols:
            mes_cols[SHE_MES_HEADERS_FY2026[h_clean]] = i

    idx_fy = None
    for i, h in enumerate(headers):
        if str(h).strip().upper() in ("FY2026", "FY26"):
            idx_fy = i
            break

    if not mes_cols:
        logger.error("SHE detalhada: nenhuma coluna mensal (202601-202612) encontrada")
        return {}

    if idx_fy is None:
        logger.warning("SHE detalhada: coluna FY2026 (Acumulado) não encontrada")

    logger.info(
        f"SHE detalhada: header linha {header_idx + 1}, "
        f"Site=col{idx_site + 1}, Dados=col{idx_dados + 1}, "
        f"meses={len(mes_cols)}, FY=col{idx_fy + 1 if idx_fy else 'N/A'}"
    )

    resultado: dict = {}
    linhas_ignoradas = 0
    linhas_processadas = 0

    for row in values[header_idx + 1:]:
        if len(row) <= max(idx_site, idx_dados):
            continue

        cad = str(row[idx_site]).strip()
        categoria = str(row[idx_dados]).strip()

        if not cad or not categoria:
            continue

        if categoria.upper() in SHE_LINHAS_TOTALIZADORAS:
            linhas_ignoradas += 1
            continue

        valores_mes: dict = {}
        for nome_mes, col_idx in mes_cols.items():
            bruto = row[col_idx] if col_idx < len(row) else ""
            valores_mes[nome_mes] = parse_float_she(bruto)

        if idx_fy is not None and idx_fy < len(row):
            valores_mes["ACUMULADO"] = parse_float_she(row[idx_fy])
        else:
            valores_mes["ACUMULADO"] = 0.0

        if cad not in resultado:
            resultado[cad] = {}
        resultado[cad][categoria] = valores_mes
        linhas_processadas += 1

    logger.info(
        f"SHE detalhada: {linhas_processadas} linhas processadas, "
        f"{linhas_ignoradas} totalizadoras ignoradas, "
        f"{len(resultado)} CADs únicos"
    )

    return resultado


@sheets_retry(max_attempts=5)
@cached(ttl_seconds=120, key_prefix="orcamento", stale_ttl_seconds=300)
def ler_aba_orcamento() -> dict:
    """
    Lê a aba 'SHE' da planilha externa 4+8 (orçamento oficial -- controladoria).
    """
    try:
        ws = get_ws_orcamento("SHE")
    except Exception as e:
        logger.warning(f"Aba 'SHE' (orçamento externo) não encontrada: {e}")
        return {}

    values = ws_get_all_values(ws)
    if not values or len(values) < 3:
        return {}

    header_idx = None
    for i, row in enumerate(values):
        up = [str(x).strip().upper() for x in row]
        if "SITE" in up and "DADOS" in up:
            header_idx = i
            break

    if header_idx is None:
        logger.error("Aba 'SHE': header (Site + Dados) não encontrado.")
        return {}

    headers = [str(h).strip() for h in values[header_idx]]
    headers_up = [h.upper() for h in headers]
    data_rows = values[header_idx + 1:]

    logger.info(f"Aba 'SHE': header detectado na linha {header_idx + 1}.")

    try:
        idx_site = headers_up.index("SITE")
        idx_dados = headers_up.index("DADOS")
    except ValueError as e:
        logger.error(f"Aba 'SHE': colunas obrigatórias ausentes: {e}")
        return {}

    meses_por_ano = {}

    for i, h in enumerate(headers):
        h_clean = str(h).strip()
        if len(h_clean) == 6 and h_clean.isdigit():
            ano = h_clean[:4]
            mes_num = h_clean[4:]
            if mes_num in MES_NUM_TO_ABR:
                mes_abr = MES_NUM_TO_ABR[mes_num]
                meses_por_ano.setdefault(ano, {})[mes_abr] = i

    if not meses_por_ano:
        logger.warning("Aba 'SHE': nenhuma coluna de mês detectada.")
        return {}

    logger.info(
        f"Aba 'SHE': anos detectados = {sorted(meses_por_ano.keys())}, "
        f"meses por ano = {[(a, len(m)) for a, m in meses_por_ano.items()]}"
    )

    orcamento = {}
    linhas_processadas = 0
    linhas_ignoradas = 0
    cads_detectados = set()

    for r in data_rows:
        if len(r) <= max(idx_site, idx_dados):
            linhas_ignoradas += 1
            continue

        site_raw = str(r[idx_site]).strip()
        dados_raw = str(r[idx_dados]).strip()

        if not site_raw or not dados_raw:
            linhas_ignoradas += 1
            continue

        if dados_raw not in CATEGORIAS_VALIDAS:
            linhas_ignoradas += 1
            continue

        cad_norm = normalizar_cad(site_raw)
        if not cad_norm or cad_norm.upper() in ("BRASIL", "TOTAL"):
            linhas_ignoradas += 1
            continue

        cads_detectados.add(cad_norm)
        key = f"{cad_norm}__{dados_raw}"

        valores_por_ano = {}
        for ano, mes_cols in meses_por_ano.items():
            valores_mes = {}
            for mes, col_idx in mes_cols.items():
                if col_idx < len(r):
                    valores_mes[mes] = parse_float_secure(r[col_idx])
                else:
                    valores_mes[mes] = 0.0
            valores_por_ano[ano] = valores_mes

        if key in orcamento:
            for ano, valores_mes in valores_por_ano.items():
                if ano in orcamento[key]:
                    for mes, val in valores_mes.items():
                        orcamento[key][ano][mes] = orcamento[key][ano].get(mes, 0.0) + val
                else:
                    orcamento[key][ano] = valores_mes
        else:
            orcamento[key] = valores_por_ano

        linhas_processadas += 1

    logger.info(
        f"Orçamento (SHE) lido: {linhas_processadas} linhas processadas, "
        f"{linhas_ignoradas} ignoradas. "
        f"CADs detectados: {len(cads_detectados)}"
    )
    return orcamento


# ==========================================
# Y?. LEITURA DO ORCAMENTO ANUAL OFICIAL (linha "Total" -- coluna BE = FY2026)
# ==========================================
@sheets_retry(max_attempts=5)
@cached(ttl_seconds=120, key_prefix="orcamento_anual", stale_ttl_seconds=300)
def ler_orcamento_anual_oficial() -> dict:
    """
    Lê SOMENTE a linha 'Total' de cada CAD na aba SHE e retorna o valor
    anual oficial publicado pela controladoria (coluna BE = "FY2026").
    """
    try:
        ws = get_ws_orcamento("SHE")
    except Exception as e:
        logger.warning(f"Aba 'SHE' (orçamento anual) não encontrada: {e}")
        return {}

    values = ws_get_all_values(ws)
    if not values or len(values) < 3:
        return {}

    header_idx = None
    for i, row in enumerate(values):
        up = [str(x).strip().upper() for x in row]
        if "SITE" in up and "DADOS" in up:
            header_idx = i
            break

    if header_idx is None:
        logger.error("ler_orcamento_anual_oficial: header não encontrado.")
        return {}

    headers = [str(h).strip() for h in values[header_idx]]
    headers_up = [h.upper() for h in headers]

    try:
        idx_site = headers_up.index("SITE")
        idx_dados = headers_up.index("DADOS")
    except ValueError as e:
        logger.error(f"ler_orcamento_anual_oficial: colunas obrigatórias ausentes: {e}")
        return {}

    idx_fy = None
    for i, h in enumerate(headers_up):
        h_clean = h.replace(" ", "")
        if h_clean in ("FY2026", "FY26"):
            idx_fy = i
            break

    if idx_fy is None:
        logger.error("ler_orcamento_anual_oficial: coluna FY2026 não encontrada.")
        return {}

    logger.info(
        f"ler_orcamento_anual_oficial: header linha {header_idx + 1}, "
        f"col Site={idx_site}, col Dados={idx_dados}, col FY2026={idx_fy}"
    )

    data_rows = values[header_idx + 1:]
    orcamento_anual = {}
    encontrados = 0
    ignorados_mlb = 0

    for r in data_rows:
        if len(r) <= max(idx_site, idx_dados, idx_fy):
            continue

        site_raw = str(r[idx_site]).strip()
        dados_raw = str(r[idx_dados]).strip()
        valor_raw = r[idx_fy] if idx_fy < len(r) else ""

        if dados_raw.lower() != "total":
            continue

        if not site_raw:
            continue

        cad_norm = normalizar_cad(site_raw)
        if not cad_norm:
            continue

        if cad_norm.upper() == "BRASIL":
            ignorados_mlb += 1
            continue

        valor = parse_float_secure(valor_raw)
        if valor > 0:
            orcamento_anual[cad_norm] = orcamento_anual.get(cad_norm, 0.0) + valor
            encontrados += 1

    logger.info(
        f"ler_orcamento_anual_oficial: {encontrados} CADs com Total, "
        f"{ignorados_mlb} BRASIL ignorado(s)."
    )
    return orcamento_anual
