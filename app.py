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
import json
import os
import re
import threading
import time
import traceback as _tb
from concurrent.futures import as_completed, ThreadPoolExecutor
from datetime import datetime, datetime as _dt, timedelta

import gspread
from flask import (
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from flask_socketio import emit, join_room

import auth_sheet
from auth_sheet import ALLOWED_EMAIL_DOMAIN, listar_todos_cads, solicitar_reset_senha
from cache import cached, invalidate, sheets_retry, stats as cache_stats
from captcha import generate_captcha, verify_captcha
from demo_sheets import is_demo
from heatmap_cluster import calcular_heatmap, invalidar_cache_heatmap
from rate_limit import check_rate_limit, register_attempt
from reporte_custos import (
    _parse_valor_br,
    gravar_realizado,
    invalidar_cache_budget,
    invalidar_cache_reporte,
    ler_budget,
    ler_projetado_nacional,
    ler_reporte_cad,
    listar_abas_disponiveis,
    MESES,
    SUBCATEGORIAS,
)
from sheets import (
    get_forecast_spreadsheet,
    get_users_spreadsheet,
    get_ws_forecast,
    ws_get_all_records,
    ws_get_all_values,
)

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
    _get_client_ip,
    _norm_email,
    _norm_str,
    CLUSTER_SHEET_MAP,
    forecast_lock,
    gerar_id_unico,
    get_cad_to_cluster,
    get_cluster_sheet_map,
    normalizar_cad,
    parse_float_secure,
    PERFIL_TO_NIVEL,
    REPORTE_CLUSTER_CADS,
    users_lock,
)
from forecast_sst.services.desvio import carregar_config_desvio
from forecast_sst.services.forecast import (
    _detect_header_idx,
    _filtrar_orc_det,
    _find_row_index_by_id,
    _ler_gastos_reais_full,
    _ler_logs_auditoria_full,
    _update_cells_by_header,
    encontrar_nome_real_da_aba,
    ler_planilha_forecast_por_aba,
)
from forecast_sst.services.janela import (
    is_maintenance_mode,
    janela_aberta_para,
    ler_janela_edicao,
    salvar_janela_edicao,
)
from forecast_sst.services.notificacoes import (
    active_connections,
    emit_notification_to_role,
    emit_notification_to_user,
    emit_pending_queue_update,
    enviar_notificacao_operador,
    room_for_email,
    room_for_role,
)
from forecast_sst.services.orcamento import (
    ler_aba_orcamento,
    ler_aba_realizado,
    ler_orcamento_anual_oficial,
    ler_orcamento_detalhado,
    ler_ultima_atualizacao_orcamento,
)
from forecast_sst.services.sap import ler_aba_forecast_sap, MESES_FORECAST_SAP
from forecast_sst.services.usuarios import _usuarios_por_email, carregar_usuarios_base

app = create_app()


# Rotas ainda não movidas para um blueprint


@app.route("/api/config-desvio", methods=["GET"])
def api_get_config_desvio():
    """Retorna a configuracao atual de margens. Autenticado."""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Nao autorizado"}), 401

    config = carregar_config_desvio()
    return jsonify(config)


@app.route("/api/config-desvio", methods=["POST"])
def api_post_config_desvio():
    """
    Atualiza margens. Apenas Desenvolvedor.
    Body: { margem_amarelo, margem_vermelho }
    """
    user = session.get("user")
    if not user:
        return jsonify({"error": "Nao autorizado"}), 401

    if user.get("nivel") != "Desenvolvedor":
        return jsonify({"error": "Somente desenvolvedores podem alterar."}), 403

    data = request.get_json(silent=True) or {}

    try:
        margem_amarelo = float(data.get("margem_amarelo", 3))
        margem_vermelho = float(data.get("margem_vermelho", 10))
    except (ValueError, TypeError):
        return jsonify({"error": "Valores invalidos."}), 400

    if margem_amarelo < 0 or margem_vermelho < 0:
        return jsonify({"error": "Margens devem ser positivas."}), 400
    if margem_amarelo >= margem_vermelho:
        return jsonify({"error": "Margem amarelo deve ser menor que vermelho."}), 400

    try:
        ss = get_forecast_spreadsheet()
        try:
            ws = ss.worksheet("config_desvio")
        except gspread.WorksheetNotFound:
            return jsonify({"error": "Aba 'config_desvio' nao encontrada na planilha."}), 500

        agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

        # Sobrescreve as linhas
        ws.clear()
        ws.update("A1:C5", [
            ["chave", "valor", "descricao"],
            ["margem_amarelo", str(margem_amarelo), "Faixa de atencao (%)"],
            ["margem_vermelho", str(margem_vermelho), "Faixa critica (%)"],
            ["atualizado_por", user.get("email", ""), ""],
            ["atualizado_em", agora, ""],
        ])

        # Invalida cache
        invalidate("config_desvio")

        logger.info(f"Config desvio atualizada por {user.get('email')}: amarelo={margem_amarelo}%, vermelho={margem_vermelho}%")

        return jsonify({
            "success": True,
            "config": {
                "margem_amarelo": margem_amarelo,
                "margem_vermelho": margem_vermelho,
                "atualizado_por": user.get("email"),
                "atualizado_em": agora,
            }
        })

    except Exception as e:
        logger.error(f"Erro ao salvar config_desvio: {e}")
        return jsonify({"error": str(e)}), 500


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

@app.route("/api/janela-edicao", methods=["GET"])
@login_required
def api_get_janela():
    """Qualquer usuário logado pode CONSULTAR o estado da janela."""
    return jsonify(ler_janela_edicao())


@app.route("/api/janela-edicao", methods=["POST"])
@role_required("Validador", "Desenvolvedor")
def api_set_janela():
    """Validador/Desenvolvedor configura janela."""
    data = request.get_json(silent=True) or {}
    inicio = (data.get("inicio") or "").strip()
    fim = (data.get("fim") or "").strip()
    mensagem = (data.get("mensagem") or "").strip()
    user_email = session.get("user", {}).get("email", "desconhecido")

    if inicio and fim:
        try:
            if _dt.fromisoformat(fim) <= _dt.fromisoformat(inicio):
                return jsonify({"error": "Data de fim deve ser maior que a de início"}), 400
        except Exception:
            return jsonify({"error": "Formato de data inválido (use YYYY-MM-DDTHH:MM)"}), 400

    try:
        resultado = salvar_janela_edicao(inicio, fim, mensagem, user_email)
        logger.info(f"[janela] {user_email} atualizou: {resultado['status']}")
        return jsonify({"ok": True, "janela": resultado})
    except Exception as e:
        logger.error(f"[janela] erro ao salvar: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/janela-edicao/abrir-agora", methods=["POST"])
@role_required("Validador", "Desenvolvedor")
def api_janela_abrir_agora():
    """Limpa as datas -> janela vira ABERTA imediatamente."""
    user_email = session.get("user", {}).get("email", "desconhecido")
    resultado = salvar_janela_edicao("", "", "Janela liberada manualmente", user_email)
    return jsonify({"ok": True, "janela": resultado})


@app.route("/api/janela-edicao/fechar-agora", methods=["POST"])
@role_required("Validador", "Desenvolvedor")
def api_janela_fechar_agora():
    """Fecha imediatamente: inicio=fim=passado."""
    user_email = session.get("user", {}).get("email", "desconhecido")
    passado = "2000-01-01T00:00:00"
    resultado = salvar_janela_edicao(passado, passado, "Janela fechada manualmente", user_email)
    return jsonify({"ok": True, "janela": resultado})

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


@app.route("/api/ultima_atualizacao_orcamento")
def api_ultima_atualizacao_orcamento():
    if not session.get("user"):
        return jsonify({"error": "não autenticado"}), 401
    try:
        dados = ler_ultima_atualizacao_orcamento()
        # Normaliza mes_corte_realizado para uppercase e valida
        _MESES_VALIDOS = {"JAN","FEV","MAR","ABR","MAI","JUN","JUL","AGO","SET","OUT","NOV","DEZ"}
        mes_corte_raw  = dados.get("mes_corte_realizado", "").strip().upper()
        mes_corte      = mes_corte_raw if mes_corte_raw in _MESES_VALIDOS else ""

        return jsonify({
            "orcamento":          dados.get("ultima_atualizacao_orcamento", ""),
            "forecast":           dados.get("ultima_atualizacao_forecast",  ""),
            "realizado":          dados.get("ultima_atualizacao_realizado", ""),
            "sap":                dados.get("ultima_atualizacao_sap",       ""),
            "reporte":            dados.get("ultima_atualizacao_reporte",   ""),
            "mes_corte_realizado": mes_corte,
        })
    except Exception as e:
        logger.error(f"[ULTIMA_ATUALIZACAO] Endpoint falhou: {e}")
        return jsonify({
            "orcamento": "",
            "forecast":  "",
            "realizado": "",
            "sap":       "", 
            "reporte": "",
        }), 200

    
@app.route("/api/forecast-sap", methods=["GET"])
def api_get_forecast_sap():
    """
    Retorna os dados da aba FORECAST_SAP filtrados por RBAC.
    Query params opcionais:
      - cad=VB04,VB03  (lista de CADs a filtrar)
    """
    user = session.get("user")
    if not user:
        return jsonify({"error": "Nao autorizado"}), 401

    # Carrega tudo
    dados_full = ler_aba_forecast_sap()
    logger.info(f"[SAP DEBUG] dados_full cads={dados_full.get('cads')} | por_cad keys={list(dados_full.get('por_cad', {}).keys())[:5]}")

    
        # Ate 3 formatos possiveis: lista com pipes, lista pura, ou string
        # Filtro RBAC — usa o campo cads_autorizados do user na sessao
    cads_permitidos = None
    try:
        cads_raw = user.get("cads_autorizados") or []
        cads_permitidos_set = set()

        # Formato 1: lista pura ['DV05','VE01']
        if isinstance(cads_raw, list):
            for c in cads_raw:
                for parte in str(c).split("|"):
                    parte = parte.strip().upper()
                    if parte:
                        cads_permitidos_set.add(parte)
        # Formato 2: string 'DV05|VE01' ou 'DV05,VE01'
        elif isinstance(cads_raw, str):
            for parte in cads_raw.replace(",", "|").split("|"):
                parte = parte.strip().upper()
                if parte:
                    cads_permitidos_set.add(parte)

        # Dev / Gerente / Diretor -> ve tudo (nao aplica filtro)
        nivel = str(user.get("nivel") or "").strip()
        if nivel in ("Desenvolvedor", "Gerente", "Diretor", "Validador"):
            cads_permitidos = None
        elif cads_permitidos_set:
            cads_permitidos = cads_permitidos_set
    except Exception as e:
        logger.warning(f"[FORECAST_SAP] Erro ao ler escopos do user: {e}")

    # Filtro adicional via ?cad=
    filtro_cad_raw = (request.args.get("cad") or "").strip()
    filtro_cad_set = None
    if filtro_cad_raw and filtro_cad_raw.upper() != "ALL":
        filtro_cad_set = {c.strip().upper() for c in filtro_cad_raw.split(",") if c.strip()}

    # Aplica filtros
    por_cad_filtrado = {}
    for cad, subs in dados_full["por_cad"].items():
        if cads_permitidos and cad not in cads_permitidos:
            continue
        if filtro_cad_set and cad not in filtro_cad_set:
            continue
        por_cad_filtrado[cad] = subs

    resposta = {
        "meses": MESES_FORECAST_SAP,
        "cads": sorted(por_cad_filtrado.keys()),
        "sub_categorias": dados_full["sub_categorias"],
        "por_cad": por_cad_filtrado,
    }
    return jsonify(resposta)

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
# SOCKET.IO -- HANDLERS
# ==========================================
@socketio.on("connect")
def handle_connect():
    if "user" not in session:
        logger.warning(f"O Socket sem sessão: {getattr(request, 'sid', '?')}")
        return False
    user = session["user"]
    logger.info(f" Socket conectado: {user.get('email')} (sid={request.sid})")


