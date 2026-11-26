/* ==========================================================================
   APP.JS — Dashboard Supervisor / Gerente
   Requer: common.js carregado antes
   ========================================================================== */

// ==========================================
// STATE LOCAL DO DASHBOARD
// ==========================================
let state = {
    forecastData: [],
    orcamentoDetalhado: {},
    colunasMeses: [],
    cadsSwitcher: [],
    abaAtiva: '',
    mesAtualSistema: new Date().getMonth() + 1,
    selectedCAD: 'ALL',
    logs: [],
    notifications: [],
    gastosList: [],
    pendingUpdatePayload: null,
    isSubmitting: false,
    searchTerm: '',
    ultimaAtualizacaoOrcamento: null,
    // Orçamento + Realizado
    orcamentoPorCad: {},
    realizadoPorCad: {},
    anoOrcamento: null,
    // 🆕 Orçamento anual OFICIAL (linha "Total" da SHE)
    orcamentoAnualOficial: {},
    // Visão ativa: 'FORECAST' | 'REALIZADO' | 'ORCAMENTO'
    visaoAtiva: 'FORECAST',

    // 🆕 ATIVIDADE RECENTE
    atividadeRecente: [],
    atividadeLimit: 5,
    ultimaAtualizacao: {},

    // 📊 MODO DE COMPARAÇÃO
    modoComparacao: 'forecast', // forecast | forecast-vs-orcamento | forecast-vs-realizado | orcamento-vs-realizado
    forecastSapData: null, // {meses, cads, sub_categorias, por_cad}    
};

let trendChart = null;
let categoryChart = null;

const ORDEM_MESES = ['JAN', 'FEV', 'MAR', 'ABR', 'MAI', 'JUN',
                     'JUL', 'AGO', 'SET', 'OUT', 'NOV', 'DEZ'];


                     

// ==========================================================================
// 🇧🇷 PARSE E FORMATAÇÃO BR PURO — fonte única de verdade
// ==========================================================================

/**
 * Converte string/numero (formato BR) em float JS.
 * Regra: '.' = milhar (descartado), ',' = decimal.
 *
 * Exemplos:
 *   parseValorSeguro('1500')        → 1500
 *   parseValorSeguro('1.500')       → 1500
 *   parseValorSeguro('1.500,75')    → 1500.75
 *   parseValorSeguro('R$ 2.000,00') → 2000
 *   parseValorSeguro('')            → 0
 */
function parseValorSeguro(raw) {
    if (raw === null || raw === undefined || raw === '') return 0;

    // 🎯 NUMBER já vem do JS (Number nativo) — devolve direto
    if (typeof raw === 'number') return isFinite(raw) ? raw : 0;

    // 🇧🇷 STRING = formato BR puro:
    //   '.' = separador de milhar (sempre descartado)
    //   ',' = separador decimal
    let s = String(raw).trim();
    if (s === '') return 0;

    // Remove R$, espaços, etc
    s = s.replace(/[^\d.,\-]/g, '');
    if (s === '' || s === '-') return 0;

    // BR puro:
    //   1) Remove TODOS os pontos (são milhar)
    //   2) Vírgula vira ponto decimal
    s = s.replace(/\./g, '').replace(',', '.');

    const n = parseFloat(s);
    return isNaN(n) ? 0 : n;
}

window.parseValorSeguro = parseValorSeguro;

/**
 * Formata número como moeda BR: 1234.5 → '1.234,50'
 * (sem 'R$' — pode adicionar onde precisar)
 */
function formatBR(valor, casas = 2) {
    const n = Number(valor);
    if (isNaN(n)) return '0,00';
    return n.toLocaleString('pt-BR', {
        minimumFractionDigits: casas,
        maximumFractionDigits: casas,
    });
}

/**
 * Formata como R$ (com símbolo): 1234.5 → 'R$ 1.234,50'
 */
function formatBRL(valor) {
    return 'R$ ' + formatBR(valor);
}

// Exporta no window pra outras telas usarem (validador, common, etc)
window.parseValorSeguro = parseValorSeguro;
window.formatBR = formatBR;
window.formatBRL = formatBRL;

// ============================================================
// 🔓 HELPER — Determina se um mês está "passado" (não editável)
// ============================================================
function isMesPassado(nomeMes) {
    const hoje = new Date();
    const mesAtualReal = hoje.getMonth() + 1;
    const numeroDoMes = ORDEM_MESES.indexOf(nomeMes) + 1;
    if (numeroDoMes === 0) return false;
    return numeroDoMes < mesAtualReal;
}

// ==========================================
// BOOT
// ==========================================
window.addEventListener('DOMContentLoaded', async () => {
    const user = await checkSession();
    if (!user) return;

    connectSocket({
        onNotification: () => {
            fetchNotifications();
        }
    });

    await loadDashboard();

    // 📊 Inicializa modo de comparação (após dados carregados)
    initModoComparacao();
});

// ==========================================
// LOAD DASHBOARD
// ==========================================
async function loadDashboard() {
    await fetchForecastData();
    await fetchForecastSap();
    await fetchLogs();
    await fetchNotifications();
    await fetchGastosList();
    await fetchAtividadeRecente();
    await fetchUltimaAtualizacao();
    await fetchUltimaAtualizacaoOrcamento(); // 🆕
    safeRenderIcons();
}

// ==========================================
// 📊 FETCH FORECAST SAP
// ==========================================
async function fetchForecastSap() {
    try {
        const r = await apiFetch("/api/forecast-sap");
        if (!r || !r.ok) {
            state.forecastSapData = null;
            return;
        }
        state.forecastSapData = await r.json();
    } catch (e) {
        console.warn("[forecast-sap] falha:", e);
        state.forecastSapData = null;
    }
}

// ==========================================
// 🆕 ÚLTIMA ATUALIZAÇÃO DO ORÇAMENTO
// ==========================================
async function fetchUltimaAtualizacaoOrcamento() {
    try {
        const r = await apiFetch('/api/ultima_atualizacao_orcamento');
        if (!r || !r.ok) return;
        const data = await r.json();
        state.ultimaAtualizacaoOrcamento = data;
        window._ultimaAtualizacaoData = data;
        // Atualiza mês de corte global (usado no cockpit do validador)
        const _MESES_VALIDOS = ['JAN','FEV','MAR','ABR','MAI','JUN','JUL','AGO','SET','OUT','NOV','DEZ'];
        const _corte = (data.mes_corte_realizado || '').trim().toUpperCase();
        window._mesCortaRealizado = _MESES_VALIDOS.includes(_corte) ? _corte : '';
        renderUltimaAtualizacaoOrcamento(data);
    } catch (e) {
        console.warn('[ultima_atualizacao_orcamento]', e);
    }
}

function renderUltimaAtualizacaoOrcamento(data) {
    if (!data) return;
    const orc  = data.orcamento || '';
    const fc   = data.forecast  || '';
    const real = data.realizado || '';
    const sap  = data.sap       || '';

    // 1 — Seção orçamento
    const elOrc = document.getElementById('orcamento-ultima-atualizacao');
    if (elOrc) {
        elOrc.textContent = orc
            ? `Atualizado em: ${orc}`
            : 'Data não informada';
    }

    // 2 — Footer (muda conforme visão ativa)
    const textoFooter = {
        'FORECAST':  fc   ? `Forecast: ${fc}`   : '',
        'REALIZADO': real ? `Realizado: ${real}` : '',
        'ORCAMENTO': orc  ? `Orçamento: ${orc}`  : '',
        'SAP':       sap  ? `SAP: ${sap}`        : '',
    }[state.visaoAtiva] || (orc ? `Orçamento: ${orc}` : '');

    const elFooterTexto   = document.getElementById('footer-ultima-atualizacao-texto');
    const elFooterWrapper = document.getElementById('footer-ultima-atualizacao');
    if (elFooterTexto) elFooterTexto.textContent = textoFooter || '—';
    if (elFooterWrapper) {
        textoFooter
            ? elFooterWrapper.classList.remove('hidden')
            : elFooterWrapper.classList.add('hidden');
    }

    // 3 — Badges por visão
    const elBadges   = document.getElementById('ultima-atualizacao-badges');
    const elBadgeFc  = document.getElementById('badge-ult-forecast');
    const elBadgeOrc = document.getElementById('badge-ult-orcamento');
    const elBadgeRl  = document.getElementById('badge-ult-realizado');
    const elBadgeSap = document.getElementById('badge-ult-sap');

    if (elBadgeFc)  elBadgeFc.textContent  = fc   || '—';
    if (elBadgeOrc) elBadgeOrc.textContent = orc  || '—';
    if (elBadgeRl)  elBadgeRl.textContent  = real || '—';
    if (elBadgeSap) elBadgeSap.textContent = sap  || '—';

    if (elBadges && (fc || orc || real || sap)) elBadges.classList.remove('hidden');
}


// ==========================================
// FETCH FORECAST
// ==========================================
async function fetchForecastData() {
    const response = await apiFetch('/api/forecast');
    if (!response || !response.ok) return;

    const data = await response.json();
    if (data.error) {
        showToast(data.error, 'error');
        return;
    }

    state.colunasMeses = data.colunas_meses || [];
    state.forecastData = data.dados || [];
    state.orcamentoDetalhado = data.orcamento_detalhado || {};
    state.cadsSwitcher = data.cads_switcher || [];
    state.abaAtiva = data.aba_ativa || '';
    state.mesAtualSistema = data.mes_atual_sistema || (new Date().getMonth() + 1);

    state.orcamentoPorCad = data.orcamento_por_cad || {};
    state.realizadoPorCad = data.realizado_por_cad || {};
    state.anoOrcamento = data.ano_orcamento || null;
    state.orcamentoAnualOficial = data.orcamento_anual_oficial || {};

    populateCADSwitcher();
    setVisao('FORECAST');

    debugKPIsOrcamento();
}

// ==========================================
// 🆕 ATIVIDADE RECENTE
// ==========================================
async function fetchAtividadeRecente() {
    const limit = state.atividadeLimit || 5;
    const response = await apiFetch(`/api/atividade_recente?limit=${limit}`);
    if (!response || !response.ok) {
        state.atividadeRecente = [];
        renderAtividadeRecente();
        return;
    }
    const data = await response.json();
    state.atividadeRecente = Array.isArray(data) ? data : [];
    renderAtividadeRecente();
}

async function fetchUltimaAtualizacao() {
    const response = await apiFetch('/api/ultima_atualizacao');
    if (!response || !response.ok) {
        state.ultimaAtualizacao = {};
        return;
    }
    const data = await response.json();
    state.ultimaAtualizacao = data || {};
}

function setAtividadeLimit(novoLimit) {
    state.atividadeLimit = parseInt(novoLimit) || 5;
    fetchAtividadeRecente();
}

function populateCADSwitcher() {
    const switcher = document.getElementById('cad-switcher');
    if (!switcher) return;

    const previous = switcher.value || 'ALL';
    switcher.innerHTML = '<option value="ALL">Todos os meus CADs</option>';

    state.cadsSwitcher.forEach(cad => {
        const opt = document.createElement('option');
        opt.value = cad;
        opt.textContent = cad;
        switcher.appendChild(opt);
    });

    if (state.cadsSwitcher.includes(previous)) {
        switcher.value = previous;
    } else {
        switcher.value = 'ALL';
    }
    state.selectedCAD = switcher.value;
}

function handleCADChange() {
    const switcher = document.getElementById('cad-switcher');
    if (switcher) state.selectedCAD = switcher.value;
    updateUI();
}

