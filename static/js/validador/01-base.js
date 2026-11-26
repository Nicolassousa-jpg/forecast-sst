/* Validador · base
   Helpers de formatação, estado global, metadados das visões, boot e cargas iniciais.
   Parte 1 de 12 — carregar na ordem numérica (escopo global compartilhado). */

/* ==========================================================================
   VALIDADOR.JS — Painel de Aprovações + Cockpit Analítico Nacional
   Filtros inteligentes (cascata cruzada) + Range de meses + View Type
   ========================================================================== */

// ===== Helpers de formatacao e meses =====
const MESES_ORDEM = ['JAN','FEV','MAR','ABR','MAI','JUN','JUL','AGO','SET','OUT','NOV','DEZ'];

function getMesesPorView(viewType) {
    if (typeof MESES_ORDEM === 'undefined') return [];
    const mesAtualIdx = new Date().getMonth();
    if (viewType === 'forecast')  return MESES_ORDEM.slice(mesAtualIdx);
    if (viewType === 'realizado') return MESES_ORDEM.slice(0, mesAtualIdx);
    if (viewType === 'sap')       return ['JUL','AGO','SET','OUT','NOV','DEZ'];
    return MESES_ORDEM.slice();
}

function getRangeIndicesPorView(viewType, colunasMeses) {
    if (!colunasMeses || !colunasMeses.length) return [0, 0];
    const mesesDaView = getMesesPorView(viewType);
    let start = -1, end = -1;
    colunasMeses.forEach((m, idx) => {
        if (mesesDaView.includes(m)) {
            if (start === -1) start = idx;
            end = idx;
        }
    });
    if (start === -1) { start = 0; end = colunasMeses.length - 1; }
    return [start, end];
}