@socketio.on("disconnect")
def handle_disconnect():
    sid = request.sid
    info = active_connections.pop(sid, None)
    if info:
        logger.info(f" Socket desconectado: {info.get('email')} (sid={sid}, role={info.get('role')})")


@socketio.on("join_tunnel")
def handle_join_tunnel(data):
    if "user" not in session:
        emit("tunnel_rejected", {"reason": "Não autenticado"})
        return

    user = session["user"]
    real_email = str(user.get("email", "")).strip().lower()
    real_role = user.get("nivel", "")

    claimed_email = str((data or {}).get("email", "")).strip().lower()
    claimed_role = (data or {}).get("role", "")

    if claimed_email != real_email or claimed_role != real_role:
        logger.warning(f"join_tunnel falso: sessão={real_email}/{real_role} vs cliente={claimed_email}/{claimed_role}")
        emit("tunnel_rejected", {"reason": "Identidade não confere."})
        return

    user_room = room_for_email(real_email)
    role_room = room_for_role(real_role)
    join_room(user_room)
    join_room(role_room)

    active_connections[request.sid] = {"email": real_email, "role": real_role, "connected_at": datetime.now()}
    emit("tunnel_joined", {"email": real_email, "role": real_role, "rooms": [user_room, role_room]})
    logger.info(f"o. Tunnel pronto: {real_email} ({real_role}) | sid={request.sid} | rooms=[{user_room}, {role_room}]")


@socketio.on("ping_check")
def handle_ping_check():
    emit("pong_check", {"timestamp": datetime.now().isoformat()})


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


@app.route("/")
def home():
    if "user" in session:
        nivel = session["user"].get("nivel")
        if nivel == "Desenvolvedor":
            return redirect(url_for("desenvolvedor_view"))
        elif nivel == "Validador":
            return redirect(url_for("validador_view"))
        return redirect(url_for("dashboard_view"))
    return render_template("index.html")


@app.route("/dashboard")
def dashboard_view():
    if "user" not in session:
        return redirect(url_for("home"))
    return render_template("dashboard.html")


@app.route("/validador")
def validador_view():
    if "user" not in session or session["user"].get("nivel") != "Validador":
        return redirect(url_for("home"))
    return render_template("validador.html")


@app.route("/desenvolvedor")
def desenvolvedor_view():
    if "user" not in session or session["user"].get("nivel") != "Desenvolvedor":
        return redirect(url_for("home"))
    return render_template("desenvolvedor.html")


# ==========================================
# APIs DE LOGIN E SESSAO
# ==========================================
@app.route("/api/login", methods=["POST"])
def api_login():
    """
    Login com bcrypt via auth_sheet.
    Lookup de usuário por dict indexado (O(1)) em vez de scan linear.
    """
    data = request.json or {}
    email = (data.get("email") or "").strip().lower()
    senha = (data.get("senha") or "").strip()

    if not email or not senha:
        return jsonify({"success": False, "message": "E-mail e senha obrigatórios."}), 400

    # ?? O(1) lookup via dict indexado por e-mail ???????????????????????????????
    user_info = _usuarios_por_email().get(email)
    if not user_info:
        return jsonify({"success": False, "message": "E-mail ou senha incorretos."}), 401

    # Verifica bloqueio temporário
    try:
        if auth_sheet.is_blocked(email):
            seg = auth_sheet.get_block_remaining_seconds(email)
            minutos = max(1, seg // 60)
            logger.warning(f"Login bloqueado: {email} ({seg}s restantes)")
            return jsonify({
                "success": False,
                "blocked": True,
                "message": f"Conta temporariamente bloqueada. Tente novamente em {minutos} minuto(s).",
                "remaining_seconds": seg,
            }), 423
    except Exception as e:
        logger.error(f"Erro ao checar bloqueio de {email}: {e}")

    # Verifica senha
    try:
        senha_ok = auth_sheet.verify_password(email, senha)
    except Exception as e:
        logger.error(f"Erro ao verificar senha de {email}: {e}")
        return jsonify({
            "success": False,
            "message": "Erro ao verificar credenciais. Tente novamente."
        }), 500

    if not senha_ok:
        try:
            result = auth_sheet.register_failed_attempt(email)
            if result.get("bloqueado"):
                logger.warning(f"Conta bloqueada por excesso de tentativas: {email}")
                return jsonify({
                    "success": False,
                    "blocked": True,
                    "message": "Muitas tentativas. Conta bloqueada por 15 minutos.",
                }), 423
            tentativas_restantes = max(0, auth_sheet.MAX_TENTATIVAS - result.get("tentativas", 0))
        except Exception as e:
            logger.error(f"Erro ao registrar tentativa falha de {email}: {e}")
            tentativas_restantes = None

        msg = "E-mail ou senha incorretos."
        if tentativas_restantes is not None and tentativas_restantes <= 2:
            msg += f" ({tentativas_restantes} tentativa(s) restante(s) antes do bloqueio)"

        return jsonify({"success": False, "message": msg}), 401

    # Login OK -- reseta tentativas
    try:
        auth_sheet.reset_failed_attempts(email)
    except Exception as e:
        logger.error(f"Erro ao resetar tentativas de {email}: {e}")

    # Verifica se precisa trocar senha
    try:
        force_change = auth_sheet.must_change_password(email)
    except Exception as e:
        logger.error(f"Erro ao checar FORCAR_TROCA de {email}: {e}")
        force_change = False

    # Cria sessão
    session["user"] = user_info
    session["force_change_password"] = force_change

    logger.info(f"Login OK: {email} ({user_info.get('nivel')}) -- force_change={force_change}")

    return jsonify({
        "success": True,
        "user": user_info,
        "force_change_password": force_change,
    })

@app.route("/api/auth/me", methods=["GET"])
def api_auth_me():
    user = session.get("user")
    if not user:
        return jsonify({"logged": False}), 401

    email = (user.get("email") or "").strip().lower()
    
    try:
        force_change = auth_sheet.must_change_password(email)
    except Exception as e:
        logger.error(f"Erro ao checar force_change de {email}: {e}")
        force_change = session.get("force_change_password", False)

    return jsonify({
        "logged": True,
        "user": user,
        "force_change_password": force_change,
    })


@app.route("/api/auth/change-password", methods=["POST"])
def api_change_password():
    user = session.get("user")
    if not user:
        return jsonify({"success": False, "message": "Sessão expirada. Faça login novamente."}), 401

    email = (user.get("email") or "").strip().lower()
    if not email:
        return jsonify({"success": False, "message": "Sessão inválida."}), 401

    data = request.json or {}
    senha_atual = (data.get("senha_atual") or "").strip()
    senha_nova = (data.get("senha_nova") or "").strip()
    senha_confirmacao = (data.get("senha_confirmacao") or "").strip()

    if not senha_atual or not senha_nova or not senha_confirmacao:
        return jsonify({"success": False, "message": "Preencha todos os campos."}), 400

    if senha_nova != senha_confirmacao:
        return jsonify({"success": False, "message": "A confirmação não bate com a nova senha."}), 400

    if senha_atual == senha_nova:
        return jsonify({"success": False, "message": "A nova senha deve ser diferente da atual."}), 400

    try:
        if not auth_sheet.verify_password(email, senha_atual):
            logger.warning(f"Tentativa de troca de senha com senha atual errada: {email}")
            return jsonify({"success": False, "message": "Senha atual incorreta."}), 401
    except Exception as e:
        logger.error(f"Erro ao verificar senha atual de {email}: {e}")
        return jsonify({"success": False, "message": "Erro ao verificar senha atual."}), 500

    erros = auth_sheet.validar_senha_forte(senha_nova)
    if erros:
        return jsonify({"success": False, "message": erros[0], "errors": erros}), 400

    try:
        if auth_sheet.is_password_in_history(email, senha_nova):
            return jsonify({
                "success": False,
                "message": "Não use uma das suas últimas 3 senhas. Escolha uma nova."
            }), 400
    except Exception as e:
        logger.error(f"Erro ao checar histórico de {email}: {e}")

    try:
        ok = auth_sheet.update_password(email, senha_nova)
        if not ok:
            return jsonify({"success": False, "message": "Não foi possível atualizar a senha. Tente novamente."}), 500
    except Exception as e:
        logger.error(f"Erro ao atualizar senha de {email}: {e}")
        return jsonify({"success": False, "message": "Erro ao salvar nova senha. Tente novamente."}), 500

    session["force_change_password"] = False
    logger.info(f"Senha alterada com sucesso: {email}")

    return jsonify({"success": True, "message": "Senha alterada com sucesso!"})

@app.route("/api/session", methods=["GET"])
def api_session():
    if "user" in session:
        return jsonify({"logged_in": True, "user": session["user"]})
    return jsonify({"logged_in": False})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    user_email = session.get("user", {}).get("email", "desconhecido")
    session.pop("user", None)
    logger.info(f"Logout: {user_email}")
    return jsonify({"success": True})

# ============================================================================
# Y?. ESQUECI MINHA SENHA -- Endpoint 1: lista CADs
# ============================================================================

@app.route("/api/auth/cads-list", methods=["GET"])
def api_auth_cads_list():
    try:
        cads = listar_todos_cads()
        return jsonify({"success": True, "cads": cads, "total": len(cads)}), 200
    except Exception as e:
        print(f"[api_auth_cads_list] erro: {e}")
        return jsonify({"success": False, "message": "Não foi possível carregar a lista de CADs.", "cads": []}), 500


# ============================================================================
# Y?. ESQUECI MINHA SENHA -- Endpoint 2: gera CAPTCHA matemático
# ============================================================================

@app.route("/api/auth/captcha", methods=["GET"])
def api_auth_captcha():
    ip = _get_client_ip()

    ok, info = check_rate_limit(key=f"captcha_gen:{ip}", max_attempts=20, window_seconds=300)
    if not ok:
        return jsonify({"success": False, "message": "Muitas requisições. Aguarde um instante."}), 429

    register_attempt(f"captcha_gen:{ip}")

    try:
        captcha = generate_captcha()
        return jsonify({"success": True, "id": captcha["id"], "question": captcha["question"]}), 200
    except Exception as e:
        print(f"[api_auth_captcha] erro: {e}")
        return jsonify({"success": False, "message": "Não foi possível gerar o desafio."}), 500


# ============================================================================
# Y?. ESQUECI MINHA SENHA -- Endpoint 3: processa solicitação de reset
# ============================================================================

@app.route("/api/auth/forgot-password", methods=["POST"])
def api_auth_forgot_password():
    t_inicio = time.time()
    DELAY_TOTAL = 0.8

    ip = _get_client_ip()
    user_agent = request.headers.get("User-Agent", "")[:300]

    MSG_GENERICA = (
        "Sua solicitação foi processada. Entre com a senha padrão e, "
        "em seguida, você criará sua nova senha pessoal de forma segura."
    )

    def _responder_generico(http_code=200, extra=None):
        elapsed = time.time() - t_inicio
        if elapsed < DELAY_TOTAL:
            time.sleep(DELAY_TOTAL - elapsed)
        body = {"success": True, "message": MSG_GENERICA}
        if extra:
            body.update(extra)
        return jsonify(body), http_code

    try:
        data = request.get_json(silent=True) or {}
    except Exception:
        data = {}

    email = (data.get("email") or "").strip().lower()
    captcha_id = (data.get("captcha_id") or "").strip()
    captcha_answer = data.get("captcha_answer", "")
    nome_digitado = (data.get("nome") or "").strip()
    cads_marcados = data.get("cads") or []
    if not isinstance(cads_marcados, list):
        cads_marcados = []

    ok_ip, info_ip = check_rate_limit(key=f"forgot_pwd_ip:{ip}", max_attempts=5, window_seconds=900)
    if not ok_ip:
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email or "(não informado)", ip, user_agent,
                                 resultado="BLOQUEADO_RATE_LIMIT_IP",
                                 detalhes=f"retry_in={info_ip['retry_in']}s")
        except Exception:
            pass
        return _responder_generico()

    register_attempt(f"forgot_pwd_ip:{ip}")

    if not email or not captcha_id or captcha_answer == "":
        return _responder_generico()

    if not email.endswith(ALLOWED_EMAIL_DOMAIN):
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email, ip, user_agent,
                                 resultado="BLOQUEADO_DOMINIO",
                                 detalhes=f"domínio fora de {ALLOWED_EMAIL_DOMAIN}")
        except Exception:
            pass
        return _responder_generico()

    captcha_ok = verify_captcha(captcha_id, captcha_answer)
    if not captcha_ok:
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email, ip, user_agent,
                                 resultado="BLOQUEADO_CAPTCHA",
                                 detalhes="CAPTCHA inválido ou expirado")
        except Exception:
            pass
        return _responder_generico()

    ok_email, info_email = check_rate_limit(key=f"forgot_pwd_email:{email}", max_attempts=1, window_seconds=900)
    if not ok_email:
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email, ip, user_agent,
                                 resultado="BLOQUEADO_RATE_LIMIT_EMAIL",
                                 detalhes=f"retry_in={info_email['retry_in']}s")
        except Exception:
            pass
        return _responder_generico()

    register_attempt(f"forgot_pwd_email:{email}")

    try:
        sucesso, codigo = solicitar_reset_senha(
            email=email,
            nome_digitado=nome_digitado,
            cads_marcados=cads_marcados,
            ip=ip,
            user_agent=user_agent,
        )
        return _responder_generico()
    except Exception as e:
        print(f"[api_auth_forgot_password] erro inesperado: {e}")
        try:
            from auth_sheet import _log_reset_tentativa
            _log_reset_tentativa(email, ip, user_agent,
                                 resultado="ERRO_INTERNO",
                                 detalhes=f"exceção: {str(e)[:200]}")
        except Exception:
            pass
        return _responder_generico()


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