// ==========================================
// SELETOR DE VISÃO
// ==========================================
function setVisao(visao) {
    state.visaoAtiva = visao;

    ['FORECAST', 'REALIZADO', 'ORCAMENTO', 'SAP'].forEach(v => {
        const btn = document.getElementById(`btn-visao-${v.toLowerCase()}`);
        if (!btn) return;
        if (v === visao) {
            btn.classList.add('bg-indigo-600', 'text-white');
            btn.classList.remove('bg-slate-100', 'dark:bg-slate-800', 'text-slate-600', 'dark:text-slate-400');
        } else {
            btn.classList.remove('bg-indigo-600', 'text-white');
            btn.classList.add('bg-slate-100', 'dark:bg-slate-800','text-slate-600', 'dark:text-slate-400');
        }
    });

    const contextText = document.getElementById('visao-context-text');
    if (contextText) {
        const msg = {
            'FORECAST':  'Projeção atual · editável',
            'REALIZADO': 'Gastos consolidados · somente leitura',
            'ORCAMENTO': 'Teto da controladoria · somente leitura',
            'SAP':       'Forecast SAP · comparativo H2 · somente leitura'
        }[visao] || '';
        contextText.textContent = msg;
    }

    // 🆕 Rebate o footer de última atualização conforme visão
    if (window._ultimaAtualizacaoData) {
        renderUltimaAtualizacaoOrcamento(window._ultimaAtualizacaoData);
    }

    updateUI();
}

const handleSearchDebounced = debounce(() => {
    const inp = document.getElementById('search-input');
    state.searchTerm = inp ? inp.value : '';
    updateUI();
}, 250);
function handleSearch() { handleSearchDebounced(); }

// ==========================================
// SELEÇÃO DE DADOS POR VISÃO
// ==========================================
function obterDadosFiltrados() {

    if (state.visaoAtiva === 'SAP') {
        return obterDadosForecastSap();
    }

    if (state.visaoAtiva === 'ORCAMENTO') {
        return obterDadosOrcamentoDetalhado();
    }

    if (state.visaoAtiva === 'REALIZADO') {
        return obterDadosRealizado();
    }

    let data = state.forecastData;

    const cadAtivo = state.selectedCAD;
    if (cadAtivo && cadAtivo !== 'ALL') {
        const cadsExpandidos = String(cadAtivo).split('|').map(s => s.trim()).filter(Boolean);
        data = data.filter(r => cadsExpandidos.includes(String(r['CAD'] || '').trim()));
    } else if (cadAtivo === 'ALL') {
        data = data.filter(r => state.cadsSwitcher.includes(String(r['CAD'] || '').trim()));
    }

    if (state.searchTerm) {
        const termo = state.searchTerm.toLowerCase();
        data = data.filter(r => Object.values(r).some(v => String(v).toLowerCase().includes(termo)));
    }

    return data;
}

function obterDadosOrcamentoDetalhado() {
    const cadAtivo = state.selectedCAD;
    let cadsParaMostrar = [];

    if (cadAtivo === 'ALL') {
        cadsParaMostrar = state.cadsSwitcher.flatMap(c =>
            String(c).split('|').map(s => s.trim()).filter(Boolean)
        );
    } else if (cadAtivo) {
        cadsParaMostrar = String(cadAtivo).split('|').map(s => s.trim()).filter(Boolean);
    }

    const linhas = [];
    cadsParaMostrar.forEach(cad => {
        const cadData = state.orcamentoDetalhado[cad];
        if (!cadData) return;

        Object.entries(cadData).forEach(([categoria, valores]) => {
            const linha = {
                'CAD': cad,
                'CATEGORIA': categoria,
                'SUB CATEGORIA': '',
            };
            ORDEM_MESES.forEach(mes => {
                linha[mes] = valores[mes] || 0;
            });
            // 🎯 ACUMULADO vem PRONTO da planilha (coluna BE = FY2026)
            linha['ACUMULADO_OFICIAL'] = valores['ACUMULADO'] || 0;
            linhas.push(linha);
        });
    });

    if (state.searchTerm) {
        const termo = state.searchTerm.toLowerCase();
        return linhas.filter(r => Object.values(r).some(v => String(v).toLowerCase().includes(termo)));
    }
    return linhas;
}

// ==========================================
// 📊 OBTER DADOS FORECAST SAP
// ==========================================
function obterDadosForecastSap() {
    const sap = state.forecastSapData;
    if (!sap || !sap.por_cad) return [];

    const cadAtivo = state.selectedCAD;
    let cadsParaMostrar = [];
    if (cadAtivo === 'ALL') {
        cadsParaMostrar = sap.cads;
    } else if (cadAtivo) {
        cadsParaMostrar = String(cadAtivo).split('|').map(s => s.trim()).filter(Boolean);
    }

    const linhas = [];
    cadsParaMostrar.forEach(cad => {
        const subs = sap.por_cad[cad];
        if (!subs) return;

        Object.keys(subs).sort().forEach(sub => {
            const pair = subs[sub];
            const forecastVals  = pair.Forecast   || {};
            const sapVals       = pair.SAP        || {};
            const aRealizarVals = pair.A_REALIZAR  || {};

            // 3 linhas por sub-categoria — títulos exatos da planilha
            const linhaForecast  = { CAD: cad, CATEGORIA: `FORECAST ${sub}`,      'SUB CATEGORIA': sub, _tipo: 'Forecast',   _sub: sub };
            const linhaSap       = { CAD: cad, CATEGORIA: `SAP ${sub} REALIZADO`,  'SUB CATEGORIA': sub, _tipo: 'SAP',        _sub: sub };
            const linhaARealizar = { CAD: cad, CATEGORIA: `SAP ${sub} A REALIZAR`, 'SUB CATEGORIA': sub, _tipo: 'A_REALIZAR', _sub: sub };

            let totalForecast = 0, totalSap = 0, totalARealizar = 0;

            sap.meses.forEach(mes => {
                const vF = Number(forecastVals[mes])  || 0;
                const vS = Number(sapVals[mes])        || 0;
                const vA = Number(aRealizarVals[mes])  || 0;

                linhaForecast[mes]  = vF;
                linhaSap[mes]       = vS;
                linhaARealizar[mes] = vA;

                totalForecast  += vF;
                totalSap       += vS;
                totalARealizar += vA;
            });

            // Δ = SAP Projetado (A_REALIZAR) - Forecast
            const variacaoAbs = totalARealizar - totalForecast;
            const variacaoPct = totalForecast === 0 ? 0 : (variacaoAbs / totalForecast) * 100;

            linhaForecast['ACUMULADO_OFICIAL']  = totalForecast;
            linhaSap['ACUMULADO_OFICIAL']        = totalSap;
            linhaARealizar['ACUMULADO_OFICIAL']  = totalARealizar;

            // Variação só aparece na linha SAP REALIZADO
            // Delta aparece na linha SAP Projetado (A_REALIZAR)
            linhaSap['_variacao_pct']        = null;
            linhaSap['_variacao_abs']        = null;
            linhaForecast['_variacao_pct']   = null;
            linhaForecast['_variacao_abs']   = null;
            linhaARealizar['_variacao_pct']  = variacaoPct;
            linhaARealizar['_variacao_abs']  = variacaoAbs;

            linhas.push(linhaForecast);
            linhas.push(linhaSap);
            linhas.push(linhaARealizar);
        });
    });

    return linhas;
}

function obterDadosRealizado() {
    const cadAtivo = state.selectedCAD;
    let cadsParaMostrar = [];

    if (cadAtivo === 'ALL') {
        cadsParaMostrar = state.cadsSwitcher.flatMap(c =>
            String(c).split('|').map(s => s.trim()).filter(Boolean)
        );
    } else if (cadAtivo) {
        cadsParaMostrar = String(cadAtivo).split('|').map(s => s.trim()).filter(Boolean);
    }

    const linhas = [];
    cadsParaMostrar.forEach(cad => {
        const cadData = state.realizadoPorCad[cad];
        if (!cadData) return;

        Object.entries(cadData).forEach(([categoria, valores]) => {
            const linha = {
                'CAD': cad,
                'CATEGORIA': categoria,
                'SUB CATEGORIA': '',
            };
            ORDEM_MESES.forEach(mes => {
                linha[mes] = valores[mes] || 0;
            });
            linhas.push(linha);
        });
    });

    if (state.searchTerm) {
        const termo = state.searchTerm.toLowerCase();
        return linhas.filter(r => Object.values(r).some(v => String(v).toLowerCase().includes(termo)));
    }
    return linhas;
}

function obterMesesFiltrados() {
    if (state.visaoAtiva === 'FORECAST') {
        // Forecast: mês ATUAL em diante (passados só no Realizado)
        const mesAtualIdx = new Date().getMonth();
        const futuros = ORDEM_MESES.slice(mesAtualIdx);
        if (Array.isArray(state.colunasMeses) && state.colunasMeses.length > 0) {
            return futuros.filter(m => state.colunasMeses.includes(m));
        }
        return futuros;
    }
    if (state.visaoAtiva === 'ORCAMENTO') {
        return [...ORDEM_MESES];
    }
    if (state.visaoAtiva === 'REALIZADO') {
        const mesAtualReal = new Date().getMonth() + 1;
        return ORDEM_MESES.slice(0, mesAtualReal - 1);
    }
    if (state.visaoAtiva === 'SAP') {
        // Forecast SAP tem só H2: JUL até DEZ
        return ['JUL', 'AGO', 'SET', 'OUT', 'NOV', 'DEZ'];
    }
    return state.colunasMeses;
}

// ==========================================
// 🆕 ORÇAMENTO ANUAL OFICIAL — Helper
// ==========================================
function obterOrcamentoAnualOficial(cadString) {
    const oficial = state.orcamentoAnualOficial || {};

    let cadsParaSomar = [];
    if (!cadString || cadString === 'ALL') {
        cadsParaSomar = state.cadsSwitcher.flatMap(c =>
            String(c).split('|').map(s => s.trim()).filter(Boolean)
        );
    } else {
        cadsParaSomar = String(cadString).split('|').map(s => s.trim()).filter(Boolean);
    }

    let total = 0;
    const encontrados = [];
    const naoEncontrados = [];

    cadsParaSomar.forEach(cad => {
        if (oficial[cad] !== undefined && oficial[cad] !== null) {
            total += parseValorSeguro(oficial[cad]);
            encontrados.push(cad);
        } else {
            naoEncontrados.push(cad);
        }
    });

    return { temOficial: encontrados.length > 0, total, encontrados, naoEncontrados };
}

// ==========================================
// ORÇAMENTO + REALIZADO — KPIs
// ==========================================
function calcularKPIsOrcamento(cad) {
    if (!cad || cad === 'ALL') {
        return { temOrcamento: false, motivo: 'CAD não selecionado' };
    }

    const orc = state.orcamentoPorCad[cad];
    if (!orc || Object.keys(orc).length === 0) {
        return { temOrcamento: false, motivo: 'Sem orçamento definido para este CAD' };
    }

    const real = state.realizadoPorCad[cad] || {};

    const mesAtualReal = new Date().getMonth() + 1;
    const mesesFechados = ORDEM_MESES.slice(0, mesAtualReal - 1);

    const oficial = obterOrcamentoAnualOficial(cad);
    let totalOrcamentoAno = 0;

    if (oficial.temOficial) {
        totalOrcamentoAno = oficial.total;
    } else {
        Object.values(orc).forEach(meses => {
            ORDEM_MESES.forEach(mes => {
                totalOrcamentoAno += parseValorSeguro(meses[mes]);
            });
        });
    }

    let totalOrcamentoMesesFechados = 0;
    Object.values(orc).forEach(meses => {
        mesesFechados.forEach(mes => {
            totalOrcamentoMesesFechados += parseValorSeguro(meses[mes]);
        });
    });

    let totalRealizadoFechados = 0;
    Object.values(real).forEach(meses => {
        mesesFechados.forEach(mes => {
            totalRealizadoFechados += parseValorSeguro(meses[mes]);
        });
    });

    const aderencia = totalOrcamentoMesesFechados > 0
        ? (totalRealizadoFechados / totalOrcamentoMesesFechados) * 100
        : 0;

    return {
        temOrcamento: true,
        cad,
        ano: state.anoOrcamento,
        totalOrcamentoAno,
        totalOrcamentoMesesFechados,
        totalRealizadoFechados,
        aderencia,
        mesesFechados,
        mesAtual: mesAtualReal,
        usouOficial: oficial.temOficial
    };
}

