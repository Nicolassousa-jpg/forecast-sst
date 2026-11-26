"""Carga de usuários e escopos (CADs por perfil) e contas da demonstração."""
import traceback as _tb

from cache import cached, sheets_retry
from sheets import get_users_spreadsheet, ws_get_all_records

from forecast_sst.extensions import logger


# ==========================================
# USUÁRIOS
# ==========================================

@sheets_retry(max_attempts=5)
@cached(ttl_seconds=120, key_prefix="users", stale_ttl_seconds=180)
def carregar_usuarios_base():
    try:
        ss = get_users_spreadsheet()
        ws_escopos = ss.worksheet("pagina1")
        ws_dir = ss.worksheet("pagina2")

        escopos = ws_get_all_records(ws_escopos)
        diretorio = ws_get_all_records(ws_dir)

        def getv(row, *keys, default=""):
            for k in keys:
                if k in row and str(row[k]).strip() != "":
                    return str(row[k]).strip()
            return default

        sup_index = {}
        ger_index = {}
        for r in escopos:
            email_sup = getv(r, "Email Sup", "EMAIL SUP", "EMAIL_SUP").lower()
            email_ger = getv(r, "Email Gerente", "EMAIL GERENTE", "EMAIL_GERENTE").lower()
            if email_sup:
                sup_index.setdefault(email_sup, []).append(r)
            if email_ger:
                ger_index.setdefault(email_ger, []).append(r)

        usuarios = []
        seen = set()

        for r in diretorio:
            email = getv(r, "USUARIO", "usuario", "Email", "email").lower()
            nome = getv(r, "NOME", "nome")
            perfil = getv(r, "PERFIL", "perfil").lower()

            if not email or email in seen:
                continue
            seen.add(email)

            nivel = "Supervisor"
            cargo = "Supervisor"
            if "gerente_nacional" in perfil or "gerente nacional" in perfil:
                # ?? Gerente com visao nacional (herda Validador, mas readonly)
                nivel, cargo = "Validador", "Gerente Nacional"
            elif "gerente" in perfil:
                nivel, cargo = "Gerente", "Gerente"
            elif "validad" in perfil:
                nivel, cargo = "Validador", "Validador"
            elif "desenvol" in perfil or "dev" in perfil:
                nivel, cargo = "Desenvolvedor", "Desenvolvedor"

            cluster = "Nacional"
            cads_list = ["ALL"]
            cad_label = "Todos os Sites"

            if nivel == "Supervisor":
                regs = sup_index.get(email, [])
                if regs:
                    cluster = getv(regs[0], "Cluster", "CLUSTER", default="Não Mapeado")
                    cads = []
                    cad_raw_list = []
                    for rr in regs:
                        cad_raw = getv(rr, "CAD", "cad")
                        if cad_raw:
                            cad_raw_list.append(cad_raw)
                            parts = [p.strip() for p in cad_raw.split("|") if p.strip()]
                            cads.extend(parts)
                    cads_list = list(dict.fromkeys(cads))
                    cad_label = " | ".join(cad_raw_list) if cad_raw_list else "Nenhum CAD atribuído"
                else:
                    cluster, cads_list, cad_label = "Não Mapeado", [], "Nenhum CAD atribuído"

            elif nivel == "Gerente":
                regs = ger_index.get(email, [])
                if regs:
                    cluster = getv(regs[0], "Cluster", "CLUSTER", default="Não Mapeado")
                    cads = []
                    for rr in regs:
                        cad_raw = getv(rr, "CAD", "cad")
                        if cad_raw:
                            cads.extend([p.strip() for p in cad_raw.split("|") if p.strip()])
                    cads_list = sorted(set(cads))
                    cad_label = "Todos do Cluster"
                else:
                    cluster, cads_list, cad_label = "Não Mapeado", [], "Nenhum CAD atribuído"

            usuarios.append({
                "email": email,
                "nome": nome,
                "cargo": cargo,
                "cluster": cluster,
                "cads_autorizados": cads_list,
                "cad_label": cad_label,
                "nivel": nivel
            })

        return usuarios
    except Exception as e:
        logger.error(f"Falha ao carregar usuários: {e}\n{_tb.format_exc()}")
        return []


@sheets_retry(max_attempts=5)
@cached(ttl_seconds=120, key_prefix="users_by_email", stale_ttl_seconds=180)
def _usuarios_por_email() -> dict:
    """
    Dict {email: user_info} para lookup O(1) no login.
    Compartilha o TTL com carregar_usuarios_base() -- ambos são invalidados
    juntos via invalidate("users").
    """
    users = carregar_usuarios_base()
    return {(u.get("email") or "").strip().lower(): u for u in users}


# ==========================================
# ROTAS DE TELAS
# ==========================================
DEMO_ACCOUNTS = [
    {"perfil": "Supervisor", "email": "wagner.leme@acme.example", "descricao": "Edita o forecast dos seus CADs"},
    {"perfil": "Gerente", "email": "debora.pacheco@acme.example", "descricao": "Acompanha o cluster"},
    {"perfil": "Validador", "email": "tiago.pinheiro@acme.example", "descricao": "Aprova pedidos e audita"},
    {"perfil": "Desenvolvedor", "email": "diego.brandao@acme.example", "descricao": "Painel técnico e cache"},
]
