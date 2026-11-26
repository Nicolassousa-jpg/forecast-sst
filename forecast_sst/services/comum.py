"""Utilitários compartilhados: parse de números, CADs, clusters e constantes."""
import re
import threading
import time

from flask import request

from cache import cached

from forecast_sst.extensions import logger


# ==========================================
# LOCKS
# ==========================================
forecast_lock = threading.RLock()
users_lock = threading.RLock()

# ==========================================
# CONSTANTES DE DOMÍNIO
# ==========================================

REPORTE_CLUSTER_CADS = {
    "Capital + Leste":       ["TX01","NP18","NP38","NP56","NP54","NP45","NP24","NP03","NP01","NP30","NP48"],
    "Capital + Sul":       ["NP44","NP07","NP51","NP28","NP31","PX04","SZ03"],
    "Especialidades":      ["DV01","DV05","NP55","NP33","NP49","NP11","NP26"],
    "Litoral":       ["VB04","VB03","PQ03","RZ04"],
    "Centro-Oeste":               ["MZ09","MZ07","MZ06","MZ03"],
    "Metros e novas unidades":["VE01","NP24","NP03","NP31","DV04","NP01","NP30","NP48","NP26",
                            "DV02","RW01","RW03","NP09"],
}

CLUSTER_SHEET_MAP = {
    "Especialidades": "Cluster Especialidades ",
    "Capital + Leste": "Capital + Leste",
    "Capital + Sul": "Capital + Sul",
    "Metros e novas unidades": "Metros e novas unidades",
    "Litoral": "Cluster Litoral",
    "Centro-Oeste": "Centro-Oeste",
}

SYSTEM_SHEETS = {"Logs_Auditoria", "Solicitacoes_Pendentes", "Notificacoes", "Gastos_Reais"}

# ✅ Carrega mapeamento dinâmico de clusters da planilha
@cached(ttl_seconds=300, key_prefix="cluster_map", stale_ttl_seconds=600)
def _carregar_cluster_map_dinamico():
    # 🔧 Usa somente o CLUSTER_SHEET_MAP estático como fonte de verdade
    logger.info(f"[CLUSTER_MAP] Usando estático: {len(CLUSTER_SHEET_MAP)} clusters")
    return CLUSTER_SHEET_MAP, {}

def get_cluster_sheet_map():
    csm, _ = _carregar_cluster_map_dinamico()
    return csm

def get_cad_to_cluster():
    _, c2c = _carregar_cluster_map_dinamico()
    return c2c


def parse_float_secure(v) -> float:
    """
    Y?Y? Parser BR puro:
      - Números nativos (int/float) -> retorna direto
      - Strings -> '.' é milhar (descartado), ',' é decimal
    """
    try:
        if v is None:
            return 0.0
        # YZ Números nativos: retorna direto
        if isinstance(v, (int, float)):
            return float(v)

        s = str(v).strip()
        if s == "" or s.lower() == "nan":
            return 0.0

        s = re.sub(r"[^\d.,\-]", "", s)
        if s == "" or s == "-":
            return 0.0

        # Y?Y? BR puro
        s = s.replace(".", "").replace(",", ".")
        return float(s)
    except Exception:
        return 0.0
    
# ==========================================
# Y?. PARSER ESPECÍFICO PARA A PLANILHA SHE (formato pt-BR sem decimais)
# ==========================================
def parse_float_she(s) -> float:
    """
    Parser dedicado pra aba SHE da planilha de orçamento.
    
    Trata o ponto como SEPARADOR DE MILHAR (formato pt-BR sem decimais):
      "9.580"       -> 9580.0     (nove mil quinhentos e oitenta)
      "1.976.204"   -> 1976204.0  (um milhão...)
      "423.310,38"  -> 423310.38  (com decimal explícito após vírgula)
      "26.130"      -> 26130.0
      ""            -> 0.0
      "-"           -> 0.0
    """
    if s is None:
        return 0.0
    s = str(s).strip()
    if not s or s in ("-", "--", "--"):
        return 0.0
    
    # Remove símbolos não-numéricos
    s = s.replace("R$", "").replace("%", "").strip()
    
    # Trata sinal negativo entre parênteses: (1.234) -> -1234
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1].strip()
    
    # Se tem vírgula -> ela é o decimal, ponto é milhar
    # Ex: "423.310,38" -> "423310.38"
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        # Sem vírgula -> ponto é SEMPRE milhar (formato pt-BR da SHE)
        # Ex: "9.580" -> "9580", "1.976.204" -> "1976204"
        s = s.replace(".", "")
    
    try:
        v = float(s)
        return -v if negative else v
    except Exception:
        return 0.0
    
