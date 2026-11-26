"""Inicialização: aquece o cache e inicia o refresh em background."""
from cache import start_background_refresher, warm
from reporte_custos import ler_projetado_nacional
from sheets import ensure_system_sheets

from forecast_sst.extensions import logger
from forecast_sst.services.comum import get_cluster_sheet_map
from forecast_sst.services.forecast import (
    _ler_gastos_reais_full,
    _ler_logs_auditoria_full,
    encontrar_nome_real_da_aba,
)
from forecast_sst.services.orcamento import (
    ler_aba_orcamento,
    ler_aba_realizado,
    ler_orcamento_anual_oficial,
    ler_orcamento_detalhado,
)
from forecast_sst.services.usuarios import carregar_usuarios_base


# ==========================================
# BOOTSTRAP -- aquece cache + inicia auto-refresh
# ==========================================
def bootstrap():
    """
    Inicialização do sistema:
      1. Garante abas de sistema no Sheets
      2. Aquece o cache em paralelo (zero cold-start para o 1º usuário)
      3. Inicia threads de auto-refresh em background
    """
    # 1. Abas de sistema
    try:
        ensure_system_sheets()
        logger.info("Bootstrap: planilhas de sistema verificadas.")
    except Exception as e:
        logger.error(f"Bootstrap: ensure_system_sheets falhou: {e}")

    # 2. Cache warm -- executa tudo em paralelo no startup
    funcs_para_warm = [
        (carregar_usuarios_base,      (), {}),
        (ler_aba_orcamento,           (), {}),
        (ler_orcamento_anual_oficial, (), {}),
        (ler_aba_realizado,           (), {}),
        (ler_orcamento_detalhado,     (), {}),
        (_ler_logs_auditoria_full,    (), {}),
        (_ler_gastos_reais_full,      (), {}),
    ]
    # Pré-aquece também o mapeamento de abas por cluster
    for cluster in get_cluster_sheet_map().keys():
        funcs_para_warm.append((encontrar_nome_real_da_aba, (cluster,), {}))

    logger.info(f"Bootstrap: aquecendo cache ({len(funcs_para_warm)} funções)")
    warm(funcs_para_warm)
    logger.info("Bootstrap: cache aquecido com sucesso.")

    # 3. Auto-refresh: TTL curto (60s) -- atualiza a cada 55s
    funcs_refresh_rapido = [
        (carregar_usuarios_base,   (), {}),
        (ler_aba_realizado,        (), {}),
        (_ler_logs_auditoria_full, (), {}),
        (_ler_gastos_reais_full,   (), {}),
    ]
    for cluster in get_cluster_sheet_map().keys():
        funcs_refresh_rapido.append((encontrar_nome_real_da_aba, (cluster,), {}))

    start_background_refresher(funcs_refresh_rapido, interval_seconds=55)

    # 4. Auto-refresh: TTL longo (120s) -- atualiza a cada 110s
    funcs_refresh_lento = [
        (ler_aba_orcamento,           (), {}),
        (ler_orcamento_anual_oficial, (), {}),
        (ler_orcamento_detalhado,     (), {}),
        (ler_projetado_nacional,      (), {}),
    ]
    start_background_refresher(funcs_refresh_lento, interval_seconds=110)

    logger.info("Bootstrap: auto-refresh em background iniciado.")
