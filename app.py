"""
Ponto de entrada local: python app.py

Em produção o servidor usa o wsgi.py. A aplicação em si mora no pacote forecast_sst/.
"""
# O monkey patch do gevent/eventlet precisa vir antes de qualquer import de rede.
import os

_ASYNC = os.environ.get("SOCKETIO_ASYNC_MODE", "gevent").strip().lower()
if _ASYNC == "gevent":
    from gevent import monkey
    monkey.patch_all()
elif _ASYNC == "eventlet":
    import eventlet
    eventlet.monkey_patch()

from forecast_sst import config, create_app  # noqa: E402
import os
import re
import time
import traceback as _tb
from datetime import datetime

import gspread
from flask import jsonify, redirect, render_template, request, send_file, session

from cache import invalidate, stats as cache_stats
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
from sheets import get_forecast_spreadsheet, get_users_spreadsheet, get_ws_forecast

from forecast_sst.auth.decorators import login_required, role_required
from forecast_sst.bootstrap import bootstrap
from forecast_sst.config import _ASYNC_MODE, MESES_ORDEM
from forecast_sst.extensions import logger, socketio
from forecast_sst.services.backups import (
    _build_metadata,
    _criar_snapshot_interno,
    _ensure_backups_sheet,
    _ler_snapshot,
)
from forecast_sst.services.comum import (
    _col_letter,
    _find_row_by_value,
    _norm_email,
    _norm_str,
    CLUSTER_SHEET_MAP,
    forecast_lock,
    gerar_id_unico,
    get_cluster_sheet_map,
    normalizar_cad,
    parse_float_secure,
    PERFIL_TO_NIVEL,
    REPORTE_CLUSTER_CADS,
    users_lock,
)
from forecast_sst.services.forecast import (
    _ler_gastos_reais_full,
    _ler_logs_auditoria_full,
    encontrar_nome_real_da_aba,
    ler_planilha_forecast_por_aba,
)
from forecast_sst.services.janela import is_maintenance_mode
from forecast_sst.services.notificacoes import (
    active_connections,
    emit_notification_to_user,
    room_for_email,
)
from forecast_sst.services.orcamento import (
    ler_aba_orcamento,
    ler_aba_realizado,
    ler_orcamento_anual_oficial,
    ler_orcamento_detalhado,
)
from forecast_sst.services.usuarios import carregar_usuarios_base

app = create_app()


# Rotas ainda não movidas para um blueprint


# ==========================================
# Y?. JANELA DE EDICAO DO FORECAST
# ==========================================

@app.route("/api/dev/maintenance/status", methods=["GET"])
def dev_maintenance_status():
    """Check rápido -- não exige token."""
    return jsonify({
        "maintenance_mode": is_maintenance_mode(),
        "via_env": os.environ.get("MAINTENANCE_MODE") == "1",
        "via_file": os.path.exists(".maintenance"),
    })


@app.route("/api/dev/maintenance/enable", methods=["POST"])
def dev_maintenance_enable():
    """ Ativa manutenção. Requer header X-Maintenance-Token."""
    token = request.headers.get("X-Maintenance-Token", "")
    expected = os.environ.get("MAINTENANCE_TOKEN", "")
    if not expected or token != expected:
        return jsonify({"success": False, "message": "Token inválido."}), 403
    try:
        with open(".maintenance", "w") as f:
            f.write(datetime.now().strftime("%d/%m/%Y %H:%M:%S"))
        logger.warning("Y> MODO MANUTENCAO ATIVADO via API.")
        return jsonify({"success": True, "message": "Modo manutenção ATIVADO."})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


@app.route("/api/dev/maintenance/disable", methods=["POST"])
def dev_maintenance_disable():
    """ Desativa manutenção. Requer header X-Maintenance-Token."""
    token = request.headers.get("X-Maintenance-Token", "")
    expected = os.environ.get("MAINTENANCE_TOKEN", "")
    if not expected or token != expected:
        return jsonify({"success": False, "message": "Token inválido."}), 403
    try:
        if os.path.exists(".maintenance"):
            os.remove(".maintenance")
        logger.warning("o. MODO MANUTENCAO DESATIVADO via API.")
        return jsonify({"success": True, "message": "Modo manutenção DESATIVADO."})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500

# ==========================================
# HELPERS (HEATMAP)
# ==========================================

@app.route('/api/heatmap/cluster')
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


@app.route('/api/heatmap/cluster/invalidar', methods=['POST'])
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

@app.route("/api/dev/forecast/diag", methods=["GET"])
@role_required("Desenvolvedor")
def dev_forecast_diag():
    out = {"ok": False}
    try:
        ss = get_forecast_spreadsheet()
        out["spreadsheet_title"] = ss.title
        out["worksheets"] = [ws.title for ws in ss.worksheets()]

        aba = encontrar_nome_real_da_aba("Especialidades")
        out["aba_resolvida_especialidades"] = aba

        if not aba:
            out["error"] = "Não resolveu o nome da aba para 'Especialidades'."
            return jsonify(out), 200

        ws = get_ws_forecast(aba)
        values = ws.get_all_values()[:5]
        out["preview_5_linhas"] = values
        out["ok"] = True
        return jsonify(out), 200

    except Exception as e:
        out["error"] = str(e)
        return jsonify(out), 200
    
#==================================
# REPORTE MENSAL DE CUSTOS
#==================================

@app.route("/reporte")
@login_required
def reporte_custos_view():
    """View principal do Reporte de Custos"""
    return render_template("reporte_custos.html")


@app.route("/api/reporte-custos/abas", methods=["GET"])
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


@app.route('/api/reporte-custos/agregado', methods=['GET'])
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

@app.route("/api/reporte-custos/clusters", methods=["GET"])
@login_required
def api_reporte_clusters():
    """Retorna lista de clusters disponíveis e seus CADs (mapa estático)"""
    return jsonify({
        "clusters": list(CLUSTER_SHEET_MAP.keys()),
        "cads_por_cluster": REPORTE_CLUSTER_CADS
    })


@app.route("/api/reporte-custos/<cad>", methods=["GET"])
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


@app.route("/api/reporte-custos/<cad>/budget", methods=["GET"])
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


@app.route("/api/reporte-custos/budget/cache/clear", methods=["POST"])
@login_required
@role_required("Desenvolvedor")
def api_reporte_budget_cache_clear():
    """Limpa cache do budget (Dev only)."""
    invalidar_cache_budget()
    return jsonify({"ok": True, "msg": "Cache do budget limpo"})

@app.route("/api/reporte-custos/update", methods=["POST"])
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