function formatarNumeroBR(valor) {
    if (valor === null || valor === undefined || valor === '') return '';
    const n = Number(valor);
    if (isNaN(n)) return '';
    return n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function formatarNumeroExport(valor) {
    if (valor === null || valor === undefined || valor === '') return '';
    const n = Number(valor);
    if (isNaN(n)) return '';
    // Remove separador de milhar (.) e troca vírgula decimal por ponto
    const br = n.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return br.replace(/\./g, '').replace(',', '.').trim();
}

function getMesesFuturos() {
    const mesAtualIdx = new Date().getMonth();
    return MESES_ORDEM.slice(mesAtualIdx);
}

function somarMesesDoJSON(valoresJson) {
    let total = 0;
    try {
        const valores = JSON.parse(valoresJson || '{}');
        const mesesParaSomar = (typeof state !== 'undefined' && state.colunasMeses && state.colunasMeses.length > 0)
            ? state.colunasMeses
            : MESES_ORDEM;
        mesesParaSomar.forEach(mes => {
            const mesUpper = String(mes).toUpperCase();
            const v = valores[mes] ?? valores[mesUpper] ?? valores[mesUpper.toLowerCase()];
            total += parseValorSeguro(v);
        });
    } catch (_) {}
    return total;
}

function somarLinhaPorMeses(linha, meses) {
    return meses.reduce((acc, m) => acc + parseValorSeguro(linha[m]), 0);
}
// ===== Fim dos helpers =====


// ==========================================
// STATE
// ==========================================
let state = {
    pendingApprovals: [],
    allForecastData: [],
    colunasMeses: [],
    todosCads: [],
    todosClusters: [],
    todasCategorias: [],
    todasSubcategorias: [],
    todasContasContabeis: [],
    todosOperadores: [],
    viewType: 'orcamento',
    filters: {
        cluster: 'ALL',
        mesStart: 0,
        mesEnd: 11,
        cads: [],
        categorias: [],
        subcategorias: [],
        contas: [],
    },
    logs: [],
    selectedSolicitacao: null,
    isProcessing: false,
    comentarioModalContext: null,
    openDropdown: null
};

let cockpitTrendChart    = null;
let cockpitCategoryChart = null;
let cockpitClusterChart  = null;

// Mês de corte para Realizado vs Futuro (vem da planilha config_atualizacao)
// Formato: 'SET', 'OUT', etc. Se vazio, usa mês atual do sistema
window._mesCortaRealizado = '';

const VIEW_META = {
    forecast: {
        label: 'Forecast', icon: 'trending-up', cor: 'indigo',
        badgeBg: 'bg-indigo-100 dark:bg-indigo-900/40 text-indigo-700 dark:text-indigo-300',
        headerGradient: 'from-indigo-600 to-purple-600', trendColor: '#2563EB',
        kpiTotal: 'Total Forecast', kpiPassado: 'Realizado YTD', kpiSubPassado: 'Meses encerrados',
        kpiFuturo: 'A Executar', kpiSubFuturo: 'Meses restantes',
        chartTitle: 'Tendência Mensal — Forecast', apiEndpoint: '/api/forecast/global',
    },
    realizado: {
        label: 'Realizado', icon: 'check-circle', cor: 'emerald',
        badgeBg: 'bg-emerald-100 dark:bg-emerald-900/40 text-emerald-700 dark:text-emerald-300',
        headerGradient: 'from-emerald-600 to-teal-600', trendColor: '#10b981',
        kpiTotal: 'Total Realizado', kpiPassado: 'Acumulado', kpiSubPassado: 'Meses com dados',
        kpiFuturo: 'Sem realizado', kpiSubFuturo: 'Meses futuros',
        chartTitle: 'Tendência Mensal — Realizado', apiEndpoint: '/api/forecast/global',
    },
    orcamento: {
        label: 'Orçamento', icon: 'wallet', cor: 'amber',
        badgeBg: 'bg-amber-100 dark:bg-amber-900/40 text-amber-700 dark:text-amber-300',
        headerGradient: 'from-amber-500 to-orange-500', trendColor: '#f59e0b',
        kpiTotal: 'Total Orçado', kpiPassado: 'Realizado', kpiSubPassado: 'Meses encerrados',
        kpiFuturo: 'Orçado (Futuro)', kpiSubFuturo: 'Meses restantes',
        chartTitle: 'Tendência Mensal — Orçamento', apiEndpoint: '/api/forecast/global',
    },
    sap: {
        label: 'SAP', icon: 'database', cor: 'purple',
        badgeBg: 'bg-indigo-100 dark:bg-indigo-900/40 text-indigo-700 dark:text-indigo-300',
        headerGradient: 'from-indigo-600 to-indigo-600', trendColor: '#1E2A5A',
        kpiTotal: 'Total SAP (H2)', kpiPassado: 'SAP Acumulado', kpiSubPassado: 'JUL-DEZ',
        kpiFuturo: 'Δ Forecast vs Projetado', kpiSubFuturo: 'Forecast − SAP Projetado',
        chartTitle: 'Comparativo Forecast × SAP', apiEndpoint: '/api/forecast/global',
    }
};

// ==========================================
// BOOT
// ==========================================
window.addEventListener('DOMContentLoaded', async () => {
    const user = await checkSession('Validador');
    if (!user) return;

    connectSocket({
        onPendingQueueChanged: () => fetchPendingApprovals(),
        onNotification: (payload) => {
            if (payload && payload.category === 'new_pending') fetchPendingApprovals();
        }
    });

    document.addEventListener('click', (e) => {
        if (e.target.closest('.smart-dropdown')) return;
        if (e.target.closest('.smart-dropdown-panel')) return;
        closeAllDropdowns();
    });

    await loadValidadorPanel();
});

async function loadValidadorPanel() {
    await Promise.all([
        fetchPendingApprovals(),
        fetchAllForecast(),
        fetchLogs(),
        fetchMesCortaRealizado(),
        fetchProjetadoNacional()
    ]);
    safeRenderIcons();
}

// Cache do projetado nacional por CAD (vem do Reporte)
window._projetadoPorCad = {};
window._projetadoTotal  = 0;

async function fetchProjetadoNacional(cads = []) {
    try {
        const qs  = cads.length ? `?cads=${cads.join(',')}` : '';
        const r   = await fetch(`/api/cockpit/projetado-nacional${qs}`);
        if (!r.ok) return;
        const data = await r.json();
        window._projetadoPorCad = data.por_cad || {};
        window._projetadoTotal  = data.total   || 0;
    } catch (e) {
        console.warn('[projetado_nacional] Falha:', e);
    }
}

async function fetchMesCortaRealizado() {
    try {
        const _MESES_VALIDOS = ['JAN','FEV','MAR','ABR','MAI','JUN','JUL','AGO','SET','OUT','NOV','DEZ'];
        const r = await fetch('/api/ultima_atualizacao_orcamento');
        if (!r.ok) return;
        const data = await r.json();
        const corte = (data.mes_corte_realizado || '').trim().toUpperCase();
        window._mesCortaRealizado = _MESES_VALIDOS.includes(corte) ? corte : '';
        console.log('[mes_corte] Carregado:', window._mesCortaRealizado || '(usando mês atual)');
    } catch (e) {
        console.warn('[mes_corte] Falha ao buscar:', e);
    }
}

// ==========================================
// HELPERS GERAIS
// ==========================================
function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
}

