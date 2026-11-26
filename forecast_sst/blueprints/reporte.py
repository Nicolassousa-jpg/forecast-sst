"""Reporte mensal de custos por unidade e heatmap por cluster."""
from datetime import datetime

import gspread
from flask import Blueprint, jsonify, render_template, request, send_file, session

from demo_sheets import is_demo
from heatmap_cluster import calcular_heatmap, invalidar_cache_heatmap
from reporte_custos import (
    _parse_valor_br,
    gravar_realizado,
    invalidar_cache_budget,
    invalidar_cache_reporte,
    ler_budget,
    ler_reporte_cad,
    listar_abas_disponiveis,
    MESES,
    SUBCATEGORIAS,
)

from forecast_sst.auth.decorators import login_required, role_required
from forecast_sst.config import MESES_ORDEM
from forecast_sst.extensions import logger
from forecast_sst.services.comum import CLUSTER_SHEET_MAP, REPORTE_CLUSTER_CADS

bp = Blueprint("reporte", __name__)


# ==========================================
# HELPERS (HEATMAP)
# ==========================================

@bp.route('/api/heatmap/cluster')
@login_required
def api_heatmap_cluster():
    """Retorna dados do heatmap por cluster."""
    user  = session.get('user', {})
    nivel = user.get('nivel', '')
    cargo = user.get('cargo', '')
    PERFIS_OK = ('Validador', 'Dev', 'Desenvolvedor')
    if nivel not in PERFIS_OK and cargo not in PERFIS_OK:
        return jsonify({'error': 'Acesso negado'}), 403
    try:
        dados = calcular_heatmap()
        return jsonify({'ok': True, 'clusters': dados, 'meses': MESES_ORDEM})
    except Exception as e:
        logger.error(f'[API HEATMAP] {e}')
        return jsonify({'error': str(e)}), 500


@bp.route('/api/heatmap/cluster/invalidar', methods=['POST'])
@login_required
def api_heatmap_invalidar():
    """Invalida o cache do heatmap."""
    user  = session.get('user', {})
    nivel = user.get('nivel', '')
    cargo = user.get('cargo', '')
    PERFIS_OK = ('Validador', 'Dev', 'Desenvolvedor')
    if nivel not in PERFIS_OK and cargo not in PERFIS_OK:
        return jsonify({'error': 'Acesso negado'}), 403
    invalidar_cache_heatmap()
    return jsonify({'ok': True, 'message': 'Cache invalidado'})
    
#==================================
# REPORTE MENSAL DE CUSTOS
#==================================

@bp.route("/reporte")
@login_required
def reporte_custos_view():
    """View principal do Reporte de Custos"""
    return render_template("reporte_custos.html")


@bp.route("/api/reporte-custos/abas", methods=["GET"])
@login_required
def api_reporte_abas():
    """Lista CADs disponíveis (filtrado por RBAC)"""
    user = session.get("user", {})
    nivel = user.get("nivel", "")
    cads_autorizados = user.get("cads_autorizados", [])

    todas_abas = listar_abas_disponiveis()

    # Validador/Dev/Gerente Nacional = vê tudo
    if nivel in ("Validador", "Desenvolvedor"):
        return jsonify({"abas": sorted(todas_abas)})

    # Supervisor/Gerente = só seus CADs
    if cads_autorizados:
        filtradas = [a for a in todas_abas if a in cads_autorizados]
        return jsonify({"abas": sorted(filtradas)})

    return jsonify({"abas": []})