@app.route("/api/reporte-custos/subcategorias", methods=["GET"])
@login_required
def api_reporte_subcategorias():
    """Retorna lista de subcategorias e áreas disponíveis"""
    return jsonify({
        "subcategorias": [{"nome": s["nome"], "area": s["area"]} for s in SUBCATEGORIAS],
        "meses": MESES,
    })


@app.route("/api/reporte-custos/cache/clear", methods=["POST"])
@login_required
@role_required("Desenvolvedor")
def api_reporte_cache_clear():
    """Limpa cache do reporte (Dev only)"""
    invalidar_cache_reporte()
    return jsonify({"ok": True, "msg": "Cache do reporte limpo"})

@app.route("/api/reporte-custos/<cad>/exportar", methods=["GET"])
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

@app.route("/api/reporte-custos/update-hc", methods=["POST"])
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


@app.route("/api/reporte-custos/update-volume", methods=["POST"])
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
        
# ==========================================
# /api/dev/realizado-preview -- Endpoint de teste
# ==========================================
@app.route("/api/dev/realizado-preview", methods=["GET"])
@role_required("Desenvolvedor")
def dev_realizado_preview():
    try:
        realizado = ler_aba_realizado()

        total_linhas = len(realizado)
        cads_unicos = sorted(set(k.split("__")[0] for k in realizado.keys()))
        categorias_unicas = sorted(set(k.split("__", 1)[1] for k in realizado.keys()))

        amostras = dict(list(realizado.items())[:5])

        return jsonify({
            "ok": True,
            "total_linhas": total_linhas,
            "total_cads": len(cads_unicos),
            "total_categorias": len(categorias_unicas),
            "cads": cads_unicos,
            "categorias": categorias_unicas,
            "amostras": amostras,
        })
    except Exception as e:
        logger.error(f"Falha em dev_realizado_preview: {_tb.format_exc()}")
        return jsonify({"ok": False, "error": str(e)}), 500

# ==========================================
# /api/dev/orcamento-preview -- Diagnóstico do orçamento
# ==========================================
@app.route("/api/dev/orcamento-preview", methods=["GET"])
@role_required("Desenvolvedor")
def dev_orcamento_preview():
    try:
        invalidate("orcamento")

        orcamento = ler_aba_orcamento()

        total_linhas = len(orcamento)
        cads_unicos = sorted(set(k.split("__")[0] for k in orcamento.keys()))
        categorias_unicas = sorted(set(k.split("__", 1)[1] for k in orcamento.keys()))
        anos_unicos = sorted({a for v in orcamento.values() for a in v.keys()})

        totais_por_ano = {}
        for chave, anos in orcamento.items():
            for ano, meses in anos.items():
                totais_por_ano.setdefault(ano, 0.0)
                totais_por_ano[ano] += sum(meses.values())

        amostras = dict(list(orcamento.items())[:3])

        return jsonify({
            "ok": True,
            "total_linhas": total_linhas,
            "total_cads": len(cads_unicos),
            "total_categorias": len(categorias_unicas),
            "anos_detectados": anos_unicos,
            "totais_por_ano": {a: round(v, 2) for a, v in totais_por_ano.items()},
            "cads": cads_unicos,
            "categorias": categorias_unicas,
            "amostras": amostras,
        })
    except Exception as e:
        logger.error(f"Falha em dev_orcamento_preview: {_tb.format_exc()}")
        return jsonify({"ok": False, "error": str(e)}), 500


# ==========================================
# TEST ENDPOINT -- Enviar notificação de teste
# ==========================================
@app.route("/api/test-notification", methods=["POST"])
@login_required
def test_notification():
    try:
        user = session.get("user", {})
        email = user.get("email", "")
        data = request.get_json() or {}
        msg = data.get("message", "Y Teste de notificação")
        msg_type = data.get("type", "info")
        
        emit_notification_to_user(email, msg, tipo=msg_type, extra={"test": True})
        return jsonify({"ok": True, "message": "Notificação enviada!", "user_email": email}), 200
    except Exception as e:
        logger.error(f"Erro ao enviar notificação de teste: {e}")
        return jsonify({"ok": False, "error": str(e)}), 500


# ==========================================
# LOGS DE AUDITORIA
# ==========================================
@app.route("/api/logs", methods=["GET"])
@login_required
def get_logs():
    user = session["user"]
    nivel = user.get("nivel", "")
    scope = (request.args.get("scope") or "meus").strip().lower()

    try:
        rows = _ler_logs_auditoria_full()
        rows = list(reversed(rows))

        pode_ver_todos = nivel in ("Gerente", "Validador", "Desenvolvedor")

        if not pode_ver_todos or scope == "meus":
            meu_nome = (user.get("nome") or "").strip().lower()
            rows = [
                r for r in rows
                if str(r.get("Operador", "")).strip().lower() == meu_nome
            ]

        return jsonify(rows[:100])
    except Exception as e:
        logger.warning(f"Falha ao ler logs: {e}")
        return jsonify([])

@app.route("/api/cache/clear-sap", methods=["POST"])
@role_required("Validador", "Desenvolvedor")
def clear_sap_cache():
    from cache import invalidate
    invalidate("forecast_sap")
    logger.info("[CACHE] Cache SAP invalidado manualmente.")
    return jsonify({"ok": True, "message": "Cache SAP invalidado."})

@app.route("/api/cache/clear-orcamento", methods=["POST"])
@role_required("Validador", "Desenvolvedor")
def clear_orcamento_cache():
    from cache import invalidate
    invalidate("orcamento_detalhado")
    invalidate("orcamento")
    invalidate("orcamento_anual_oficial")
    logger.info("[CACHE] Cache Orçamento invalidado manualmente.")
    return jsonify({"ok": True, "message": "Cache de Orçamento invalidado."})