function calcularKPIsOrcamentoAgregado(cads) {
    let totalOrcamentoMesesFechados = 0;
    let totalRealizadoFechados = 0;
    let temAlgumOrcamento = false;
    let mesesFechados = [];

    cads.forEach(cad => {
        const k = calcularKPIsOrcamento(cad);
        if (k.temOrcamento) {
            temAlgumOrcamento = true;
            totalOrcamentoMesesFechados += k.totalOrcamentoMesesFechados;
            totalRealizadoFechados += k.totalRealizadoFechados;
            mesesFechados = k.mesesFechados;
        }
    });

    if (!temAlgumOrcamento) {
        return { temOrcamento: false, motivo: 'Nenhum CAD com orçamento' };
    }

    const oficial = obterOrcamentoAnualOficial('ALL');
    const totalOrcamentoAno = oficial.temOficial ? oficial.total : 0;

    const aderencia = totalOrcamentoMesesFechados > 0
        ? (totalRealizadoFechados / totalOrcamentoMesesFechados) * 100
        : 0;

    return {
        temOrcamento: true,
        cad: 'ALL',
        ano: state.anoOrcamento,
        totalOrcamentoAno,
        totalOrcamentoMesesFechados,
        totalRealizadoFechados,
        aderencia,
        mesesFechados,
        mesAtual: new Date().getMonth() + 1,
        usouOficial: oficial.temOficial
    };
}

function debugKPIsOrcamento() {
    console.group('🆕 [DEBUG] Orçamento + Realizado');
    console.log('Ano do orçamento:', state.anoOrcamento);
    console.log('CADs com orçamento mensal:', Object.keys(state.orcamentoPorCad));
    console.log('CADs com orçamento anual oficial:', Object.keys(state.orcamentoAnualOficial));
    console.log('CADs com orçamento detalhado (SHE):', Object.keys(state.orcamentoDetalhado));
    console.log('CADs com realizado:', Object.keys(state.realizadoPorCad));

    state.cadsSwitcher.forEach(cad => {
        const kpis = calcularKPIsOrcamento(cad);
        const oficial = obterOrcamentoAnualOficial(cad);
        console.log(`📊 ${cad}:`, kpis, '| Oficial:', oficial);
    });

    console.groupEnd();
}

// ==========================================
// RENDERIZAÇÃO DOS KPIs DE ORÇAMENTO
// ==========================================
function renderOrcamentoKPIs() {
    const section = document.getElementById('orcamento-section');
    const cardsEl = document.getElementById('orcamento-cards');
    const emptyEl = document.getElementById('orcamento-empty');
    const subtitleEl = document.getElementById('orcamento-subtitle');
    const contextEl = document.getElementById('orcamento-context');
    const anoBadgeEl = document.getElementById('orcamento-ano-badge');
    const emptyMsgEl = document.getElementById('orcamento-empty-msg');

    if (!section) return;

    if (anoBadgeEl && state.anoOrcamento) {
        anoBadgeEl.textContent = String(state.anoOrcamento);
    }

    let kpis;
    let labelContexto;

    if (state.selectedCAD === 'ALL') {
        kpis = calcularKPIsOrcamentoAgregado(state.cadsSwitcher);
        labelContexto = `${state.cadsSwitcher.length} CADs · Consolidado`;
        if (subtitleEl) subtitleEl.textContent = `Visão consolidada de ${state.cadsSwitcher.length} CADs`;
    } else {
        kpis = calcularKPIsOrcamento(state.selectedCAD);
        labelContexto = `CAD ${state.selectedCAD}`;
        if (subtitleEl) subtitleEl.textContent = `Referência da controladoria`;
    }

    if (contextEl) contextEl.textContent = labelContexto;

    if (!kpis.temOrcamento) {
        if (cardsEl) cardsEl.classList.add('hidden');
        if (emptyEl) emptyEl.classList.remove('hidden');
        if (emptyMsgEl) {
            emptyMsgEl.textContent = state.selectedCAD === 'ALL'
                ? 'Nenhum dos seus CADs tem orçamento publicado ainda.'
                : `Os KPIs ficam disponíveis assim que a controladoria publicar o orçamento do CAD ${state.selectedCAD}.`;
        }
        safeRenderIcons();
        return;
    }

    if (cardsEl) cardsEl.classList.remove('hidden');
    if (emptyEl) emptyEl.classList.add('hidden');

    setText('orc-anual', formatCurrency(kpis.totalOrcamentoAno));

    setText('orc-realizado', formatCurrency(kpis.totalRealizadoFechados));
    // 🆕 Bug "mêses" → "meses" CORRIGIDO
    setText('orc-realizado-meses', `de ${formatCurrency(kpis.totalOrcamentoMesesFechados)} previsto (${kpis.mesesFechados.length} ${kpis.mesesFechados.length !== 1 ? 'meses' : 'mês'})`);

    // 🆕 Card de aderência foi REMOVIDO do HTML — não tenta mais atualizar
    safeRenderIcons();
}

function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
}

// ==========================================
// UI MASTER UPDATE
// ==========================================
function updateUI() {
    const dataFiltrada = obterDadosFiltrados();
    const mesesFiltrados = obterMesesFiltrados();
    updateSummary(dataFiltrada, mesesFiltrados);
    renderTable(dataFiltrada, mesesFiltrados);
    renderCharts(dataFiltrada, mesesFiltrados);
    renderOrcamentoKPIs();
    safeRenderIcons();
    renderCardComparacao();
}

function updateSummary(dataList, mesesFiltrados) {
    let grandTotal = 0;

    // 🆕 Na visão ORÇAMENTO usa o ACUMULADO_OFICIAL (sem somar)
    if (state.visaoAtiva === 'ORCAMENTO') {
        dataList.forEach(row => {
            grandTotal += parseValorSeguro(row['ACUMULADO_OFICIAL']);
        });
    } else if (state.visaoAtiva === 'SAP') {
        // Na visão SAP só soma as linhas "SAP" (evita contar 2x com Forecast)
        dataList.forEach(row => {
            if (row._tipo === 'SAP') {
                mesesFiltrados.forEach(mes => {
                    grandTotal += parseValorSeguro(row[mes]) || 0;
                });
            }
        });
    } else {
        dataList.forEach(row => {
            mesesFiltrados.forEach(mes => {
                grandTotal += parseValorSeguro(row[mes]) || 0;
            });
        });
    }

    const monthlyAvg = mesesFiltrados.length > 0 ? grandTotal / mesesFiltrados.length : 0;

    // 🆕 Labels dinâmicos por visão
    const LABELS_POR_VISAO = {
        'FORECAST':  { titulo: 'Total Anual · Forecast',  subtitulo: 'Projeção do operador (Forecast)' },
        'REALIZADO': { titulo: 'Total YTD · Realizado',   subtitulo: `Gasto real (${mesesFiltrados.length} ${mesesFiltrados.length !== 1 ? 'meses' : 'mês'} fechado${mesesFiltrados.length !== 1 ? 's' : ''})` },
        'ORCAMENTO': { titulo: 'Total Anual · Orçamento', subtitulo: 'Teto da controladoria' },
        'SAP':       { titulo: 'Total H2 · SAP',          subtitulo: 'Realizado no SAP (JUL a DEZ)' }
    };
    const labels = LABELS_POR_VISAO[state.visaoAtiva] || LABELS_POR_VISAO['FORECAST'];

    const annualEl = document.getElementById('card-annual-total');
    const annualLabelEl = document.getElementById('card-annual-label');
    const annualSubtitleEl = document.getElementById('card-annual-subtitle');
    const avgEl = document.getElementById('card-monthly-avg');
    const linhasEl = document.getElementById('card-linhas-count');

    if (annualEl) annualEl.textContent = formatCurrency(grandTotal);
    if (annualLabelEl) annualLabelEl.textContent = labels.titulo;
    if (annualSubtitleEl) annualSubtitleEl.textContent = labels.subtitulo;
    if (avgEl) avgEl.textContent = formatCurrency(monthlyAvg);
    if (linhasEl) linhasEl.textContent = String(dataList.length);
}