@bp.route('/api/reporte-custos/agregado', methods=['GET'])
@login_required
def api_reporte_agregado():
    '''Agrega dados de multiplos CADs somando projetado/realizado por mes.'''
    user             = session.get('user', {})
    nivel            = user.get('nivel', '')
    cads_autorizados = user.get('cads_autorizados', [])
    cads_param       = request.args.get('cads', '').strip()
    cads_lista       = [c.strip() for c in cads_param.split(',') if c.strip()] if cads_param else []

    # RBAC — sem chamar listar_abas_disponiveis (evita quota)
    if nivel in ('Validador', 'Desenvolvedor'):
        # Validador ve tudo — confia nos CADs enviados pelo frontend
        cads_alvo = cads_lista
    elif cads_autorizados:
        permitidos = set(cads_autorizados)
        cads_alvo = [c for c in cads_lista if c in permitidos]
    else:
        return jsonify({'error': 'Sem permissao'}), 403

    if not cads_alvo:
        return jsonify({'error': 'Nenhum CAD autorizado na lista'}), 403


    # Agrega
    N = 12
    agg = {
        'cad': 'AGREGADO',
        'cads': cads_alvo,
        'hc':         {'projetado': [0.0]*N, 'real': [0.0]*N, 'delta': [0.0]*N},
        'volume':     {'projetado': [0.0]*N, 'real': [0.0]*N, 'delta': [0.0]*N},
        'cpi':        {'projetado': [0.0]*N, 'real': [0.0]*N, 'delta': [0.0]*N},
        'custo_total':{'projetado': [0.0]*N, 'real': [0.0]*N, 'delta': [0.0]*N, 'custo_hc': [0.0]*N},
        'subcategorias': [],
        'areas': {},
        'budget': None,
    }

    sub_map = {}

    for cad in cads_alvo:
        d = ler_reporte_cad(cad)
        if not d:
            continue
        for chave in ('hc', 'volume', 'cpi', 'custo_total'):
            bloco = d.get(chave) or {}
            for tipo in ('projetado', 'real', 'delta', 'custo_hc'):
                src = bloco.get(tipo) or []
                if not src:
                    continue
                if chave not in agg or tipo not in agg[chave]:
                    continue
                for i in range(N):
                    agg[chave][tipo][i] += float(src[i] if i < len(src) else 0)
        for sub in (d.get('subcategorias') or []):
            nome = sub.get('nome', '')
            if nome not in sub_map:
                sub_map[nome] = {
                    'nome':      nome,
                    'area':      sub.get('area', ''),
                    'real_only': sub.get('real_only', False),
                    'projetado': [0.0]*N,
                    'realizado': [0.0]*N,
                    'delta':     [0.0]*N,
                    'custo_hc':  [0.0]*N,
                }
            for tipo in ('projetado', 'realizado', 'delta', 'custo_hc'):
                for i in range(N):
                    sub_map[nome][tipo][i] += float((sub.get(tipo) or [0]*N)[i] or 0)

    agg['subcategorias'] = list(sub_map.values())

    # Recalcula areas
    areas = {}
    for sub in agg['subcategorias']:
        area = sub.get('area', 'Outros')
        if area not in areas:
            areas[area] = {'nome': area, 'subcategorias': [], 'totais': {
                'projetado': [0.0]*N, 'real': [0.0]*N, 'delta': [0.0]*N, 'custo_hc': [0.0]*N}}
        areas[area]['subcategorias'].append(sub)
        for tipo in ('projetado', 'realizado', 'delta', 'custo_hc'):
            chave_area = 'real' if tipo == 'realizado' else tipo
            if chave_area in areas[area]['totais']:
                for i in range(N):
                    areas[area]['totais'][chave_area][i] += float((sub.get(tipo) or [0]*N)[i] or 0)
    agg['areas'] = areas

    logger.info('[REPORTE_AGREGADO] {} CADs agregados'.format(len(cads_alvo)))
    return jsonify(agg)

@bp.route("/api/reporte-custos/clusters", methods=["GET"])
@login_required
def api_reporte_clusters():
    """Retorna lista de clusters disponíveis e seus CADs (mapa estático)"""
    return jsonify({
        "clusters": list(CLUSTER_SHEET_MAP.keys()),
        "cads_por_cluster": REPORTE_CLUSTER_CADS
    })


@bp.route("/api/reporte-custos/<cad>", methods=["GET"])
@login_required
def api_reporte_cad(cad):
    """Lê dados completos de um CAD (calculados no backend)"""
    user = session.get("user", {})
    nivel = user.get("nivel", "")
    cads_autorizados = user.get("cads_autorizados", [])

    # RBAC
    if nivel not in ("Validador", "Desenvolvedor"):
        if cads_autorizados and cad not in cads_autorizados:
            return jsonify({"error": "Acesso negado a este CAD"}), 403

    dados = ler_reporte_cad(cad)
    if dados is None:
        return jsonify({"error": f"CAD '{cad}' não encontrado"}), 404

    return jsonify(dados)