# ==========================================================================
# ATIVIDADE RECENTE
# ==========================================================================
@app.route("/api/atividade_recente", methods=["GET"])
@login_required
def get_atividade_recente():
    user = session["user"]
    meu_nome = (user.get("nome") or "").strip().lower()

    try:
        limit = int(request.args.get("limit") or 5)
    except ValueError:
        limit = 5
    limit = max(1, min(50, limit))

    feed = []

    logs = _ler_logs_auditoria_full()
    for r in logs:
        operador = str(r.get("Operador", "")).lower()
        if not meu_nome or meu_nome not in operador:
            continue
        cad = str(r.get("CAD", "")).strip()
        cat_sub = str(r.get("Categoria_Sub", "")).strip()
        feed.append({
            "tipo": "forecast",
            "data_hora": str(r.get("Data_Hora", "")),
            "cad": cad,
            "categoria_sub": cat_sub,
            "descricao_curta": f"Editou {cad} / {cat_sub}",
            "descricao_longa": str(r.get("Alteracao", "")),
            "justificativa": str(r.get("Justificativa", "")),
            "valor": None,
        })

    gastos = _ler_gastos_reais_full()
    for r in gastos:
        operador_gasto = (
            str(r.get("Operador", "")).strip()
            or str(r.get("Nome", "")).strip()
        ).lower()
        if not meu_nome or meu_nome not in operador_gasto:
            continue

        cad = str(r.get("CAD", "")).strip()
        sub = str(r.get("Sub_Categoria", "")).strip()
        mes = str(r.get("Mes", "")).strip()
        amount = parse_float_secure(r.get("Amount"))
        desc = str(r.get("Descricao", "")).strip()
        amount_fmt = f"R$ {amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

        feed.append({
            "tipo": "gasto",
            "data_hora": str(r.get("Data_Hora", "")),
            "cad": cad,
            "categoria_sub": sub,
            "descricao_curta": f"Lançou {amount_fmt} em {cad} / {sub} ({mes})",
            "descricao_longa": desc,
            "justificativa": "",
            "valor": amount,
        })

    def _parse_data(s):
        try:
            return datetime.strptime(str(s), "%d/%m/%Y %H:%M:%S")
        except Exception:
            return datetime.min
    feed.sort(key=lambda x: _parse_data(x["data_hora"]), reverse=True)

    return jsonify(feed[:limit])

# ==========================================================================
# ULTIMA ATUALIZAfO POR LINHA
# ==========================================================================
@app.route("/api/ultima_atualizacao", methods=["GET"])
@login_required
def get_ultima_atualizacao():
    try:
        logs = _ler_logs_auditoria_full()

        mapa = {}
        for r in logs:
            cad = str(r.get("CAD", "")).strip()
            cat_sub = str(r.get("Categoria_Sub", "")).strip()
            data_str = str(r.get("Data_Hora", "")).strip()
            operador = str(r.get("Operador", "")).strip()

            if not cad or not cat_sub or not data_str:
                continue

            chave = f"{cad}|{cat_sub}"
            try:
                dt = datetime.strptime(data_str, "%d/%m/%Y %H:%M:%S")
            except Exception:
                continue

            atual = mapa.get(chave)
            if atual is None or dt > atual["_dt"]:
                mapa[chave] = {"_dt": dt, "data_hora": data_str, "operador": operador}

        for v in mapa.values():
            v.pop("_dt", None)
        return jsonify(mapa)
    except Exception as e:
        logger.warning(f"Falha ao ler última atualização: {e}")
        return jsonify({})