// ==========================================
// TABELA
// ==========================================
function renderTable(dataList, mesesFiltrados) {
    const thead = document.getElementById('forecast-table-headers');
    const tbody = document.getElementById('forecast-table-body');
    if (!thead || !tbody) return;

    const labelPrimeiraColuna = state.visaoAtiva === 'FORECAST'
        ? 'CAD · Categoria · Sub'
        : state.visaoAtiva === 'SAP'
            ? 'CAD · Tipo'
            : 'CAD · Categoria';

    let headerHTML = `<tr class="bg-slate-50 dark:bg-slate-800/40 text-slate-500 dark:text-slate-400 text-xs font-semibold uppercase border-bborder-slate-100 dark:border-slate-800">`;
    headerHTML += `<th class="py-4 px-6 brand-table-ident">${labelPrimeiraColuna}</th>`;
    mesesFiltrados.forEach(mes => {
        headerHTML += `<th class="py-4 px-6 text-right brand-table-val">${escapeHTML(mes)}</th>`;
    });
    headerHTML += `<th class="py-4 px-6 text-right brand-table-val">Acumulado</th>`;
    if (state.visaoAtiva !== 'SAP') {
        headerHTML += `<th class="py-4 px-6 text-center brand-table-val">Ação</th>`;
    } else {
        headerHTML += `<th class="py-4 px-6 text-center brand-table-val">Δ vs Forecast</th>`;
    }
    headerHTML += `</tr>`;
    thead.innerHTML = headerHTML;

    tbody.innerHTML = '';

    if (dataList.length === 0) {
        const colspan = mesesFiltrados.length + 3;
        tbody.innerHTML = `
            <tr>
                <td colspan="${colspan}" class="text-center py-10 text-slate-500 font-bold text-sm">
                    Nenhum registro encontrado com os filtros atuais.
                </td>
            </tr>`;
        return;
    }

    const podeEditar = window.AppCommon.currentUser && window.AppCommon.currentUser.nivel !== 'Gerente';

    dataList.forEach(row => {
        const cad = String(row['CAD'] || '').trim();
        const categoria = String(row['CATEGORIA'] || '').trim();
        const subCategoria = String(row['SUB CATEGORIA'] || '').trim();

        // 🎯 ACUMULADO:
        //   - Visão ORÇAMENTO → vem PRONTO da planilha (coluna BE = FY2026), zero soma
        //   - Outras visões → soma os meses (como antes)
        let acumuladoExibir;
        if (state.visaoAtiva === 'ORCAMENTO' && row['ACUMULADO_OFICIAL'] !== undefined) {
            acumuladoExibir = parseValorSeguro(row['ACUMULADO_OFICIAL']);
        } else if (state.visaoAtiva === 'SAP' && row['ACUMULADO_OFICIAL'] !== undefined) {
            acumuladoExibir = parseValorSeguro(row['ACUMULADO_OFICIAL']);
        } else {
            let rowSum = 0;
            mesesFiltrados.forEach(mes => rowSum += parseValorSeguro(row[mes]) || 0);
            acumuladoExibir = rowSum;
        }

        const tr = document.createElement('tr');
        tr.className = "hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors border-b border-slate-150 dark:border-slate-800";

        // 🆕 Destaque visual para linhas SAP
        const ehSap = state.visaoAtiva === 'SAP';
        const ehLinhaSap       = ehSap && row._tipo === 'SAP';
const ehLinhaForecast  = ehSap && row._tipo === 'Forecast';
const ehLinhaARealizar = ehSap && row._tipo === 'A_REALIZAR';

        if (ehLinhaSap) {
            tr.className += ' bg-slate-50/60 dark:bg-slate-800/20';
        }

        const mostrarSub = state.visaoAtiva === 'FORECAST' && subCategoria;
        // 🆕 Busca última atualização desta linha (CAD | Categoria_Sub)
        const chaveCatSub = subCategoria ? `${categoria} | ${subCategoria}` : categoria;
        const chaveLog = `${cad}|${chaveCatSub}`;
        const ultEdit = state.ultimaAtualizacao[chaveLog];
        const mostrarUltEdit = state.visaoAtiva === 'FORECAST' && ultEdit;

        // 🆕 Coluna identificadora — layout especial pra SAP
        let identCol = '';
        if (ehSap) {
    const badgeTipo = ehLinhaSap
        ? '<span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-black uppercase bg-purple-100 dark:bg-purple-900/40 text-purple-700 dark:text-purple-300">SAP REALIZADO </span>'
        : ehLinhaARealizar
            ? '<span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-black uppercase bg-amber-100 dark:bg-amber-900/40 text-amber-700 dark:text-amber-300">SAP A REALIZAR </span>'
            : '<span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-black uppercase bg-blue-100 dark:bg-blue-900/40 text-blue-700 dark:text-blue-300">FORECAST </span>';
            identCol = `
                <td class="py-4 px-6 brand-table-ident">
                    ${ehLinhaForecast ? `<div class="font-extrabold text-brand-blue dark:text-white">${escapeHTML(cad)}</div>` : `<div class="opacity-0 select-none pointer-events-none">${escapeHTML(cad)}</div>`}
                    <div class="flex items-center gap-2 mt-0.5">
                        ${badgeTipo}
                        <span class="text-xs text-slate-600 dark:text-slate-300 font-semibold">${escapeHTML(row._sub || '')}</span>
                    </div>
                </td>
            `;
        } else {
            identCol = `
                <td class="py-4 px-6 brand-table-ident">
                    <div class="font-extrabold text-brand-blue dark:text-white">${escapeHTML(cad)}</div>
                    <div class="text-xs text-slate-500 mt-0.5">${escapeHTML(categoria)}</div>
                    ${mostrarSub ? `<div class="text-[10px] text-slate-400 italic">${escapeHTML(subCategoria)}</div>` : ''}
                    ${mostrarUltEdit ? `
                        <div class="text-[10px] text-slate-400 mt-1 flex items-center gap-1">
                            <i data-lucide="clock" class="w-3 h-3"></i>
                            <span>${escapeHTML(formatarDataRelativa(ultEdit.data_hora))} · ${escapeHTML(simplificarNomeOperador(ultEdit.operador))}</span>
                        </div>
                    ` : ''}
                </td>
            `;
        }
        let rowHTML = identCol;

        mesesFiltrados.forEach(mes => {
            const val = parseValorSeguro(row[mes]) || 0;
            const classeMes = ehLinhaSap
                ? 'py-4 px-6 text-right font-semibold brand-table-val text-purple-700 dark:text-purple-300'
                : 'py-4 px-6 text-right font-semibold brand-table-val';
            rowHTML += `<td class="${classeMes}">${formatNumber(val)}</td>`;
        });

        // Coluna Acumulado — cor diferente pra SAP
        const classeAcum = ehLinhaSap
            ? 'py-4 px-6 text-right font-black brand-table-val text-purple-700 dark:text-purple-300'
            : 'py-4 px-6 text-right font-black brand-table-val text-indigo-600 dark:text-indigo-400';
        rowHTML += `<td class="${classeAcum}">${formatNumber(acumuladoExibir)}</td>`;

        

        // 🆕 Coluna Δ vs Forecast (só na visão SAP)
        if (ehSap) {
            if (ehLinhaARealizar) {
                const pct = Number(row._variacao_pct) || 0;
                const abs = Number(row._variacao_abs) || 0;
                let corFaixa = 'verde';
                const absPct = Math.abs(pct);
                if (absPct > 10) corFaixa = 'vermelho';
                else if (absPct > 3) corFaixa = 'amarelo';

                const corBg = {
                    verde: 'bg-emerald-100 dark:bg-emerald-900/40 text-emerald-700 dark:text-emerald-300',
                    amarelo: 'bg-amber-100 dark:bg-amber-900/40 text-amber-700 dark:text-amber-300',
                    vermelho: 'bg-red-100 dark:bg-red-900/40 text-red-700 dark:text-red-300',
                }[corFaixa];

                const seta = pct > 0 ? '▲' : (pct < 0 ? '▼' : '•');
                const sinal = pct >= 0 ? '+' : '';

                rowHTML += `
                    <td class="py-4 px-6 text-center">
                        <div class="inline-flex flex-col items-center gap-0.5">
                            <span class="inline-flex items-center gap-1 px-2 py-1 rounded-lg font-black text-xs ${corBg}">
                                ${seta} ${sinal}${pct.toFixed(2)}%
                            </span>
                            <span class="text-[9px] text-slate-400">${sinal}${formatNumber(abs)}</span>
                        </div>
                    </td>
                `;
            } else {
                // Linha Forecast na SAP — vazia (a variação aparece na linha SAP abaixo)
                rowHTML += `<td class="py-4 px-6 text-center text-slate-300 dark:text-slate-600">—</td>`;
            }

            tr.innerHTML = rowHTML;
            tbody.appendChild(tr);
            return; // pula o bloco de ações abaixo
        }

        const podeEditarLinha = podeEditar && state.visaoAtiva ==='FORECAST';
        if (podeEditarLinha) {
            rowHTML += `
                <td class="py-4 px-6 text-center">
                    <button class="btn-edit-row p-2 rounded-lg hover:bg-indigo-100 dark:hover:bg-indigo-900/40 text-indigo-600 dark:text-indigo-400"
                            data-cad="${escapeHTML(cad)}"
                            data-categoria="${escapeHTML(categoria)}"
                            data-sub="${escapeHTML(subCategoria)}"
                            title="Editar">
                        <i data-lucide="edit-3" class="w-4 h-4 pointer-events-none"></i>
                    </button>
                </td>`;
        } else {
            rowHTML += `<td class="py-4 px-6 text-center text-slate-400 text-xs">Apenas leitura</td>`;
        }

        tr.innerHTML = rowHTML;
        tbody.appendChild(tr);
    });

    tbody.querySelectorAll('.btn-edit-row').forEach(btn => {
        btn.addEventListener('click', () => {
            openModal(btn.dataset.cad, btn.dataset.categoria, btn.dataset.sub);
        });
    });
}

// ==========================================
// CHARTS
// ==========================================
function renderCharts(dataList, mesesFiltrados) {
    if (typeof Chart === 'undefined') {
        console.warn("Chart.js não disponível.");
        return;
    }
    renderTrendChart(dataList, mesesFiltrados);
    renderCategoryChart(dataList, mesesFiltrados);
}

// ==========================================
// 📊 ANÁLISE COMPARATIVA
// ==========================================

/**
 * Retorna os meses relevantes para o modo de comparação selecionado.
 */
function obterMesesParaModo(modo) {
    const mesAtualIdx = new Date().getMonth(); // 0-11

    switch (modo) {
        case 'forecast':
            // Só futuros (do mês atual em diante)
            return ORDEM_MESES.slice(mesAtualIdx);

        case 'forecast-vs-orcamento':
            // FY inteiro
            return [...ORDEM_MESES];

        case 'forecast-vs-realizado':
        case 'orcamento-vs-realizado':
            // Só passados (jan até mês anterior)
            return ORDEM_MESES.slice(0, mesAtualIdx);

        default:
            return [...ORDEM_MESES];
    }
}

/**
 * Retorna { totalPorMes: {jan:0, fev:0...}, totalGeral } para uma fonte.
 * fonte: 'forecast' | 'orcamento' | 'realizado'
 */
function obterTotaisPorFonte(fonte, meses) {
    const cadAtivo = state.selectedCAD;
    let cadsParaMostrar = [];

    if (cadAtivo === 'ALL') {
        cadsParaMostrar = state.cadsSwitcher.flatMap(c =>
            String(c).split('|').map(s => s.trim()).filter(Boolean)
        );
    } else if (cadAtivo) {
        cadsParaMostrar = String(cadAtivo).split('|').map(s => s.trim()).filter(Boolean);
    }

    const totalPorMes = {};
    meses.forEach(m => { totalPorMes[m] = 0; });
    const porCategoria = {};

    if (fonte === 'forecast') {
        state.forecastData.forEach(row => {
            const cad = String(row['CAD'] || '').trim();
            if (cadAtivo !== 'ALL' && !cadsParaMostrar.includes(cad)) return;
            const cat = String(row['CATEGORIA'] || 'Sem Categoria').trim() || 'Sem Categoria';
            meses.forEach(mes => {
                const v = parseValorSeguro(row[mes]) || 0;
                totalPorMes[mes] += v;
                porCategoria[cat] = (porCategoria[cat] || 0) + v;
            });
        });
    } else if (fonte === 'orcamento') {
        cadsParaMostrar.forEach(cad => {
            const cadData = state.orcamentoDetalhado[cad];
            if (!cadData) return;
            Object.entries(cadData).forEach(([cat, valores]) => {
                meses.forEach(mes => {
                    const v = Number(valores[mes]) || 0;
                    totalPorMes[mes] += v;
                    porCategoria[cat] = (porCategoria[cat] || 0) + v;
                });
            });
        });
    } else if (fonte === 'realizado') {
        cadsParaMostrar.forEach(cad => {
            const cadData = state.realizadoPorCad[cad];
            if (!cadData) return;
            Object.entries(cadData).forEach(([cat, valores]) => {
                meses.forEach(mes => {
                    const v = Number(valores[mes]) || 0;
                    totalPorMes[mes] += v;
                    porCategoria[cat] = (porCategoria[cat] || 0) + v;
                });
            });
        });
    }

    const totalGeral = Object.values(totalPorMes).reduce((s, v) => s + v, 0);
    return { totalPorMes, totalGeral, porCategoria };
}

/**
 * Retorna { fonteA, fonteB, labelA, labelB, corA, corB } para o modo atual.
 * fonteA/B: 'forecast' | 'orcamento' | 'realizado' | null
 */
function obterConfigModoComparacao(modo) {
    const configs = {
        'forecast': {
            fonteA: 'forecast', fonteB: null,
            labelA: 'Forecast', labelB: null,
            corA: '#2563EB', corB: null,
        },
        'forecast-vs-orcamento': {
            fonteA: 'forecast', fonteB: 'orcamento',
            labelA: 'Forecast', labelB: 'Orçamento',
            corA: '#2563EB', corB: '#8B5CF6',
        },
        'forecast-vs-realizado': {
            fonteA: 'forecast', fonteB: 'realizado',
            labelA: 'Forecast', labelB: 'Realizado',
            corA: '#2563EB', corB: '#10B981',
        },
        'orcamento-vs-realizado': {
            fonteA: 'orcamento', fonteB: 'realizado',
            labelA: 'Orçamento', labelB: 'Realizado',
            corA: '#8B5CF6', corB: '#10B981',
        },
    };
    return configs[modo] || configs['forecast'];
}

/**
 * Renderiza os KPIs do card de comparação.
 */