@bp.route("/api/reporte-custos/<cad>/budget", methods=["GET"])
@login_required
def api_reporte_budget(cad):
    """Retorna dados de budget para um CAD."""
    user  = session.get("user", {})
    nivel = user.get("nivel", "")

    # RBAC — Supervisor/Gerente só veem seus CADs
    if nivel in ("Supervisor", "Gerente"):
        cads_auth = user.get("cads_autorizados", [])
        if cad not in cads_auth:
            return jsonify({"error": "Sem permissão para este CAD"}), 403

    dados = ler_budget(cad)
    if not dados:
        return jsonify({"error": f"Budget não encontrado para '{cad}'"}), 404

    return jsonify({"cad": cad, "budget": dados})


@bp.route("/api/reporte-custos/budget/cache/clear", methods=["POST"])
@login_required
@role_required("Desenvolvedor")
def api_reporte_budget_cache_clear():
    """Limpa cache do budget (Dev only)."""
    invalidar_cache_budget()
    return jsonify({"ok": True, "msg": "Cache do budget limpo"})

@bp.route("/api/reporte-custos/update", methods=["POST"])
@login_required
def api_reporte_update():
    """Grava valor REALIZADO de uma subcategoria/mês"""
    user = session.get("user", {})
    nivel = user.get("nivel", "")
    cads_autorizados = user.get("cads_autorizados", [])

    data = request.get_json()
    if not data:
        return jsonify({"error": "Body vazio"}), 400

    cad = data.get("cad", "").strip().upper()
    subcategoria = data.get("subcategoria", "").strip()
    mes_idx = data.get("mes_idx")  # 0-11
    valor_raw = data.get("valor", "")

    # Validações
    if not cad or not subcategoria or mes_idx is None:
        return jsonify({"error": "Campos obrigatórios: cad, subcategoria, mes_idx, valor"}), 400

    if not isinstance(mes_idx, int) or mes_idx < 0 or mes_idx > 11:
        return jsonify({"error": "mes_idx deve ser 0-11"}), 400

    # RBAC — quem pode editar
    if nivel not in ("Validador", "Desenvolvedor"):
        if cads_autorizados and cad not in cads_autorizados:
            return jsonify({"error": "Sem permissão para editar este CAD"}), 403

    # Parse valor
    from reporte_custos import _parse_valor_br
    valor = _parse_valor_br(valor_raw) if isinstance(valor_raw, str) else float(valor_raw)

    result = gravar_realizado(cad, subcategoria, mes_idx, valor)

    if "error" in result:
        return jsonify(result), 400

    return jsonify(result)


@bp.route("/api/reporte-custos/subcategorias", methods=["GET"])
@login_required
def api_reporte_subcategorias():
    """Retorna lista de subcategorias e áreas disponíveis"""
    return jsonify({
        "subcategorias": [{"nome": s["nome"], "area": s["area"]} for s in SUBCATEGORIAS],
        "meses": MESES,
    })


@bp.route("/api/reporte-custos/cache/clear", methods=["POST"])
@login_required
@role_required("Desenvolvedor")
def api_reporte_cache_clear():
    """Limpa cache do reporte (Dev only)"""
    invalidar_cache_reporte()
    return jsonify({"ok": True, "msg": "Cache do reporte limpo"})