@app.route("/api/dev/debug-cell", methods=["GET"])
@role_required("Validador", "Desenvolvedor")
def dev_debug_cell():
    """
    Debug temporário: mostra TODAS as linhas da SHE (orçamento) e Realizado
    para um determinado CAD + CATEGORIA.
    
    Uso: /api/dev/debug-cell?cad=DV05&categoria=2.%20Equipo%20de%20proteccion&mes=AGO
    """
    cad_q = (request.args.get("cad") or "").strip()
    cat_q = (request.args.get("categoria") or "").strip()
    mes_q = (request.args.get("mes") or "").strip().upper()

    if not cad_q or not cat_q:
        return jsonify({"error": "Use ?cad=XX&categoria=YY&mes=ZZ"}), 400

    cad_norm = normalizar_cad(cad_q)
    cat_norm = re.sub(r"\s+", " ", cat_q).strip().lower()

    out = {
        "input": {"cad": cad_q, "cad_norm": cad_norm, "categoria": cat_q, "cat_norm": cat_norm, "mes": mes_q},
        "orcamento": {},
        "realizado": {},
    }

    # ===== ORCAMENTO =====
    try:
        orc = ler_aba_orcamento()
        matches_orc = {}
        for chave, anos in orc.items():
            if "__" not in chave:
                continue
            cad_k, cat_k = chave.split("__", 1)
            if normalizar_cad(cad_k) == cad_norm and re.sub(r"\s+", " ", cat_k).strip().lower() == cat_norm:
                matches_orc[chave] = anos
        out["orcamento"]["matches"] = matches_orc
        out["orcamento"]["total_chaves_que_batem"] = len(matches_orc)
        # Total agregado pro mês
        if mes_q:
            total = 0.0
            for k, anos in matches_orc.items():
                for ano, meses in anos.items():
                    total += meses.get(mes_q, 0.0)
            out["orcamento"][f"soma_total_{mes_q}_todos_anos"] = round(total, 2)
            # Por ano 2026
            total_2026 = 0.0
            for k, anos in matches_orc.items():
                total_2026 += anos.get("2026", {}).get(mes_q, 0.0)
            out["orcamento"][f"soma_{mes_q}_2026"] = round(total_2026, 2)
    except Exception as e:
        out["orcamento"]["erro"] = str(e)

    # ===== REALIZADO =====
    try:
        real = ler_aba_realizado()
        matches_real = {}
        for chave, valores in real.items():
            if "__" not in chave:
                continue
            cad_k, leg_k = chave.split("__", 1)
            if normalizar_cad(cad_k) == cad_norm and re.sub(r"\s+", " ", leg_k).strip().lower() == cat_norm:
                matches_real[chave] = valores
        out["realizado"]["matches"] = matches_real
        out["realizado"]["total_chaves_que_batem"] = len(matches_real)
        if mes_q:
            total = sum(v.get(mes_q, 0.0) for v in matches_real.values())
            out["realizado"][f"soma_{mes_q}"] = round(total, 2)
    except Exception as e:
        out["realizado"]["erro"] = str(e)

    return jsonify(out)


# ==========================================
# /api/dev/db-status
# ==========================================
@app.route("/api/dev/db-status", methods=["GET"])
@role_required("Desenvolvedor")
def dev_db_status():
    try:
        ss = get_forecast_spreadsheet()
        worksheets = ss.worksheets()
        try:
            tamanho_estimado = f"{len(worksheets)} abas"
        except Exception:
            tamanho_estimado = "--"

        return jsonify({
            "status": "online",
            "file_name": ss.title,
            "tamanho": tamanho_estimado,
            "ultima_modificacao": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "bloqueado_na_rede": "Não",
            "spreadsheet_id": ss.id,
            "total_worksheets": len(worksheets),
        })
    except Exception as e:
        logger.error(f"db-status falhou: {e}")
        return jsonify({
            "status": "offline",
            "file_name": "--",
            "tamanho": "--",
            "ultima_modificacao": "--",
            "bloqueado_na_rede": "Não",
            "error": str(e),
        }), 200