async function renderCardComparacao() {
    const card = document.getElementById('comparacao-card');
    if (!card) return;

    // Só aparece na visão FORECAST
    if (state.visaoAtiva !== 'FORECAST') {
        card.classList.add('hidden');
        return;
    }

    card.classList.remove('hidden');

    const modo = state.modoComparacao || 'forecast';
    const meses = obterMesesParaModo(modo);
    const cfg = obterConfigModoComparacao(modo);

    // Atualiza tabs ativas
    document.querySelectorAll('.modo-comparacao-tab').forEach(btn => {
        if (btn.dataset.modo === modo) btn.classList.add('active');
        else btn.classList.remove('active');
    });

    // Totais de cada fonte
    const totForecast = obterTotaisPorFonte('forecast', meses);
    const totOrcamento = obterTotaisPorFonte('orcamento', meses);
    const totRealizado = obterTotaisPorFonte('realizado', meses);

    // KPIs A / B / C sempre mostram Forecast / Orçamento / Realizado
    setText('kpi-comp-a-valor', 'R$ ' + Number(totForecast.totalGeral).toLocaleString('pt-BR', { maximumFractionDigits: 0 }));
    setText('kpi-comp-b-valor', 'R$ ' + Number(totOrcamento.totalGeral).toLocaleString('pt-BR', { maximumFractionDigits: 0 }));
    setText('kpi-comp-c-valor', 'R$ ' + Number(totRealizado.totalGeral).toLocaleString('pt-BR', { maximumFractionDigits: 0 }));

    // Subtítulos: qual período foi considerado
    const periodoLabel = meses.length > 0 ? `${meses[0]}—${meses[meses.length - 1]}` : '—';
    setText('kpi-comp-a-sub', periodoLabel);
    setText('kpi-comp-b-sub', periodoLabel);
    setText('kpi-comp-c-sub', periodoLabel);

    // KPI Desvio: depende do modo
    const kpiDesvio = document.getElementById('kpi-comp-desvio');
    const desvioLabel = document.getElementById('kpi-comp-desvio-label');
    const desvioValor = document.getElementById('kpi-comp-desvio-valor');
    const desvioSub = document.getElementById('kpi-comp-desvio-sub');

    // Remove classes antigas
    if (kpiDesvio) {
        kpiDesvio.classList.remove('desvio-verde', 'desvio-amarelo', 'desvio-vermelho', 'desvio-neutro');
    }

    if (modo === 'forecast') {
        // Sem comparação — mostra só o total do forecast
        if (desvioLabel) desvioLabel.textContent = 'Total período';
        if (desvioValor) desvioValor.textContent = 'R$ ' + Number(totForecast.totalGeral).toLocaleString('pt-BR', { maximumFractionDigits: 0 });
        if (desvioSub) desvioSub.textContent = `${meses.length} meses futuros`;
        if (kpiDesvio) kpiDesvio.classList.add('desvio-neutro');
    } else {
        // Comparação A vs B
        const totA = obterTotaisPorFonte(cfg.fonteA, meses).totalGeral;
        const totB = obterTotaisPorFonte(cfg.fonteB, meses).totalGeral;
        const margens = await obterConfigDesvio();
        const desvio = calcularDesvio(totA, totB, margens);

        if (desvioLabel) desvioLabel.textContent = `${cfg.labelA} vs ${cfg.labelB}`;

        if (desvio.sem_orcamento || totB === 0) {
            if (desvioValor) desvioValor.textContent = '—';
            if (desvioSub) desvioSub.textContent = 'Sem base para comparação';
            if (kpiDesvio) kpiDesvio.classList.add('desvio-neutro');
        } else {
            const sinal = desvio.pct >= 0 ? '+' : '';
            if (desvioValor) desvioValor.textContent = `${sinal}${desvio.pct.toFixed(2)}%`;
            const diffFmt = 'R$ ' + Math.abs(desvio.diff).toLocaleString('pt-BR', { maximumFractionDigits: 0 });
            if (desvioSub) desvioSub.textContent = `${desvio.pct >= 0 ? '▲' : '▼'} ${diffFmt}`;
            if (kpiDesvio) kpiDesvio.classList.add('desvio-' + desvio.faixa);
        }
    }

    if (window.lucide) window.lucide.createIcons();
}

/**
 * Handler das tabs do card de comparação.
 */
function setModoComparacao(modo) {
    state.modoComparacao = modo;
    try { localStorage.setItem('modoComparacao', modo); } catch (_) {}
    renderCardComparacao();
    // Re-renderiza os charts pra refletir o novo modo
    const mesesFiltrados = obterMesesFiltrados();
    const dataList = obterDadosFiltrados();
    renderCharts(dataList, mesesFiltrados);
}

// Restaura escolha do localStorage e ativa listeners
function initModoComparacao() {
    try {
        const salvo = localStorage.getItem('modoComparacao');
        if (salvo) state.modoComparacao = salvo;
    } catch (_) {}

    document.querySelectorAll('.modo-comparacao-tab').forEach(btn => {
        btn.addEventListener('click', () => {
            const modo = btn.dataset.modo;
            if (modo) setModoComparacao(modo);
        });
    });
}

// Expõe globalmente
window.setModoComparacao = setModoComparacao;

function renderTrendChart(dataList, mesesFiltrados) {
    const canvas = document.getElementById('trendChart');
    if (!canvas) return;

    try {
        if (trendChart) {
            try { trendChart.destroy(); } catch (_) {}
            trendChart = null;
        }
        // ==========================================
        // 🆕 MODO SAP — 4 linhas comparativas (auto-detecta subs)
        // ==========================================
        if (state.visaoAtiva === 'SAP') {
            const sap = state.forecastSapData;
            if (!sap || !sap.por_cad) return;

            const MESES_SAP = sap.meses || ['JUL','AGO','SET','OUT','NOV','DEZ'];

            // Determina CADs a usar (respeita filtro)
            const cadAtivo = state.selectedCAD;
            let cadsUso = [];
            if (cadAtivo === 'ALL' || !cadAtivo) {
                cadsUso = sap.cads || [];
            } else {
                cadsUso = String(cadAtivo).split('|').map(s => s.trim()).filter(Boolean);
            }

            // Agrega por sub-categoria (soma dos CADs do escopo)
            const agregado = {}; // {sub: {Forecast: {mes: val}, SAP: {mes: val}}}
            cadsUso.forEach(cad => {
                const subs = sap.por_cad[cad];
                if (!subs) return;
                Object.entries(subs).forEach(([sub, tipos]) => {
                    if (!agregado[sub]) agregado[sub] = { Forecast: {}, SAP: {} };
                    ['Forecast', 'SAP'].forEach(tipo => {
                        MESES_SAP.forEach(mes => {
                            const v = Number((tipos[tipo] || {})[mes]) || 0;
                            agregado[sub][tipo][mes] = (agregado[sub][tipo][mes] || 0) + v;
                        });
                    });
                });
            });

            // Paleta de cores por sub-categoria (auto-detecta e cicla)
            const PALETA_SUB = [
                { forecast: '#2563EB', sap: '#2563EB' },  // azul
                { forecast: '#8B5CF6', sap: '#8B5CF6' },  // roxo
                { forecast: '#10B981', sap: '#10B981' },  // verde
                { forecast: '#F59E0B', sap: '#F59E0B' },  // âmbar
                { forecast: '#EC4899', sap: '#EC4899' },  // rosa
                { forecast: '#06B6D4', sap: '#06B6D4' },  // ciano
            ];

            const subsOrdenadas = Object.keys(agregado).sort();
            const datasets = [];
            subsOrdenadas.forEach((sub, idx) => {
                const cor = PALETA_SUB[idx % PALETA_SUB.length];

                // Linha Forecast (sólida)
                datasets.push({
                    label: `Forecast ${sub}`,
                    data: MESES_SAP.map(m => agregado[sub].Forecast[m] || 0),
                    borderColor: cor.forecast,
                    backgroundColor: cor.forecast + '20',
                    fill: false,
                    tension: 0.3,
                    borderWidth: 2.5,
                    pointRadius: 3,
                    pointHoverRadius: 6,
                    pointBackgroundColor: cor.forecast,
                    pointBorderColor: '#fff',
                    pointBorderWidth: 1.5,
                });

                // Linha SAP (tracejada)
                datasets.push({
                    label: `SAP ${sub}`,
                    data: MESES_SAP.map(m => agregado[sub].SAP[m] || 0),
                    borderColor: cor.sap,
                    backgroundColor: cor.sap + '20',
                    fill: false,
                    tension: 0.3,
                    borderWidth: 2,
                    borderDash: [8, 4],
                    pointRadius: 3,
                    pointHoverRadius: 6,
                    pointBackgroundColor: cor.sap,
                    pointBorderColor: '#fff',
                    pointBorderWidth: 1.5,
                });
            });

            trendChart = new Chart(canvas, {
                type: 'line',
                data: { labels: MESES_SAP, datasets: datasets },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: 'index', intersect: false },
                    plugins: {
                        legend: {
                            display: true,
                            position: 'top',
                            align: 'end',
                            labels: {
                                boxWidth: 14,
                                boxHeight: 3,
                                padding: 8,
                                font: { size: 10, weight: 'bold' },
                            }
                        },
                        tooltip: {
                            callbacks: {
                                label: function(ctx) {
                                    const label = ctx.dataset.label || '';
                                    const valor = ctx.parsed.y || 0;
                                    return `${label}: R$ ${valor.toLocaleString('pt-BR', { maximumFractionDigits: 0 })}`;
                                }
                            }
                        }
                    },
                    scales: {
                        y: {
                            ticks: {
                                callback: (v) => 'R$ ' + Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 0 })
                            }
                        }
                    }
                }
            });
            return;
        }
        // ==========================================
        // MODO COMPARATIVO (só na visão FORECAST)
        // ==========================================
        const modoAtivo = state.modoComparacao || 'forecast';
        const emModoComparativo = state.visaoAtiva === 'FORECAST' && modoAtivo !== 'forecast';

        if (emModoComparativo) {
            const cfg = obterConfigModoComparacao(modoAtivo);
            const meses = obterMesesParaModo(modoAtivo);

            if (meses.length === 0) {
                console.warn('[trendChart] Nenhum mês para o modo:', modoAtivo);
                return;
            }

            const totA = obterTotaisPorFonte(cfg.fonteA, meses);
            const totB = obterTotaisPorFonte(cfg.fonteB, meses);

            const dadosA = meses.map(m => totA.totalPorMes[m] || 0);
            const dadosB = meses.map(m => totB.totalPorMes[m] || 0);

            trendChart = new Chart(canvas, {
                type: 'line',
                data: {
                    labels: meses,
                    datasets: [
                        {
                            label: cfg.labelA,
                            data: dadosA,
                            borderColor: cfg.corA,
                            backgroundColor: cfg.corA + '20',
                            fill: false,
                            tension: 0.3,
                            borderWidth: 3,
                            pointRadius: 4,
                            pointHoverRadius: 7,
                            pointBackgroundColor: cfg.corA,
                            pointBorderColor: '#fff',
                            pointBorderWidth: 2,
                            order: 1,
                        },
                        {
                            label: cfg.labelB,
                            data: dadosB,
                            borderColor: cfg.corB,
                            backgroundColor: cfg.corB + '20',
                            fill: false,
                            tension: 0.3,
                            borderWidth: 2.5,
                            borderDash: [8, 4],
                            pointRadius: 4,
                            pointHoverRadius: 7,
                            pointBackgroundColor: cfg.corB,
                            pointBorderColor: '#fff',
                            pointBorderWidth: 2,
                            order: 2,
                        }
                    ]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: {
                        mode: 'index',
                        intersect: false,
                    },
                    plugins: {
                        legend: {
                            display: true,
                            position: 'top',
                            align: 'end',
                            labels: {
                                boxWidth: 14,
                                boxHeight: 3,
                                padding: 12,
                                usePointStyle: false,
                                font: { size: 11, weight: 'bold' },
                            }
                        },
                        tooltip: {
                            callbacks: {
                                label: function(ctx) {
                                    const label = ctx.dataset.label || '';
                                    const valor = ctx.parsed.y || 0;
                                    return `${label}: R$ ${valor.toLocaleString('pt-BR', { maximumFractionDigits: 0 })}`;
                                },
                                afterBody: function(items) {
                                    if (items.length < 2) return '';
                                    const a = items[0].parsed.y || 0;
                                    const b = items[1].parsed.y || 0;
                                    if (b === 0) return '';
                                    const pct = ((a - b) / b) * 100;
                                    const sinal = pct >= 0 ? '+' : '';
                                    const seta = pct > 0 ? '▲' : (pct < 0 ? '▼' : '•');
                                    return `\nDesvio: ${seta} ${sinal}${pct.toFixed(2)}%`;
                                }
                            }
                        }
                    },
                    scales: {
                        y: {
                            ticks: {
                                callback: (v) => 'R$ ' + Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 0 })
                            }
                        }
                    }
                }
            });

            return;
        }

        // ==========================================
        // MODO PADRÃO (1 linha só) — como era antes
        // ==========================================
        const monthlyTotals = {};
        mesesFiltrados.forEach(mes => { monthlyTotals[mes] = 0; });

        dataList.forEach(row => {
            mesesFiltrados.forEach(mes => {
                monthlyTotals[mes] += parseValorSeguro(row[mes]) || 0;
            });
        });

        const corPorVisao = {
            'FORECAST': '#2563EB',
            'REALIZADO': '#10B981',
            'ORCAMENTO': '#8B5CF6'
        };
        const cor = corPorVisao[state.visaoAtiva] || '#2563EB';

        trendChart = new Chart(canvas, {
            type: 'line',
            data: {
                labels: mesesFiltrados,
                datasets: [{
                    label: `SST Mensal (R$)`,
                    data: Object.values(monthlyTotals),
                    borderColor: cor,
                    backgroundColor: cor + '14',
                    fill: true,
                    tension: 0.3,
                    borderWidth: 3,
                    pointRadius: 4,
                    pointHoverRadius: 6
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: {
                    y: {
                        ticks: {
                            callback: (v) => 'R$ ' + Number(v).toLocaleString('pt-BR')
                        }
                    }
                }
            }
        });
    } catch (err) {
        console.error("Falha ao renderizar trendChart:", err);
    }
}