# ==========================================
# FORECAST -- leituras independentes em paralelo
# ==========================================
@app.route("/api/forecast", methods=["GET"])
@login_required
def get_forecast():
    user = session["user"]
    nivel = user.get("nivel")

    ANO_ORCAMENTO = 2026

    # =========================================================
    # LEITURA DAS LINHAS DE FORECAST
    # =========================================================
    # DEPOIS:
    if nivel in ("Validador", "Desenvolvedor"):
        # Validador/Dev: lê TODOS os clusters em paralelo (visão nacional completa)
        def _ler_cluster_forecast_vd(cluster):
            aba = encontrar_nome_real_da_aba(cluster)
            if not aba:
                return [], []
            try:
                r, cols, _ = ler_planilha_forecast_por_aba(aba)
                return r, cols
            except Exception as e:
                logger.warning(f"get_forecast (validador): falha ao ler cluster '{cluster}': {e}")
                return [], []

        all_rows_vd    = []
        colunas_meses  = []
        clusters_lista = list(get_cluster_sheet_map().keys())

        with ThreadPoolExecutor(max_workers=min(6, len(clusters_lista))) as pool:
            futures_vd = {pool.submit(_ler_cluster_forecast_vd, c): c for c in clusters_lista}
            for fut in as_completed(futures_vd):
                r, cols = fut.result()
                all_rows_vd.extend(r)
                if cols and not colunas_meses:
                    colunas_meses = cols

        filtered = all_rows_vd
        aba_real = "Nacional"
    else:
        # Supervisor/Gerente: lê TODOS os clusters em paralelo
        # (CADs podem estar espalhados em clusters diferentes)
        cads_permitidos = {normalizar_cad(c) for c in user.get("cads_autorizados", [])}

        def _ler_cluster_forecast(cluster):
            aba = encontrar_nome_real_da_aba(cluster)
            if not aba:
                return [], []
            try:
                r, cols, _ = ler_planilha_forecast_por_aba(aba)
                return r, cols
            except Exception as e:
                logger.warning(f"get_forecast: falha ao ler cluster '{cluster}': {e}")
                return [], []

        all_rows = []
        colunas_meses = []
        clusters_lista = list(get_cluster_sheet_map().keys())

        with ThreadPoolExecutor(max_workers=min(6, len(clusters_lista))) as pool:
            futures = {pool.submit(_ler_cluster_forecast, c): c for c in clusters_lista}
            for fut in as_completed(futures):
                r, cols = fut.result()
                for mes in cols:
                    if mes not in colunas_meses:
                        colunas_meses.append(mes)
                all_rows.extend(r)

        filtered = [r for r in all_rows if normalizar_cad(r.get("CAD", "")) in cads_permitidos]
        aba_real = user.get("cluster", "")

    cads_switcher = sorted(set(
        str(r.get("CAD", "")).strip() for r in filtered if str(r.get("CAD", "")).strip()
    ))

    cads_visiveis = {normalizar_cad(c) for c in cads_switcher}

    # =========================================================
    # LEITURAS PARALELAS: orçamento, realizado, etc.
    # =========================================================
    resultados: dict = {}

    def _ler(nome, fn, *args, **kwargs):
        try:
            resultados[nome] = fn(*args, **kwargs)
        except Exception as e:
            logger.warning(f"get_forecast: falha ao ler '{nome}': {e}")
            resultados[nome] = {}

    tasks = [
        ("orcamento",       ler_aba_orcamento),
        ("orcamento_anual", ler_orcamento_anual_oficial),
        ("realizado",       ler_aba_realizado),
        ("orcamento_det",   ler_orcamento_detalhado),
    ]

    threads = [
        threading.Thread(target=_ler, args=(nome, fn), daemon=True)
        for nome, fn in tasks
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    # =========================================================
    # MONTA DICTS FILTRADOS POR CAD VISÍVEL
    # =========================================================
    orcamento_full = {}
    for chave, anos in resultados.get("orcamento", {}).items():
        if "__" not in chave:
            continue
        cad, categoria = chave.split("__", 1)
        if cad not in cads_visiveis:
            continue
        valores_ano = anos.get(str(ANO_ORCAMENTO), {})
        if not valores_ano:
            continue
        orcamento_full.setdefault(cad, {})[categoria] = valores_ano

    orcamento_anual_oficial = {
        cad: valor
        for cad, valor in resultados.get("orcamento_anual", {}).items()
        if cad in cads_visiveis
    }

    realizado_full = {}
    for chave, valores_mes in resultados.get("realizado", {}).items():
        if "__" not in chave:
            continue
        cad, categoria = chave.split("__", 1)
        if cad not in cads_visiveis:
            continue
        realizado_full.setdefault(cad, {})[categoria] = valores_mes

    return jsonify({
        "aba_ativa":               aba_real,
        "colunas_meses":           colunas_meses,
        "dados":                   filtered,
        "cads_switcher":           cads_switcher,
        "mes_atual_sistema":       datetime.now().month,
        "ano_orcamento":           ANO_ORCAMENTO,
        "orcamento_por_cad":       orcamento_full,
        "realizado_por_cad":       realizado_full,
        "orcamento_anual_oficial": orcamento_anual_oficial,
       "orcamento_detalhado": _filtrar_orc_det(
    resultados.get("orcamento_det", {}),
    cads_visiveis
),
    })

@app.route("/api/forecast/global", methods=["GET"])
@login_required
def get_global_forecast():
    """
    Endpoint global do cockpit.
    Suporta 3 views via ?view=forecast|realizado|orcamento (default: forecast)

    - forecast:  lê todas as abas de cluster (paralelo)
    - realizado: monta linhas direto da aba SHE (categorias reais, JAN→AGO)
    - orcamento: idem realizado, mas com valores da aba SHE (ano 2026)
    """
    user = session.get("user", {})
    nivel = user.get("nivel", "")

    # DEPOIS:
    view = (request.args.get("view") or "forecast").strip().lower()
    if view not in ("forecast", "realizado", "orcamento", "sap"):
        view = "forecast"

    cads_autorizados    = user.get("cads_autorizados") or []
    aplicar_filtro_rbac = nivel in ("Supervisor", "Gerente") and cads_autorizados

    # 🔧 FIX — inicializa variáveis de escopo para evitar UnboundLocalError
    todos_cads             = []
    todos_clusters         = list(get_cluster_sheet_map().keys())
    todas_categorias       = []
    todas_subcategorias    = []
    todas_contas_contabeis = []
    todos_operadores       = []
    dados_globais          = []
    todas_colunas_meses    = []

    # =========================================================
    # VIEW=SAP -> le direto da aba FORECAST_SAP
    # =========================================================
    if view == "sap":
        MESES_SAP = ["JUL", "AGO", "SET", "OUT", "NOV", "DEZ"]

        try:
            sap_data = ler_aba_forecast_sap()
        except Exception as e:
            logger.error(f"view=sap falhou ao ler aba: {e}")
            return jsonify({"error": str(e)}), 500

        # ✅ Usa mapa dinâmico CAD→Cluster
        cad_cluster_dinamico = get_cad_to_cluster()
        cad_to_cluster = {}
        try:
            for cluster in get_cluster_sheet_map().keys():
                aba_real = encontrar_nome_real_da_aba(cluster)
                if not aba_real:
                    continue
                try:
                    rows, _cols, _hdrs = ler_planilha_forecast_por_aba(aba_real)
                    for r in rows:
                        cad_k = normalizar_cad(str(r.get("CAD", "")).strip())
                        if cad_k and cad_k not in cad_to_cluster:
                            cad_to_cluster[cad_k] = cluster
                except Exception:
                    continue
        except Exception as e:
            logger.warning(f"[view=sap] Nao conseguiu montar mapa cluster: {e}")

        linhas_sap = []
        for cad, subs in (sap_data.get("por_cad") or {}).items():
            cad_norm = normalizar_cad(cad)
            # ✅ Tenta mapa dinâmico primeiro, depois fallback do forecast
            cluster = (
                cad_cluster_dinamico.get(cad_norm, '') or
                cad_cluster_dinamico.get(cad, '') or
                cad_to_cluster.get(cad_norm, '')
            )

            for sub_nome in sorted(subs.keys()):
                pair = subs[sub_nome]
                forecast_vals  = pair.get("Forecast", {}) or {}
                sap_vals       = pair.get("SAP", {}) or {}
                a_realizar_vals = pair.get("A_REALIZAR", {}) or {}

                total_forecast  = sum(float(forecast_vals.get(m, 0) or 0) for m in MESES_SAP)
                total_sap       = sum(float(sap_vals.get(m, 0) or 0) for m in MESES_SAP)
                variacao_abs    = total_sap - total_forecast
                variacao_pct    = (variacao_abs / total_forecast * 100) if total_forecast else 0.0

                linha_forecast = {
                    "CLUSTER_SST": cluster, "CAD": cad,
                    "CATEGORIA": f"FORECAST {sub_nome}", "SUB CATEGORIA": sub_nome,
                    "Conta contábil": "", "Operador": "", "Comentários": "",
                    "_tipo": "Forecast", "_sub": sub_nome,
                    "_variacao_pct": variacao_pct, "_variacao_abs": variacao_abs,
                    "ACUMULADO": total_forecast,
                }
                for mes in MESES_SAP:
                    linha_forecast[mes] = float(forecast_vals.get(mes, 0) or 0)
                linhas_sap.append(linha_forecast)

                linha_sap = {
                    "CLUSTER_SST": cluster, "CAD": cad,
                    "CATEGORIA": f"SAP {sub_nome}", "SUB CATEGORIA": sub_nome,
                    "Conta contábil": "", "Operador": "", "Comentários": "",
                    "_tipo": "SAP", "_sub": sub_nome,
                    "_variacao_pct": variacao_pct, "_variacao_abs": variacao_abs,
                    "ACUMULADO": total_sap,
                }
                for mes in MESES_SAP:
                    linha_sap[mes] = float(sap_vals.get(mes, 0) or 0)
                linhas_sap.append(linha_sap)

                total_a_realizar = sum(float(a_realizar_vals.get(m, 0) or 0) for m in MESES_SAP)
                linha_a_realizar = {
                    "CLUSTER_SST": cluster, "CAD": cad,
                    "CATEGORIA": f"SAP {sub_nome} A REALIZAR", "SUB CATEGORIA": sub_nome,
                    "Conta contábil": "", "Operador": "", "Comentários": "",
                    "_tipo": "A_REALIZAR", "_sub": sub_nome,
                    "_variacao_pct": None, "_variacao_abs": None,
                    "ACUMULADO": total_a_realizar,
                }
                for mes in MESES_SAP:
                    linha_a_realizar[mes] = float(a_realizar_vals.get(mes, 0) or 0)
                linhas_sap.append(linha_a_realizar)

        # ✅ RBAC: filtra por cads_autorizados para Supervisor/Gerente
        if aplicar_filtro_rbac:
            cads_norm = {normalizar_cad(c) for c in cads_autorizados}
            linhas_sap = [
                r for r in linhas_sap
                if normalizar_cad(str(r.get("CAD", "")).strip()) in cads_norm
            ]

        todos_cads = sorted(set(str(r.get("CAD", "")).strip() for r in linhas_sap if str(r.get("CAD", "")).strip()))
        todos_clusters = (
            sorted(set(r.get("CLUSTER_SST", "") for r in linhas_sap if r.get("CLUSTER_SST", "")))
            if aplicar_filtro_rbac else list(get_cluster_sheet_map().keys())
        )
        todas_categorias    = sorted(set(str(r.get("CATEGORIA", "")).strip() for r in linhas_sap if str(r.get("CATEGORIA", "")).strip()))
        todas_subcategorias = sorted(set(str(r.get("SUB CATEGORIA", "")).strip() for r in linhas_sap if str(r.get("SUB CATEGORIA", "")).strip()))

        logger.info(f"[view=sap] Retornando {len(linhas_sap)} linhas de {len(todos_cads)} CADs.")

        return jsonify({
            "view": "sap",
            "colunas_meses": MESES_SAP,
            "dados": linhas_sap,
            "todos_cads": todos_cads,
            "todos_clusters": todos_clusters,
            "todas_categorias": todas_categorias,
            "todas_subcategorias": todas_subcategorias,
            "todas_contas_contabeis": [],
            "todos_operadores": [],
        })

    # =========================================================
    # 1) LE TODOS OS CLUSTERS EM PARALELO (estrutura base)
    # =========================================================
    def _ler_cluster(cluster):
        aba_real = encontrar_nome_real_da_aba(cluster)
        if not aba_real:
            return cluster, [], []
        try:
            rows, colunas_meses, _hdrs = ler_planilha_forecast_por_aba(aba_real)
            return cluster, rows, colunas_meses
        except Exception as e:
            logger.warning(f"Falha ao ler cluster '{cluster}': {e}")
            return cluster, [], []

    dados_globais       = []
    todas_colunas_meses = []

    clusters_lista = list(get_cluster_sheet_map().keys())

    for _c in clusters_lista:
        _aba = encontrar_nome_real_da_aba(_c)
        logger.info(f"[DEBUG CLUSTER] '{_c}' → aba='{_aba}'")

    max_workers    = min(6, len(clusters_lista)) or 1

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(_ler_cluster, c): c for c in clusters_lista}
        for fut in as_completed(futures):
            cluster, rows, colunas_meses = fut.result()
            for mes in colunas_meses:
                if mes not in todas_colunas_meses:
                    todas_colunas_meses.append(mes)
            for r in rows:
                r2 = dict(r)
                r2["CLUSTER_SST"] = cluster
                dados_globais.append(r2)

    # =========================================================
    # 2) SE view != forecast -> AGREGA por CATEGORIA + substitui valores
    # =========================================================
    if view in ("realizado", "orcamento"):
        MESES_PT = ["JAN","FEV","MAR","ABR","MAI","JUN","JUL","AGO","SET","OUT","NOV","DEZ"]

        def _norm_cat(s):
            return re.sub(r"\s+", " ", str(s or "")).strip().lower()

        # ✅ Mapa dinâmico CAD→Cluster (usado nas duas views)
        cad_cluster_dinamico = get_cad_to_cluster()

        # Fallback do forecast para CADs não mapeados
        cad_to_cluster = {}
        for r in dados_globais:
            cad_k = normalizar_cad(str(r.get("CAD", "")).strip())
            if cad_k and cad_k not in cad_to_cluster:
                cad_to_cluster[cad_k] = r.get("CLUSTER_SST", "")

        if view == "realizado":
            try:
                source_data = ler_aba_realizado()
            except Exception as e:
                logger.error(f"view=realizado falhou: {e}")
                return jsonify({"error": str(e)}), 500

            logger.info(f"[{view}] source_data com {len(source_data)} chaves. Amostra: {list(source_data.keys())[:3]}")

            linhas_realizado = []
            for chave, valores_mes in source_data.items():
                if "__" not in chave:
                    continue
                cad_raw, categoria = chave.split("__", 1)
                cad_norm = normalizar_cad(cad_raw)
                # ✅ Tenta mapa dinâmico primeiro, depois fallback
                cluster = (
                    cad_cluster_dinamico.get(cad_norm, '') or
                    cad_cluster_dinamico.get(cad_raw.upper(), '') or
                    cad_to_cluster.get(cad_norm, '')
                )

                nova_linha = {
                    "CLUSTER_SST":    cluster,
                    "CAD":            cad_raw,
                    "CATEGORIA":      categoria,
                    "SUB CATEGORIA":  categoria,
                    "Conta contábil": "",
                    "Operador":       "",
                    "Comentários":    "",
                }
                for mes in MESES_PT:
                    nova_linha[mes] = valores_mes.get(mes, 0.0)

                linhas_realizado.append(nova_linha)

            dados_globais       = linhas_realizado
            todas_colunas_meses = ["JAN","FEV","MAR","ABR","MAI","JUN","JUL","AGO"]
            logger.info(f"[{view}] Linhas finais: {len(dados_globais)}")

        else:
            try:
                orc_det = ler_orcamento_detalhado()
            except Exception as e:
                logger.error(f"view=orcamento (detalhado) falhou: {e}")
                orc_det = {}

            # 🔧 FIX — complementa com orçamento anual oficial
            # para incluir CADs que não têm aba no Reporte
            try:
                orc_anual = ler_orcamento_anual_oficial()
            except Exception as e:
                logger.warning(f"view=orcamento (anual) falhou: {e}")
                orc_anual = {}

            espelho = []
            cads_no_det = set()

            # 1) CADs que têm detalhamento por categoria (Reporte)
            for cad, categorias in orc_det.items():
                cads_no_det.add(normalizar_cad(cad))
                cad_norm = normalizar_cad(cad)
                cluster = (
                    cad_cluster_dinamico.get(cad_norm, '') or
                    cad_cluster_dinamico.get(cad.upper(), '') or
                    cad_to_cluster.get(cad_norm, '')
                )
                for categoria, valores_mes in categorias.items():
                    nova_linha = {
                        "CLUSTER_SST":    cluster,
                        "CAD":            cad,
                        "CATEGORIA":      categoria,
                        "SUB CATEGORIA":  categoria,
                        "Conta contábil": "",
                        "Operador":       "",
                        "Comentários":    "",
                        "ACUMULADO":      valores_mes.get("ACUMULADO", 0.0),
                    }
                    for mes in MESES_PT:
                        nova_linha[mes] = valores_mes.get(mes, 0.0)
                    espelho.append(nova_linha)

            # 2) 🆕 CADs que SÓ têm orçamento anual (sem aba no Reporte)
            for cad_raw, total_anual in orc_anual.items():
                cad_norm = normalizar_cad(cad_raw)
                if cad_norm in cads_no_det:
                    continue  # já incluído acima

                cluster = (
                    cad_cluster_dinamico.get(cad_norm, '') or
                    cad_cluster_dinamico.get(cad_raw.upper(), '') or
                    cad_to_cluster.get(cad_norm, '')
                )

                # Distribui o total anual pelos 12 meses sem erro de arredondamento
                total_float = round(float(total_anual or 0), 2)
                base_mensal = int(total_float * 100) // 12  # em centavos, sem arredondamento
                residuo     = int(total_float * 100) - base_mensal * 12  # centavos restantes

                nova_linha = {
                    "CLUSTER_SST":    cluster,
                    "CAD":            cad_raw,
                    "CATEGORIA":      "Total Orçamento",
                    "SUB CATEGORIA":  "Total Orçamento",
                    "Conta contábil": "",
                    "Operador":       "",
                    "Comentários":    "",
                    "ACUMULADO":      total_float,
                }
                for i, mes in enumerate(MESES_PT):
                    # Os primeiros `residuo` meses recebem 1 centavo a mais
                    extra = 1 if i < residuo else 0
                    nova_linha[mes] = round((base_mensal + extra) / 100, 2)
                espelho.append(nova_linha)

            dados_globais       = espelho
            todas_colunas_meses = MESES_PT.copy()
            logger.info(
                f"[orcamento] Espelho: {len(espelho)} linhas | "
                f"Det: {len(orc_det)} CADs | "
                f"Anual: {len(orc_anual)} CADs"
            )
    # =========================================================
    # 3) ✅ RBAC: filtra dados_globais por cads_autorizados (Supervisor/Gerente)
    # =========================================================
    if aplicar_filtro_rbac:
        cads_norm = {normalizar_cad(c) for c in cads_autorizados}
        dados_globais = [
            r for r in dados_globais
            if normalizar_cad(str(r.get("CAD", "")).strip()) in cads_norm
        ]

    # =========================================================
    # 4) MONTA LISTAS DE FILTROS
    # =========================================================
    # DEPOIS:
    todos_cads = sorted(set(
        str(r.get("CAD", "")).strip() for r in dados_globais
        if str(r.get("CAD", "")).strip()
    ))

    # 🔧 FIX — une dados reais + mapa para não perder clusters sem CLUSTER_SST
    _clusters_dos_dados = sorted(set(
        r.get("CLUSTER_SST", "") for r in dados_globais
        if r.get("CLUSTER_SST", "")
    ))
    _clusters_do_mapa   = list(get_cluster_sheet_map().keys())
    todos_clusters      = sorted(set(_clusters_dos_dados + _clusters_do_mapa))
    todas_categorias       = sorted(set(str(r.get("CATEGORIA", "")).strip() for r in dados_globais if str(r.get("CATEGORIA", "")).strip()))
    todas_subcategorias    = sorted(set(str(r.get("SUB CATEGORIA", "")).strip() for r in dados_globais if str(r.get("SUB CATEGORIA", "")).strip()))
    todas_contas_contabeis = sorted(set(
        str(r.get("Conta contábil", "")).strip()
        for r in dados_globais
        if str(r.get("Conta contábil", "")).strip()
    ))
    todos_operadores = sorted(set(
        str(r.get("Operador", "")).strip()
        for r in dados_globais
        if str(r.get("Operador", "")).strip()
    ))

    return jsonify({
        "view":                    view,
        "colunas_meses":           todas_colunas_meses,
        "dados":                   dados_globais,
        "todos_cads":              todos_cads,
        "todos_clusters":          todos_clusters,
        "todas_categorias":        todas_categorias,
        "todas_subcategorias":     todas_subcategorias,
        "todas_contas_contabeis":  todas_contas_contabeis,
        "todos_operadores":        todos_operadores,
    })


