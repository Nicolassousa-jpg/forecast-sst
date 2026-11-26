"""Forecast, janela de edição, aprovações, auditoria, gastos e desvio."""
import json
import re
import threading
import traceback as _tb
from concurrent.futures import as_completed, ThreadPoolExecutor
from datetime import datetime, datetime as _dt, timedelta

import gspread
from flask import Blueprint, current_app, jsonify, request, session

from cache import cached, invalidate, sheets_retry
from reporte_custos import ler_projetado_nacional
from sheets import get_forecast_spreadsheet, get_ws_forecast, ws_get_all_records, ws_get_all_values

from forecast_sst.auth.decorators import login_required, role_required
from forecast_sst.extensions import logger
from forecast_sst.services.comum import (
    _col_letter,
    forecast_lock,
    gerar_id_unico,
    get_cad_to_cluster,
    get_cluster_sheet_map,
    normalizar_cad,
    parse_float_secure,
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
from forecast_sst.services.janela import janela_aberta_para, ler_janela_edicao, salvar_janela_edicao
from forecast_sst.services.notificacoes import (
    emit_notification_to_role,
    emit_notification_to_user,
    emit_pending_queue_update,
    enviar_notificacao_operador,
)
from forecast_sst.services.orcamento import (
    ler_aba_orcamento,
    ler_aba_realizado,
    ler_orcamento_anual_oficial,
    ler_orcamento_detalhado,
    ler_ultima_atualizacao_orcamento,
)
from forecast_sst.services.sap import ler_aba_forecast_sap, MESES_FORECAST_SAP
from forecast_sst.services.usuarios import carregar_usuarios_base

bp = Blueprint("forecast", __name__)


@bp.route("/api/config-desvio", methods=["GET"])
def api_get_config_desvio():
    """Retorna a configuracao atual de margens. Autenticado."""
    user = session.get("user")
    if not user:
        return jsonify({"error": "Nao autorizado"}), 401

    config = carregar_config_desvio()
    return jsonify(config)


@bp.route("/api/config-desvio", methods=["POST"])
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

@bp.route("/api/janela-edicao", methods=["GET"])
@login_required
def api_get_janela():
    """Qualquer usuário logado pode CONSULTAR o estado da janela."""
    return jsonify(ler_janela_edicao())


@bp.route("/api/janela-edicao", methods=["POST"])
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


@bp.route("/api/janela-edicao/abrir-agora", methods=["POST"])
@role_required("Validador", "Desenvolvedor")
def api_janela_abrir_agora():
    """Limpa as datas -> janela vira ABERTA imediatamente."""
    user_email = session.get("user", {}).get("email", "desconhecido")
    resultado = salvar_janela_edicao("", "", "Janela liberada manualmente", user_email)
    return jsonify({"ok": True, "janela": resultado})


@bp.route("/api/janela-edicao/fechar-agora", methods=["POST"])
@role_required("Validador", "Desenvolvedor")
def api_janela_fechar_agora():
    """Fecha imediatamente: inicio=fim=passado."""
    user_email = session.get("user", {}).get("email", "desconhecido")
    passado = "2000-01-01T00:00:00"
    resultado = salvar_janela_edicao(passado, passado, "Janela fechada manualmente", user_email)
    return jsonify({"ok": True, "janela": resultado})


@bp.route("/api/ultima_atualizacao_orcamento")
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

    
@bp.route("/api/forecast-sap", methods=["GET"])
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


# ==========================================================================
# ATIVIDADE RECENTE
# ==========================================================================
@bp.route("/api/atividade_recente", methods=["GET"])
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
@bp.route("/api/ultima_atualizacao", methods=["GET"])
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
@bp.route("/api/forecast", methods=["GET"])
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

@bp.route("/api/forecast/global", methods=["GET"])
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


@bp.route('/api/cockpit/projetado-nacional', methods=['GET'])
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

# ==========================================
#  AUDITORIA AVANCADA -- Validador
# ==========================================
@bp.route("/api/validador/audit/full", methods=["GET"])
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
@bp.route("/api/validador/edit-direct", methods=["POST"])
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
@bp.route("/api/forecast/update", methods=["POST"])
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

# ==========================================
# APROVACOES
# ==========================================
@bp.route("/api/approvals", methods=["GET"])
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


@bp.route("/api/approvals/action", methods=["POST"])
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


# ==========================================
# GASTOS REAIS
# ==========================================
@bp.route("/api/gastos", methods=["GET"])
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


@bp.route("/api/gastos", methods=["POST"])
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


# ============================================================
# REAL X PLAN FY — lê aba REAL_X_PLAN_FY da planilha principal
# ============================================================
@bp.route('/api/real-x-plan-fy')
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