function renderCategoryChart(dataList, mesesFiltrados) {
    const canvas = document.getElementById('categoryChart');
    if (!canvas) return;

    try {
        const categoryMap = {};
        dataList.forEach(row => {
            const cat = String(row['CATEGORIA'] || 'Sem Categoria').trim() || 'Sem Categoria';

            // 🆕 Na visão ORÇAMENTO usa ACUMULADO_OFICIAL (sem somar meses)
            let valorLinha;
            if (state.visaoAtiva === 'ORCAMENTO' && row['ACUMULADO_OFICIAL'] !== undefined) {
                valorLinha = parseValorSeguro(row['ACUMULADO_OFICIAL']);
            } else {
                valorLinha = 0;
                mesesFiltrados.forEach(mes => valorLinha += parseValorSeguro(row[mes]) || 0);
            }

            categoryMap[cat] = (categoryMap[cat] || 0) + valorLinha;
        });

        if (categoryChart) {
            try { categoryChart.destroy(); } catch (_) {}
            categoryChart = null;
        }

        categoryChart = new Chart(canvas, {
            type: 'doughnut',
            data: {
                labels: Object.keys(categoryMap),
                datasets: [{
                    data: Object.values(categoryMap),
                    backgroundColor: [
                        '#1E2A5A', '#2563EB', '#5EEAD4',
                        '#F59E0B', '#10B981', '#EC4899',
                        '#8B5CF6', '#06B6D4', '#F43F5E'
                    ]
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: {
                        position: 'bottom',
                        labels: { font: { size: 10 }, boxWidth: 12 }
                    }
                }
            }
        });
    } catch (err) {
        console.error("Falha ao renderizar categoryChart:", err);
    }
}

// ==========================================
// 🎯 CÁLCULO DE DESVIO DE ORÇAMENTO
// ==========================================

// Cache local das margens (evita fetch a cada envio)
let _configDesvioCache = null;
let _configDesvioCacheTs = 0;
const CONFIG_DESVIO_TTL_MS = 60 * 1000; // 60s

async function obterConfigDesvio() {
    const agora = Date.now();
    if (_configDesvioCache && (agora - _configDesvioCacheTs) < CONFIG_DESVIO_TTL_MS) {
        return _configDesvioCache;
    }
    try {
        const r = await apiFetch("/api/config-desvio");
        if (r && r.ok) {
            _configDesvioCache = await r.json();
            _configDesvioCacheTs = agora;
            return _configDesvioCache;
        }
    } catch (e) {
        console.warn("[desvio] fallback para margens padrao:", e);
    }
    // Fallback
    return { margem_amarelo: 3, margem_vermelho: 10 };
}

/**
 * Calcula o desvio percentual de um forecast vs orçamento.
 * Retorna: { pct, faixa, diff, sem_orcamento? }
 */
function calcularDesvio(forecast, orcamento, margens) {
    const f = Number(forecast) || 0;
    const o = Number(orcamento) || 0;

    if (o === 0) {
        return { pct: 0, faixa: "verde", diff: f, sem_orcamento: true };
    }

    const diff = f - o;
    const pct = (diff / o) * 100;
    const abs = Math.abs(pct);

    let faixa = "verde";
    if (abs > (margens.margem_vermelho || 10)) faixa = "vermelho";
    else if (abs > (margens.margem_amarelo || 3)) faixa = "amarelo";

    return { pct: Math.round(pct * 100) / 100, faixa, diff };
}

/**
 * Busca o orçamento (SHE) para um CAD + Categoria + Mês
 * Retorna o valor numérico ou 0 se não encontrar.
 */
function obterOrcamentoParaEdicao(cad, categoria, mes) {
    const cadData = state.orcamentoDetalhado[cad];
    if (!cadData) return 0;
    const catData = cadData[categoria];
    if (!catData) return 0;
    return Number(catData[mes]) || 0;
}

/**
 * Guarda o payload pendente enquanto o modal de confirmação está aberto.
 */
let _pendingConfirmData = null;

/**
 * Abre o modal de confirmação com a análise de desvios.
 * @param {Object} params - { cad, categoria, subCategoria, valoresNovos, valoresAntigos, justificativa }
 */
async function abrirModalConfirmDesvio(params) {
    const { cad, categoria, subCategoria, valoresNovos, valoresAntigos, justificativa } = params;

    const modal = document.getElementById("modal-confirm-desvio");
    if (!modal) {
        console.error("Modal modal-confirm-desvio nao encontrado");
        // Fallback: envia direto sem confirmação
        return { confirmado: true };
    }

    const margens = await obterConfigDesvio();

    // Monta lista de desvios (só meses editáveis)
    const linhas = [];
    let kpiVerde = 0, kpiAmarelo = 0, kpiVermelho = 0;

    Object.entries(valoresNovos).forEach(([mes, valorNovo]) => {
        const orcamento = obterOrcamentoParaEdicao(cad, categoria, mes);
        const desvio = calcularDesvio(valorNovo, orcamento, margens);
        const valorAntigo = Number(valoresAntigos[mes]) || 0;

        linhas.push({
            mes,
            anterior: valorAntigo,
            novo: valorNovo,
            orcamento,
            desvio,
        });

        if (desvio.faixa === "verde") kpiVerde++;
        else if (desvio.faixa === "amarelo") kpiAmarelo++;
        else kpiVermelho++;
    });

    // Preenche o modal
    const subtitleEl = document.getElementById("confirm-desvio-subtitle");
    const itemEl = document.getElementById("confirm-desvio-item");
    const kpiV = document.getElementById("confirm-desvio-kpi-verde");
    const kpiA = document.getElementById("confirm-desvio-kpi-amarelo");
    const kpiR = document.getElementById("confirm-desvio-kpi-vermelho");
    const tbody = document.getElementById("confirm-desvio-tbody");
    const justEl = document.getElementById("confirm-desvio-just");
    const alertaEl = document.getElementById("confirm-desvio-alerta");
    const alertaText = document.getElementById("confirm-desvio-alerta-text");

    if (itemEl) itemEl.innerHTML = `<span class="text-brand-blue dark:text-yellow-300">${escapeHTML(cad)}</span> <span class="text-slate-400">|</span> ${escapeHTML(categoria)}${subCategoria ? ` <span class="text-slate-400">|</span> <span class="text-slate-500 italic">${escapeHTML(subCategoria)}</span>` : ""}`;

    if (kpiV) kpiV.textContent = kpiVerde;
    if (kpiA) kpiA.textContent = kpiAmarelo;
    if (kpiR) kpiR.textContent = kpiVermelho;

    if (tbody) {
        tbody.innerHTML = linhas.map(l => {
            const sinal = l.desvio.pct >= 0 ? "+" : "";
            const seta = l.desvio.pct > 0 ? "▲" : (l.desvio.pct < 0 ? "▼" : "•");
            const badgeLabel = l.desvio.sem_orcamento
                ? "s/ orçamento"
                : `${seta} ${sinal}${l.desvio.pct.toFixed(1)}%`;
            const icone = l.desvio.faixa === "verde" ? "✓" : (l.desvio.faixa === "amarelo" ? "!" : "‼");

            return `
                <tr class="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    <td class="py-2 px-3 font-bold text-slate-700 dark:text-slate-300">${escapeHTML(l.mes)}</td>
                    <td class="py-2 px-3 text-right font-mono text-slate-500 dark:text-slate-400">${formatBR(l.anterior)}</td>
                    <td class="py-2 px-3 text-right font-mono font-bold text-slate-800 dark:text-slate-200">${formatBR(l.novo)}</td>
                    <td class="py-2 px-3 text-right font-mono text-slate-500 dark:text-slate-400">${l.orcamento ? formatBR(l.orcamento) : "—"}</td>
                    <td class="py-2 px-3 text-right font-mono font-bold ${l.desvio.faixa === "vermelho" ? "text-red-600" : (l.desvio.faixa === "amarelo" ? "text-amber-600" : "text-emerald-600")}">
                        ${l.desvio.sem_orcamento ? "—" : `${sinal}${l.desvio.pct.toFixed(2)}%`}
                    </td>
                    <td class="py-2 px-3 text-center">
                        <span class="desvio-badge ${l.desvio.faixa}">${icone} ${badgeLabel}</span>
                    </td>
                </tr>
            `;
        }).join("");
    }

    if (justEl) justEl.textContent = justificativa || "—";

    // Alerta contextual
    // Alerta contextual
    if (alertaEl && alertaText) {
        if (kpiVermelho > 0) {
            alertaEl.className = "mt-3 rounded-xl p-3 text-xs flex items-start gap-2 bg-red-50 dark:bg-red-900/20 border border-red-200/40 text-red-700 dark:text-red-300";
            alertaText.innerHTML = `🚨 <strong>${kpiVermelho} mês(es) com desvio crítico detectado.</strong>`;
        } else if (kpiAmarelo > 0) {
            alertaEl.className = "mt-3 rounded-xl p-3 text-xs flex items-start gap-2 bg-amber-50 dark:bg-amber-900/20 border border-amber-200/40 text-amber-700 dark:text-amber-300";
            alertaText.innerHTML = `<strong>Atenção:</strong> ${kpiAmarelo} mês(es) com variação acima do esperado.`;
        } else {
            alertaEl.className = "mt-3 rounded-xl p-3 text-xs flex items-start gap-2 bg-emerald-50 dark:bg-emerald-900/20 border border-emerald-200/40 text-emerald-700 dark:text-emerald-300";
            alertaText.innerHTML = `✅ <strong>Nenhum desvio significativo detectado.</strong>`;
        }
    }

    // Guarda os dados para o "Confirmar Envio"
    _pendingConfirmData = params;

    // Mostra o modal
    modal.classList.remove("hidden");
    modal.classList.add("flex");
    if (window.lucide) window.lucide.createIcons();
}

function fecharModalConfirmDesvio() {
    const modal = document.getElementById("modal-confirm-desvio");
    if (modal) {
        modal.classList.add("hidden");
        modal.classList.remove("flex");
    }
    _pendingConfirmData = null;
}

/**
 * Callback do botão "Confirmar Envio" no modal de desvios.
 * Fecha esse modal e chama o envio real para o backend.
 */
async function confirmarEnvioComDesvios() {
    if (!_pendingConfirmData) {
        showToast("Nenhum envio pendente.", "warning");
        return;
    }
    const dados = _pendingConfirmData;
    fecharModalConfirmDesvio();
    await enviarSolicitacaoBackend(dados);
}

/**
 * Envia efetivamente a solicitação para o backend.
 * Separado de handleModalSubmit() para permitir a etapa de confirmação.
 */
async function enviarSolicitacaoBackend({ cad, categoria, subCategoria, valoresNovos, justificativa }) {
    if (state.isSubmitting) return;
    state.isSubmitting = true;
    showLoading("Enviando proposta...");

    try {
        const payload = {
            cad,
            categoria,
            sub_categoria: subCategoria,
            valores: valoresNovos,
            comentario: justificativa,
        };
        const response = await apiFetch("/api/forecast/update", {
            method: "POST",
            body: JSON.stringify(payload),
        });
        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || "Proposta enviada com sucesso!", "success");
            closeModal();
        } else {
            showToast(res.message || "Falha ao enviar proposta.", "error");
        }
    } finally {
        state.isSubmitting = false;
        hideLoading();
        state.pendingUpdatePayload = null;
    }
}

