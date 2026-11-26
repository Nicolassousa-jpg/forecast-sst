"""
============================================================================
auth_sheet.py — Camada de autenticação via planilha "AUTH"

Responsabilidades:
- Conectar à planilha de senhas (LOGIN_SHEET_ID)
- Cache em memória dos registros AUTH (refresh a cada 5 min)
- Funções: verify_password, update_password, gestão de bloqueio etc.
- 🆕 Fluxo "Esqueci minha senha" com verificação de identidade

⚠️ Nunca armazenar senha em texto puro — sempre bcrypt hash.
⚡ Versão otimizada: todas as escritas usam batch update (1 chamada API).
============================================================================
"""

import os
import json
import time
import threading
import unicodedata
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List, Set, Tuple

import bcrypt
import gspread
from google.oauth2.service_account import Credentials


# ============================================================================
# CONSTANTES
# ============================================================================

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

LOGIN_SHEET_ID = os.environ.get("LOGIN_SHEET_ID", "").strip()
AUTH_TAB_NAME = "AUTH"

# 🆕 Planilha de usuários/categorias (CADs e perfis)
# 🆕 Planilha de usuários/categorias (CADs e perfis)
# Aceita SPREADSHEET_USERS_ID (nome usado no projeto) com fallback
USERS_SHEET_ID = (
    os.environ.get("SPREADSHEET_USERS_ID")
    or os.environ.get("USERS_SHEET_ID")
    or ""
).strip()
USERS_PAGINA1 = "pagina1"   # CADs + Sup/Gerente
USERS_PAGINA2 = "pagina2"   # NOME / USUARIO / PERFIL

# Domínio aceito no "Esqueci minha senha"
ALLOWED_EMAIL_DOMAIN = "@acme.example"

# Senha padrão pra reset (vem do .env)
DEFAULT_PASSWORD = os.environ.get("DEFAULT_PASSWORD", "").strip()

# Colunas da aba AUTH
AUTH_COLS = [
    "EMAIL",
    "SENHA_HASH",
    "FORCAR_TROCA",
    "SENHA_TROCADA_EM",
    "TENTATIVAS_FALHAS",
    "BLOQUEADO_ATE",
    "SENHA_ANTERIOR",
    "SENHA_ANTERIOR_2",
    "SENHA_ANTERIOR_3",
]

# Cache: 5 minutos
CACHE_TTL_SECONDS = 5 * 60

# bcrypt: rounds (12 = bom equilíbrio segurança/performance)
BCRYPT_ROUNDS = 12

# Política de bloqueio
MAX_TENTATIVAS = 5
BLOQUEIO_MINUTOS = 15


# ============================================================================
# CONEXÃO COM GOOGLE SHEETS
# ============================================================================

_gc = None
_gc_lock = threading.Lock()


def _get_gc():
    """
    Conexão com Google Sheets (singleton).
    """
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
                    "Credenciais do Google não encontradas (auth_sheet)."
                )
            try:
                info = json.loads(sa_json)
            except json.JSONDecodeError as e:
                raise RuntimeError(f"GOOGLE_SA_JSON inválido: {e}")
            creds = Credentials.from_service_account_info(info, scopes=SCOPES)

        _gc = gspread.authorize(creds)
        return _gc


def _get_auth_worksheet():
    """Retorna o worksheet da aba AUTH na planilha de login."""
    if not LOGIN_SHEET_ID:
        raise RuntimeError("LOGIN_SHEET_ID não definido no .env")
    gc = _get_gc()
    sh = gc.open_by_key(LOGIN_SHEET_ID)
    return sh.worksheet(AUTH_TAB_NAME)


# 🆕 Workbooks de usuários (pagina1, pagina2)
def _get_users_worksheet(tab_name: str):
    """Retorna o worksheet da planilha de usuários (pagina1 ou pagina2)."""
    if not USERS_SHEET_ID:
        raise RuntimeError("USERS_SHEET_ID não definido no .env")
    gc = _get_gc()
    sh = gc.open_by_key(USERS_SHEET_ID)
    return sh.worksheet(tab_name)


# ============================================================================
# CACHE EM MEMÓRIA
# ============================================================================

_cache: Dict[str, Any] = {
    "data": None,
    "loaded_at": 0,
}
_cache_lock = threading.Lock()


