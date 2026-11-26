"""Snapshots de backup do forecast e metadados das planilhas."""
import json
from datetime import datetime

from cache import cached, sheets_retry
from sheets import get_forecast_spreadsheet, get_users_spreadsheet, ws_get_all_records

from forecast_sst.extensions import logger
from forecast_sst.services.comum import _norm_str, get_cluster_sheet_map, SYSTEM_SHEETS
from forecast_sst.services.forecast import encontrar_nome_real_da_aba


# ==========================================
# /api/dev/metadata
# ==========================================
@sheets_retry(max_attempts=5)
@cached(ttl_seconds=120, key_prefix="dev_metadata", stale_ttl_seconds=300)
def _build_metadata():
    ss_users = get_users_spreadsheet()
    ws_escopos = ss_users.worksheet("pagina1")
    ws_dir = ss_users.worksheet("pagina2")

    escopos = ws_get_all_records(ws_escopos)
    diretorio = ws_get_all_records(ws_dir)

    def getv(row, *keys, default=""):
        for k in keys:
            if k in row and _norm_str(row[k]) != "":
                return _norm_str(row[k])
        return default

    cads = set()
    supervisores = set()
    gerentes = set()
    emails_sup = set()
    emails_ger = set()
    sub_categorias = set()
    cats_accounts_dict = {}
    supervisores_map = {}
    gerentes_map = {}
    clusters = set()

    for r in escopos:
        cad_raw = getv(r, "CAD", "cad")
        if cad_raw:
            for c in cad_raw.split("|"):
                c = c.strip()
                if c:
                    cads.add(c)

        sup = getv(r, "Supervisor", "SUPERVISOR")
        if sup:
            supervisores.add(sup)
        email_sup = getv(r, "Email Sup", "EMAIL SUP", "EMAIL_SUP").lower()
        if email_sup:
            emails_sup.add(email_sup)
        if sup and email_sup:
            supervisores_map[sup] = email_sup

        ger = getv(r, "Gerente", "GERENTE")
        if ger:
            gerentes.add(ger)
        email_ger = getv(r, "Email Gerente", "EMAIL GERENTE", "EMAIL_GERENTE").lower()
        if email_ger:
            emails_ger.add(email_ger)
        if ger and email_ger:
            gerentes_map[ger] = email_ger

        sub = getv(r, "SUB CATEGORIA", "Sub_Categoria", "Sub Categoria")
        if sub:
            sub_categorias.add(sub)

        cat = getv(r, "Categorias", "Categoria", "CATEGORIA")
        conta = getv(r, "Conta contábil", "Conta Contabil", "Conta")
        if cat:
            cats_accounts_dict.setdefault(cat, conta or "")

        cluster = getv(r, "Cluster", "CLUSTER")
        if cluster:
            clusters.add(cluster)

    for r in diretorio:
        email = getv(r, "USUARIO", "usuario", "Email", "email").lower()
        nome = getv(r, "NOME", "nome")
        perfil = getv(r, "PERFIL", "perfil").lower()
        if not email or not nome:
            continue
        if "gerente" in perfil:
            gerentes.add(nome)
            gerentes_map.setdefault(nome, email)
            emails_ger.add(email)
        elif "supervisor" in perfil:
            supervisores.add(nome)
            supervisores_map.setdefault(nome, email)
            emails_sup.add(email)

    return {
        "cads": sorted(cads),
        "supervisores": sorted(supervisores),
        "gerentes": sorted(gerentes),
        "emails_sup": sorted(emails_sup),
        "emails_ger": sorted(emails_ger),
        "sub_categorias": sorted(sub_categorias),
        "cats_accounts": [{"categoria": k, "conta": v} for k, v in sorted(cats_accounts_dict.items())],
        "supervisores_map": supervisores_map,
        "gerentes_map": gerentes_map,
        "clusters": sorted(clusters) + list(get_cluster_sheet_map().keys()),
    }
    