@app.route('/api/cockpit/projetado-nacional', methods=['GET'])
@login_required
def api_cockpit_projetado_nacional():
    user             = session.get('user', {})
    nivel            = user.get('nivel', '')
    cads_autorizados = user.get('cads_autorizados') or []
    cads_param  = request.args.get('cads', '').strip()
    cads_filtro = {c.strip() for c in cads_param.split(',') if c.strip()} if cads_param else set()
    try:
        todos = ler_projetado_nacional()
    except Exception as e:
        logger.error('[PROJETADO_NACIONAL] Endpoint falhou: {}'.format(e))
        return jsonify({'ok': False, 'total': 0, 'por_cad': {}}), 200
    if nivel in ('Validador', 'Desenvolvedor'):
        por_cad = dict(todos)
    elif cads_autorizados:
        permitidos = {normalizar_cad(c) for c in cads_autorizados}
        por_cad = {k: v for k, v in todos.items() if normalizar_cad(k) in permitidos}
    else:
        return jsonify({'ok': False, 'total': 0, 'por_cad': {}}), 200
    if cads_filtro:
        por_cad = {k: v for k, v in por_cad.items() if k in cads_filtro}
    total = round(sum(por_cad.values()), 2)
    logger.info('[PROJETADO_NACIONAL] {} CADs | Total: {:,.2f}'.format(len(por_cad), total))
    return jsonify({'ok': True, 'total': total, 'por_cad': por_cad})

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