# ==========================================
# /api/dev/db-health
# ==========================================
@app.route("/api/dev/db-health", methods=["GET"])
@role_required("Desenvolvedor")
def dev_db_health():
    try:
        users = carregar_usuarios_base()
        total_usuarios = len(users)

        def normalize_cad(cad: str) -> str:
            c = str(cad or "").strip().upper()
            if c.startswith("BR") and len(c) > 2:
                return c[2:]
            return c

        cads_no_excel_raw = set()
        for cluster in get_cluster_sheet_map().keys():
            aba_real = encontrar_nome_real_da_aba(cluster)
            if not aba_real:
                continue
            rows, _meses, _hdrs = ler_planilha_forecast_por_aba(aba_real)
            for r in rows:
                cad = _norm_str(r.get("CAD")).upper()
                if cad:
                    cads_no_excel_raw.add(cad)

        cads_supervisionados_raw = set()
        for u in users:
            if u.get("nivel") == "Supervisor":
                for c in u.get("cads_autorizados", []):
                    norm = _norm_str(c).upper()
                    if norm:
                        cads_supervisionados_raw.add(norm)

        cads_excel_norm = {normalize_cad(c): c for c in cads_no_excel_raw}
        cads_sup_norm = {normalize_cad(c): c for c in cads_supervisionados_raw}

        keys_excel = set(cads_excel_norm.keys())
        keys_sup = set(cads_sup_norm.keys())

        orfaos_keys = keys_excel - keys_sup
        sem_dados_keys = keys_sup - keys_excel

        orfaos = sorted([cads_excel_norm[k] for k in orfaos_keys if k and k != "ALL"])
        sem_dados = sorted([cads_sup_norm[k] for k in sem_dados_keys if k and k != "ALL"])

        divergencias_nomenclatura = []
        for k in keys_excel & keys_sup:
            nome_excel = cads_excel_norm[k]
            nome_sup = cads_sup_norm[k]
            if nome_excel != nome_sup:
                divergencias_nomenclatura.append({
                    "cad_base": k,
                    "no_excel": nome_excel,
                    "no_escopo": nome_sup,
                })

        healthy = (
            len(orfaos) == 0
            and len(sem_dados) == 0
            and len(divergencias_nomenclatura) == 0
        )

        return jsonify({
            "status": "healthy" if healthy else "warning",
            "total_usuarios": total_usuarios,
            "total_cads_ativos": len(cads_no_excel_raw),
            "orfaos_sem_supervisor": orfaos,
            "supervisores_sem_lancamento_no_excel": sem_dados,
            "divergencias_nomenclatura": divergencias_nomenclatura,
            "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        })
    except Exception as e:
        logger.error(f"db-health falhou: {e}")
        return jsonify({
            "status": "warning",
            "total_usuarios": 0,
            "total_cads_ativos": 0,
            "orfaos_sem_supervisor": [],
            "supervisores_sem_lancamento_no_excel": [],
            "divergencias_nomenclatura": [],
            "error": str(e),
        }), 200
    
# ==========================================
# /api/dev/anomalies
# ==========================================
@app.route("/api/dev/anomalies", methods=["GET"])
@role_required("Desenvolvedor")
def dev_anomalies():
    try:
        anomalies = []
        for cluster in get_cluster_sheet_map().keys():
            aba_real = encontrar_nome_real_da_aba(cluster)
            if not aba_real:
                continue
            rows, colunas_meses, _hdrs = ler_planilha_forecast_por_aba(aba_real)
            for r in rows:
                cad = _norm_str(r.get("CAD"))
                sub = _norm_str(r.get("SUB CATEGORIA"))
                if not cad or not sub:
                    continue

                soma = sum(parse_float_secure(r.get(m)) for m in colunas_meses)
                if soma == 0:
                    anomalies.append({
                        "tipo": "ZERADO",
                        "localizacao": f"{cluster}  {cad}",
                        "detalhe": f"'{sub}' está com todos os meses em zero.",
                    })
                    continue

                valores = [parse_float_secure(r.get(m)) for m in colunas_meses]
                nao_zero = [v for v in valores if v > 0]
                if len(nao_zero) >= 3:
                    media = sum(nao_zero) / len(nao_zero)
                    if media > 0:
                        for i, v in enumerate(valores):
                            if v > media * 5 and v > 1000:
                                anomalies.append({
                                    "tipo": "OUTLIER",
                                    "localizacao": f"{cluster}  {cad}",
                                    "detalhe": f"'{sub}' em {colunas_meses[i]}: R$ {v:,.2f} é >5x a média.",
                                })
                                break

        anomalies.sort(key=lambda a: 0 if a["tipo"] == "OUTLIER" else 1)
        return jsonify(anomalies[:200])
    except Exception as e:
        logger.error(f"dev_anomalies falhou: {e}")
        return jsonify([])


# ==========================================
# /api/dev/sanitize-db
# ==========================================
@app.route("/api/dev/sanitize-db", methods=["POST"])
@role_required("Desenvolvedor")
def dev_sanitize_db():
    try:
        _criar_snapshot_interno(prefix="pre_sanitize_")

        total_corrigidas = 0
        for cluster in get_cluster_sheet_map().keys():
            aba_real = encontrar_nome_real_da_aba(cluster)
            if not aba_real:
                continue
            ws = get_ws_forecast(aba_real)
            values = ws.get_all_values()
            if not values:
                continue

            mudou = False
            new_values = []
            for r in values:
                new_row = []
                for cell in r:
                    if isinstance(cell, str):
                        clean = re.sub(r"\s+", " ", cell).strip()
                        if clean != cell:
                            mudou = True
                            total_corrigidas += 1
                        new_row.append(clean)
                    else:
                        new_row.append(cell)
                new_values.append(new_row)

            if mudou:
                end_col = _col_letter(max(len(r) for r in new_values))
                rng = f"A1:{end_col}{len(new_values)}"
                ws.update(values=new_values, range_name=rng, value_input_option="USER_ENTERED")

        invalidate("forecast_aba")
        invalidate("aba_real")

        return jsonify({
            "success": True,
            "message": f"Saneamento concluído. {total_corrigidas} células normalizadas. Backup criado."
        })
    except Exception as e:
        logger.error(f"dev_sanitize_db falhou: {_tb.format_exc()}")
        return jsonify({"success": False, "message": f"Falha: {e}"}), 500

# ==========================================================================
# /api/dev/profile
# ==========================================================================
@app.route("/api/dev/profile", methods=["GET"])
@role_required("Desenvolvedor")
def dev_profile():
    clear_cache = request.args.get("clear_cache") == "1"
    if clear_cache:
        invalidate()

    resultados = []

    def medir(nome, func, *args, **kwargs):
        t0 = time.time()
        try:
            res = func(*args, **kwargs)
            ms = (time.time() - t0) * 1000
            tamanho = None
            try:
                if isinstance(res, (list, dict)):
                    tamanho = len(res)
                elif isinstance(res, tuple):
                    tamanho = len(res[0]) if res and hasattr(res[0], "__len__") else "?"
            except Exception:
                pass
            resultados.append({"funcao": nome, "tempo_ms": round(ms, 1), "tamanho_retorno": tamanho, "erro": None})
        except Exception as e:
            ms = (time.time() - t0) * 1000
            resultados.append({"funcao": nome, "tempo_ms": round(ms, 1), "tamanho_retorno": None, "erro": str(e)})

    fase_cold = []
    if clear_cache:
        t0_total = time.time()
        medir("ler_aba_orcamento", ler_aba_orcamento)
        medir("ler_orcamento_anual_oficial", ler_orcamento_anual_oficial)
        medir("ler_aba_realizado", ler_aba_realizado)
        medir("ler_orcamento_detalhado", ler_orcamento_detalhado)
        medir("_ler_logs_auditoria_full", _ler_logs_auditoria_full)
        medir("_ler_gastos_reais_full", _ler_gastos_reais_full)
        medir("carregar_usuarios_base", carregar_usuarios_base)
        for cluster in get_cluster_sheet_map().keys():
            aba = encontrar_nome_real_da_aba(cluster)
            if aba:
                medir(f"forecast_aba[{cluster}]", ler_planilha_forecast_por_aba, aba)
        total_cold_ms = round((time.time() - t0_total) * 1000, 1)
        fase_cold = list(resultados)
        resultados.clear()

    t0_total = time.time()
    medir("ler_aba_orcamento", ler_aba_orcamento)
    medir("ler_orcamento_anual_oficial", ler_orcamento_anual_oficial)
    medir("ler_aba_realizado", ler_aba_realizado)
    medir("ler_orcamento_detalhado", ler_orcamento_detalhado)
    medir("_ler_logs_auditoria_full", _ler_logs_auditoria_full)
    medir("_ler_gastos_reais_full", _ler_gastos_reais_full)
    medir("carregar_usuarios_base", carregar_usuarios_base)
    for cluster in get_cluster_sheet_map().keys():
        aba = encontrar_nome_real_da_aba(cluster)
        if aba:
            medir(f"forecast_aba[{cluster}]", ler_planilha_forecast_por_aba, aba)
    total_warm_ms = round((time.time() - t0_total) * 1000, 1)

    resumo = {
        "cache_stats": cache_stats(),
        "warm": {
            "total_ms": total_warm_ms,
            "funcoes": sorted(resultados, key=lambda x: x["tempo_ms"], reverse=True),
        },
    }
    if clear_cache:
        resumo["cold"] = {
            "total_ms": total_cold_ms,
            "funcoes": sorted(fase_cold, key=lambda x: x["tempo_ms"], reverse=True),
        }
        resumo["speedup_warm_vs_cold"] = (
            round(total_cold_ms / total_warm_ms, 1) if total_warm_ms > 0 else "z"
        )

    return jsonify(resumo)


@app.route("/api/dev/metadata", methods=["GET"])
@role_required("Desenvolvedor")
def dev_metadata():
    try:
        return jsonify(_build_metadata())
    except Exception as e:
        logger.error(f"dev_metadata falhou: {e}")
        return jsonify({
            "cads": [], "supervisores": [], "gerentes": [],
            "emails_sup": [], "emails_ger": [], "sub_categorias": [],
            "cats_accounts": [], "supervisores_map": {}, "gerentes_map": {},
            "clusters": list(get_cluster_sheet_map().keys()),
            "error": str(e),
        }), 200


# ==========================================
# /api/dev/users -- CRUD de Usuários (pagina2)
# ==========================================
@app.route("/api/dev/users", methods=["GET"])
@role_required("Desenvolvedor")
def dev_users_list():
    try:
        users = carregar_usuarios_base()
        return jsonify(users)
    except Exception as e:
        logger.error(f"dev_users_list falhou: {e}")
        return jsonify([])


@app.route("/api/dev/users", methods=["POST"])
@role_required("Desenvolvedor")
def dev_users_save():
    data = request.json or {}
    nome = _norm_str(data.get("nome"))
    email = _norm_email(data.get("usuario") or data.get("email"))
    perfil = _norm_str(data.get("perfil")).lower()

    if not nome or not email:
        return jsonify({"success": False, "message": "Nome e e-mail são obrigatórios."}), 400
    if not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", email):
        return jsonify({"success": False, "message": "E-mail inválido."}), 400
    if perfil not in PERFIL_TO_NIVEL:
        return jsonify({"success": False, "message": f"Perfil inválido: {perfil}"}), 400

    try:
        with users_lock:
            ss = get_users_spreadsheet()
            ws = ss.worksheet("pagina2")
            row_idx, _existing = _find_row_by_value(ws, "USUARIO", email)

            header = ws.row_values(1)
            hup = [h.strip().upper() for h in header]

            def col_for(*names):
                for n in names:
                    if n.upper() in hup:
                        return hup.index(n.upper()) + 1
                return None

            col_nome = col_for("NOME")
            col_user = col_for("USUARIO")
            col_perfil = col_for("PERFIL")

            if not all([col_nome, col_user, col_perfil]):
                return jsonify({"success": False, "message": "Cabeçalho da aba pagina2 incompleto."}), 500

            if row_idx:
                updates = []
                updates.append({"range": f"{_col_letter(col_nome)}{row_idx}", "values": [[nome]]})
                updates.append({"range": f"{_col_letter(col_perfil)}{row_idx}", "values": [[perfil]]})
                ws.batch_update(updates, value_input_option="USER_ENTERED")
                msg = "Usuário atualizado."
            else:
                new_row = [""] * len(header)
                new_row[col_nome - 1] = nome
                new_row[col_user - 1] = email
                new_row[col_perfil - 1] = perfil
                ws.append_row(new_row, value_input_option="USER_ENTERED")
                msg = "Usuário criado."

        invalidate("users")
        invalidate("users_by_email")
        invalidate("dev_metadata")
        return jsonify({"success": True, "message": msg})
    except Exception as e:
        logger.error(f"dev_users_save falhou: {_tb.format_exc()}")
        return jsonify({"success": False, "message": f"Falha: {e}"}), 500


@app.route("/api/dev/users", methods=["DELETE"])
@role_required("Desenvolvedor")
def dev_users_delete():
    data = request.json or {}
    email = _norm_email(data.get("usuario") or data.get("email"))
    if not email:
        return jsonify({"success": False, "message": "E-mail obrigatório."}), 400

    try:
        with users_lock:
            ss = get_users_spreadsheet()
            ws = ss.worksheet("pagina2")
            row_idx, _existing = _find_row_by_value(ws, "USUARIO", email)
            if not row_idx:
                return jsonify({"success": False, "message": "Usuário não encontrado."}), 404
            ws.delete_rows(row_idx)
        invalidate("users")
        invalidate("users_by_email")
        invalidate("dev_metadata")
        return jsonify({"success": True, "message": "Usuário excluído."})
    except Exception as e:
        logger.error(f"dev_users_delete falhou: {e}")
        return jsonify({"success": False, "message": f"Falha: {e}"}), 500


# ==========================================
# /api/dev/users/import -- Importar xlsx
# ==========================================
@app.route("/api/dev/users/import", methods=["POST"])
@role_required("Desenvolvedor")
def dev_users_import():
    try:
        from openpyxl import load_workbook
    except ImportError:
        return jsonify({"success": False, "message": "openpyxl não instalado no servidor."}), 500

    if "file" not in request.files:
        return jsonify({"success": False, "message": "Arquivo não enviado."}), 400

    f = request.files["file"]
    if not f.filename.lower().endswith((".xlsx", ".xls")):
        return jsonify({"success": False, "message": "Apenas .xlsx/.xls."}), 400

    try:
        wb = load_workbook(f, data_only=True, read_only=True)
        ws_src = wb.active
        rows = list(ws_src.iter_rows(values_only=True))
        if not rows:
            return jsonify({"success": False, "message": "Planilha vazia."}), 400

        header = [_norm_str(h).upper() for h in rows[0]]
        try:
            idx_nome = header.index("NOME")
            idx_user = header.index("USUARIO")
            idx_perfil = header.index("PERFIL")
        except ValueError:
            return jsonify({"success": False, "message": "Colunas obrigatórias: NOME, USUARIO, PERFIL."}), 400

        criados, atualizados, ignorados = 0, 0, 0
        with users_lock:
            ss = get_users_spreadsheet()
            ws_dst = ss.worksheet("pagina2")
            existing_values = ws_dst.get_all_values()
            dst_header = existing_values[0] if existing_values else ["NOME", "USUARIO", "PERFIL"]
            dst_hup = [h.upper() for h in dst_header]

            col_nome = dst_hup.index("NOME") + 1
            col_user = dst_hup.index("USUARIO") + 1
            col_perfil = dst_hup.index("PERFIL") + 1

            email_to_row = {}
            for i, r in enumerate(existing_values[1:], start=2):
                if col_user - 1 < len(r):
                    em = _norm_email(r[col_user - 1])
                    if em:
                        email_to_row[em] = i

            new_rows_to_append = []
            batch_updates = []

            for r in rows[1:]:
                if not r or all(c is None or _norm_str(c) == "" for c in r):
                    continue
                nome = _norm_str(r[idx_nome])
                email = _norm_email(r[idx_user])
                perfil = _norm_str(r[idx_perfil]).lower()

                if not nome or not email or perfil not in PERFIL_TO_NIVEL:
                    ignorados += 1
                    continue

                if email in email_to_row:
                    idx_row = email_to_row[email]
                    batch_updates.append({"range": f"{_col_letter(col_nome)}{idx_row}", "values": [[nome]]})
                    batch_updates.append({"range": f"{_col_letter(col_perfil)}{idx_row}", "values": [[perfil]]})
                    atualizados += 1
                else:
                    new_row = [""] * len(dst_header)
                    new_row[col_nome - 1] = nome
                    new_row[col_user - 1] = email
                    new_row[col_perfil - 1] = perfil
                    new_rows_to_append.append(new_row)
                    criados += 1

            if batch_updates:
                ws_dst.batch_update(batch_updates, value_input_option="USER_ENTERED")
            if new_rows_to_append:
                ws_dst.append_rows(new_rows_to_append, value_input_option="USER_ENTERED")

        invalidate("users")
        invalidate("users_by_email")
        invalidate("dev_metadata")
        return jsonify({
            "success": True,
            "message": f"Importado. Criados: {criados}  Atualizados: {atualizados}  Ignorados: {ignorados}"
        })
    except Exception as e:
        logger.error(f"dev_users_import falhou: {_tb.format_exc()}")
        return jsonify({"success": False, "message": f"Falha: {e}"}), 500


# ==========================================
# /api/dev/scopes -- CRUD de Vínculos (pagina1)
# ==========================================
@app.route("/api/dev/scopes", methods=["GET"])
@role_required("Desenvolvedor")
def dev_scopes_list():
    try:
        ss = get_users_spreadsheet()
        ws = ss.worksheet("pagina1")
        values = ws.get_all_values()
        if not values:
            return jsonify([])

        header = [h.strip() for h in values[0]]
        out = []
        for i, r in enumerate(values[1:], start=2):
            if not any(_norm_str(x) for x in r):
                continue
            d = {h: (r[idx] if idx < len(r) else "") for idx, h in enumerate(header) if h}
            d["original_id"] = i
            out.append(d)
        return jsonify(out)
    except Exception as e:
        logger.error(f"dev_scopes_list falhou: {e}")
        return jsonify([])


@app.route("/api/dev/scopes", methods=["POST"])
@role_required("Desenvolvedor")
def dev_scopes_save():
    data = request.json or {}
    cad = _norm_str(data.get("cad"))
    cluster = _norm_str(data.get("cluster"))
    supervisor = _norm_str(data.get("supervisor"))
    email_sup = _norm_email(data.get("email_sup"))
    gerente = _norm_str(data.get("gerente"))
    email_ger = _norm_email(data.get("email_ger"))
    categoria = _norm_str(data.get("categoria"))
    sub_categoria = _norm_str(data.get("sub_categoria"))
    conta = _norm_str(data.get("conta"))
    original_id = data.get("original_id")

    if not cad or not cluster:
        return jsonify({"success": False, "message": "CAD e Cluster são obrigatórios."}), 400

    try:
        with users_lock:
            ss = get_users_spreadsheet()
            ws = ss.worksheet("pagina1")
            header = ws.row_values(1)
            hup = [h.strip().upper() for h in header]

            def col_for(*names):
                for n in names:
                    if n.upper() in hup:
                        return hup.index(n.upper()) + 1
                return None

            cols = {
                "cad": col_for("CAD"),
                "cluster": col_for("CLUSTER"),
                "supervisor": col_for("SUPERVISOR"),
                "email_sup": col_for("EMAIL SUP", "EMAIL_SUP"),
                "gerente": col_for("GERENTE"),
                "email_ger": col_for("EMAIL GERENTE", "EMAIL_GERENTE"),
                "categoria": col_for("CATEGORIAS", "CATEGORIA"),
                "sub_categoria": col_for("SUB CATEGORIA"),
                "conta": col_for("CONTA CONTÁBIL", "CONTA CONTABIL"),
            }
            missing = [k for k, v in cols.items() if v is None]
            if missing:
                return jsonify({"success": False, "message": f"Colunas faltando na pagina1: {missing}"}), 500

            payload_map = {
                "cad": cad, "cluster": cluster, "supervisor": supervisor,
                "email_sup": email_sup, "gerente": gerente, "email_ger": email_ger,
                "categoria": categoria, "sub_categoria": sub_categoria, "conta": conta,
            }

            try:
                row_idx = int(original_id) if original_id not in (None, "", "null") else None
            except (ValueError, TypeError):
                row_idx = None

            if row_idx:
                batch = []
                for key, col in cols.items():
                    batch.append({"range": f"{_col_letter(col)}{row_idx}", "values": [[payload_map[key]]]})
                ws.batch_update(batch, value_input_option="USER_ENTERED")
                msg = "Vínculo atualizado."
            else:
                new_row = [""] * len(header)
                for key, col in cols.items():
                    new_row[col - 1] = payload_map[key]
                ws.append_row(new_row, value_input_option="USER_ENTERED")
                msg = "Vínculo criado."

        invalidate("users")
        invalidate("users_by_email")
        invalidate("dev_metadata")
        return jsonify({"success": True, "message": msg})
    except Exception as e:
        logger.error(f"dev_scopes_save falhou: {_tb.format_exc()}")
        return jsonify({"success": False, "message": f"Falha: {e}"}), 500


@app.route("/api/dev/scopes", methods=["DELETE"])
@role_required("Desenvolvedor")
def dev_scopes_delete():
    data = request.json or {}
    try:
        row_idx = int(data.get("id"))
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "ID inválido."}), 400

    try:
        with users_lock:
            ss = get_users_spreadsheet()
            ws = ss.worksheet("pagina1")
            ws.delete_rows(row_idx)
        invalidate("users")
        invalidate("users_by_email")
        invalidate("dev_metadata")
        return jsonify({"success": True, "message": "Vínculo excluído."})
    except Exception as e:
        logger.error(f"dev_scopes_delete falhou: {e}")
        return jsonify({"success": False, "message": f"Falha: {e}"}), 500


