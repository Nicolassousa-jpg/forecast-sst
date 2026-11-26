"""Leitura e normalização da aba FORECAST_SAP."""
import re

from cache import cached, sheets_retry
from sheets import get_ws_forecast, ws_get_all_values

from forecast_sst.extensions import logger
from forecast_sst.services.comum import parse_float_secure


# ==========================================================================
# 📊 FORECAST SAP — Comparação com dados do ERP
# ==========================================================================

MESES_FORECAST_SAP = ["JUL", "AGO", "SET", "OUT", "NOV", "DEZ"]


def _parse_categoria_sap(raw: str):
    """
    Extrai tipo (Forecast/SAP) e sub-categoria de textos como:
      "FORECAST EPI"    -> ("Forecast", "EPI")
      "SAP EPI"         -> ("SAP", "EPI")
      "FORECAST 710013" -> ("Forecast", "710013")
      "SAP 710013"      -> ("SAP", "710013")
    """
    s = str(raw or "").strip()
    if not s:
        return ("", "")
    upper = s.upper()
    if upper.startswith("FORECAST "):
        return ("Forecast", s[len("FORECAST "):].strip())
    if upper.startswith("SAP "):
        return ("SAP", s[len("SAP "):].strip())
    return ("", s)


# Mapeamento conta → categoria SAP
_SAP_CONTA_CATEGORIA = {
    "710007":     "EPI",
    "5305020003": "EPI",
    "710013":     "710013",
    "5305020037": "710013",
}

def _limpar_cad_sap(valor: str) -> str:
    """'0I_BRNP09' → 'NP09'  |  '0I_NP45' → 'NP45'  |  'BRVB04' → 'VB04'"""
    import re
    cad = str(valor or "").strip()
    cad = re.sub(r"^0I_", "", cad)
    cad = re.sub(r"^BR",  "", cad)
    return cad.upper()

def _extrair_conta_sap(cc_razao: str) -> str | None:
    """Busca conta alvo dentro do campo CC Razão (busca parcial)."""
    texto = str(cc_razao or "").strip()
    for conta in _SAP_CONTA_CATEGORIA:
        if conta in texto:
            return conta
    return None

def _parse_mes_sap(data_val) -> int | None:
    """Extrai número do mês de datetime, 'dd/mm/yyyy' ou 'yyyy-mm-dd'."""
    import re
    if data_val is None or data_val == "":
        return None
    if hasattr(data_val, "month"):
        return data_val.month
    s = str(data_val).strip()
    m = re.match(r"\d{1,2}/(\d{1,2})/\d{4}", s)
    if m:
        return int(m.group(1))
    m = re.match(r"\d{4}-(\d{2})-\d{2}", s)
    if m:
        return int(m.group(1))
    return None