# ==========================================
#  AUDITORIA AVANCADA -- Validador
# ==========================================
@app.route("/api/validador/audit/full", methods=["GET"])
@role_required("Validador", "Desenvolvedor")
def validador_audit_full():
    """
    Retorna TUDO necessário para a tela de auditoria avançada:
    - logs completos (já classificados)
    - stats (counts por tipo, mes, dia)
    - rankings (top validadores)
    - alertas (mudanças >50%, ações rápidas)
    - listas únicas para filtros
    """
    try:
        logs_raw = _ler_logs_auditoria_full()
        logs = list(reversed(logs_raw))  # mais recente primeiro

        # ??? Helpers ????????????????????????????????????????????
        def classify(operador_str: str) -> str:
            op = (operador_str or "").lower()
            if "valida" in op and "direta" in op:
                return "edicao_direta"
            if "aprovador" in op:
                return "aprovado"
            if "rejeit" in op:
                return "rejeitado"
            return "submissao"

        def extract_validador(operador_str: str) -> str:
            """Extrai só o nome do validador/operador principal."""
            s = (operador_str or "").strip()
            # Remove sufixos tipo " (Aprovador)" e " / xxxx (Autor)"
            if "(" in s:
                s = s.split("(")[0].strip()
            if "/" in s:
                s = s.split("/")[0].strip()
            return s or "Desconhecido"

        def parse_dt(dt_str: str):
            try:
                return datetime.strptime((dt_str or "").strip(), "%d/%m/%Y %H:%M:%S")
            except Exception:
                try:
                    return datetime.strptime((dt_str or "").strip(), "%d/%m/%Y")
                except Exception:
                    return None

        def calc_max_change_pct(alteracao_str: str) -> float:
            """Extrai a maior mudança percentual da string de alterações."""
            import re
            max_pct = 0.0
            # Pattern: "MES: R$ 1000.00 -> R$ 1500.00"
            matches = re.findall(r'R\$\s*([\d.,\-]+)\s*->\s*R\$\s*([\d.,\-]+)', alteracao_str or "")
            for old_s, new_s in matches:
                try:
                    old_v = parse_float_secure(old_s)
                    new_v = parse_float_secure(new_s)
                    if old_v != 0:
                        pct = abs((new_v - old_v) / old_v) * 100
                    elif new_v != 0:
                        pct = 100.0  # de zero pra algo é mudança "completa"
                    else:
                        pct = 0.0
                    if pct > max_pct:
                        max_pct = pct
                except Exception:
                    pass
            return max_pct

        # ??? Processa cada log ??????????????????????????????????
        eventos = []
        for r in logs:
            tipo = classify(r.get("Operador", ""))
            dt = parse_dt(r.get("Data_Hora", ""))
            validador = extract_validador(r.get("Operador", ""))
            max_pct = calc_max_change_pct(r.get("Alteracao", ""))

            eventos.append({
                "data_hora": r.get("Data_Hora", ""),
                "data_iso": dt.isoformat() if dt else None,
                "tipo": tipo,
                "operador_raw": r.get("Operador", ""),
                "validador": validador,
                "cad": r.get("CAD", ""),
                "categoria_sub": r.get("Categoria_Sub", ""),
                "alteracao": r.get("Alteracao", ""),
                "justificativa": r.get("Justificativa", ""),
                "max_change_pct": round(max_pct, 1),
            })

        # ??? Stats ??????????????????????????????????????????????
        agora = datetime.now()
        h30 = agora - timedelta(days=30)
        h7 = agora - timedelta(days=7)

        counts = {"aprovado": 0, "rejeitado": 0, "edicao_direta": 0, "submissao": 0, "total": 0}
        counts_30d = dict(counts)
        counts_7d = dict(counts)

        # Série temporal últimos 30 dias (1 ponto por dia)
        serie_temporal = {}
        for i in range(30):
            dia = (agora - timedelta(days=i)).strftime("%d/%m")
            serie_temporal[dia] = {"aprovado": 0, "rejeitado": 0, "edicao_direta": 0, "submissao": 0}

        # Heatmap: hora (0-23) x dia_semana (0=Dom, 6=Sab)
        heatmap = [[0]*24 for _ in range(7)]

        # Ranking por validador (só ações com nome conhecido e tipo de aprovação/edição)
        ranking = {}

        for ev in eventos:
            tipo = ev["tipo"]
            counts[tipo] = counts.get(tipo, 0) + 1
            counts["total"] += 1

            dt = parse_dt(ev["data_hora"])
            if not dt:
                continue

            if dt >= h30:
                counts_30d[tipo] += 1
                counts_30d["total"] += 1
                dia_key = dt.strftime("%d/%m")
                if dia_key in serie_temporal:
                    serie_temporal[dia_key][tipo] += 1

            if dt >= h7:
                counts_7d[tipo] += 1
                counts_7d["total"] += 1

            # Heatmap (semana = 0=Dom..6=Sab, Python weekday=0=Seg..6=Dom)
            wd_python = dt.weekday()
            wd_display = (wd_python + 1) % 7  # 0=Dom, 1=Seg, ..., 6=Sab
            heatmap[wd_display][dt.hour] += 1

            # Ranking: conta ações por validador (exceto submissões)
            if tipo in ("aprovado", "rejeitado", "edicao_direta"):
                v = ev["validador"]
                if v not in ranking:
                    ranking[v] = {"aprovado": 0, "rejeitado": 0, "edicao_direta": 0, "total": 0}
                ranking[v][tipo] += 1
                ranking[v]["total"] += 1

        ranking_list = sorted(
            [{"validador": k, **v} for k, v in ranking.items()],
            key=lambda x: x["total"],
            reverse=True
        )[:10]

        # ??? Alertas ????????????????????????????????????????????
        alertas = []

        # Alerta 1: Mudanças > 50%
        for ev in eventos[:200]:  # só nos 200 mais recentes
            if ev["max_change_pct"] >= 50.0 and ev["tipo"] in ("aprovado", "edicao_direta"):
                alertas.append({
                    "tipo": "mudanca_alta",
                    "severidade": "warning",
                    "icone": "trending-up",
                    "mensagem": f"Mudança de {ev['max_change_pct']:.0f}% em {ev['cad']} | {ev['categoria_sub']}",
                    "detalhe": ev["alteracao"],
                    "validador": ev["validador"],
                    "data_hora": ev["data_hora"],
                })

        # Alerta 2: Múltiplas ações do mesmo validador em <2min
        for i, ev in enumerate(eventos[:200]):
            dt_i = parse_dt(ev["data_hora"])
            if not dt_i:
                continue
            count_proximo = 0
            for j in range(max(0, i-5), min(len(eventos), i+6)):
                if j == i:
                    continue
                ev_j = eventos[j]
                if ev_j["validador"] != ev["validador"]:
                    continue
                dt_j = parse_dt(ev_j["data_hora"])
                if not dt_j:
                    continue
                if abs((dt_i - dt_j).total_seconds()) <= 120:
                    count_proximo += 1
            if count_proximo >= 4:  # 5+ ações em 2min
                alertas.append({
                    "tipo": "rajada",
                    "severidade": "info",
                    "icone": "zap",
                    "mensagem": f"{ev['validador']} fez {count_proximo + 1} ações em ~2min",
                    "detalhe": f"Em torno de {ev['data_hora']}",
                    "validador": ev["validador"],
                    "data_hora": ev["data_hora"],
                })

        # Deduplicate alertas (mesmo validador + mensagem)
        seen_alertas = set()
        alertas_dedup = []
        for a in alertas:
            key = (a["tipo"], a["validador"], a["mensagem"][:50])
            if key in seen_alertas:
                continue
            seen_alertas.add(key)
            alertas_dedup.append(a)

        # ??? Listas únicas para filtros ??????????????????????????
        validadores_lista = sorted(set(e["validador"] for e in eventos if e["validador"] != "Desconhecido"))
        cads_lista = sorted(set(e["cad"] for e in eventos if e["cad"]))

        # Inverte série temporal pra ordem cronológica
        serie_keys_ordenadas = list(reversed(list(serie_temporal.keys())))
        serie_final = {
            "labels": serie_keys_ordenadas,
            "aprovado": [serie_temporal[k]["aprovado"] for k in serie_keys_ordenadas],
            "rejeitado": [serie_temporal[k]["rejeitado"] for k in serie_keys_ordenadas],
            "edicao_direta": [serie_temporal[k]["edicao_direta"] for k in serie_keys_ordenadas],
            "submissao": [serie_temporal[k]["submissao"] for k in serie_keys_ordenadas],
        }

        return jsonify({
            "ok": True,
            "eventos": eventos,
            "counts": counts,
            "counts_30d": counts_30d,
            "counts_7d": counts_7d,
            "serie_temporal": serie_final,
            "heatmap": heatmap,
            "ranking": ranking_list,
            "alertas": alertas_dedup[:20],
            "filtros": {
                "validadores": validadores_lista,
                "cads": cads_lista,
            },
        })

    except Exception as e:
        logger.error(f"validador_audit_full falhou: {e}", exc_info=True)
        return jsonify({"ok": False, "error": str(e)}), 500

# ==========================================
# Y> EDICAO DIRETA -- Validador grava forecast SEM passar pela fila
# ==========================================
@app.route("/api/validador/edit-direct", methods=["POST"])
@role_required("Validador", "Desenvolvedor")
def validador_edit_direct():
    """
    Aplica edição direta no forecast (sem passar por Solicitacoes_Pendentes).
    - Grava na planilha do cluster correto
    - Registra log de auditoria
    - Notifica TODOS os Supervisores que têm o CAD em cads_autorizados
    """
    user = session["user"]
    data = request.json or {}

    cluster = str(data.get("cluster", "")).strip()
    cad = str(data.get("cad", "")).strip()
    categoria = str(data.get("categoria", "")).strip()
    sub_categoria = str(data.get("sub_categoria", "")).strip()
    valores_novos = data.get("valores") or {}
    comentario = (data.get("comentario") or "").strip()

    if not all([cluster, cad, categoria, sub_categoria]):
        return jsonify({"success": False, "message": "Dados incompletos."}), 400
    if not comentario:
        return jsonify({"success": False, "message": "Comentário é obrigatório."}), 400
    if not valores_novos:
        return jsonify({"success": False, "message": "Informe ao menos um valor."}), 400

    try:
        with forecast_lock:
            aba_real = encontrar_nome_real_da_aba(cluster)
            if not aba_real:
                return jsonify({"success": False, "message": f"Aba do cluster '{cluster}' não encontrada."}), 404

            ws_cluster = get_ws_forecast(aba_real)
            values = ws_get_all_values(ws_cluster)
            if not values:
                return jsonify({"success": False, "message": f"Aba '{aba_real}' vazia."}), 400

            header_idx = _detect_header_idx(values)
            headers = [str(h).strip() for h in values[header_idx]]
            headers_up = [h.strip().upper() for h in headers]

            try:
                idx_cad = headers_up.index("CAD")
                idx_cat = headers_up.index("CATEGORIA")
                idx_sub = headers_up.index("SUB CATEGORIA")
            except ValueError:
                return jsonify({"success": False, "message": "Cabeçalho inválido na aba do cluster."}), 400

            idx_coment = None
            for i, h in enumerate(headers_up):
                if "COMENT" in h:
                    idx_coment = i
                    break

            target_row_idx_0based = None
            for i in range(header_idx + 1, len(values)):
                r = values[i]
                row_cad = str(r[idx_cad]).strip() if idx_cad < len(r) else ""
                row_cat = str(r[idx_cat]).strip() if idx_cat < len(r) else ""
                row_sub = str(r[idx_sub]).strip() if idx_sub < len(r) else ""
                if normalizar_cad(row_cad) == normalizar_cad(cad) and row_cat == categoria and row_sub == sub_categoria:
                    target_row_idx_0based = i
                    break

            if target_row_idx_0based is None:
                return jsonify({"success": False, "message": f"Linha {cad} | {sub_categoria} não localizada."}), 404

            alteracoes = []
            row = values[target_row_idx_0based]
            if len(row) < len(headers):
                row = row + [""] * (len(headers) - len(row))

            for mes, val_novo in (valores_novos or {}).items():
                mes_u = str(mes).strip().upper()
                if mes_u in headers_up:
                    j = headers_up.index(mes_u)
                    antigo = parse_float_secure(row[j])
                    novo = parse_float_secure(val_novo)
                    if antigo != novo:
                        row[j] = novo
                        alteracoes.append(f"{mes}: R$ {antigo:.2f} -> R$ {novo:.2f}")

            if idx_coment is not None:
                comentario_atual = str(row[idx_coment]).strip()
                novo_comentario = f"[{datetime.now().strftime('%d/%m/%Y')}] Edição direta por {user.get('nome')}: {comentario}"
                row[idx_coment] = (comentario_atual + " | " + novo_comentario) if comentario_atual else novo_comentario

            row_1based = target_row_idx_0based + 1
            end_col_letter = _col_letter(len(headers))
            rng = f"A{row_1based}:{end_col_letter}{row_1based}"
            ws_cluster.update(values=[row], range_name=rng, value_input_option="RAW")

            ws_logs = get_ws_forecast("Logs_Auditoria")
            ws_logs.append_row([
                datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                f"{user.get('nome')} (Validador/Edição Direta)",
                cad,
                f"{categoria} | {sub_categoria}",
                " | ".join(alteracoes) if alteracoes else "Sem alterações numéricas",
                comentario,
            ], value_input_option="USER_ENTERED")

            invalidate("forecast")
            invalidate("approvals")

        # YZ Busca supervisores que têm o CAD em cads_autorizados
        supervisores_notificados = []
        try:
            cad_norm = normalizar_cad(cad)
            users_all = carregar_usuarios_base()
            for u in users_all:
                if u.get("nivel") != "Supervisor":
                    continue
                cads_aut = u.get("cads_autorizados") or []
                # Compara cada CAD autorizado (normalizado) com o CAD da edição
                if any(normalizar_cad(c) == cad_norm for c in cads_aut):
                    email_sup = (u.get("email") or "").strip().lower()
                    if email_sup:
                        msg = (
                            f"Y> Validador {user.get('nome')} ajustou um forecast do seu CAD.\n"
                            f" {cad} | {sub_categoria}\n"
                            f" Alterações: {' | '.join(alteracoes) if alteracoes else 'sem mudança numérica'}\n"
                            f" Motivo: {comentario}"
                        )
                        try:
                            enviar_notificacao_operador(email_sup, msg, tipo="warning")
                            emit_notification_to_user(
                                email_sup,
                                f"Y> Validador ajustou: {cad} | {sub_categoria}",
                                tipo="warning",
                                extra={"category": "edicao_direta_validador", "cad": cad}
                            )
                            supervisores_notificados.append(email_sup)
                        except Exception as e:
                            logger.warning(f"Falha ao notificar supervisor {email_sup}: {e}")
        except Exception as e:
            logger.warning(f"Falha ao buscar supervisores do CAD {cad}: {e}")

        logger.info(
            f"Y> EDICAO DIRETA por {user.get('email')} | "
            f"{cluster} | {cad} | {categoria}/{sub_categoria} | "
            f"alterações={len(alteracoes)} | supervisores_notificados={len(supervisores_notificados)} | "
            f"motivo='{comentario[:80]}'"
        )

        return jsonify({
            "success": True,
            "message": f"Edição aplicada ({len(alteracoes)} alteração(ões)). {len(supervisores_notificados)} supervisor(es) notificado(s).",
            "alteracoes": alteracoes,
            "supervisores_notificados": supervisores_notificados,
        })

    except Exception as e:
        logger.error(f"validador_edit_direct falhou: {e}", exc_info=True)
        return jsonify({"success": False, "message": f"Erro interno: {e}"}), 500
    