def _load_all_auth_records(force: bool = False) -> List[Dict[str, Any]]:
    """Carrega todos os registros da aba AUTH com cache."""
    now = time.time()
    with _cache_lock:
        if (
            not force
            and _cache["data"] is not None
            and (now - _cache["loaded_at"]) < CACHE_TTL_SECONDS
        ):
            return _cache["data"]

        ws = _get_auth_worksheet()
        records = _safe_get_all_records(ws)

        normalized = []
        for row in records:
            norm = {}
            for k, v in row.items():
                key = str(k).strip().upper().replace(" ", "_")
                norm[key] = v
            normalized.append(norm)

        _cache["data"] = normalized
        _cache["loaded_at"] = now
        return normalized

def _safe_get_all_records(ws):
    """
    Wrapper seguro para get_all_records().
    Lê a linha 1 como headers e filtra colunas vazias,
    evitando erros de "duplicate headers: ['']".
    """
    try:
        headers = ws.row_values(1)
    except Exception:
        return ws.get_all_records()

    expected = []
    seen = set()
    for h in headers:
        h_clean = str(h or "").strip()
        if not h_clean or h_clean in seen:
            continue
        seen.add(h_clean)
        expected.append(h_clean)

    if not expected:
        return ws.get_all_records()

    try:
        return ws.get_all_records(expected_headers=expected)
    except Exception:
        return ws.get_all_records()

def invalidate_cache():
    """Força reload do cache na próxima chamada."""
    with _cache_lock:
        _cache["data"] = None
        _cache["loaded_at"] = 0


# 🆕 Cache da pagina1 (CADs) e pagina2 (perfis) — TTL maior pq muda pouco
_users_cache: Dict[str, Any] = {
    "pagina1": None,
    "pagina1_loaded_at": 0,
    "pagina2": None,
    "pagina2_loaded_at": 0,
}
_users_cache_lock = threading.Lock()
USERS_CACHE_TTL = 2 * 60   # 2 min


def _load_pagina1(force: bool = False) -> List[Dict[str, Any]]:
    """Carrega aba pagina1 (CAD/Cluster/Sup/Gerente/etc) com cache."""
    now = time.time()
    with _users_cache_lock:
        if (
            not force
            and _users_cache["pagina1"] is not None
            and (now - _users_cache["pagina1_loaded_at"]) < USERS_CACHE_TTL
        ):
            return _users_cache["pagina1"]

        ws = _get_users_worksheet(USERS_PAGINA1)
        records = _safe_get_all_records(ws)
        _users_cache["pagina1"] = records
        _users_cache["pagina1_loaded_at"] = now
        return records


def _load_pagina2(force: bool = False) -> List[Dict[str, Any]]:
    """Carrega aba pagina2 (NOME/USUARIO/PERFIL) com cache."""
    now = time.time()
    with _users_cache_lock:
        if (
            not force
            and _users_cache["pagina2"] is not None
            and (now - _users_cache["pagina2_loaded_at"]) < USERS_CACHE_TTL
        ):
            return _users_cache["pagina2"]

        ws = _get_users_worksheet(USERS_PAGINA2)
        records = _safe_get_all_records(ws)
        _users_cache["pagina2"] = records
        _users_cache["pagina2_loaded_at"] = now
        return records


def invalidate_users_cache():
    """Força reload das abas pagina1 e pagina2."""
    with _users_cache_lock:
        _users_cache["pagina1"] = None
        _users_cache["pagina1_loaded_at"] = 0
        _users_cache["pagina2"] = None
        _users_cache["pagina2_loaded_at"] = 0


# ============================================================================
# HELPERS DE NORMALIZAÇÃO
# ============================================================================

def _normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def _str_to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    s = str(val or "").strip().upper()
    return s in ("TRUE", "VERDADEIRO", "1", "SIM", "YES")


def _str_to_int(val: Any, default: int = 0) -> int:
    try:
        return int(str(val).strip())
    except (ValueError, TypeError):
        return default