@sheets_retry(max_attempts=5)
@cached(ttl_seconds=1800, key_prefix="forecast_sap", stale_ttl_seconds=3600)
def ler_aba_forecast_sap():
    """
    Lê a aba FORECAST_SAP da planilha principal e retorna estrutura
    compatível com o frontend.

    Estrutura esperada da aba (colunas):
      A = CAD
      B = CATEGORIA  (ex: "FORECAST EPI", "SAP EPI REALIZADO", "SAP EPI A REALIZAR",
                           "FORECAST 710013", "SAP 710013 REALIZADO", "SAP 710013 A REALIZAR")
      C = JUL
      D = AGO
      E = SET
      F = OUT
      G = NOV
      H = DEZ
      I = VARIAÇÃO R$   (ignorado aqui — calculado no frontend)
      J = VARIAÇÃO %    (ignorado aqui — calculado no frontend)

    Retorna:
    {
      "cads": ["VB04", ...],
      "sub_categorias": ["EPI", "710013"],
      "meses": ["JUL", "AGO", "SET", "OUT", "NOV", "DEZ"],
      "por_cad": {
        "DV05": {
          "EPI": {
            "Forecast":    {"JUL": 132023, ...},
            "SAP":         {"JUL": 241516, ...},
            "A_REALIZAR":  {"JUL": 36351,  ...},
          },
          "710013": {
            "Forecast":    {"JUL": 357171, ...},
            "SAP":         {"JUL": 536644, ...},
            "A_REALIZAR":  {"JUL": 879057, ...},
          }
        }
      }
    }
    """
    from collections import defaultdict

    resultado = {
        "cads": [],
        "sub_categorias": ["EPI", "710013"],
        "meses": MESES_FORECAST_SAP,
        "por_cad": {},
    }

    # Mapeamento: texto da coluna CATEGORIA → (sub, tipo_interno)
    CATEGORIA_MAP = {
        "FORECAST EPI":         ("EPI",    "Forecast"),
        "SAP EPI REALIZADO":    ("EPI",    "SAP"),
        "SAP EPI A REALIZAR":   ("EPI",    "A_REALIZAR"),
        "FORECAST 710013":      ("710013", "Forecast"),
        "SAP 710013 REALIZADO": ("710013", "SAP"),
        "SAP 710013 A REALIZAR":("710013", "A_REALIZAR"),
    }

    try:
        ws = get_ws_forecast("FORECAST_SAP")
        linhas = ws_get_all_values(ws)

        if not linhas or len(linhas) < 2:
            logger.warning("[FORECAST_SAP] Aba FORECAST_SAP vazia ou sem dados.")
            return resultado

        # Detecta índices das colunas pelo header
        header = [str(c or "").strip().upper() for c in linhas[0]]

        def _col(nome, fallback):
            try:
                return header.index(nome)
            except ValueError:
                logger.warning(f"[FORECAST_SAP] Coluna '{nome}' não encontrada — fallback={fallback}")
                return fallback

        COL_CAD      = _col("CAD",       0)
        COL_CATEG    = _col("CATEGORIA", 1)
        COL_JUL      = _col("JUL",       2)
        # Os demais meses seguem sequencialmente a partir de JUL
        # mas vamos mapear todos pelo header pra garantir

        # Monta índice de cada mês
        col_mes = {}
        for mes in MESES_FORECAST_SAP:
            try:
                col_mes[mes] = header.index(mes)
            except ValueError:
                col_mes[mes] = None

        cads_set = set()
        erros = 0
        processadas = 0

        # Estrutura intermediária
        dados = defaultdict(lambda: {
            "EPI":    {"Forecast": {}, "SAP": {}, "A_REALIZAR": {}},
            "710013": {"Forecast": {}, "SAP": {}, "A_REALIZAR": {}},
        })

        for i, row in enumerate(linhas[1:], start=2):
            try:
                cad_raw   = str(row[COL_CAD]   if COL_CAD   < len(row) else "").strip()
                categ_raw = str(row[COL_CATEG]  if COL_CATEG < len(row) else "").strip()

                if not cad_raw or not categ_raw:
                    continue

                # Normaliza CAD (remove BR prefix se houver)
                cad = cad_raw.upper().removeprefix("BR")

                # Mapeia categoria
                categ_up = categ_raw.upper()
                mapeamento = CATEGORIA_MAP.get(categ_up)
                if not mapeamento:
                    # Tenta match parcial (tolerância a espaços extras)
                    mapeamento = next(
                        (v for k, v in CATEGORIA_MAP.items() if k in categ_up or categ_up in k),
                        None
                    )
                if not mapeamento:
                    continue

                sub, tipo = mapeamento

                # Lê valores dos meses
                for mes in MESES_FORECAST_SAP:
                    idx = col_mes.get(mes)
                    if idx is None or idx >= len(row):
                        val = 0.0
                    else:
                        val = parse_float_secure(row[idx])
                    dados[cad][sub][tipo][mes] = val

                cads_set.add(cad)
                processadas += 1

            except Exception as e:
                erros += 1
                if erros <= 5:
                    logger.warning(f"[FORECAST_SAP] Linha {i}: {e}")

        # Monta resultado final
        for cad in sorted(cads_set):
            resultado["por_cad"][cad] = {}
            for sub in ["EPI", "710013"]:
                resultado["por_cad"][cad][sub] = {
                    "Forecast":   {m: round(dados[cad][sub]["Forecast"].get(m, 0.0), 2)   for m in MESES_FORECAST_SAP},
                    "SAP":        {m: round(dados[cad][sub]["SAP"].get(m, 0.0), 2)        for m in MESES_FORECAST_SAP},
                    "A_REALIZAR": {m: round(dados[cad][sub]["A_REALIZAR"].get(m, 0.0), 2) for m in MESES_FORECAST_SAP},
                }

        resultado["cads"] = sorted(cads_set)

        logger.info(
            f"[FORECAST_SAP] Lido da aba FORECAST_SAP: {len(resultado['cads'])} CADs, "
            f"{processadas} linhas válidas, {erros} ignoradas."
        )
        return resultado

    except Exception as e:
        logger.error(f"[FORECAST_SAP] Erro ao ler aba FORECAST_SAP: {e}")
        return resultado