def gerar_id_unico() -> str:
    """
    Y?" Gera ID único como STRING prefixada.
    
    Formato: 'ID-1824990123456789'
    
    Ys Por que prefixar?
    O Google Sheets, com value_input_option="USER_ENTERED", interpreta
    números muito grandes (>15 dígitos) como notação científica.
    Ex: 1824990123456789 -> "1,82499E+15"
    
    Prefixar com letras força o Sheets a tratar SEMPRE como texto.
    
    Retorna: string tipo "ID-1824990123456789"
    """
    import time, random
    numero = (int(time.time() * 1000) << 10) | random.randint(0, 1023)
    return f"ID-{numero}"


def normalizar_cad(cad_str: str) -> str:
    cad_clean = str(cad_str).strip().upper()
    if cad_clean.startswith("BR") and len(cad_clean) > 2:
        return cad_clean[2:]
    return cad_clean


def _col_letter(n: int) -> str:
    """Converte índice 1-based para letra de coluna (A, Z, AA, AB...)."""
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s

# ============================================================================
# Y?. HELPER -- IP do cliente (respeita proxy reverso)
# ============================================================================

def _get_client_ip():
    """Retorna o IP real do cliente (considerando proxy/Cloudflare/Nginx)."""
    # X-Forwarded-For pode ter "ip1, ip2, ip3" -- pega o primeiro
    xff = request.headers.get("X-Forwarded-For", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.remote_addr or "0.0.0.0"

# ==========================================
# REALIZADO -- Leitura da aba consolidada
# ==========================================

# Mapeamento de meses abreviados PT-BR (case-insensitive)
MESES_ABREVIADOS = {"JAN", "FEV", "MAR", "ABR", "MAI", "JUN",
                    "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"}
        
# ==========================================
# ORCAMENTO 4+8 -- Leitura da aba SHE (planilha externa)
# ==========================================

MES_NUM_TO_ABR = {
    "01": "JAN", "02": "FEV", "03": "MAR", "04": "ABR",
    "05": "MAI", "06": "JUN", "07": "JUL", "08": "AGO",
    "09": "SET", "10": "OUT", "11": "NOV", "12": "DEZ",
}

CATEGORIAS_VALIDAS = {
    "1. Profisionales de Safety",
    "1. Profisionales de Salud",
    "2. Equipo de proteccion",
    "3. Salud",
    "4. Medio Ambiente",
    "5. Proteccion de Incendios",
    "6 .Entrenamientos",
    "7. Eventos / Campañas",
    "8. Seguridad",
    "Outros 710007",
    "Outros 710013",
}

# ==========================================================================
#  PAINEL DO DESENVOLVEDOR -- APIs /api/dev/*
# ==========================================================================

PERFIL_TO_NIVEL = {
    "supervisor": "Supervisor",
    "gerente": "Gerente",
    "validador": "Validador",
    "validacao": "Validador",
    "desenvolvedor": "Desenvolvedor",
    "dev": "Desenvolvedor",
}

NIVEL_TO_PERFIL = {
    "Supervisor": "supervisor",
    "Gerente": "gerente",
    "Validador": "validador",
    "Desenvolvedor": "desenvolvedor",
}


def _norm_str(v) -> str:
    if v is None:
        return ""
    return str(v).strip()


def _norm_email(v) -> str:
    return _norm_str(v).lower()


def _find_row_by_value(ws, column_header: str, value: str):
    values = ws.get_all_values()
    if not values:
        return None, None
    header = [h.strip() for h in values[0]]
    hup = [h.upper() for h in header]
    target_up = column_header.strip().upper()
    if target_up not in hup:
        return None, None
    col_idx = hup.index(target_up)
    target = _norm_str(value).lower()
    for i, r in enumerate(values[1:], start=2):
        if col_idx < len(r) and _norm_str(r[col_idx]).lower() == target:
            d = {h: (r[idx] if idx < len(r) else "") for idx, h in enumerate(header) if h}
            return i, d
    return None, None