# ==========================================
# UPDATE FORECAST
# ==========================================
@app.route("/api/forecast/update", methods=["POST"])
@login_required
def update_forecast():
    # Y?. BLOQUEIO POR JANELA DE EDICAO
    user = session.get("user", {}) or {}
    role = user.get("role", "")
    if not janela_aberta_para(role):
        janela = ler_janela_edicao()
        return jsonify({
            "error": "Edição bloqueada",
            "motivo": janela.get("motivo", "Sistema em modo somente leitura"),
            "janela": janela,
        }), 403
    user = session["user"]
    if user.get("nivel") == "Gerente":
        return jsonify({"success": False, "message": "Acesso negado. Apenas leitura."}), 403

    data = request.json or {}
    cad = str(data.get("cad", "")).strip()
    categoria = str(data.get("categoria", "")).strip()
    sub_categoria = str(data.get("sub_categoria", "")).strip()
    valores_novos = data.get("valores")
    comentario = (data.get("comentario") or "").strip()

    if not all([cad, categoria, sub_categoria, valores_novos]):
        return jsonify({"success": False, "message": "Dados incompletos."}), 400
    if not comentario:
        return jsonify({"success": False, "message": "Justificativa obrigatória."}), 400

    sol_id = gerar_id_unico()
    now = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

    row = [
        sol_id, now, user.get("nome", ""), user.get("email", ""),
        user.get("cluster", ""), cad, categoria, sub_categoria,
        json.dumps(valores_novos, ensure_ascii=False), comentario, "Pendente",
    ]

    try:
        with forecast_lock:
            ws = get_ws_forecast("Solicitacoes_Pendentes")
            ws.append_row(row, value_input_option="USER_ENTERED")
            invalidate("approvals")
    except Exception as e:
        logger.error(f"Erro ao gravar solicitação: {e}")
        return jsonify({"success": False, "message": f"Falha ao gravar: {e}"}), 500

    msg_validador = f" Nova solicitação de {user.get('nome')} ({user.get('cluster')}): {cad} | {sub_categoria}"
    emit_notification_to_role("Validador", msg_validador, tipo="info", extra={"category": "new_pending"})
    emit_notification_to_role("Desenvolvedor", msg_validador, tipo="info", extra={"category": "new_pending"})
    emit_pending_queue_update()

    try:
        users = carregar_usuarios_base()
        gerentes = [
            u for u in users
            if u.get("nivel") == "Gerente" and str(u.get("cluster", "")).strip() == str(user.get("cluster", "")).strip()
        ]
        msg_gerente = f" {user.get('nome')} solicitou ajuste em {cad} | {sub_categoria}"
        for g in gerentes:
            emit_notification_to_user(g.get("email"), msg_gerente, tipo="info", extra={"category": "supervisor_request_info"})
    except Exception as e:
        logger.warning(f"Falha ao notificar gerentes: {e}")

    return jsonify({"success": True, "message": "Proposta enviada com sucesso! Aguarde a validação."})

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
# APROVACOES
# ==========================================
@app.route("/api/approvals", methods=["GET"])
@role_required("Validador", "Desenvolvedor")
@sheets_retry(max_attempts=5)
@cached(ttl_seconds=30, key_prefix="approvals")
def get_pending_approvals():
    try:
        ws = get_ws_forecast("Solicitacoes_Pendentes")
        rows = ws_get_all_records(ws)
        pend = [r for r in rows if str(r.get("Status", "")).strip().lower() == "pendente"]
        return jsonify(pend)
    except Exception as e:
        logger.warning(f"Falha ao ler aprovações pendentes: {e}")
        return jsonify([])


@app.route("/api/approvals/action", methods=["POST"])
@role_required("Validador", "Desenvolvedor")
def process_approval():
    user = session["user"]
    
    # ?? Bloqueio de Gerente Nacional (readonly)
    if user.get("cargo") == "Gerente Nacional":
        return jsonify({"success": False, "message": "Acesso somente leitura. Gerente Nacional nao pode aprovar ou rejeitar."}), 403
    
    data = request.json or {}

    solicitacao_id = str(data.get("id") or "").strip()
    if not solicitacao_id:
        return jsonify({"success": False, "message": "ID inválido."}), 400

    action = str(data.get("action", "")).strip().upper()
    if action not in ("APPROVE", "REJECT"):
        return jsonify({"success": False, "message": "Ação inválida."}), 400

    try:
        ws_pend = get_ws_forecast("Solicitacoes_Pendentes")
        row_idx, sol = _find_row_index_by_id(ws_pend, solicitacao_id)
        if not row_idx:
            return jsonify({"success": False, "message": "Solicitação não encontrada."}), 404

        email_operador = str(sol.get("Email_Operador", "")).strip().lower()
        cad = str(sol.get("CAD", "")).strip()
        cluster = str(sol.get("Cluster", "")).strip()
        categoria = str(sol.get("Categoria", "")).strip()
        sub_categoria = str(sol.get("Sub_Categoria", "")).strip()
        justificativa = str(sol.get("Justificativa", "")).strip()

        comentario_aprovador = str(data.get("comentario", "")).strip()
        if not comentario_aprovador:
            return jsonify({"success": False, "message": "O comentário é obrigatório para aprovar ou rejeitar."}), 400
        if len(comentario_aprovador) < 5:
            return jsonify({"success": False, "message": "Comentário muito curto. Escreva ao menos 5 caracteres."}), 400

        # ?? REJECT ????????????????????????????????????????????????????????????
        if action == "REJECT":
            _update_cells_by_header(ws_pend, row_idx, {
                "Status": "Rejeitado",
                "Comentario_Aprovador": comentario_aprovador,
            })
            if email_operador:
                enviar_notificacao_operador(
                    email_operador,
                    f" Sua solicitação para {cad} | {sub_categoria} foi REJEITADA por {user.get('nome')}.\n Motivo: {comentario_aprovador}",
                    tipo="warning",
                )
                emit_notification_to_user(
                    email_operador,
                    f" Rejeitado: {cad} | {sub_categoria}",
                    tipo="warning",
                    extra={"category": "approval_result", "result": "rejected", "cad": cad}
                )

            invalidate("approvals")
            emit_pending_queue_update()
            return jsonify({"success": True, "message": "Proposta rejeitada."})

        # ?? APPROVE ???????????????????????????????????????????????????????????
        aba_real = encontrar_nome_real_da_aba(cluster)
        if not aba_real:
            return jsonify({"success": False, "message": f"Aba do cluster '{cluster}' não encontrada."}), 404

        ws_cluster = get_ws_forecast(aba_real)
        values = ws_get_all_values(ws_cluster)
        if not values:
            return jsonify({"success": False, "message": f"Aba '{aba_real}' vazia."}), 400

        header_idx = _detect_header_idx(values)
        headers = [str(h).strip() for h in values[header_idx]]
        headers_up = [h.strip().upper() for h in headers]

        try:
            idx_cad = headers_up.index("CAD")
            idx_cat = headers_up.index("CATEGORIA")
            idx_sub = headers_up.index("SUB CATEGORIA")
        except ValueError:
            return jsonify({"success": False, "message": "Cabeçalho inválido na aba do cluster."}), 400

        idx_coment = None
        for i, h in enumerate(headers_up):
            if "COMENT" in h:
                idx_coment = i
                break

        target_row_idx_0based = None
        for i in range(header_idx + 1, len(values)):
            r = values[i]
            row_cad = str(r[idx_cad]).strip() if idx_cad < len(r) else ""
            row_cat = str(r[idx_cat]).strip() if idx_cat < len(r) else ""
            row_sub = str(r[idx_sub]).strip() if idx_sub < len(r) else ""
            if normalizar_cad(row_cad) == normalizar_cad(cad) and row_cat == categoria and row_sub == sub_categoria:
                target_row_idx_0based = i
                break

        if target_row_idx_0based is None:
            return jsonify({"success": False, "message": f"Linha {cad} | {sub_categoria} não localizada."}), 404

        try:
            valores_novos = json.loads(sol.get("Valores_JSON", "{}") or "{}")
        except Exception:
            return jsonify({"success": False, "message": "Valores_JSON inválido."}), 400

        alteracoes = []
        row = values[target_row_idx_0based]
        if len(row) < len(headers):
            row = row + [""] * (len(headers) - len(row))

        for mes, val_novo in (valores_novos or {}).items():
            mes_u = str(mes).strip().upper()
            if mes_u in headers_up:
                j = headers_up.index(mes_u)
                antigo = parse_float_secure(row[j])
                novo = parse_float_secure(val_novo)
                if antigo != novo:
                    row[j] = novo
                    alteracoes.append(f"{mes}: R$ {antigo:.2f} -> R$ {novo:.2f}")

        if idx_coment is not None:
            comentario_atual = str(row[idx_coment]).strip()
            novo_comentario = f"[{datetime.now().strftime('%d/%m/%Y')}] Aprovado por {user.get('nome')}: {justificativa}"
            row[idx_coment] = (comentario_atual + " | " + novo_comentario) if comentario_atual else novo_comentario

        row_1based = target_row_idx_0based + 1
        end_col_letter = _col_letter(len(headers))
        rng = f"A{row_1based}:{end_col_letter}{row_1based}"
        ws_cluster.update(values=[row], range_name=rng, value_input_option="RAW")

        ws_logs = get_ws_forecast("Logs_Auditoria")
        ws_logs.append_row([
            datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            f"{user.get('nome')} (Aprovador) / {sol.get('Operador','')} (Autor)",
            cad,
            f"{categoria} | {sub_categoria}",
            " | ".join(alteracoes) if alteracoes else "Sem alterações numéricas",
            justificativa,
        ], value_input_option="USER_ENTERED")

        _update_cells_by_header(ws_pend, row_idx, {
            "Status": "Aprovado",
            "Comentario_Aprovador": comentario_aprovador,
        })

        if email_operador:
            enviar_notificacao_operador(
                email_operador,
                f"YY Sua solicitação para {cad} | {sub_categoria} foi APROVADA por {user.get('nome')}.\n {comentario_aprovador}",
                tipo="success",
            )
            emit_notification_to_user(
                email_operador,
                f"YY Aprovado: {cad} | {sub_categoria}",
                tipo="success",
                extra={"category": "approval_result", "result": "approved", "cad": cad}
            )

        invalidate("approvals")
        invalidate("forecast_aba")
        invalidate("orcamento_detalhado")
        invalidate("logs_auditoria_full")

        emit_pending_queue_update()
        return jsonify({"success": True, "message": "Proposta aprovada com sucesso."})

    except Exception as e:
        logger.error(f"Falha no process_approval: {_tb.format_exc()}")
        return jsonify({"success": False, "message": f"Falha de execução: {e}"}), 500