@app.route("/api/dev/backups", methods=["GET"])
@role_required("Desenvolvedor")
def dev_backups_list():
    try:
        ws = _ensure_backups_sheet()
        rows = ws.get_all_values()
        if len(rows) < 2:
            return jsonify([])

        header = [h.strip() for h in rows[0]]
        idx_id = header.index("ID") if "ID" in header else 0
        idx_criacao = header.index("Criacao") if "Criacao" in header else 1
        idx_tamanho = header.index("Tamanho_KB") if "Tamanho_KB" in header else 2

        seen = {}
        for r in rows[1:]:
            if idx_id >= len(r):
                continue
            rid = _norm_str(r[idx_id])
            if not rid:
                continue
            base_id = rid.split("__part")[0]
            if base_id not in seen:
                seen[base_id] = {
                    "id": base_id,
                    "criacao": r[idx_criacao] if idx_criacao < len(r) else "",
                    "tamanho_kb": parse_float_secure(r[idx_tamanho]) if idx_tamanho < len(r) else 0,
                }
            else:
                seen[base_id]["tamanho_kb"] += parse_float_secure(r[idx_tamanho]) if idx_tamanho < len(r) else 0

        out = sorted(seen.values(), key=lambda x: x["id"], reverse=True)
        return jsonify(out)
    except Exception as e:
        logger.error(f"dev_backups_list falhou: {e}")
        return jsonify([])