// Expõe globalmente para o onclick do modal
window.fecharModalConfirmDesvio = fecharModalConfirmDesvio;
window.confirmarEnvioComDesvios = confirmarEnvioComDesvios;

// ESC fecha o modal de confirmação
document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
        const m = document.getElementById("modal-confirm-desvio");
        if (m && !m.classList.contains("hidden")) fecharModalConfirmDesvio();
    }
});

// ==========================================
// MODAL DE EDIÇÃO DE FORECAST
// ==========================================
function openModal(cad, categoria, subCategoria) {
    const modal = document.getElementById('edit-modal');
    if (!modal) {
        showToast('Modal de edição não encontrado no HTML.', 'error');
        return;
    }

    const rowData = state.forecastData.find(r =>
        String(r['CAD'] || '').trim() === cad
        && String(r['CATEGORIA'] || '').trim() === categoria
        && String(r['SUB CATEGORIA'] || '').trim() === subCategoria
    );

    if (!rowData) {
        showToast('Registro não encontrado no estado atual.', 'error');
        return;
    }

    const titleEl = document.getElementById('modal-title');
    const subtitleEl = document.getElementById('modal-subtitle');
    if (titleEl) titleEl.innerHTML = `${escapeHTML(cad)} <span class="text-yellow-400">|</span> ${escapeHTML(categoria)}`;
    if (subtitleEl) subtitleEl.textContent = subCategoria;

    const inputsContainer = document.getElementById('modal-inputs');
    if (inputsContainer) {
        inputsContainer.innerHTML = '';

        state.colunasMeses.forEach((mes) => {
            const val = parseValorSeguro(rowData[mes]) || 0;

            const isPast = isMesPassado(mes);
            const disabledAttr = isPast ? 'disabled title="Mês passado — não editável"' : '';
            const disabledClass = isPast ? 'opacity-50 cursor-not-allowed' : '';

            inputsContainer.innerHTML += `
    <div class="flex flex-col">
        <label class="text-[10px] font-bold uppercase text-slate-500 mb-1">${escapeHTML(mes)}</label>
        <input type="text"
               inputmode="decimal"
               pattern="[\\d.,\\-]*"
               data-mes="${escapeHTML(mes)}"
               value="${formatBR(val)}"
               ${disabledAttr}
               class="modal-mes-input bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-3 py-2 text-sm font-bold ${disabledClass}">
    </div>
`;
        });
    }

    const justEl = document.getElementById('modal-justificativa');
    if (justEl) justEl.value = '';

    state.pendingUpdatePayload = { cad, categoria, sub_categoria: subCategoria };

    modal.classList.remove('hide');
    modal.classList.add('show');
    safeRenderIcons();
}

function closeModal() {
    const modal = document.getElementById('edit-modal');
    if (modal) {
        modal.classList.remove('show');
        modal.classList.add('hide');
    }
    state.pendingUpdatePayload = null;
}

async function handleModalSubmit() {
    if (state.isSubmitting) return;
    if (!state.pendingUpdatePayload) {
        showToast('Nenhuma edição em andamento.', 'warning');
        return;
    }

    const { cad, categoria, sub_categoria: subCategoria } = state.pendingUpdatePayload;

    const justEl = document.getElementById('modal-justificativa');
    const justificativa = (justEl ? justEl.value : '').trim();

    if (!justificativa) {
        showToast('A justificativa de auditoria é obrigatória.', 'warning');
        return;
    }

    // Coleta valores dos inputs
    const valoresNovos = {};
    let temNegativo = false;
    document.querySelectorAll('.modal-mes-input').forEach(input => {
        if (input.disabled) return;
        const mes = input.dataset.mes;
        const val = parseValorSeguro(input.value);
        if (val < 0) temNegativo = true;
        valoresNovos[mes] = val;
    });

    if (Object.keys(valoresNovos).length === 0) {
        showToast('Nenhum mês editável neste período.', 'warning');
        return;
    }

    if (temNegativo) {
        showToast('Valores negativos não são permitidos.', 'error');
        return;
    }

    // 🎯 Busca valores ANTERIORES para exibir "de → para"
    const rowData = state.forecastData.find(r =>
        String(r['CAD'] || '').trim() === cad
        && String(r['CATEGORIA'] || '').trim() === categoria
        && String(r['SUB CATEGORIA'] || '').trim() === subCategoria
    );
    const valoresAntigos = {};
    Object.keys(valoresNovos).forEach(mes => {
        valoresAntigos[mes] = rowData ? (parseValorSeguro(rowData[mes]) || 0) : 0;
    });

    // 🎯 FECHA o modal de edição e ABRE o modal de confirmação de desvios
    closeModal();

    await abrirModalConfirmDesvio({
        cad,
        categoria,
        subCategoria,
        valoresNovos,
        valoresAntigos,
        justificativa,
    });
}

// ==========================================
// NOTIFICAÇÕES (persistidas)
// ==========================================
async function fetchNotifications() {
    const response = await apiFetch('/api/notifications');
    if (!response || !response.ok) return;

    const notifs = await response.json();
    state.notifications = Array.isArray(notifs) ? notifs : [];
    renderNotifications();
}

function renderNotifications() {
    const list = document.getElementById('notifications-list');
    const badge = document.getElementById('notifications-badge');
    const emptyState = document.getElementById('notifications-empty');

    const naoLidas = state.notifications.filter(n => n.Status === 'Nao_Lida').length;

    if (badge) {
        if (naoLidas > 0) {
            badge.textContent = naoLidas > 99 ? '99+' : String(naoLidas);
            badge.classList.remove('hidden');
        } else {
            badge.classList.add('hidden');
        }
    }

    if (!list) return;

    if (state.notifications.length === 0) {
        list.innerHTML = '';
        if (emptyState) emptyState.classList.remove('hidden');
        return;
    }

    if (emptyState) emptyState.classList.add('hidden');

    const ordenadas = [...state.notifications].reverse();
    list.innerHTML = '';

    ordenadas.forEach(n => {
        const isUnread = n.Status === 'Nao_Lida';
        const dot = isUnread
            ? '<span class="w-2 h-2 rounded-full bg-indigo-500 inline-block mr-2 animate-pulse"></span>'
            : '<span class="w-2 h-2 inline-block mr-2"></span>';

        const item = document.createElement('div');
        item.className = `p-3 border-b border-slate-100 dark:border-slate-800 ${isUnread ? 'bg-indigo-50/40 dark:bg-indigo-900/10' : ''}`;
        item.innerHTML = `
            <div class="flex items-start gap-2">
                <div class="mt-1.5">${dot}</div>
                <div class="flex-1">
                    <p class="text-sm font-semibold text-slate-700 dark:text-slate-200">${escapeHTML(n.Mensagem || '')}</p>
                    <p class="text-[10px] text-slate-400 mt-1">${escapeHTML(n.Data_Hora || '')}</p>
                </div>
            </div>
        `;
        list.appendChild(item);
    });
}

async function markNotificationsAsRead() {
    const response = await apiFetch('/api/notifications/read', { method: 'POST' });
    if (!response || !response.ok) return;
    fetchNotifications();
}

function toggleNotificationsPanel() {
    const panel = document.getElementById('notifications-panel');
    if (!panel) return;

    const isHidden = panel.classList.contains('hidden');
    if (isHidden) {
        panel.classList.remove('hidden');
        markNotificationsAsRead();
    } else {
        panel.classList.add('hidden');
    }
}

// ==========================================
// LOGS DE AUDITORIA
// ==========================================
async function fetchLogs() {
    const response = await apiFetch('/api/logs');
    if (!response || !response.ok) return;

    const logs = await response.json();
    state.logs = Array.isArray(logs) ? logs : [];
    renderLogs();
}

function renderLogs() {
    const list = document.getElementById('logs-list');
    if (!list) return;

    if (state.logs.length === 0) {
        list.innerHTML = `
            <div class="text-center py-8 text-slate-500 text-sm">
                Nenhum log de auditoria registrado.
            </div>`;
        return;
    }

    list.innerHTML = '';
    state.logs.slice(0, 30).forEach(log => {
        const item = document.createElement('div');
        item.className = 'p-3 border-b border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/30';
        item.innerHTML = `
            <div class="flex items-start justify-between gap-2">
                <div class="flex-1 min-w-0">
                    <p class="text-xs font-bold text-indigo-600 dark:text-indigo-400">${escapeHTML(log.Operador || '')}</p>
                    <p class="text-sm font-semibold text-slate-700 dark:text-slate-200 mt-0.5">
                        ${escapeHTML(log.CAD || '')} <span class="text-slate-400">|</span> ${escapeHTML(log.Categoria_Sub || '')}
                    </p>
                    <p class="text-[11px] text-slate-500 mt-1">${escapeHTML(log.Alteracao || '')}</p>
                    <p class="text-[10px] text-slate-400 italic mt-1">"${escapeHTML(log.Justificativa || '')}"</p>
                </div>
                <p class="text-[10px] text-slate-400 whitespace-nowrap">${escapeHTML(log.Data_Hora || '')}</p>
            </div>
        `;
        list.appendChild(item);
    });
}

// ==========================================
// 🆕 RENDER ATIVIDADE RECENTE (painel topo)
// ==========================================
function renderAtividadeRecente() {
    const list = document.getElementById('atividade-recente-list');
    const empty = document.getElementById('atividade-recente-empty');
    const select = document.getElementById('atividade-limit-select');

    if (!list) return;

    // Sincroniza o select com o estado
    if (select && String(select.value) !== String(state.atividadeLimit)) {
        select.value = String(state.atividadeLimit);
    }

    if (!state.atividadeRecente || state.atividadeRecente.length === 0) {
        list.innerHTML = '';
        if (empty) empty.classList.remove('hidden');
        return;
    }

    if (empty) empty.classList.add('hidden');
    list.innerHTML = '';

    state.atividadeRecente.forEach(item => {
        const isForecast = item.tipo === 'forecast';
        const icone = isForecast ? 'edit-3' : 'dollar-sign';
        const corBg = isForecast 
            ? 'bg-indigo-100 dark:bg-indigo-900/30 text-indigo-600 dark:text-indigo-400'
            : 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-600 dark:text-emerald-400';

        const dataFmt = formatarDataRelativa(item.data_hora);

        const div = document.createElement('div');
        div.className = 'flex items-start gap-3 p-3 rounded-lg hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors';
        div.innerHTML = `
            <div class="${corBg} p-2 rounded-lg flex-shrink-0">
                <i data-lucide="${icone}" class="w-4 h-4"></i>
            </div>
            <div class="flex-1 min-w-0">
                <p class="text-sm font-semibold text-slate-700 dark:text-slate-200">
                    ${escapeHTML(item.descricao_curta)}
                </p>
                ${item.descricao_longa ? `
                    <p class="text-[11px] text-slate-500 mt-0.5 truncate">
                        ${escapeHTML(item.descricao_longa)}
                    </p>
                ` : ''}
                ${item.justificativa ? `
                    <p class="text-[10px] text-slate-400 italic mt-0.5">
                        "${escapeHTML(item.justificativa)}"
                    </p>
                ` : ''}
                <p class="text-[10px] text-slate-400 mt-1">${escapeHTML(dataFmt)}</p>
            </div>
        `;
        list.appendChild(div);
    });

    safeRenderIcons();
}