@app.route("/api/notifications", methods=["GET"])
@login_required
def get_user_notifications():
    try:
        ws = get_ws_forecast("Notificacoes")
        rows = ws_get_all_records(ws)
        email_user = session["user"]["email"].strip().lower()
        rows = [r for r in rows if str(r.get("Destinatario", "")).strip().lower() == email_user]
        return jsonify(rows)
    except Exception as e:
        logger.warning(f"Falha ao ler notificações: {e}")
        return jsonify([])


@app.route("/api/notifications/read", methods=["POST"])
@login_required
def mark_notifications_as_read():
    try:
        email_user = session["user"]["email"].strip().lower()
        ws = get_ws_forecast("Notificacoes")
        values = ws_get_all_values(ws)
        if not values:
            return jsonify({"success": True})

        header = values[0]
        hup = [h.strip().upper() for h in header]
        try:
            idx_dest = hup.index("DESTINATARIO")
            idx_status = hup.index("STATUS")
        except ValueError:
            return jsonify({"success": False, "message": "Cabeçalho inválido."}), 500

        updates = []
        for i, r in enumerate(values[1:], start=2):
            dest = str(r[idx_dest]).strip().lower() if idx_dest < len(r) else ""
            status = str(r[idx_status]).strip() if idx_status < len(r) else ""
            if dest == email_user and status == "Nao_Lida":
                col_letter = _col_letter(idx_status + 1)
                updates.append((f"{col_letter}{i}", "Lida"))

        if updates:
            ws.batch_update(
                [{"range": cell, "values": [[val]]} for cell, val in updates],
                value_input_option="USER_ENTERED"
            )

        return jsonify({"success": True})
    except Exception as e:
        logger.error(f"Erro ao marcar notificações: {e}")
        return jsonify({"success": False, "message": str(e)}), 500


# ==========================================
# GASTOS REAIS
# ==========================================
@app.route("/api/gastos", methods=["GET"])
@login_required
def get_gastos():
    user = session["user"]
    nivel = user.get("nivel")

    try:
        ws = get_ws_forecast("Gastos_Reais")
        rows = ws_get_all_records(ws)

        if nivel not in ("Validador", "Desenvolvedor"):
            cads_permitidos = {normalizar_cad(c) for c in user.get("cads_autorizados", [])}
            rows = [r for r in rows if normalizar_cad(r.get("CAD", "")) in cads_permitidos]

        return jsonify(rows)
    except Exception as e:
        logger.warning(f"Falha ao ler gastos: {e}")
        return jsonify([])


@app.route("/api/gastos", methods=["POST"])
@login_required
def submit_gasto():
    user = session["user"]
    if user.get("nivel") == "Gerente":
        return jsonify({"success": False, "message": "Acesso negado. Apenas leitura."}), 403

    data = request.json or {}
    cad = str(data.get("cad", "")).strip()
    categoria = str(data.get("categoria", "")).strip()
    sub_categoria = str(data.get("sub_categoria", "")).strip()
    mes = str(data.get("mes", "")).strip().upper()
    amount = parse_float_secure(data.get("amount"))
    descricao = str(data.get("descricao", "")).strip()

    if not all([cad, categoria, sub_categoria, mes, descricao]):
        return jsonify({"success": False, "message": "Todos os campos são obrigatórios."}), 400
    if amount <= 0:
        return jsonify({"success": False, "message": "Valor deve ser maior que zero."}), 400

    try:
        ws = get_ws_forecast("Gastos_Reais")
        ws.append_row([
            gerar_id_unico(),
            datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            user.get("nome", ""),
            cad, categoria, sub_categoria, mes,
            str(amount), descricao,
        ], value_input_option="USER_ENTERED")
        invalidate("gastos_reais_full")
        return jsonify({"success": True, "message": "Lançamento registrado com sucesso."})
    except Exception as e:
        logger.error(f"Falha ao gravar gasto: {e}")
        return jsonify({"success": False, "message": f"Falha ao gravar: {e}"}), 500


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


# ============================================================
# REAL X PLAN FY — lê aba REAL_X_PLAN_FY da planilha principal
# ============================================================
@app.route('/api/real-x-plan-fy')
@login_required
def api_real_x_plan_fy():
    try:
        from datetime import datetime as _dt

        def _parse_br(v):
            if not v:
                return 0.0
            try:
                return float(str(v).strip().replace('.', '').replace(',', '.'))
            except Exception:
                return 0.0

        ss     = get_forecast_spreadsheet()
        ws     = ss.worksheet('REAL_X_PLAN_FY')
        values = ws.get_all_values()
        values = values[1:]  # pula cabeçalho (linha 1)

        real_fy = {}
        plan_fy = {}

        for row in values:
            # Col A (idx 0) = CAD Real, Col B (idx 1) = Valor Real
            cad_real = str(row[0]).strip() if len(row) > 0 and row[0] else None
            val_real = str(row[1]).strip() if len(row) > 1 and row[1] else None
            # Col D (idx 3) = CAD Plan, Col E (idx 4) = Valor Plan
            cad_plan = str(row[3]).strip() if len(row) > 3 and row[3] else None
            val_plan = str(row[4]).strip() if len(row) > 4 and row[4] else None

            if cad_real:
                real_fy[cad_real] = _parse_br(val_real)
            if cad_plan:
                plan_fy[cad_plan] = _parse_br(val_plan)

        todos_cads = sorted(set(real_fy.keys()) | set(plan_fy.keys()))

        # ✅ RBAC — Supervisor/Gerente veem apenas seus CADs
        _user             = session.get('user', {})
        _nivel            = _user.get('nivel', '')
        _cads_autorizados = _user.get('cads_autorizados') or []
        if _nivel in ('Supervisor', 'Gerente') and _cads_autorizados:
            _cads_norm = {normalizar_cad(c) for c in _cads_autorizados}
            todos_cads = [c for c in todos_cads if normalizar_cad(c) in _cads_norm]

        # Monta mapa CAD → Cluster
        CADS_POR_CLUSTER = {
            "Capital + Leste":       ["RX01","NP18","NP38","NP56","NP54","NP45"],
            "Capital + Sul":       ["PX04","SZ03","NP44","NP51","NP07","NP28"],
            "Especialidades":      ["DV01","DV04","DV05","NP55","NP33","NP49","NP11"],
            "Litoral":       ["VB04","VB03","PQ03","RZ04"],
            "Centro-Oeste":               ["MZ09","MZ07","MZ06","MZ03"],
            "Metros e novas unidades":["VE01","NP24","NP03","NP31","NP01","NP30","NP48","NP26"],
        }
        _cad_cluster = {}
        for cluster_name, cads in CADS_POR_CLUSTER.items():
            for c in cads:
                _cad_cluster[c.upper()] = cluster_name

        dados = []
        for cad in todos_cads:
            r = real_fy.get(cad, 0.0)
            p = plan_fy.get(cad, 0.0)
            delta_abs = round(r - p, 2)
            delta_pct = round((delta_abs / p * 100), 2) if p != 0 else None
            dados.append({
                'cad':       cad,
                'cluster':   _cad_cluster.get(cad.upper(), '—'),
                'real':      round(r, 2),
                'plan':      round(p, 2),
                'delta_abs': delta_abs,
                'delta_pct': delta_pct,
            })

        return jsonify({
            'status':     'ok',
            'data':       dados,
            'total_real': round(sum(real_fy.values()), 2),
            'total_plan': round(sum(plan_fy.values()), 2),
            'updated_at': _dt.now().isoformat(),
        })

    except Exception as e:
        current_app.logger.error(f'[real_x_plan_fy] {e}')
        return jsonify({'status': 'error', 'message': str(e)}), 500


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