@app.route("/api/dev/backups", methods=["POST"])
@role_required("Desenvolvedor")
def dev_backups_create():
    try:
        snap = _criar_snapshot_interno(prefix="backup_")
        return jsonify({
            "success": True,
            "message": f"Snapshot {snap['id']} criado ({snap['tamanho_kb']} KB).",
            "snapshot": snap,
        })
    except Exception as e:
        logger.error(f"dev_backups_create falhou: {_tb.format_exc()}")
        return jsonify({"success": False, "message": f"Falha: {e}"}), 500


@app.route("/api/dev/backups/restore", methods=["POST"])
@role_required("Desenvolvedor")
def dev_backups_restore():
    data = request.json or {}
    snap_id = _norm_str(data.get("id"))
    if not snap_id:
        return jsonify({"success": False, "message": "ID do snapshot obrigatório."}), 400

    try:
        _criar_snapshot_interno(prefix="pre_restore_")

        payload = _ler_snapshot(snap_id)
        abas_payload = payload.get("abas", {})
        if not abas_payload:
            return jsonify({"success": False, "message": "Snapshot sem dados."}), 400

        ss = get_forecast_spreadsheet()
        existing = {ws.title for ws in ss.worksheets()}
        restauradas = 0

        with forecast_lock:
            for aba_nome, valores in abas_payload.items():
                if not valores:
                    continue
                if aba_nome not in existing:
                    ws = ss.add_worksheet(
                        title=aba_nome,
                        rows=max(500, len(valores) + 50),
                        cols=max(20, max(len(r) for r in valores) + 5),
                    )
                else:
                    ws = ss.worksheet(aba_nome)
                    ws.clear()

                max_cols = max(len(r) for r in valores) if valores else 1
                norm_valores = [r + [""] * (max_cols - len(r)) for r in valores]

                end_col = _col_letter(max_cols)
                rng = f"A1:{end_col}{len(norm_valores)}"
                ws.update(values=norm_valores, range_name=rng, value_input_option="USER_ENTERED")
                restauradas += 1

        invalidate("forecast_aba")
        invalidate("aba_real")
        invalidate("approvals")
        invalidate("users")
        invalidate("users_by_email")
        invalidate("dev_metadata")

        return jsonify({"success": True, "message": f"Restauração concluída. {restauradas} abas reescritas."})
    except Exception as e:
        logger.error(f"dev_backups_restore falhou: {_tb.format_exc()}")
        return jsonify({"success": False, "message": f"Falha: {e}"}), 500