@bp.route("/api/reporte-custos/<cad>/exportar", methods=["GET"])
@login_required
def api_reporte_exportar(cad):
    import io
    import requests as req
    from reporte_custos import _abrir_planilha, REPORTE_SHEET_ID, _get_gc
    from google.auth.transport.requests import Request as GoogleRequest

    # ── RBAC ─────────────────────────────────────────────────────────────
    user             = session.get("user", {})
    nivel            = user.get("nivel", "")
    cads_autorizados = user.get("cads_autorizados", [])

    if nivel not in ("Validador", "Desenvolvedor"):
        if cad not in cads_autorizados:
            return jsonify({"error": "Acesso negado a este CAD"}), 403

    # ── Busca GID da aba ─────────────────────────────────────────────────
    try:
        wb  = _abrir_planilha()
        ws  = wb.worksheet(cad)
        gid = ws.id
    except gspread.exceptions.WorksheetNotFound:
        return jsonify({"error": f"Aba '{cad}' não encontrada"}), 404
    except Exception as e:
        logger.error(f"[REPORTE EXPORT] Erro ao buscar GID: {e}")
        return jsonify({"error": str(e)}), 500

    if is_demo():
        from openpyxl import Workbook
        _wb = Workbook()
        _sh = _wb.active
        _sh.title = cad[:31]
        for _row in ws.get_all_values():
            _sh.append(_row)
        _buf = io.BytesIO()
        _wb.save(_buf)
        _buf.seek(0)
        return send_file(
            _buf,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name=f"Reporte_{cad}_DEMO.xlsx",
        )

    # ── Pega token da service account (gspread 6.x) ──────────────────────
    try:
        gc    = _get_gc()
        creds = gc.http_client.auth  # ← correto no gspread 6.x

        # Refresh se expirado ou sem token
        if not creds.valid or not creds.token:
            creds.refresh(GoogleRequest())

        token = creds.token

    except Exception as e:
        logger.error(f"[REPORTE EXPORT] Erro ao obter token: {e}")
        return jsonify({"error": f"Erro de autenticação: {str(e)}"}), 500

    # ── Baixa o xlsx autenticado ─────────────────────────────────────────
    try:
        export_url = (
            f"https://docs.google.com/spreadsheets/d/{REPORTE_SHEET_ID}"
            f"/export?format=xlsx&gid={gid}"
        )

        response = req.get(
            export_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30
        )

        if response.status_code != 200:
            logger.error(
                f"[REPORTE EXPORT] Google retornou {response.status_code}: "
                f"{response.text[:300]}"
            )
            return jsonify({
                "error": f"Google retornou HTTP {response.status_code}"
            }), 502

    except Exception as e:
        logger.error(f"[REPORTE EXPORT] Erro ao baixar xlsx: {e}")
        return jsonify({"error": str(e)}), 500

    # ── Serve o arquivo pro usuário sem expor a URL ──────────────────────
    filename = f"Reporte_{cad}_{datetime.now().strftime('%Y%m%d')}.xlsx"

    return send_file(
        io.BytesIO(response.content),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename
    )

@bp.route("/api/reporte-custos/update-hc", methods=["POST"])
@login_required
def api_reporte_update_hc():
    """Grava valor HC Real de um mês"""
    from reporte_custos import gravar_hc_real, _parse_valor_br

    user             = session.get("user", {})
    nivel            = user.get("nivel", "")
    cads_autorizados = user.get("cads_autorizados", [])

    data = request.get_json()
    if not data:
        return jsonify({"error": "Body vazio"}), 400

    cad       = data.get("cad", "").strip().upper()
    mes_idx   = data.get("mes_idx")
    valor_raw = data.get("valor", "")

    if not cad or mes_idx is None:
        return jsonify({"error": "Campos obrigatórios: cad, mes_idx, valor"}), 400

    if not isinstance(mes_idx, int) or mes_idx < 0 or mes_idx > 11:
        return jsonify({"error": "mes_idx deve ser 0-11"}), 400

    # RBAC
    if nivel not in ("Validador", "Desenvolvedor"):
        if cads_autorizados and cad not in cads_autorizados:
            return jsonify({"error": "Sem permissão para editar este CAD"}), 403

    valor  = _parse_valor_br(valor_raw) if isinstance(valor_raw, str) else float(valor_raw)
    result = gravar_hc_real(cad, mes_idx, valor)

    if "error" in result:
        return jsonify(result), 400

    return jsonify(result)


@bp.route("/api/reporte-custos/update-volume", methods=["POST"])
@login_required
def api_reporte_update_volume():
    """Grava valor Volume Real (SI Real) de um mês"""
    from reporte_custos import gravar_volume_real, _parse_valor_br

    user             = session.get("user", {})
    nivel            = user.get("nivel", "")
    cads_autorizados = user.get("cads_autorizados", [])

    data = request.get_json()
    if not data:
        return jsonify({"error": "Body vazio"}), 400

    cad       = data.get("cad", "").strip().upper()
    mes_idx   = data.get("mes_idx")
    valor_raw = data.get("valor", "")

    if not cad or mes_idx is None:
        return jsonify({"error": "Campos obrigatórios: cad, mes_idx, valor"}), 400

    if not isinstance(mes_idx, int) or mes_idx < 0 or mes_idx > 11:
        return jsonify({"error": "mes_idx deve ser 0-11"}), 400

    # RBAC
    if nivel not in ("Validador", "Desenvolvedor"):
        if cads_autorizados and cad not in cads_autorizados:
            return jsonify({"error": "Sem permissão para editar este CAD"}), 403

    valor  = _parse_valor_br(valor_raw) if isinstance(valor_raw, str) else float(valor_raw)
    result = gravar_volume_real(cad, mes_idx, valor)

    if "error" in result:
        return jsonify(result), 400

    return jsonify(result)
