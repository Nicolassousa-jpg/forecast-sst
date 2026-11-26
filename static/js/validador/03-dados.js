/* Validador · dados
   Carga do dataset nacional (forecast/orçamento/SAP) para o cockpit.
   Parte 3 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ==========================================
// FETCH FORECAST (por viewType)
// ==========================================
async function fetchAllForecast() {
    // 🆕 view=sap: reutiliza dados do /api/forecast-sap (evita quota dupla)
    if (state.viewType === 'sap') {
        await _montarDadosSapParaCockpit();
        return;
    }

    const response = await apiFetch(`/api/forecast/global?view=${state.viewType}`);
    if (!response || !response.ok) {
        console.error('fetchAllForecast: endpoint falhou');
        return;
    }

    const data = await response.json();
    if (data.error) { showToast(data.error, 'error'); return; }

    // ✅ Busca Realizado YTD em paralelo (só na view forecast)
    if (state.viewType === 'forecast') {
        try {
            const respReal = await apiFetch('/api/forecast/global?view=realizado');
            if (respReal && respReal.ok) {
                const dataReal = await respReal.json();
                if (dataReal && dataReal.dados) {
                    const _MESES_ANO = ['JAN','FEV','MAR','ABR','MAI','JUN','JUL','AGO','SET','OUT','NOV','DEZ'];
                    const _mesAtualNome = _MESES_ANO[new Date().getMonth()];
                    const _colsReal = dataReal.colunas_meses || [];
                    // Meses encerrados = antes do mês atual
                    const _mesesEncerrados = _colsReal.filter(m => {
                        const idxM = _MESES_ANO.indexOf(m);
                        return idxM < new Date().getMonth();
                    });
                    let _totalRealYTD = 0;
                    dataReal.dados.forEach(row => {
                        _mesesEncerrados.forEach(mes => {
                            _totalRealYTD += parseValorSeguro(row[mes]) || 0;
                        });
                    });
                    window._realizadoYTD = _totalRealYTD;
                }
            }
        } catch(e) {
            console.warn('[Realizado YTD] falha:', e);
            window._realizadoYTD = null;
        }
    } else {
        window._realizadoYTD = null;
    }

    state.colunasMeses           = data.colunas_meses         || [];
    state.allForecastData        = data.dados                 || [];
    state.todosCads              = data.todos_cads             || [];
    state.todosClusters          = data.todos_clusters         || [];
    state.todasCategorias        = data.todas_categorias       || derivarUnicos('CATEGORIA');
    state.todasSubcategorias     = data.todas_subcategorias    || derivarUnicos('SUB CATEGORIA');
    state.todasContasContabeis   = data.todas_contas_contabeis || derivarUnicos('Conta contábil');
    state.todosOperadores        = data.todos_operadores       || [];

    if (typeof getRangeIndicesPorView === 'function' && state.colunasMeses.length > 0) {
        const [rStart, rEnd] = getRangeIndicesPorView(state.viewType, state.colunasMeses);
        state.filters.mesStart = rStart;
        state.filters.mesEnd   = rEnd;
    } else {
        state.filters.mesStart = 0;
        state.filters.mesEnd   = state.colunasMeses.length - 1;
    }

    inicializarFiltros();
    renderCockpit();
}

async function _montarDadosSapParaCockpit() {
    if (!window._sapDataCache) {
        try {
            const r = await apiFetch('/api/forecast-sap');
            if (!r || !r.ok) return;
            window._sapDataCache = await r.json();
        } catch(e) {
            console.warn('[SAP cockpit] falha:', e);
            return;
        }
    }

    const sap = window._sapDataCache;
    if (!sap || !sap.por_cad) return;

    const MESES_SAP = sap.meses || ['JUL','AGO','SET','OUT','NOV','DEZ'];

    // ✅ Salva mapa CAD→Cluster ANTES de sobrescrever allForecastData
    const cadParaCluster = {};
    state.allForecastData.forEach(r => {
        if (r.CAD && r.CLUSTER_SST) cadParaCluster[r.CAD] = r.CLUSTER_SST;
    });

    // ✅ Também busca dos clusters retornados pela API SAP
    if (sap.cad_cluster) {
        Object.entries(sap.cad_cluster).forEach(([cad, cl]) => {
            cadParaCluster[cad] = cl;
        });
    }

    const linhas = [];
    Object.entries(sap.por_cad).forEach(([cad, subs]) => {
        const cluster = cadParaCluster[cad] || '';
        Object.keys(subs).sort().forEach(sub => {
            const pair          = subs[sub];
            const forecastVals  = pair.Forecast    || {};
            const sapVals       = pair.SAP         || {};
            const aRealizarVals = pair.A_REALIZAR  || {};

            const totalF = MESES_SAP.reduce((s, m) => s + (Number(forecastVals[m])  || 0), 0);
            const totalS = MESES_SAP.reduce((s, m) => s + (Number(sapVals[m])        || 0), 0);
            const totalA = MESES_SAP.reduce((s, m) => s + (Number(aRealizarVals[m]) || 0), 0);
            // Δ = SAP Projetado - Forecast
            const varAbs = totalA - totalF;
            const varPct = totalF === 0 ? 0 : (varAbs / totalF) * 100;

            const base = { CAD: cad, CLUSTER_SST: cluster, 'SUB CATEGORIA': sub }; // ✅

            const linhaF = { ...base, CATEGORIA: `FORECAST ${sub}`, _tipo: 'Forecast',      _sub: sub, _variacao_pct: null,   _variacao_abs: null,   ACUMULADO: totalF };
            const linhaS = { ...base, CATEGORIA: `SAP ${sub} REALIZADO`,  _tipo: 'SAP',     _sub: sub, _variacao_pct: null,   _variacao_abs: null,   ACUMULADO: totalS };
            const linhaA = { ...base, CATEGORIA: `SAP ${sub} A REALIZAR`, _tipo: 'A_REALIZAR', _sub: sub, _variacao_pct: varPct, _variacao_abs: varAbs, ACUMULADO: totalA };

            MESES_SAP.forEach(m => {
                linhaF[m] = Number(forecastVals[m])  || 0;
                linhaS[m] = Number(sapVals[m])        || 0;
                linhaA[m] = Number(aRealizarVals[m]) || 0;
            });

            linhas.push(linhaF, linhaS, linhaA);
        });
    });

    state.colunasMeses         = MESES_SAP;
    state.allForecastData      = linhas;
    state.todosCads            = sap.cads || [];
    state.todosClusters        = [...new Set(linhas.map(r => r.CLUSTER_SST).filter(Boolean))].sort(); // ✅
    state.todasCategorias      = [...new Set(linhas.map(r => r.CATEGORIA))].sort();
    state.todasSubcategorias   = [...new Set(linhas.map(r => r['SUB CATEGORIA']))].sort();
    state.todasContasContabeis = [];
    state.todosOperadores      = [];
    state.filters.mesStart     = 0;
    state.filters.mesEnd       = MESES_SAP.length - 1;

    inicializarFiltros();
    renderCockpit();
}