# ==========================================
# /api/dev/download-db
# ==========================================
@app.route("/api/dev/download-db", methods=["GET"])
@role_required("Desenvolvedor")
def dev_download_db():
    try:
        ss = get_forecast_spreadsheet()
        url = f"https://docs.google.com/spreadsheets/d/{ss.id}/export?format=xlsx"
        return redirect(url)
    except Exception as e:
        logger.error(f"dev_download_db falhou: {e}")
        return jsonify({"error": f"Falha: {e}"}), 500


@app.route("/api/dev/download-users-db", methods=["GET"])
@role_required("Desenvolvedor")
def dev_download_users_db():
    try:
        ss = get_users_spreadsheet()
        url = f"https://docs.google.com/spreadsheets/d/{ss.id}/export?format=xlsx"
        return redirect(url)
    except Exception as e:
        logger.error(f"dev_download_users_db falhou: {e}")
        return jsonify({"error": f"Falha: {e}"}), 500


# ==========================================
# /api/dev/cache
# ==========================================
@app.route("/api/dev/cache", methods=["GET"])
@role_required("Desenvolvedor")
def dev_cache_stats():
    try:
        return jsonify(cache_stats())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/dev/cache/clear", methods=["POST"])
@role_required("Desenvolvedor")
def dev_cache_clear():
    try:
        invalidate()
        return jsonify({"success": True, "message": "Cache limpo."})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# ==========================================================================
#  DEBUG -- Diagnóstico de Notificações
# ==========================================================================

@app.route("/api/dev/socket-status", methods=["GET"])
@role_required("Desenvolvedor", "Validador")
def dev_socket_status():
    try:
        conexoes = []
        for sid, info in active_connections.items():
            conexoes.append({
                "sid": sid,
                "email": info.get("email"),
                "role": info.get("role"),
                "connected_at": info.get("connected_at").strftime("%d/%m/%Y %H:%M:%S") if info.get("connected_at") else "-",
            })

        por_role = {}
        for c in conexoes:
            role = c["role"] or "?"
            por_role.setdefault(role, []).append(c["email"])

        return jsonify({
            "ok": True,
            "total_conectados": len(conexoes),
            "por_role": por_role,
            "conexoes_detalhadas": conexoes,
            "async_mode": _ASYNC_MODE,
            "socketio_async_mode_real": socketio.async_mode,
        })
    except Exception as e:
        return jsonify({"ok": False, "error": str(e), "traceback": _tb.format_exc()}), 500