function derivarUnicos(coluna) {
    const set = new Set();
    state.allForecastData.forEach(r => {
        const v = String(r[coluna] || '').trim();
        if (v) set.add(v);
    });
    return [...set].sort();
}

function downloadCSV(filename, headers, rows) {
    const escapeStr = (v) => `"${String(v == null ? '' : v).replace(/"/g, '""')}"`;

    const escapeVal = (v) => {
        if (v === null || v === undefined || v === '') return '';
        // Apenas Number nativo vira número no CSV
        // Vírgula decimal para Google Sheets pt-BR reconhecer como número editável
        if (typeof v === 'number' && isFinite(v)) {
            return v.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        }
        return escapeStr(String(v));
    };

    const SEP = ';';
    const csv = [headers.map(escapeStr).join(SEP)]
        .concat(rows.map(r => r.map(escapeVal).join(SEP)))
        .join('\n');
    const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${filename}_${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    showToast(`✅ ${rows.length} linhas exportadas.`, 'success');
}

// ==========================================
// VIEW TYPE SWITCHER
// ==========================================
function switchViewType(type) {
    if (!VIEW_META[type]) return;
    state.viewType = type;

    ['forecast', 'realizado', 'orcamento', 'sap'].forEach(t => {
        const btn = document.getElementById(`view-btn-${t}`);
        if (!btn) return;
        if (t === type) {
            btn.classList.add('active');
            btn.classList.remove('text-slate-500');
        } else {
            btn.classList.remove('active');
            btn.classList.add('text-slate-500');
        }
    });

    const meta = VIEW_META[type];
    const badge = document.getElementById('cockpit-view-badge');
    if (badge) {
        badge.className = `inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-black uppercase tracking-wider ${meta.badgeBg}`;
        badge.innerHTML = `<i data-lucide="${meta.icon}" class="w-3 h-3"></i> ${meta.label}`;
    }

    const headerIcon = document.getElementById('cockpit-header-icon');
    if (headerIcon) {
        headerIcon.className = `p-3 rounded-xl bg-gradient-to-br ${meta.headerGradient} text-white shadow-lg transition-all`;
    }

    setText('kpi-label-total',   meta.kpiTotal);
    setText('kpi-label-passado', meta.kpiPassado);
    setText('kpi-sub-passado',   meta.kpiSubPassado);
    setText('kpi-label-futuro',  meta.kpiFuturo);
    setText('kpi-sub-futuro',    meta.kpiSubFuturo);

    const trendTitle = document.getElementById('trend-chart-title');
    if (trendTitle) {
        trendTitle.innerHTML = `<i data-lucide="line-chart" class="w-4 h-4 text-indigo-600 dark:text-indigo-400"></i> ${meta.chartTitle}`;
    }

    safeRenderIcons();
    fetchAllForecast();
}