# ==========================================
# /api/dev/backups -- Snapshots em JSON
# ==========================================
BACKUPS_SHEET_NAME = "Backups_Snapshots"
BACKUPS_HEADER = ["ID", "Criacao", "Tamanho_KB", "Origem", "Payload_JSON"]
BACKUP_MAX_CELL_CHARS = 45000


def _ensure_backups_sheet():
    ss = get_forecast_spreadsheet()
    existing = {ws.title for ws in ss.worksheets()}
    if BACKUPS_SHEET_NAME not in existing:
        ws = ss.add_worksheet(title=BACKUPS_SHEET_NAME, rows=500, cols=10)
        ws.update(values=[BACKUPS_HEADER], range_name="A1")
        return ws
    return ss.worksheet(BACKUPS_SHEET_NAME)


def _dump_forecast_payload() -> dict:
    ss = get_forecast_spreadsheet()
    abas_para_backup = []

    for cluster in get_cluster_sheet_map().keys():
        aba_real = encontrar_nome_real_da_aba(cluster)
        if aba_real:
            abas_para_backup.append(aba_real)

    for s in SYSTEM_SHEETS:
        abas_para_backup.append(s)

    payload = {"abas": {}, "criado_em": datetime.now().isoformat()}
    for nome in abas_para_backup:
        try:
            ws = ss.worksheet(nome)
            payload["abas"][nome] = ws.get_all_values()
        except Exception as e:
            logger.warning(f"Backup: aba '{nome}' não pôde ser lida: {e}")
    return payload


def _criar_snapshot_interno(prefix: str = "backup_") -> dict:
    ws = _ensure_backups_sheet()
    payload = _dump_forecast_payload()
    payload_json = json.dumps(payload, ensure_ascii=False)
    tamanho_kb = round(len(payload_json.encode("utf-8")) / 1024, 1)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    snap_id = f"{prefix}{ts}"
    criacao = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    if len(payload_json) > BACKUP_MAX_CELL_CHARS:
        logger.warning(f"Snapshot {snap_id} tem {len(payload_json)} chars (>{BACKUP_MAX_CELL_CHARS}). Dividindo em partes.")
        chunks = [payload_json[i:i + BACKUP_MAX_CELL_CHARS] for i in range(0, len(payload_json), BACKUP_MAX_CELL_CHARS)]
        rows = []
        for idx, chunk in enumerate(chunks):
            chunk_id = f"{snap_id}__part{idx+1}of{len(chunks)}"
            rows.append([chunk_id, criacao, str(tamanho_kb), "auto", chunk])
        ws.append_rows(rows, value_input_option="RAW")
    else:
        ws.append_row([snap_id, criacao, str(tamanho_kb), "auto", payload_json], value_input_option="RAW")

    return {"id": snap_id, "criacao": criacao, "tamanho_kb": tamanho_kb}


def _ler_snapshot(snap_id: str) -> dict:
    ws = _ensure_backups_sheet()
    rows = ws.get_all_values()
    if not rows:
        raise RuntimeError("Nenhum backup encontrado.")

    header = [h.strip() for h in rows[0]]
    try:
        idx_id = header.index("ID")
        idx_payload = header.index("Payload_JSON")
    except ValueError:
        raise RuntimeError("Cabeçalho da aba Backups_Snapshots inválido.")

    parts = {}
    direct_payload = None
    for r in rows[1:]:
        if idx_id >= len(r):
            continue
        rid = _norm_str(r[idx_id])
        if rid == snap_id:
            direct_payload = r[idx_payload] if idx_payload < len(r) else ""
            break
        if rid.startswith(snap_id + "__part"):
            try:
                part_str = rid.split("__part")[1]
                num = int(part_str.split("of")[0])
                parts[num] = r[idx_payload] if idx_payload < len(r) else ""
            except (ValueError, IndexError):
                continue

    if direct_payload is not None:
        full_json = direct_payload
    elif parts:
        full_json = "".join(parts[k] for k in sorted(parts.keys()))
    else:
        raise RuntimeError(f"Snapshot '{snap_id}' não encontrado.")

    return json.loads(full_json)