// 🆕 Helper — formata data como "Há 30min" / "Há 2h" / "Ontem" / "22/jun 14:30"
function formatarDataRelativa(dataStr) {
    if (!dataStr) return '';
    
    try {
        // Formato esperado: "dd/mm/yyyy HH:MM:SS"
        const m = String(dataStr).match(/^(\d{2})\/(\d{2})\/(\d{4}) (\d{2}):(\d{2}):(\d{2})$/);
        if (!m) return dataStr;
        
        const [, dia, mes, ano, hora, min, seg] = m;
        const dt = new Date(`${ano}-${mes}-${dia}T${hora}:${min}:${seg}`);
        const agora = new Date();
        const diffMs = agora - dt;
        const diffMin = Math.floor(diffMs / 60000);
        const diffH = Math.floor(diffMs / 3600000);
        const diffDias = Math.floor(diffMs / 86400000);

        if (diffMin < 1) return 'Agora';
        if (diffMin < 60) return `Há ${diffMin}min`;
        if (diffH < 24) return `Há ${diffH}h`;
        if (diffDias === 1) return `Ontem · ${hora}:${min}`;
        if (diffDias < 7) return `Há ${diffDias} dias · ${hora}:${min}`;

        // Mais de 7 dias: mostra data completa
        const meses = ['jan','fev','mar','abr','mai','jun','jul','ago','set','out','nov','dez'];
        return `${dia}/${meses[parseInt(mes,10)-1]} ${hora}:${min}`;
    } catch {
        return dataStr;
    }
}

// 🆕 Simplifica nomes compostos 
function simplificarNomeOperador(operador) {
    if (!operador) return '—';
    const str = String(operador);

    // Caso composto: pega o "Autor"
    const matchAutor = str.match(/([^\/]+)\s*\(Autor\)/i);
    if (matchAutor) return matchAutor[1].trim();

    // Caso simples: remove parênteses se houver
    return str.replace(/\s*\([^)]*\)\s*/g, '').trim() || str;
}

// ==========================================
// GASTOS REAIS
// ==========================================
async function fetchGastosList() {
    const response = await apiFetch('/api/gastos');
    if (!response || !response.ok) {
        state.gastosList = [];
        return;
    }
    const gastos = await response.json();
    state.gastosList = Array.isArray(gastos) ? gastos : [];
    renderGastosList();
}

function renderGastosList() {
    const list = document.getElementById('gastos-list');
    if (!list) return;

    if (state.gastosList.length === 0) {
        list.innerHTML = `
            <div class="text-center py-8 text-slate-500 text-sm">
                Nenhum lançamento registrado.
            </div>`;
        return;
    }

    list.innerHTML = '';
    [...state.gastosList].reverse().slice(0, 20).forEach(g => {
        const item = document.createElement('div');
        item.className = 'p-3 border-b border-slate-100 dark:border-slate-800';
        item.innerHTML = `
            <div class="flex items-start justify-between gap-3">
                <div class="flex-1 min-w-0">
                    <p class="text-sm font-bold text-slate-700 dark:text-slate-200">
                        ${escapeHTML(g.CAD || '')} <span class="text-slate-400">|</span> ${escapeHTML(g.Sub_Categoria || '')}
                    </p>
                    <p class="text-[11px] text-slate-500 mt-1">${escapeHTML(g.Descricao || '')}</p>
                    <p class="text-[10px] text-slate-400 mt-1">
                        ${escapeHTML(g.Mes || '')} · ${escapeHTML(g.Operador || '')} · ${escapeHTML(g.Data_Hora || '')}
                    </p>
                </div>
                <p class="text-sm font-black text-indigo-600 dark:text-indigo-400 whitespace-nowrap">
                    ${formatCurrency(g.Amount)}
                </p>
            </div>
        `;
        list.appendChild(item);
    });
}

function populateGastoRealForm() {
    const cadSelect = document.getElementById('gasto-cad');
    const catSelect = document.getElementById('gasto-categoria');
    const subSelect = document.getElementById('gasto-sub-categoria');
    const mesSelect = document.getElementById('gasto-mes');

    if (!cadSelect) return;

    cadSelect.innerHTML = '<option value="">Selecione um CAD</option>';
    if (state.cadsSwitcher.length === 0) {
        const opt = document.createElement('option');
        opt.value = '';
        opt.textContent = 'Nenhum CAD disponível';
        opt.disabled = true;
        cadSelect.appendChild(opt);
    } else {
        state.cadsSwitcher.forEach(cad => {
            const opt = document.createElement('option');
            opt.value = cad;
            opt.textContent = cad;
            cadSelect.appendChild(opt);
        });
    }

    if (mesSelect) {
        mesSelect.innerHTML = '<option value="">Selecione o mês</option>';
        state.colunasMeses.forEach((mes) => {
            if (!isMesPassado(mes)) {
                const opt = document.createElement('option');
                opt.value = mes;
                opt.textContent = mes;
                mesSelect.appendChild(opt);
            }
        });
    }

    if (catSelect) catSelect.innerHTML = '<option value="">Selecione um CAD primeiro</option>';
    if (subSelect) subSelect.innerHTML = '<option value="">Selecione um CAD primeiro</option>';
}

function syncGastoCategorias() {
    const cadSelect = document.getElementById('gasto-cad');
    const catSelect = document.getElementById('gasto-categoria');
    const subSelect = document.getElementById('gasto-sub-categoria');
    if (!cadSelect || !catSelect || !subSelect) return;

    const cadEscolhido = cadSelect.value;
    if (!cadEscolhido) {
        catSelect.innerHTML = '<option value="">Selecione um CAD primeiro</option>';
        subSelect.innerHTML = '<option value="">Selecione um CAD primeiro</option>';
        return;
    }

    const linhasDoCAD = state.forecastData.filter(r => String(r['CAD'] || '').trim() === cadEscolhido);
    if (linhasDoCAD.length === 0) {
        catSelect.innerHTML = '<option value="">Nenhuma categoria para este CAD</option>';
        subSelect.innerHTML = '<option value="">Nenhuma sub-categoria</option>';
        return;
    }

    const categorias = [...new Set(linhasDoCAD.map(r => String(r['CATEGORIA'] || '').trim()).filter(Boolean))];
    catSelect.innerHTML = '<option value="">Selecione uma categoria</option>';
    categorias.forEach(cat => {
        const opt = document.createElement('option');
        opt.value = cat;
        opt.textContent = cat;
        catSelect.appendChild(opt);
    });
    subSelect.innerHTML = '<option value="">Selecione uma categoria primeiro</option>';
}

function syncGastoSubCategorias() {
    const cadSelect = document.getElementById('gasto-cad');
    const catSelect = document.getElementById('gasto-categoria');
    const subSelect = document.getElementById('gasto-sub-categoria');
    if (!cadSelect || !catSelect || !subSelect) return;

    const cadEscolhido = cadSelect.value;
    const catEscolhida = catSelect.value;
    if (!cadEscolhido || !catEscolhida) {
        subSelect.innerHTML = '<option value="">Selecione uma categoria primeiro</option>';
        return;
    }

    const linhas = state.forecastData.filter(r =>
        String(r['CAD'] || '').trim() === cadEscolhido
        && String(r['CATEGORIA'] || '').trim() === catEscolhida
    );

    const subs = [...new Set(linhas.map(r => String(r['SUB CATEGORIA'] || '').trim()).filter(Boolean))];
    subSelect.innerHTML = '<option value="">Selecione uma sub-categoria</option>';
    subs.forEach(sub => {
        const opt = document.createElement('option');
        opt.value = sub;
        opt.textContent = sub;
        subSelect.appendChild(opt);
    });
}

async function submitGastoReal() {
    if (state.isSubmitting) return;

    const cad = document.getElementById('gasto-cad')?.value || '';
    const categoria = document.getElementById('gasto-categoria')?.value || '';
    const subCategoria = document.getElementById('gasto-sub-categoria')?.value || '';
    const mes = document.getElementById('gasto-mes')?.value || '';
    const amount = parseValorSeguro(document.getElementById('gasto-amount')?.value);
    const descricao = document.getElementById('gasto-descricao')?.value || '';

    if (!cad || !categoria || !subCategoria || !mes || !descricao.trim()) {
        showToast('Preencha todos os campos.', 'warning');
        return;
    }
    if (amount <= 0) {
        showToast('Valor deve ser maior que zero.', 'warning');
        return;
    }

    state.isSubmitting = true;
    showLoading('Registrando lançamento...');

    try {
        const response = await apiFetch('/api/gastos', {
            method: 'POST',
            body: JSON.stringify({ cad, categoria, sub_categoria: subCategoria, mes, amount, descricao: descricao.trim() })
        });

        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || 'Lançamento registrado.', 'success');
            ['gasto-cad', 'gasto-categoria', 'gasto-sub-categoria', 'gasto-mes', 'gasto-amount', 'gasto-descricao']
                .forEach(id => {
                    const el = document.getElementById(id);
                    if (el) el.value = '';
                });
            fetchGastosList();
        } else {
            showToast(res.message || 'Falha ao registrar.', 'error');
        }
    } finally {
        state.isSubmitting = false;
        hideLoading();
    }
}

// ==========================================
// TABS DO DASHBOARD
// ==========================================
function switchDashboardTab(tab) {
    const tabs = ['forecast', 'spending', 'history', 'rxp'];

    tabs.forEach(t => {
        const panel = document.getElementById(`tab-panel-${t}`);
        const btn = document.getElementById(`tab-btn-${t}`);
        if (!panel || !btn) return;

        if (t === tab) {
            panel.classList.remove('hidden');
            btn.classList.add('border-indigo-600', 'text-indigo-600', 'dark:text-indigo-400');
            btn.classList.remove('border-transparent', 'text-slate-500');
        } else {
            panel.classList.add('hidden');
            btn.classList.remove('border-indigo-600', 'text-indigo-600', 'dark:text-indigo-400');
            btn.classList.add('border-transparent', 'text-slate-500');
        }
    });

    if (tab === 'spending') {
        populateGastoRealForm();
    } else if (tab === 'history') {
        fetchLogs();
    } else if (tab === 'rxp') {
        if (typeof loadRealXPlanFY === 'function') loadRealXPlanFY();
    }

    safeRenderIcons();
}

// ==========================================
// EXPORT CSV
// ==========================================
function exportToCSV() {
    const dataFiltrada = obterDadosFiltrados();
    const mesesFiltrados = obterMesesFiltrados();

    if (dataFiltrada.length === 0) {
        showToast('Nada para exportar com os filtros atuais.', 'warning');
        return;
    }

    let csv = '\uFEFF';
    const incluiSub = state.visaoAtiva === 'FORECAST';
    const headers = incluiSub
        ? ['CAD', 'Categoria', 'Sub Categoria', ...mesesFiltrados, 'Acumulado']
        : ['CAD', 'Categoria', ...mesesFiltrados, 'Acumulado'];
    csv += headers.map(h => `"${h}"`).join(';') + '\n';

    dataFiltrada.forEach(row => {
        const cad = String(row['CAD'] || '').trim();
        const cat = String(row['CATEGORIA'] || '').trim();
        const sub = String(row['SUB CATEGORIA'] || '').trim();

        // 🎯 Acumulado:
        //   - Visão ORÇAMENTO → vem PRONTO da planilha (sem somar)
        //   - Outras → soma os meses (como antes)
        let acumuladoExibir;
        if (state.visaoAtiva === 'ORCAMENTO' && row['ACUMULADO_OFICIAL'] !== undefined) {
            acumuladoExibir = parseValorSeguro(row['ACUMULADO_OFICIAL']);
        } else {
            acumuladoExibir = 0;
            mesesFiltrados.forEach(mes => acumuladoExibir += parseValorSeguro(row[mes]) || 0);
        }

        const valoresMes = mesesFiltrados.map(mes => {
            const v = parseValorSeguro(row[mes]) || 0;
            return v.toFixed(2).replace('.', ',');
        });

        const cells = incluiSub
            ? [`"${cad}"`, `"${cat}"`, `"${sub}"`, ...valoresMes, acumuladoExibir.toFixed(2).replace('.', ',')]
            : [`"${cad}"`, `"${cat}"`, ...valoresMes, acumuladoExibir.toFixed(2).replace('.', ',')];
        csv += cells.join(';') + '\n';
    });

    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    const visaoLower = state.visaoAtiva.toLowerCase();
    link.download = `${visaoLower}_${state.abaAtiva || 'export'}_${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);

    showToast(`${dataFiltrada.length} linhas exportadas.`, 'success');
}