@app.route("/api/dev/notify-test", methods=["POST"])
@role_required("Desenvolvedor", "Validador")
def dev_notify_test():
    user = session["user"]
    data = request.json or {}

    destinatario = (data.get("destinatario") or "").strip().lower()
    if not destinatario:
        destinatario = user.get("email", "").strip().lower()

    tipo = (data.get("tipo") or "info").strip().lower()
    if tipo not in ("info", "success", "warning", "error"):
        tipo = "info"

    mensagem = (data.get("mensagem") or "").strip()
    if not mensagem:
        mensagem = f"Y Teste de notificação enviada por {user.get('nome', '?')} em {datetime.now().strftime('%H:%M:%S')}"

    conectado = False
    sid_destino = None
    for sid, info in active_connections.items():
        if info.get("email", "").lower() == destinatario:
            conectado = True
            sid_destino = sid
            break

    try:
        emit_notification_to_user(
            destinatario, mensagem, tipo=tipo,
            extra={"category": "debug_test", "source": "dev_notify_test"}
        )
        socket_ok = True
        socket_erro = None
    except Exception as e:
        socket_ok = False
        socket_erro = str(e)

    try:
        ws = get_ws_forecast("Notificacoes")
        ws.append_row([
            datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            destinatario, mensagem, "Nao_Lida",
        ], value_input_option="USER_ENTERED")
        sheets_ok = True
        sheets_erro = None
    except Exception as e:
        sheets_ok = False
        sheets_erro = str(e)

    return jsonify({
        "ok": socket_ok and sheets_ok,
        "destinatario": destinatario,
        "destinatario_conectado_via_socket": conectado,
        "sid_destino": sid_destino,
        "mensagem_enviada": mensagem,
        "tipo": tipo,
        "socket_emit": {"ok": socket_ok, "erro": socket_erro},
        "sheets_persist": {"ok": sheets_ok, "erro": sheets_erro},
        "rooms_destino": [room_for_email(destinatario)],
        "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    })


@app.route("/api/dev/notify-broadcast", methods=["POST"])
@role_required("Desenvolvedor")
def dev_notify_broadcast():
    data = request.json or {}
    mensagem = (data.get("mensagem") or "Y Broadcast de teste").strip()

    try:
        socketio.emit("notification_stream", {
            "msg": mensagem,
            "tipo": "info",
            "timestamp": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "category": "debug_broadcast",
        })
        return jsonify({"ok": True, "mensagem": mensagem, "total_destinatarios": len(active_connections)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ==========================================
#  ANUNCIO GLOBAL -- Desenvolvedor envia notificação direcionada
# ==========================================
@app.route("/api/dev/anuncio-global", methods=["POST"])
@role_required("Desenvolvedor")
def dev_anuncio_global():
    """
    Envia anúncio para um dos 3 modos:
      - modo='todos'      -> todos os usuários cadastrados
      - modo='usuarios'   -> lista de emails específicos (campo 'emails')
      - modo='perfis'     -> todos os usuários de nível(eis) específico(s) (campo 'perfis')

    Persiste 1 linha por destinatário na aba 'Notificacoes' (offline também recebe).
    Dispara SocketIO em broadcast/direcionado (UX instantânea).
    """
    user = session["user"]
    data = request.json or {}

    titulo = (data.get("titulo") or "").strip()
    mensagem = (data.get("mensagem") or "").strip()
    tipo = (data.get("tipo") or "info").strip().lower()
    modo = (data.get("modo") or "todos").strip().lower()
    emails_input = data.get("emails") or []
    perfis_input = data.get("perfis") or []

    if tipo not in {"info", "warning", "success", "critical"}:
        tipo = "info"

    if not mensagem:
        return jsonify({"ok": False, "error": "Mensagem é obrigatória"}), 400

    if modo not in {"todos", "usuarios", "perfis"}:
        return jsonify({"ok": False, "error": "Modo inválido"}), 400

    msg_final = f" {titulo}\n{mensagem}" if titulo else mensagem

    try:
        users = carregar_usuarios_base()

        # YZ Resolve destinatários conforme o modo
        if modo == "todos":
            emails = list({
                (u.get("email") or "").strip().lower()
                for u in users
                if u.get("email")
            })

        elif modo == "usuarios":
            if not isinstance(emails_input, list) or not emails_input:
                return jsonify({"ok": False, "error": "Selecione ao menos um usuário"}), 400
            emails_norm = {str(e).strip().lower() for e in emails_input if e}
            # Garante que só envia para emails REALMENTE cadastrados
            cadastrados = {(u.get("email") or "").strip().lower() for u in users if u.get("email")}
            emails = list(emails_norm & cadastrados)
            if not emails:
                return jsonify({"ok": False, "error": "Nenhum usuário válido encontrado"}), 400

        else:  # modo == "perfis"
            if not isinstance(perfis_input, list) or not perfis_input:
                return jsonify({"ok": False, "error": "Selecione ao menos um perfil"}), 400
            perfis_norm = {str(p).strip() for p in perfis_input if p}
            # Bloqueia tentativa de enviar pro próprio Desenvolvedor
            perfis_norm.discard("Desenvolvedor")
            if not perfis_norm:
                return jsonify({"ok": False, "error": "Nenhum perfil válido"}), 400
            emails = list({
                (u.get("email") or "").strip().lower()
                for u in users
                if u.get("email") and str(u.get("nivel", "")).strip() in perfis_norm
            })
            if not emails:
                return jsonify({"ok": False, "error": "Nenhum usuário encontrado nos perfis selecionados"}), 400

        # o. Persiste no Sheets
        ws = get_ws_forecast("Notificacoes")
        agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        rows = [
            [gerar_id_unico(), agora, email, msg_final, "Nao_Lida"]
            for email in emails
        ]
        ws.append_rows(rows, value_input_option="USER_ENTERED")

        #  Dispara SocketIO
        autor = user.get("nome") or user.get("email", "Desenvolvedor")
        payload_base = {
            "msg": msg_final,
            "tipo": tipo,
            "timestamp": agora,
            "category": "anuncio_global",
            "titulo": titulo,
            "autor": autor,
        }

        if modo == "todos":
            # Broadcast para todos os conectados
            socketio.emit("notification_stream", payload_base)
        else:
            # Direcionado: emite UMA vez por destinatário com campo 'email'
            # O handler frontend ignora se email != currentUser.email
            for email in emails:
                socketio.emit("notification_stream", {**payload_base, "email": email})

        logger.info(
            f" ANUNCIO {modo.upper()} enviado por {user.get('email')} | "
            f"título='{titulo}' | tipo={tipo} | destinatários={len(emails)}"
        )

        return jsonify({
            "ok": True,
            "total_destinatarios": len(emails),
            "modo": modo,
            "autor": autor,
            "timestamp": agora,
        })

    except Exception as e:
        logger.error(f"dev_anuncio_global falhou: {e}", exc_info=True)
        return jsonify({"ok": False, "error": str(e)}), 500
    
@app.route("/debug-notif")
@role_required("Desenvolvedor", "Validador")
def debug_notif_view():
    return render_template("debug_notif.html")

if __name__ == "__main__":
    bootstrap()
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("HOST", "0.0.0.0")
    logger.info(f"Iniciando em {host}:{port} (async_mode={config.ASYNC_MODE})")
    socketio.run(
        app,
        host=host,
        port=port,
        debug=config.DEBUG_MODE,
        use_reloader=False,
        allow_unsafe_werkzeug=True,
    )