def _parse_datetime(val: Any) -> Optional[datetime]:
    if not val:
        return None
    s = str(val).strip()
    if not s:
        return None
    formats = [
        "%Y-%m-%d %H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%Y-%m-%dT%H:%M:%S",
    ]
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _format_datetime(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


# 🆕 Normalização de strings pra comparação (nome de usuário)
def _normalize_text(s: str) -> str:
    """
    Normaliza texto pra comparação:
    - lowercase
    - remove acentos
    - colapsa espaços múltiplos
    - strip
    """
    if not s:
        return ""
    s = str(s).strip().lower()
    # Remove acentos
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    # Colapsa espaços
    s = " ".join(s.split())
    return s


# ============================================================================
# LEITURA — busca registro de auth
# ============================================================================

def get_auth_record(email: str) -> Optional[Dict[str, Any]]:
    """Busca o registro AUTH pelo email."""
    email_norm = _normalize_email(email)
    if not email_norm:
        return None

    records = _load_all_auth_records()
    for row in records:
        if _normalize_email(row.get("EMAIL", "")) == email_norm:
            return row
    return None


def _find_row_index(email: str) -> Optional[int]:
    """Retorna o índice da linha (1-based) do email na planilha AUTH."""
    email_norm = _normalize_email(email)
    if not email_norm:
        return None

    ws = _get_auth_worksheet()
    col_emails = ws.col_values(1)
    for idx, val in enumerate(col_emails, start=1):
        if idx == 1:  # header
            continue
        if _normalize_email(val) == email_norm:
            return idx
    return None


# ============================================================================
# HASH / VERIFICAÇÃO DE SENHA
# ============================================================================

def hash_password(senha: str) -> str:
    """Gera hash bcrypt da senha."""
    if not senha:
        raise ValueError("Senha não pode ser vazia")
    salt = bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
    h = bcrypt.hashpw(senha.encode("utf-8"), salt)
    return h.decode("utf-8")


def _check_hash(senha: str, hash_str: str) -> bool:
    """Compara senha em texto puro com hash bcrypt."""
    if not senha or not hash_str:
        return False
    try:
        return bcrypt.checkpw(senha.encode("utf-8"), hash_str.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def verify_password(email: str, senha: str) -> bool:
    """Verifica se a senha bate com o hash armazenado."""
    rec = get_auth_record(email)
    if not rec:
        return False
    hash_armazenado = str(rec.get("SENHA_HASH", "")).strip()
    return _check_hash(senha, hash_armazenado)


# ============================================================================
# BLOQUEIO POR TENTATIVAS
# ============================================================================

def is_blocked(email: str) -> bool:
    rec = get_auth_record(email)
    if not rec:
        return False
    bloqueado_ate = _parse_datetime(rec.get("BLOQUEADO_ATE"))
    if not bloqueado_ate:
        return False
    return datetime.now() < bloqueado_ate


def get_block_remaining_seconds(email: str) -> int:
    rec = get_auth_record(email)
    if not rec:
        return 0
    bloqueado_ate = _parse_datetime(rec.get("BLOQUEADO_ATE"))
    if not bloqueado_ate:
        return 0
    delta = (bloqueado_ate - datetime.now()).total_seconds()
    return max(0, int(delta))


def register_failed_attempt(email: str) -> Dict[str, Any]:
    """Incrementa TENTATIVAS_FALHAS. Bloqueia se atingir o máximo."""
    row_idx = _find_row_index(email)
    if not row_idx:
        return {"tentativas": 0, "bloqueado": False}

    rec = get_auth_record(email)
    tentativas = _str_to_int(rec.get("TENTATIVAS_FALHAS"), 0) + 1

    bloqueado = False
    bloqueado_ate_str = ""

    if tentativas >= MAX_TENTATIVAS:
        bloqueado = True
        bloqueado_ate_str = _format_datetime(
            datetime.now() + timedelta(minutes=BLOQUEIO_MINUTOS)
        )

    ws = _get_auth_worksheet()
    ws.update(
        range_name=f"E{row_idx}:F{row_idx}",
        values=[[tentativas, bloqueado_ate_str]],
        value_input_option="USER_ENTERED"
    )

    invalidate_cache()
    return {"tentativas": tentativas, "bloqueado": bloqueado}


def reset_failed_attempts(email: str) -> None:
    """Zera tentativas e desbloqueia."""
    row_idx = _find_row_index(email)
    if not row_idx:
        return

    ws = _get_auth_worksheet()
    ws.update(
        range_name=f"E{row_idx}:F{row_idx}",
        values=[[0, ""]],
        value_input_option="USER_ENTERED"
    )

    invalidate_cache()


# ============================================================================
# FORÇAR TROCA DE SENHA
# ============================================================================

def must_change_password(email: str) -> bool:
    rec = get_auth_record(email)
    if not rec:
        return False
    return _str_to_bool(rec.get("FORCAR_TROCA"))


def set_forcar_troca(email: str, valor: bool) -> None:
    row_idx = _find_row_index(email)
    if not row_idx:
        return

    ws = _get_auth_worksheet()
    ws.update_cell(row_idx, 3, "TRUE" if valor else "FALSE")
    invalidate_cache()


# ============================================================================
# TROCAR SENHA + HISTÓRICO
# ============================================================================

def is_password_in_history(email: str, nova_senha: str) -> bool:
    rec = get_auth_record(email)
    if not rec:
        return False

    hashes = [
        rec.get("SENHA_HASH"),
        rec.get("SENHA_ANTERIOR"),
        rec.get("SENHA_ANTERIOR_2"),
        rec.get("SENHA_ANTERIOR_3"),
    ]
    for h in hashes:
        h = str(h or "").strip()
        if h and _check_hash(nova_senha, h):
            return True
    return False


def update_password(email: str, nova_senha: str) -> bool:
    """Troca senha movendo histórico (mantém SENHA_ANTERIOR_X)."""
    row_idx = _find_row_index(email)
    if not row_idx:
        return False

    rec = get_auth_record(email)
    hash_atual = str(rec.get("SENHA_HASH") or "").strip()
    anterior_1 = str(rec.get("SENHA_ANTERIOR") or "").strip()
    anterior_2 = str(rec.get("SENHA_ANTERIOR_2") or "").strip()

    novo_hash = hash_password(nova_senha)
    agora = _format_datetime(datetime.now())

    ws = _get_auth_worksheet()
    ws.update(
        range_name=f"B{row_idx}:I{row_idx}",
        values=[[
            novo_hash,
            "FALSE",
            agora,
            0,
            "",
            hash_atual,
            anterior_1,
            anterior_2,
        ]],
        value_input_option="RAW"
    )

    invalidate_cache()
    return True


# ============================================================================
# CRIAÇÃO DE NOVO REGISTRO
# ============================================================================

def create_or_update_auth(
    email: str,
    senha: str,
    forcar_troca: bool = True,
) -> None:
    """Cria ou atualiza registro AUTH (overwrite limpo, sem histórico)."""
    novo_hash = hash_password(senha)
    agora = _format_datetime(datetime.now())
    forcar_str = "TRUE" if forcar_troca else "FALSE"

    row_idx = _find_row_index(email)
    ws = _get_auth_worksheet()

    if row_idx:
        ws.update(
            range_name=f"B{row_idx}:F{row_idx}",
            values=[[novo_hash, forcar_str, agora, 0, ""]],
            value_input_option="USER_ENTERED"
        )
    else:
        nova_linha = [
            _normalize_email(email),
            novo_hash,
            forcar_str,
            agora,
            0,
            "",
            "",
            "",
            "",
        ]
        ws.append_row(nova_linha, value_input_option="USER_ENTERED")

    invalidate_cache()


# ============================================================================
# VALIDAÇÃO DE SENHA FORTE
# ============================================================================

def validar_senha_forte(senha: str) -> List[str]:
    erros = []

    if not senha or len(senha) < 8:
        erros.append("A senha deve ter pelo menos 8 caracteres")

    if senha and not any(c.isalpha() for c in senha):
        erros.append("A senha deve conter pelo menos 1 letra")

    if senha and not any(c.isdigit() for c in senha):
        erros.append("A senha deve conter pelo menos 1 número")

    senhas_proibidas = {
        "12345678", "password", "senha1234", "acme2025",
        "12341234", "qwerty12", "abc12345", "11111111"
    }
    if senha and senha.lower() in senhas_proibidas:
        erros.append("Esta senha é muito comum. Escolha uma mais segura")

    return erros


# ============================================================================
# 🆕 ESQUECI MINHA SENHA — HELPERS DE BUSCA
# ============================================================================

def _buscar_perfil(email: str) -> Optional[str]:
    """
    Busca o PERFIL do usuário em pagina2 pela coluna USUARIO.
    Retorna 'supervisor' / 'gerente' / 'validador' / 'desenvolvedor' (lowercase).
    None se não encontrar.
    """
    email_norm = _normalize_email(email)
    if not email_norm:
        return None

    try:
        registros = _load_pagina2()
    except Exception as e:
        print(f"[auth_sheet] Erro ao carregar pagina2: {e}")
        return None

    for row in registros:
        usuario = _normalize_email(row.get("USUARIO", ""))
        if usuario == email_norm:
            perfil = str(row.get("PERFIL", "")).strip().lower()
            return perfil if perfil else None
    return None


def _buscar_nome(email: str) -> Optional[str]:
    """Busca o NOME do usuário em pagina2 pela coluna USUARIO."""
    email_norm = _normalize_email(email)
    if not email_norm:
        return None

    try:
        registros = _load_pagina2()
    except Exception:
        return None

    for row in registros:
        usuario = _normalize_email(row.get("USUARIO", ""))
        if usuario == email_norm:
            nome = str(row.get("NOME", "")).strip()
            return nome if nome else None
    return None


def _buscar_cads_do_usuario(email: str) -> Set[str]:
    email_norm = _normalize_email(email)
    if not email_norm:
        return set()

    try:
        registros = _load_pagina1()
    except Exception as e:
        print(f"[auth_sheet] Erro ao carregar pagina1: {e}")
        return set()

    cads = set()
    for row in registros:
        cad_raw = str(row.get("CAD", "")).strip()
        if not cad_raw:
            continue
        email_sup = _normalize_email(row.get("Email Sup", ""))
        email_ger = _normalize_email(row.get("Email Gerente", ""))
        if email_sup == email_norm or email_ger == email_norm:
            # ✅ Separa múltiplos CADs na mesma célula (ex: "DV05 | VE01")
            for cad in cad_raw.split("|"):
                cad_limpo = cad.strip()
                if cad_limpo:
                    cads.add(cad_limpo)
    return cads

def listar_todos_cads() -> List[str]:
    """
    Lista todos os CADs únicos da pagina1 (coluna A "CAD").
    Usado pelo frontend pra montar os checkboxes.
    Ordem alfabética.
    """
    try:
        registros = _load_pagina1()
    except Exception as e:
        print(f"[auth_sheet] Erro ao listar CADs: {e}")
        return []

    cads = set()
    for row in registros:
        cad = str(row.get("CAD", "")).strip()
        if cad:
            cads.add(cad)
    return sorted(cads, key=lambda x: x.lower())


# ============================================================================
# 🆕 ESQUECI MINHA SENHA — INVALIDAÇÃO DE SESSÕES
# ============================================================================

def _invalidar_sessoes_do_usuario(email: str) -> int:
    """
    Tenta invalidar sessões ativas do usuário.
    Faz import lazy pra não criar dependência circular.
    Retorna número de sessões derrubadas (0 se módulo não existir).
    """
    try:
        # Tenta importar do módulo de sessões (se existir no projeto)
        from sessoes import invalidar_todas_sessoes_do_usuario  # type: ignore
        return invalidar_todas_sessoes_do_usuario(email)
    except ImportError:
        pass

    try:
        from sessoes import invalidar_sessoes_usuario  # type: ignore
        return invalidar_sessoes_usuario(email)
    except ImportError:
        pass

    # Módulo não existe — não é erro, só não derruba sessões
    return 0


# ============================================================================
# 🆕 ESQUECI MINHA SENHA — NOTIFICAÇÃO
# ============================================================================

def _criar_notificacao_reset(email: str, ip: str) -> bool:
    """
    Cria notificação no app avisando o usuário que a senha foi resetada.
    Import lazy pra evitar dependência circular.
    """
    try:
        # importlib used to avoid static import resolution errors in some editors
        import importlib

        mod = importlib.import_module("notificacoes")
        criar_notificacao = getattr(mod, "criar_notificacao")
        agora = _format_datetime(datetime.now())
        criar_notificacao(
            email_destinatario=email,
            tipo="SECURITY",
            titulo="🔐 Sua senha foi redefinida",
            mensagem=(
                f"Sua senha foi redefinida em {agora} pelo IP {ip}. "
                f"Se não foi você, contate o suporte imediatamente."
            ),
        )
        return True
    except (ImportError, Exception) as e:
        print(f"[auth_sheet] Notificação de reset não criada: {e}")
        return False


# ============================================================================
# 🆕 ESQUECI MINHA SENHA — LOG DE AUDITORIA
# ============================================================================

def _log_reset_tentativa(
    email: str,
    ip: str,
    user_agent: str,
    resultado: str,
    detalhes: str = "",
) -> None:
    """
    Registra tentativa de reset na aba LOGS.
    Resultados possíveis:
      RESET_OK
      RESET_BLOQUEADO_RATE_LIMIT_IP
      RESET_BLOQUEADO_RATE_LIMIT_EMAIL
      RESET_BLOQUEADO_DOMINIO
      RESET_BLOQUEADO_CAPTCHA
      RESET_FALHOU_EMAIL_INEXISTENTE
      RESET_FALHOU_PERFIL_DESCONHECIDO
      RESET_FALHOU_CADS_INCORRETOS
      RESET_FALHOU_NOME_INCORRETO
      RESET_FALHOU_DEFAULT_PASSWORD_VAZIO
      RESET_ERRO_INTERNO
    """
    try:
        from logs import registrar_log
        registrar_log(
            tipo_operacao=f"FORGOT_PASSWORD_{resultado}",
            usuario=email or "(vazio)",
            justificativa=detalhes or "-",
            metadata={
                "ip": ip,
                "user_agent": (user_agent or "")[:200],
                "timestamp": _format_datetime(datetime.now()),
            },
        )
        return
    except (ImportError, Exception):
        pass

    # Fallback: registra no console
    print(
        f"[auth_sheet][LOG] {datetime.now().isoformat()} "
        f"FORGOT_PASSWORD_{resultado} email={email} ip={ip} detalhes={detalhes}"
    )


# ============================================================================
# 🆕 ESQUECI MINHA SENHA — FUNÇÃO PRINCIPAL
# ============================================================================

def solicitar_reset_senha(
    email: str,
    nome_digitado: str,
    cads_marcados: List[str],
    ip: str = "0.0.0.0",
    user_agent: str = "",
) -> Tuple[bool, str]:
    """
    Função principal do fluxo "Esqueci minha senha".

    NÃO faz validação de CAPTCHA aqui (responsabilidade do endpoint).
    NÃO faz rate-limit aqui (responsabilidade do endpoint).
    
    Esta função apenas:
      1. Valida o domínio @acme.example
      2. Busca o usuário em AUTH
      3. Determina o perfil em pagina2
      4. Valida o desafio apropriado (CADs ou Nome)
      5. Reseta a senha pra DEFAULT_PASSWORD + FORCAR_TROCA=TRUE
      6. Invalida sessões + cria notificação
      7. Registra log de auditoria

    Retorna (sucesso_real, codigo_resultado).
    O endpoint sempre devolve mensagem genérica pro front, independente do resultado.
    """
    email_norm = _normalize_email(email)

    # Valida domínio
    if not email_norm.endswith(ALLOWED_EMAIL_DOMAIN):
        _log_reset_tentativa(
            email_norm, ip, user_agent,
            resultado="BLOQUEADO_DOMINIO",
            detalhes=f"domínio fora de {ALLOWED_EMAIL_DOMAIN}"
        )
        return False, "DOMINIO_INVALIDO"

    # Garante senha padrão configurada
    if not DEFAULT_PASSWORD:
        _log_reset_tentativa(
            email_norm, ip, user_agent,
            resultado="FALHOU_DEFAULT_PASSWORD_VAZIO",
            detalhes="DEFAULT_PASSWORD não configurado no .env"
        )
        return False, "ERRO_INTERNO"

    # Busca usuário em AUTH
    auth_rec = get_auth_record(email_norm)
    if not auth_rec:
        _log_reset_tentativa(
            email_norm, ip, user_agent,
            resultado="FALHOU_EMAIL_INEXISTENTE",
            detalhes="e-mail não cadastrado em AUTH"
        )
        return False, "EMAIL_NAO_EXISTE"

    # Descobre perfil em pagina2
    perfil = _buscar_perfil(email_norm)
    if not perfil:
        _log_reset_tentativa(
            email_norm, ip, user_agent,
            resultado="FALHOU_PERFIL_DESCONHECIDO",
            detalhes="usuário sem registro em pagina2"
        )
        return False, "PERFIL_DESCONHECIDO"

    # Valida desafio conforme perfil
    if perfil in ("supervisor", "gerente"):
        cads_reais = _buscar_cads_do_usuario(email_norm)
        cads_marcados_set = {str(c).strip() for c in (cads_marcados or []) if str(c).strip()}

        if not cads_reais:
            # Sup/Gerente sem CADs cadastrados — situação anômala
            _log_reset_tentativa(
                email_norm, ip, user_agent,
                resultado="FALHOU_PERFIL_DESCONHECIDO",
                detalhes=f"{perfil} sem CADs em pagina1"
            )
            return False, "PERFIL_DESCONHECIDO"

        if cads_marcados_set != cads_reais:
            _log_reset_tentativa(
                email_norm, ip, user_agent,
                resultado="FALHOU_CADS_INCORRETOS",
                detalhes=(
                    f"perfil={perfil} "
                    f"esperados={len(cads_reais)} "
                    f"marcados={len(cads_marcados_set)}"
                )
            )
            return False, "DESAFIO_INCORRETO"

    elif perfil in ("validador", "desenvolvedor"):
        nome_real = _buscar_nome(email_norm)
        if not nome_real:
            _log_reset_tentativa(
                email_norm, ip, user_agent,
                resultado="FALHOU_PERFIL_DESCONHECIDO",
                detalhes=f"{perfil} sem nome em pagina2"
            )
            return False, "PERFIL_DESCONHECIDO"

        if _normalize_text(nome_digitado) != _normalize_text(nome_real):
            _log_reset_tentativa(
                email_norm, ip, user_agent,
                resultado="FALHOU_NOME_INCORRETO",
                detalhes=f"perfil={perfil}"
            )
            return False, "DESAFIO_INCORRETO"

    else:
        # Perfil desconhecido / inválido
        _log_reset_tentativa(
            email_norm, ip, user_agent,
            resultado="FALHOU_PERFIL_DESCONHECIDO",
            detalhes=f"perfil={perfil}"
        )
        return False, "PERFIL_DESCONHECIDO"

    # ========================================================================
    # ✅ DESAFIO PASSOU — RESETA A SENHA
    # ========================================================================
    try:
        create_or_update_auth(
            email=email_norm,
            senha=DEFAULT_PASSWORD,
            forcar_troca=True,
        )
    except Exception as e:
        _log_reset_tentativa(
            email_norm, ip, user_agent,
            resultado="ERRO_INTERNO",
            detalhes=f"falha ao resetar senha: {e}"
        )
        return False, "ERRO_INTERNO"

    # Invalida sessões ativas
    sessoes_invalidadas = 0
    try:
        sessoes_invalidadas = _invalidar_sessoes_do_usuario(email_norm)
    except Exception as e:
        print(f"[auth_sheet] Falha ao invalidar sessões de {email_norm}: {e}")

    # Cria notificação
    try:
        _criar_notificacao_reset(email_norm, ip)
    except Exception as e:
        print(f"[auth_sheet] Falha ao criar notificação de {email_norm}: {e}")

    # Log final de sucesso
    _log_reset_tentativa(
        email_norm, ip, user_agent,
        resultado="OK",
        detalhes=(
            f"perfil={perfil} "
            f"sessoes_invalidadas={sessoes_invalidadas}"
        )
    )

    return True, "RESET_OK"


# ============================================================================
# DEBUG / HEALTH CHECK
# ============================================================================

def health_check() -> Dict[str, Any]:
    """Útil pra debugar: testa conexão e retorna info das planilhas."""
    result = {
        "auth": {"ok": False},
        "users_pagina1": {"ok": False},
        "users_pagina2": {"ok": False},
        "default_password_configurado": bool(DEFAULT_PASSWORD),
    }

    # Testa AUTH
    try:
        ws = _get_auth_worksheet()
        records = _load_all_auth_records(force=True)
        result["auth"] = {
            "ok": True,
            "planilha_id": LOGIN_SHEET_ID,
            "aba": AUTH_TAB_NAME,
            "total_registros": len(records),
        }
    except Exception as e:
        result["auth"] = {"ok": False, "erro": str(e)}

    # Testa pagina1
    try:
        registros = _load_pagina1(force=True)
        cads_unicos = listar_todos_cads()
        result["users_pagina1"] = {
            "ok": True,
            "planilha_id": USERS_SHEET_ID,
            "aba": USERS_PAGINA1,
            "total_linhas": len(registros),
            "cads_unicos": len(cads_unicos),
        }
    except Exception as e:
        result["users_pagina1"] = {"ok": False, "erro": str(e)}

    # Testa pagina2
    try:
        registros = _load_pagina2(force=True)
        perfis = {}
        for row in registros:
            p = str(row.get("PERFIL", "")).strip().lower()
            if p:
                perfis[p] = perfis.get(p, 0) + 1
        result["users_pagina2"] = {
            "ok": True,
            "aba": USERS_PAGINA2,
            "total_linhas": len(registros),
            "perfis": perfis,
        }
    except Exception as e:
        result["users_pagina2"] = {"ok": False, "erro": str(e)}

    return result