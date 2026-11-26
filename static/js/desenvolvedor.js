/* ==========================================================================
   DESENVOLVEDOR.JS — Console de DevTools e Administração
   Requer: common.js carregado antes
   ========================================================================== */

// ==========================================
// STATE LOCAL DO DESENVOLVEDOR
// ==========================================
let state = {
    // Saúde do sistema
    dbStatus: null,
    dbHealth: null,
    anomalies: [],

    // Fila pendente (mesma do Validador)
    pendingApprovals: [],
    allForecastData: [],
    colunasMeses: [],

    // Logs
    logs: [],

    // Usuários
    users: [],
    editingUserEmail: null,

    // Escopos
    scopes: [],
    editingScopeId: null,
    metadata: null,  // autocomplete

    // Backups
    backups: [],

    // Modal selecionado
    selectedSolicitacao: null,

    // Protege contra duplo clique
    isProcessing: false
};

// ==========================================
// BOOT
// ==========================================
window.addEventListener('DOMContentLoaded', async () => {
    const user = await checkSession('Desenvolvedor');
    if (!user) return;

    // Conecta Socket.IO (Dev também escuta fila pendente)
    connectSocket({
        onPendingQueueChanged: () => {
            console.log('🔄 Fila pendente mudou — refetch automático.');
            fetchPendingApprovals();
        },
        onNotification: (payload) => {
            if (payload.category === 'new_pending') {
                fetchPendingApprovals();
            }
        }
    });

    await loadDevConsole();
});

// ==========================================
// LOAD PRINCIPAL
// ==========================================
async function loadDevConsole() {
    // Carga inicial em paralelo (mais rápido)
    await Promise.all([
        fetchDbStatus(),
        fetchDbHealth(),
        fetchPendingApprovals(),
        fetchLogs(),
        fetchMetadata()
    ]);
    safeRenderIcons();
}

// ==========================================
// SAÚDE DO SISTEMA — DB STATUS
// ==========================================
async function fetchDbStatus() {
    const response = await apiFetch('/api/dev/db-status');
    if (!response || !response.ok) return;

    state.dbStatus = await response.json();
    renderDbStatus();
}

function renderDbStatus() {
    const container = document.getElementById('db-status-card');
    if (!container || !state.dbStatus) return;

    const s = state.dbStatus;
    const isOnline = s.status === 'online';
    const dotClass = isOnline
        ? 'bg-emerald-500 shadow-emerald-500/50'
        : 'bg-red-500 shadow-red-500/50';
    const statusLabel = isOnline ? 'Online' : 'Offline';
    const bloqueadoBadge = s.bloqueado_na_rede && s.bloqueado_na_rede.toLowerCase().includes('sim')
        ? '<span class="px-2 py-0.5 rounded-md bg-yellow-100 dark:bg-yellow-900/30 text-yellow-700 dark:text-yellow-400 text-[10px] font-bold">EXCEL ABERTO</span>'
        : '';

    container.innerHTML = `
        <div class="flex items-center gap-3 mb-3">
            <div class="w-3 h-3 rounded-full ${dotClass} shadow-lg animate-pulse"></div>
            <h3 class="font-black text-sm text-slate-700 dark:text-slate-200">Base de Dados</h3>
            <span class="text-[10px] font-bold uppercase ${isOnline ? 'text-emerald-600' : 'text-red-600'}">${statusLabel}</span>
            ${bloqueadoBadge}
        </div>
        <div class="space-y-1.5 text-xs">
            <div class="flex justify-between">
                <span class="text-slate-500">Arquivo</span>
                <span class="font-bold text-slate-700 dark:text-slate-300">${escapeHTML(s.file_name || '—')}</span>
            </div>
            <div class="flex justify-between">
                <span class="text-slate-500">Tamanho</span>
                <span class="font-bold text-slate-700 dark:text-slate-300">${escapeHTML(s.tamanho || '—')}</span>
            </div>
            <div class="flex justify-between">
                <span class="text-slate-500">Última modificação</span>
                <span class="font-bold text-slate-700 dark:text-slate-300">${escapeHTML(s.ultima_modificacao || '—')}</span>
            </div>
        </div>
    `;
}

// ==========================================
// SAÚDE DO SISTEMA — DB HEALTH
// ==========================================
async function fetchDbHealth() {
    const response = await apiFetch('/api/dev/db-health');
    if (!response || !response.ok) return;

    state.dbHealth = await response.json();
    renderDbHealth();
}

function renderDbHealth() {
    const container = document.getElementById('db-health-card');
    if (!container || !state.dbHealth) return;

    const h = state.dbHealth;
    const healthy = h.status === 'healthy';
    const orfaos = h.orfaos_sem_supervisor || [];
    const semDados = h.supervisores_sem_lancamento || [];

    const statusColor = healthy ? 'emerald' : 'yellow';
    const statusIcon = healthy ? 'check-circle-2' : 'alert-triangle';
    const statusLabel = healthy ? 'Saudável' : 'Atenção';

    let html = `
        <div class="flex items-center gap-3 mb-3">
            <i data-lucide="${statusIcon}" class="w-5 h-5 text-${statusColor}-500"></i>
            <h3 class="font-black text-sm text-slate-700 dark:text-slate-200">Integridade Cruzada</h3>
            <span class="text-[10px] font-bold uppercase text-${statusColor}-600">${statusLabel}</span>
        </div>
        <div class="space-y-1.5 text-xs mb-3">
            <div class="flex justify-between">
                <span class="text-slate-500">Total de usuários</span>
                <span class="font-bold text-slate-700 dark:text-slate-300">${h.total_usuarios || 0}</span>
            </div>
            <div class="flex justify-between">
                <span class="text-slate-500">CADs ativos na planilha</span>
                <span class="font-bold text-slate-700 dark:text-slate-300">${h.total_cads_ativos || 0}</span>
            </div>
        </div>
    `;

    if (orfaos.length > 0) {
        html += `
            <div class="mt-3 p-2 rounded-lg bg-yellow-50 dark:bg-yellow-900/10 border border-yellow-200 dark:border-yellow-900/30">
                <p class="text-[10px] font-bold uppercase text-yellow-700 dark:text-yellow-400 mb-1">⚠️ CADs sem supervisor (${orfaos.length})</p>
                <p class="text-[11px] text-slate-600 dark:text-slate-400">${escapeHTML(orfaos.slice(0, 10).join(', '))}${orfaos.length > 10 ? '...' : ''}</p>
            </div>
        `;
    }

    if (semDados.length > 0) {
        html += `
            <div class="mt-2 p-2 rounded-lg bg-orange-50 dark:bg-orange-900/10 border border-orange-200 dark:border-orange-900/30">
                <p class="text-[10px] font-bold uppercase text-orange-700 dark:text-orange-400 mb-1">📋 Supervisores sem lançamento (${semDados.length})</p>
                <p class="text-[11px] text-slate-600 dark:text-slate-400">${escapeHTML(semDados.slice(0, 10).join(', '))}${semDados.length > 10 ? '...' : ''}</p>
            </div>
        `;
    }

    container.innerHTML = html;
    safeRenderIcons();
}

// ==========================================
// ANOMALIAS
// ==========================================
async function fetchAnomalies() {
    showLoading('Detectando anomalias...');
    try {
        const response = await apiFetch('/api/dev/anomalies');
        if (!response || !response.ok) return;

        state.anomalies = await response.json();
        renderAnomalies();
    } finally {
        hideLoading();
    }
}

function renderAnomalies() {
    const list = document.getElementById('anomalies-list');
    if (!list) return;

    if (!state.anomalies || state.anomalies.length === 0) {
        list.innerHTML = `
            <div class="text-center py-8 text-slate-500 text-sm">
                <i data-lucide="check-circle-2" class="w-10 h-10 mx-auto mb-2 text-emerald-500"></i>
                <p>Nenhuma anomalia detectada.</p>
            </div>`;
        safeRenderIcons();
        return;
    }

    list.innerHTML = '';
    state.anomalies.forEach(a => {
        const tipo = String(a.tipo || '');
        const isZerado = tipo === 'ZERADO';
        const cor = isZerado ? 'slate' : 'red';
        const icon = isZerado ? 'circle-slash' : 'alert-octagon';

        const item = document.createElement('div');
        item.className = `p-3 border-b border-slate-100 dark:border-slate-800 border-l-4 border-l-${cor}-500`;
        item.innerHTML = `
            <div class="flex items-start gap-3">
                <i data-lucide="${icon}" class="w-4 h-4 text-${cor}-500 flex-shrink-0 mt-0.5"></i>
                <div class="flex-1 min-w-0">
                    <div class="flex items-center gap-2 mb-1">
                        <span class="text-[10px] font-bold uppercase px-2 py-0.5 rounded-md bg-${cor}-100 dark:bg-${cor}-900/30 text-${cor}-700 dark:text-${cor}-400">${escapeHTML(tipo)}</span>
                        <span class="text-xs font-bold text-slate-700 dark:text-slate-200">${escapeHTML(a.localizacao || '')}</span>
                    </div>
                    <p class="text-[11px] text-slate-500">${escapeHTML(a.detalhe || '')}</p>
                </div>
            </div>
        `;
        list.appendChild(item);
    });
    safeRenderIcons();
}

// ==========================================
// SANITIZAÇÃO DO BANCO
// ==========================================
async function sanitizeDatabase() {
    if (state.isProcessing) return;

    const confirmacao = await showConfirm(
        'Esta ação vai limpar espaços, normalizar strings e gerar um backup automático antes. Continuar?',
        { confirmText: 'Sim, sanitizar', cancelText: 'Cancelar' }
    );
    if (!confirmacao) return;

    state.isProcessing = true;
    showLoading('Sanitizando base de dados...');

    try {
        const response = await apiFetch('/api/dev/sanitize-db', { method: 'POST' });
        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || 'Saneamento concluído.', 'success');
            await fetchDbHealth();
            await fetchBackups();
        } else {
            showToast(res.message || 'Falha ao sanitizar.', 'error');
        }
    } finally {
        state.isProcessing = false;
        hideLoading();
    }
}

// ==========================================
// FETCH FORECAST GLOBAL (para comparativo no modal)
// ==========================================
async function fetchAllForecast() {
    const response = await apiFetch('/api/forecast/global');
    if (!response || !response.ok) return;

    const data = await response.json();
    if (data.error) {
        showToast(data.error, 'error');
        return;
    }

    state.colunasMeses = data.colunas_meses || [];
    state.allForecastData = data.dados || [];
}

// ==========================================
// FILA DE APROVAÇÕES PENDENTES
// ==========================================
async function fetchPendingApprovals() {
    const response = await apiFetch('/api/approvals');
    if (!response || !response.ok) return;

    const data = await response.json();
    state.pendingApprovals = Array.isArray(data) ? data : [];
    renderPendingTable();
    updatePendingBadge();
}

function updatePendingBadge() {
    const badge = document.getElementById('pending-count-badge');
    const headerCount = document.getElementById('pending-count-header');

    const total = state.pendingApprovals.length;

    if (badge) {
        if (total > 0) {
            badge.textContent = total > 99 ? '99+' : String(total);
            badge.classList.remove('hidden');
        } else {
            badge.classList.add('hidden');
        }
    }

    if (headerCount) headerCount.textContent = String(total);
}

function renderPendingTable() {
    const tbody = document.getElementById('pending-table-body');
    const emptyState = document.getElementById('pending-empty-state');
    if (!tbody) return;

    if (state.pendingApprovals.length === 0) {
        tbody.innerHTML = '';
        if (emptyState) emptyState.classList.remove('hidden');
        return;
    }

    if (emptyState) emptyState.classList.add('hidden');

    tbody.innerHTML = '';
    state.pendingApprovals.forEach(sol => {
        const tr = document.createElement('tr');
        tr.className = 'hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors border-b border-slate-100 dark:border-slate-800';

        let totalImpacto = 0;
        try {
            const valores = JSON.parse(sol.Valores_JSON || '{}');
            Object.values(valores).forEach(v => { totalImpacto += parseValorSeguro(v); });
        } catch (_) {
            totalImpacto = 0;
        }

        const justificativaShort = String(sol.Justificativa || '').substring(0, 80)
            + (String(sol.Justificativa || '').length > 80 ? '...' : '');

        tr.innerHTML = `
            <td class="py-4 px-6">
                <div class="text-xs font-bold text-indigo-600 dark:text-indigo-400">${escapeHTML(sol.Operador || '')}</div>
                <div class="text-[10px] text-slate-400 mt-0.5">${escapeHTML(sol.Cluster || '')}</div>
                <div class="text-[10px] text-slate-400">${escapeHTML(sol.Data_Hora || '')}</div>
            </td>
            <td class="py-4 px-6">
                <div class="font-extrabold text-brand-blue dark:text-white text-sm">${escapeHTML(sol.CAD || '')}</div>
                <div class="text-xs text-slate-500 mt-0.5">${escapeHTML(sol.Categoria || '')}</div>
                <div class="text-[10px] text-slate-400 italic">${escapeHTML(sol.Sub_Categoria || '')}</div>
            </td>
            <td class="py-4 px-6 text-xs text-slate-600 dark:text-slate-300 max-w-xs">
                <p class="italic">"${escapeHTML(justificativaShort)}"</p>
            </td>
            <td class="py-4 px-6 text-right">
                <div class="font-black text-sm text-indigo-600 dark:text-indigo-400">${formatCurrency(totalImpacto)}</div>
                <div class="text-[10px] text-slate-400 mt-0.5">Total proposto</div>
            </td>
            <td class="py-4 px-6 text-center">
                <button class="btn-review-sol px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-bold inline-flex items-center gap-2 transition-colors"
                        data-id="${escapeHTML(String(sol.ID))}">
                    <i data-lucide="eye" class="w-4 h-4 pointer-events-none"></i>
                    Analisar
                </button>
            </td>
        `;
        tbody.appendChild(tr);
    });

    tbody.querySelectorAll('.btn-review-sol').forEach(btn => {
        btn.addEventListener('click', () => openSolicitacaoDetail(btn.dataset.id));
    });

    safeRenderIcons();
}

// ==========================================
// MODAL DE DETALHE DA SOLICITAÇÃO
// ==========================================
async function openSolicitacaoDetail(solicitacaoId) {
    const sol = state.pendingApprovals.find(s => String(s.ID) === String(solicitacaoId));
    if (!sol) {
        showToast('Solicitação não encontrada (talvez já tenha sido processada).', 'warning');
        fetchPendingApprovals();
        return;
    }

    state.selectedSolicitacao = sol;

    const modal = document.getElementById('detail-modal');
    if (!modal) {
        showToast('Modal de detalhe não encontrado no HTML.', 'error');
        return;
    }

    // Garante que o forecast global está carregado (lazy load)
    if (state.allForecastData.length === 0) {
        showLoading('Carregando dados nacionais...');
        try {
            await fetchAllForecast();
        } finally {
            hideLoading();
        }
    }

    const titleEl = document.getElementById('detail-modal-title');
    const subtitleEl = document.getElementById('detail-modal-subtitle');
    const operadorEl = document.getElementById('detail-modal-operador');
    const dataEl = document.getElementById('detail-modal-data');
    const justEl = document.getElementById('detail-modal-justificativa');

    if (titleEl) {
        titleEl.innerHTML = `${escapeHTML(sol.CAD || '')} <span class="text-yellow-400">|</span> ${escapeHTML(sol.Categoria || '')}`;
    }
    if (subtitleEl) subtitleEl.textContent = sol.Sub_Categoria || '';
    if (operadorEl) {
        operadorEl.innerHTML = `<strong>${escapeHTML(sol.Operador || '')}</strong> · ${escapeHTML(sol.Cluster || '')}`;
    }
    if (dataEl) dataEl.textContent = sol.Data_Hora || '';
    if (justEl) justEl.textContent = sol.Justificativa || '';

    renderComparativoTable(sol);

    modal.classList.remove('hide', 'hidden');
    modal.classList.add('show');
    safeRenderIcons();
}

function closeSolicitacaoDetail() {
    const modal = document.getElementById('detail-modal');
    if (modal) {
        modal.classList.remove('show');
        modal.classList.add('hide', 'hidden');
    }
    state.selectedSolicitacao = null;
}

function renderComparativoTable(sol) {
    const container = document.getElementById('detail-comparativo');
    if (!container) return;

    const linhaOriginal = state.allForecastData.find(r =>
        String(r['CAD'] || '').trim() === String(sol.CAD || '').trim()
        && String(r['CATEGORIA'] || '').trim() === String(sol.Categoria || '').trim()
        && String(r['SUB CATEGORIA'] || '').trim() === String(sol.Sub_Categoria || '').trim()
    );

    let valoresNovos = {};
    try {
        valoresNovos = JSON.parse(sol.Valores_JSON || '{}');
    } catch (e) {
        console.error('JSON corrompido na solicitação:', e);
        container.innerHTML = `
            <div class="text-center py-6 text-red-500 text-sm font-bold">
                ⚠️ Os valores desta solicitação estão corrompidos. Recomenda-se rejeitar.
            </div>`;
        return;
    }

    if (state.colunasMeses.length === 0) {
        container.innerHTML = `
            <div class="text-center py-6 text-slate-500 text-sm">
                Aguardando dados do forecast nacional...
            </div>`;
        return;
    }

    let totalAntigo = 0;
    let totalNovo = 0;
    let html = `
        <table class="w-full text-sm">
            <thead>
                <tr class="text-xs uppercase font-semibold text-slate-500 dark:text-slate-400 border-b border-slate-200 dark:border-slate-700">
                    <th class="py-2 px-3 text-left">Mês</th>
                    <th class="py-2 px-3 text-right">Atual</th>
                    <th class="py-2 px-3 text-right">Proposto</th>
                    <th class="py-2 px-3 text-right">Variação</th>
                </tr>
            </thead>
            <tbody>
    `;

    state.colunasMeses.forEach(mes => {
        const valAntigo = linhaOriginal ? (parseValorSeguro(linhaOriginal[mes])) : 0;
        const valNovo = parseValorSeguro(valoresNovos[mes]);
        const temNovo = !isNaN(valNovo);
        const valNovoFinal = temNovo ? valNovo : valAntigo;
        const variacao = valNovoFinal - valAntigo;

        totalAntigo += valAntigo;
        totalNovo += valNovoFinal;

        const variationClass = variacao > 0
            ? 'text-emerald-600 dark:text-emerald-400'
            : variacao < 0
                ? 'text-red-600 dark:text-red-400'
                : 'text-slate-400';

        const variationSign = variacao > 0 ? '+' : '';
        const highlightClass = temNovo && variacao !== 0
            ? 'bg-yellow-50 dark:bg-yellow-900/10 font-bold'
            : '';

        html += `
            <tr class="border-b border-slate-100 dark:border-slate-800 ${highlightClass}">
                <td class="py-2 px-3 font-semibold">${escapeHTML(mes)}</td>
                <td class="py-2 px-3 text-right text-slate-600 dark:text-slate-400">${formatNumber(valAntigo)}</td>
                <td class="py-2 px-3 text-right ${temNovo ? 'text-indigo-600 dark:text-indigo-400 font-bold' : 'text-slate-400'}">${formatNumber(valNovoFinal)}</td>
                <td class="py-2 px-3 text-right ${variationClass} font-semibold">${variationSign}${formatNumber(variacao)}</td>
            </tr>
        `;
    });

    const variacaoTotal = totalNovo - totalAntigo;
    const variacaoTotalClass = variacaoTotal > 0
        ? 'text-emerald-600 dark:text-emerald-400'
        : variacaoTotal < 0
            ? 'text-red-600 dark:text-red-400'
            : 'text-slate-400';
    const variacaoTotalSign = variacaoTotal > 0 ? '+' : '';

    html += `
            </tbody>
            <tfoot>
                <tr class="border-t-2 border-slate-300 dark:border-slate-600 font-black">
                    <td class="py-3 px-3 text-xs uppercase">Total Anual</td>
                    <td class="py-3 px-3 text-right">${formatCurrency(totalAntigo)}</td>
                    <td class="py-3 px-3 text-right text-indigo-600 dark:text-indigo-400">${formatCurrency(totalNovo)}</td>
                    <td class="py-3 px-3 text-right ${variacaoTotalClass}">${variacaoTotalSign}${formatCurrency(variacaoTotal)}</td>
                </tr>
            </tfoot>
        </table>
    `;

    container.innerHTML = html;

    // KPIs opcionais
    const kpiAntigoEl = document.getElementById('detail-kpi-antigo');
    const kpiNovoEl = document.getElementById('detail-kpi-novo');
    const kpiVariacaoEl = document.getElementById('detail-kpi-variacao');

    if (kpiAntigoEl) kpiAntigoEl.textContent = formatCurrency(totalAntigo);
    if (kpiNovoEl) kpiNovoEl.textContent = formatCurrency(totalNovo);
    if (kpiVariacaoEl) {
        kpiVariacaoEl.textContent = `${variacaoTotalSign}${formatCurrency(variacaoTotal)}`;
        kpiVariacaoEl.className = `text-2xl font-black ${variacaoTotalClass}`;
    }
}

// ==========================================
// AÇÕES: APROVAR / REJEITAR
// ==========================================
async function approveSolicitacao() {
    if (state.isProcessing) return;
    if (!state.selectedSolicitacao) {
        showToast('Nenhuma solicitação selecionada.', 'warning');
        return;
    }

    const sol = state.selectedSolicitacao;
    const confirmacao = await showConfirm(
        `Confirmar APROVAÇÃO da solicitação de ${sol.Operador} para ${sol.CAD} | ${sol.Sub_Categoria}?`,
        { confirmText: 'Sim, aprovar', cancelText: 'Cancelar' }
    );

    if (!confirmacao) return;
    await processAction(sol.ID, 'APPROVE');
}

async function rejectSolicitacao() {
    if (state.isProcessing) return;
    if (!state.selectedSolicitacao) {
        showToast('Nenhuma solicitação selecionada.', 'warning');
        return;
    }

    const sol = state.selectedSolicitacao;
    const confirmacao = await showConfirm(
        `Confirmar REJEIÇÃO da solicitação de ${sol.Operador} para ${sol.CAD} | ${sol.Sub_Categoria}?`,
        { confirmText: 'Sim, rejeitar', cancelText: 'Cancelar', danger: true }
    );

    if (!confirmacao) return;
    await processAction(sol.ID, 'REJECT');
}

async function processAction(solicitacaoId, action) {
    state.isProcessing = true;
    showLoading(action === 'APPROVE' ? 'Aprovando solicitação...' : 'Rejeitando solicitação...');

    try {
        const response = await apiFetch('/api/approvals/action', {
            method: 'POST',
            body: JSON.stringify({ id: solicitacaoId, action })
        });

        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(
                action === 'APPROVE'
                    ? '🟢 Solicitação aprovada com sucesso.'
                    : '🔴 Solicitação rejeitada com sucesso.',
                action === 'APPROVE' ? 'success' : 'warning'
            );
            closeSolicitacaoDetail();
            await fetchPendingApprovals();
            await fetchLogs();
            if (action === 'APPROVE') {
                await fetchAllForecast();
            }
        } else {
            showToast(res.message || 'Falha ao processar.', 'error');
        }
    } finally {
        state.isProcessing = false;
        hideLoading();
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
    state.logs.slice(0, 100).forEach(log => {
        const operador = String(log.Operador || '');
        const isAprovador = operador.toLowerCase().includes('aprovador');
        const corBorda = isAprovador
            ? 'border-l-4 border-emerald-500'
            : 'border-l-4 border-slate-300 dark:border-slate-700';

        const item = document.createElement('div');
        item.className = `p-3 border-b border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/30 ${corBorda}`;
        item.innerHTML = `
            <div class="flex items-start justify-between gap-2">
                <div class="flex-1 min-w-0">
                    <p class="text-xs font-bold text-indigo-600 dark:text-indigo-400">${escapeHTML(operador)}</p>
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
// METADADOS (autocomplete dos forms)
// ==========================================
async function fetchMetadata() {
    const response = await apiFetch('/api/dev/metadata');
    if (!response || !response.ok) return;

    const data = await response.json();
    if (data.error) {
        showToast(data.error, 'error');
        return;
    }
    state.metadata = data;
}

// ==========================================
// CRUD DE USUÁRIOS — LISTAR
// ==========================================
async function fetchUsers() {
    const response = await apiFetch('/api/dev/users');
    if (!response || !response.ok) return;

    const data = await response.json();
    state.users = Array.isArray(data) ? data : [];
    renderUsersTable();
}

function renderUsersTable() {
    const tbody = document.getElementById('users-table-body');
    const emptyState = document.getElementById('users-empty-state');
    if (!tbody) return;

    // Filtro de busca
    const searchEl = document.getElementById('users-search');
    const searchVal = (searchEl ? searchEl.value : '').toLowerCase().trim();

    let filtrados = state.users;
    if (searchVal) {
        filtrados = state.users.filter(u =>
            String(u.email || '').toLowerCase().includes(searchVal)
            || String(u.nome || '').toLowerCase().includes(searchVal)
            || String(u.nivel || '').toLowerCase().includes(searchVal)
            || String(u.cluster || '').toLowerCase().includes(searchVal)
        );
    }

    if (filtrados.length === 0) {
        tbody.innerHTML = '';
        if (emptyState) emptyState.classList.remove('hidden');
        return;
    }
    if (emptyState) emptyState.classList.add('hidden');

    // Cor por nível
    const corNivel = {
        'Supervisor': 'indigo',
        'Gerente': 'purple',
        'Validador': 'emerald',
        'Desenvolvedor': 'red'
    };

    tbody.innerHTML = '';
    filtrados.forEach(u => {
        const nivel = String(u.nivel || 'Supervisor');
        const cor = corNivel[nivel] || 'slate';
        const cadLabel = String(u.cad_label || '').substring(0, 50)
            + (String(u.cad_label || '').length > 50 ? '...' : '');

        const tr = document.createElement('tr');
        tr.className = 'hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors border-b border-slate-100 dark:border-slate-800';
        tr.innerHTML = `
            <td class="py-3 px-4">
                <div class="font-bold text-sm text-slate-700 dark:text-slate-200">${escapeHTML(u.nome || '')}</div>
                <div class="text-[11px] text-slate-500">${escapeHTML(u.email || '')}</div>
            </td>
            <td class="py-3 px-4">
                <span class="px-2 py-1 rounded-md bg-${cor}-100 dark:bg-${cor}-900/30 text-${cor}-700 dark:text-${cor}-400 text-[10px] font-bold uppercase">
                    ${escapeHTML(nivel)}
                </span>
            </td>
            <td class="py-3 px-4 text-xs text-slate-600 dark:text-slate-400">${escapeHTML(u.cluster || '—')}</td>
            <td class="py-3 px-4 text-[11px] text-slate-500">${escapeHTML(cadLabel || '—')}</td>
            <td class="py-3 px-4 text-right">
                <button class="btn-edit-user p-2 rounded-lg hover:bg-indigo-100 dark:hover:bg-indigo-900/40 text-indigo-600 dark:text-indigo-400"
                        data-email="${escapeHTML(u.email)}"
                        title="Editar">
                    <i data-lucide="edit-3" class="w-4 h-4 pointer-events-none"></i>
                </button>
                <button class="btn-delete-user p-2 rounded-lg hover:bg-red-100 dark:hover:bg-red-900/40 text-red-600 dark:text-red-400"
                        data-email="${escapeHTML(u.email)}"
                        data-nome="${escapeHTML(u.nome)}"
                        title="Excluir">
                    <i data-lucide="trash-2" class="w-4 h-4 pointer-events-none"></i>
                </button>
            </td>
        `;
        tbody.appendChild(tr);
    });

    tbody.querySelectorAll('.btn-edit-user').forEach(btn => {
        btn.addEventListener('click', () => openUserModal(btn.dataset.email));
    });
    tbody.querySelectorAll('.btn-delete-user').forEach(btn => {
        btn.addEventListener('click', () => confirmDeleteUser(btn.dataset.email, btn.dataset.nome));
    });

    safeRenderIcons();
}

const handleUsersSearchDebounced = debounce(() => renderUsersTable(), 250);
function handleUsersSearch() { handleUsersSearchDebounced(); }

// ==========================================
// MODAL DE USUÁRIO (criar / editar)
// ==========================================
function openUserModal(email = null) {
    const modal = document.getElementById('user-modal');
    if (!modal) {
        showToast('Modal de usuário não encontrado no HTML.', 'error');
        return;
    }

    const titleEl = document.getElementById('user-modal-title');
    const nomeInput = document.getElementById('user-input-nome');
    const emailInput = document.getElementById('user-input-email');
    const perfilSelect = document.getElementById('user-input-perfil');

    state.editingUserEmail = email;

    if (email) {
        // Modo edição
        const user = state.users.find(u => String(u.email).toLowerCase() === String(email).toLowerCase());
        if (!user) {
            showToast('Usuário não encontrado.', 'error');
            return;
        }
        if (titleEl) titleEl.textContent = 'Editar Usuário';
        if (nomeInput) nomeInput.value = user.nome || '';
        if (emailInput) {
            emailInput.value = user.email || '';
            emailInput.disabled = true;  // não permite mudar e-mail (chave primária)
        }
        if (perfilSelect) {
            // Mapeia o nivel de volta pro perfil do Excel
            const perfilMap = {
                'Supervisor': 'supervisor',
                'Gerente': 'gerente',
                'Validador': 'validador',
                'Desenvolvedor': 'desenvolvedor'
            };
            perfilSelect.value = perfilMap[user.nivel] || 'supervisor';
        }
    } else {
        // Modo criação
        if (titleEl) titleEl.textContent = 'Novo Usuário';
        if (nomeInput) nomeInput.value = '';
        if (emailInput) {
            emailInput.value = '';
            emailInput.disabled = false;
        }
        if (perfilSelect) perfilSelect.value = 'supervisor';
    }

    modal.classList.remove('hide', 'hidden');
    modal.classList.add('show');
    safeRenderIcons();
}

function closeUserModal() {
    const modal = document.getElementById('user-modal');
    if (modal) {
        modal.classList.remove('show');
        modal.classList.add('hide', 'hidden');
    }
    state.editingUserEmail = null;
}

async function saveUser() {
    if (state.isProcessing) return;

    const nome = (document.getElementById('user-input-nome')?.value || '').trim();
    const email = (document.getElementById('user-input-email')?.value || '').trim().toLowerCase();
    const perfil = (document.getElementById('user-input-perfil')?.value || '').trim().toLowerCase();

    if (!nome || !email) {
        showToast('Nome e e-mail são obrigatórios.', 'warning');
        return;
    }

    // Validação simples de e-mail
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
        showToast('E-mail em formato inválido.', 'warning');
        return;
    }

    state.isProcessing = true;
    showLoading('Salvando usuário...');

    try {
        const response = await apiFetch('/api/dev/users', {
            method: 'POST',
            body: JSON.stringify({ nome, usuario: email, perfil })
        });
        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || 'Usuário salvo.', 'success');
            closeUserModal();
            await fetchUsers();
        } else {
            showToast(res.message || 'Falha ao salvar.', 'error');
        }
    } finally {
        state.isProcessing = false;
        hideLoading();
    }
}

async function confirmDeleteUser(email, nome) {
    if (state.isProcessing) return;

    const confirmacao = await showConfirm(
        `Excluir o usuário "${nome}" (${email})? Esta ação não pode ser desfeita.`,
        { confirmText: 'Sim, excluir', cancelText: 'Cancelar', danger: true }
    );
    if (!confirmacao) return;

    state.isProcessing = true;
    showLoading('Excluindo usuário...');

    try {
        const response = await apiFetch('/api/dev/users', {
            method: 'DELETE',
            body: JSON.stringify({ usuario: email })
        });
        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || 'Usuário excluído.', 'success');
            await fetchUsers();
        } else {
            showToast(res.message || 'Falha ao excluir.', 'error');
        }
    } finally {
        state.isProcessing = false;
        hideLoading();
    }
}

// ==========================================
// IMPORT DE PLANILHA DE USUÁRIOS
// ==========================================
function openUserImportDialog() {
    const input = document.getElementById('user-import-file');
    if (!input) {
        showToast('Input de upload não encontrado.', 'error');
        return;
    }
    input.click();
}

async function handleUserImportFile(event) {
    const file = event.target.files[0];
    if (!file) return;

    if (state.isProcessing) return;

    if (!/\.(xlsx|xls)$/i.test(file.name)) {
        showToast('Apenas arquivos .xlsx ou .xls.', 'warning');
        event.target.value = '';
        return;
    }

    if (file.size > 16 * 1024 * 1024) {
        showToast('Arquivo muito grande (máx 16MB).', 'warning');
        event.target.value = '';
        return;
    }

    const confirmacao = await showConfirm(
        `Importar planilha "${file.name}"? Usuários existentes serão atualizados, novos serão criados. As colunas obrigatórias são: NOME, USUARIO, PERFIL.`,
        { confirmText: 'Sim, importar', cancelText: 'Cancelar' }
    );

    if (!confirmacao) {
        event.target.value = '';
        return;
    }

    state.isProcessing = true;
    showLoading('Importando planilha...');

    try {
        const formData = new FormData();
        formData.append('file', file);

        const response = await apiFetchForm('/api/dev/users/import', formData);
        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || 'Importação concluída.', 'success', 6000);
            await fetchUsers();
        } else {
            showToast(res.message || 'Falha na importação.', 'error', 6000);
        }
    } finally {
        state.isProcessing = false;
        hideLoading();
        event.target.value = '';  // permite re-importar o mesmo arquivo
    }
}

// ==========================================
// CRUD DE ESCOPOS — LISTAR
// ==========================================
async function fetchScopes() {
    const response = await apiFetch('/api/dev/scopes');
    if (!response || !response.ok) return;

    const data = await response.json();
    state.scopes = Array.isArray(data) ? data : [];
    renderScopesTable();
}

function renderScopesTable() {
    const tbody = document.getElementById('scopes-table-body');
    const emptyState = document.getElementById('scopes-empty-state');
    if (!tbody) return;

    const searchEl = document.getElementById('scopes-search');
    const searchVal = (searchEl ? searchEl.value : '').toLowerCase().trim();

    let filtrados = state.scopes;
    if (searchVal) {
        filtrados = state.scopes.filter(s =>
            String(s['CAD'] || '').toLowerCase().includes(searchVal)
            || String(s['Cluster'] || '').toLowerCase().includes(searchVal)
            || String(s['Supervisor'] || '').toLowerCase().includes(searchVal)
            || String(s['Gerente'] || '').toLowerCase().includes(searchVal)
            || String(s['SUB CATEGORIA'] || '').toLowerCase().includes(searchVal)
            || String(s['Categorias'] || '').toLowerCase().includes(searchVal)
        );
    }

    if (filtrados.length === 0) {
        tbody.innerHTML = '';
        if (emptyState) emptyState.classList.remove('hidden');
        return;
    }
    if (emptyState) emptyState.classList.add('hidden');

    tbody.innerHTML = '';
    filtrados.forEach(s => {
        const id = s.original_id;
        const tr = document.createElement('tr');
        tr.className = 'hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors border-b border-slate-100 dark:border-slate-800';
        tr.innerHTML = `
            <td class="py-3 px-4">
                <div class="font-bold text-sm text-brand-blue dark:text-white">${escapeHTML(s['CAD'] || '—')}</div>
                <div class="text-[11px] text-slate-500">${escapeHTML(s['Cluster'] || '—')}</div>
            </td>
            <td class="py-3 px-4">
                <div class="text-xs font-semibold text-slate-700 dark:text-slate-200">${escapeHTML(s['Supervisor'] || '—')}</div>
                <div class="text-[10px] text-slate-500">${escapeHTML(s['Email Sup'] || '')}</div>
            </td>
            <td class="py-3 px-4">
                <div class="text-xs font-semibold text-slate-700 dark:text-slate-200">${escapeHTML(s['Gerente'] || '—')}</div>
                <div class="text-[10px] text-slate-500">${escapeHTML(s['Email Gerente'] || '')}</div>
            </td>
            <td class="py-3 px-4">
                <div class="text-xs font-semibold text-slate-700 dark:text-slate-200">${escapeHTML(s['Categorias'] || '—')}</div>
                <div class="text-[10px] text-slate-500 italic">${escapeHTML(s['SUB CATEGORIA'] || '')}</div>
                <div class="text-[10px] text-slate-400 mt-0.5">${escapeHTML(s['Conta contábil'] || '')}</div>
            </td>
            <td class="py-3 px-4 text-right">
                <button class="btn-edit-scope p-2 rounded-lg hover:bg-indigo-100 dark:hover:bg-indigo-900/40 text-indigo-600 dark:text-indigo-400"
                        data-id="${escapeHTML(String(id))}"
                        title="Editar">
                    <i data-lucide="edit-3" class="w-4 h-4 pointer-events-none"></i>
                </button>
                <button class="btn-delete-scope p-2 rounded-lg hover:bg-red-100 dark:hover:bg-red-900/40 text-red-600 dark:text-red-400"
                        data-id="${escapeHTML(String(id))}"
                        data-label="${escapeHTML(String(s['CAD'] || '') + ' | ' + String(s['SUB CATEGORIA'] || ''))}"
                        title="Excluir">
                    <i data-lucide="trash-2" class="w-4 h-4 pointer-events-none"></i>
                </button>
            </td>
        `;
        tbody.appendChild(tr);
    });

    tbody.querySelectorAll('.btn-edit-scope').forEach(btn => {
        btn.addEventListener('click', () => openScopeModal(btn.dataset.id));
    });
    tbody.querySelectorAll('.btn-delete-scope').forEach(btn => {
        btn.addEventListener('click', () => confirmDeleteScope(btn.dataset.id, btn.dataset.label));
    });

    safeRenderIcons();
}

const handleScopesSearchDebounced = debounce(() => renderScopesTable(), 250);
function handleScopesSearch() { handleScopesSearchDebounced(); }

// ==========================================
// MODAL DE ESCOPO (criar / editar)
// ==========================================
function openScopeModal(scopeId = null) {
    const modal = document.getElementById('scope-modal');
    if (!modal) {
        showToast('Modal de escopo não encontrado no HTML.', 'error');
        return;
    }

    const titleEl = document.getElementById('scope-modal-title');
    state.editingScopeId = scopeId;

    // Popula datalists de autocomplete
    populateScopeDatalists();

    const fields = {
        cad: document.getElementById('scope-input-cad'),
        cluster: document.getElementById('scope-input-cluster'),
        supervisor: document.getElementById('scope-input-supervisor'),
        email_sup: document.getElementById('scope-input-email-sup'),
        gerente: document.getElementById('scope-input-gerente'),
        email_ger: document.getElementById('scope-input-email-ger'),
        categoria: document.getElementById('scope-input-categoria'),
        sub_categoria: document.getElementById('scope-input-sub'),
        conta: document.getElementById('scope-input-conta')
    };

    if (scopeId !== null && scopeId !== undefined && scopeId !== '') {
        // Modo edição
        const scope = state.scopes.find(s => String(s.original_id) === String(scopeId));
        if (!scope) {
            showToast('Vínculo não encontrado.', 'error');
            return;
        }
        if (titleEl) titleEl.textContent = 'Editar Vínculo';
        if (fields.cad) fields.cad.value = scope['CAD'] || '';
        if (fields.cluster) fields.cluster.value = scope['Cluster'] || '';
        if (fields.supervisor) fields.supervisor.value = scope['Supervisor'] || '';
        if (fields.email_sup) fields.email_sup.value = scope['Email Sup'] || '';
        if (fields.gerente) fields.gerente.value = scope['Gerente'] || '';
        if (fields.email_ger) fields.email_ger.value = scope['Email Gerente'] || '';
        if (fields.categoria) fields.categoria.value = scope['Categorias'] || '';
        if (fields.sub_categoria) fields.sub_categoria.value = scope['SUB CATEGORIA'] || '';
        if (fields.conta) fields.conta.value = scope['Conta contábil'] || '';
    } else {
        // Modo criação
        if (titleEl) titleEl.textContent = 'Novo Vínculo';
        Object.values(fields).forEach(f => { if (f) f.value = ''; });
    }

    modal.classList.remove('hide', 'hidden');
    modal.classList.add('show');
    safeRenderIcons();
}

function populateScopeDatalists() {
    if (!state.metadata) return;

    const fillDatalist = (id, values) => {
        const dl = document.getElementById(id);
        if (!dl) return;
        dl.innerHTML = '';
        (values || []).forEach(v => {
            const opt = document.createElement('option');
            opt.value = v;
            dl.appendChild(opt);
        });
    };

    fillDatalist('dl-cads', state.metadata.cads);
    fillDatalist('dl-supervisores', state.metadata.supervisores);
    fillDatalist('dl-gerentes', state.metadata.gerentes);
    fillDatalist('dl-emails-sup', state.metadata.emails_sup);
    fillDatalist('dl-emails-ger', state.metadata.emails_ger);
    fillDatalist('dl-sub-categorias', state.metadata.sub_categorias);
    fillDatalist('dl-categorias', (state.metadata.cats_accounts || []).map(c => c.categoria));
}

// Autocomplete: ao escolher supervisor, preenche e-mail automaticamente
function autofillScopeSupervisorEmail() {
    if (!state.metadata) return;
    const supInput = document.getElementById('scope-input-supervisor');
    const emailInput = document.getElementById('scope-input-email-sup');
    if (!supInput || !emailInput) return;

    const map = state.metadata.supervisores_map || {};
    const sup = (supInput.value || '').trim();
    if (sup && map[sup] && !emailInput.value.trim()) {
        emailInput.value = map[sup];
    }
}

function autofillScopeGerenteEmail() {
    if (!state.metadata) return;
    const gerInput = document.getElementById('scope-input-gerente');
    const emailInput = document.getElementById('scope-input-email-ger');
    if (!gerInput || !emailInput) return;

    const map = state.metadata.gerentes_map || {};
    const ger = (gerInput.value || '').trim();
    if (ger && map[ger] && !emailInput.value.trim()) {
        emailInput.value = map[ger];
    }
}

function autofillScopeContaContabil() {
    if (!state.metadata) return;
    const catInput = document.getElementById('scope-input-categoria');
    const contaInput = document.getElementById('scope-input-conta');
    if (!catInput || !contaInput) return;

    const lista = state.metadata.cats_accounts || [];
    const cat = (catInput.value || '').trim();
    if (cat && !contaInput.value.trim()) {
        const match = lista.find(c => c.categoria === cat);
        if (match) contaInput.value = match.conta || '';
    }
}

function closeScopeModal() {
    const modal = document.getElementById('scope-modal');
    if (modal) {
        modal.classList.remove('show');
        modal.classList.add('hide', 'hidden');
    }
    state.editingScopeId = null;
}

async function saveScope() {
    if (state.isProcessing) return;

    const payload = {
        cad: (document.getElementById('scope-input-cad')?.value || '').trim(),
        cluster: (document.getElementById('scope-input-cluster')?.value || '').trim(),
        supervisor: (document.getElementById('scope-input-supervisor')?.value || '').trim(),
        email_sup: (document.getElementById('scope-input-email-sup')?.value || '').trim().toLowerCase(),
        gerente: (document.getElementById('scope-input-gerente')?.value || '').trim(),
        email_ger: (document.getElementById('scope-input-email-ger')?.value || '').trim().toLowerCase(),
        categoria: (document.getElementById('scope-input-categoria')?.value || '').trim(),
        sub_categoria: (document.getElementById('scope-input-sub')?.value || '').trim(),
        conta: (document.getElementById('scope-input-conta')?.value || '').trim(),
        original_id: state.editingScopeId
    };

    if (!payload.cad || !payload.cluster) {
        showToast('CAD e Cluster são obrigatórios.', 'warning');
        return;
    }

    // Validação leve de e-mails (se preenchidos)
    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (payload.email_sup && !emailRegex.test(payload.email_sup)) {
        showToast('E-mail do Supervisor em formato inválido.', 'warning');
        return;
    }
    if (payload.email_ger && !emailRegex.test(payload.email_ger)) {
        showToast('E-mail do Gerente em formato inválido.', 'warning');
        return;
    }

    state.isProcessing = true;
    showLoading('Salvando vínculo...');

    try {
        const response = await apiFetch('/api/dev/scopes', {
            method: 'POST',
            body: JSON.stringify(payload)
        });
        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || 'Vínculo salvo.', 'success');
            closeScopeModal();
            await fetchScopes();
            await fetchMetadata();  // recarrega autocomplete
        } else {
            showToast(res.message || 'Falha ao salvar.', 'error');
        }
    } finally {
        state.isProcessing = false;
        hideLoading();
    }
}

async function confirmDeleteScope(scopeId, label) {
    if (state.isProcessing) return;

    const confirmacao = await showConfirm(
        `Excluir o vínculo "${label}"? Esta ação não pode ser desfeita.`,
        { confirmText: 'Sim, excluir', cancelText: 'Cancelar', danger: true }
    );
    if (!confirmacao) return;

    state.isProcessing = true;
    showLoading('Excluindo vínculo...');

    try {
        const response = await apiFetch('/api/dev/scopes', {
            method: 'DELETE',
            body: JSON.stringify({ id: scopeId })
        });
        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || 'Vínculo excluído.', 'success');
            await fetchScopes();
        } else {
            showToast(res.message || 'Falha ao excluir.', 'error');
        }
    } finally {
        state.isProcessing = false;
        hideLoading();
    }
}

// ==========================================
// SISTEMA DE BACKUPS
// ==========================================
async function fetchBackups() {
    const response = await apiFetch('/api/dev/backups');
    if (!response || !response.ok) return;

    const data = await response.json();
    state.backups = Array.isArray(data) ? data : [];
    renderBackups();
}

function renderBackups() {
    const list = document.getElementById('backups-list');
    const emptyState = document.getElementById('backups-empty-state');
    if (!list) return;

    if (state.backups.length === 0) {
        list.innerHTML = '';
        if (emptyState) emptyState.classList.remove('hidden');
        return;
    }
    if (emptyState) emptyState.classList.add('hidden');

    list.innerHTML = '';
    state.backups.forEach(b => {
        const id = String(b.id || '');
        const isPreRestore = id.startsWith('pre_restore_');
        const isPreSanitize = id.startsWith('pre_sanitize_');
        const isManual = id.startsWith('backup_');

        let badge = '';
        let badgeColor = 'slate';
        if (isManual) { badge = 'MANUAL'; badgeColor = 'indigo'; }
        else if (isPreSanitize) { badge = 'PRÉ-SANITIZAÇÃO'; badgeColor = 'yellow'; }
        else if (isPreRestore) { badge = 'PRÉ-RESTORE'; badgeColor = 'orange'; }

        const item = document.createElement('div');
        item.className = 'p-3 border-b border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/30';
        item.innerHTML = `
            <div class="flex items-center justify-between gap-3">
                <div class="flex-1 min-w-0">
                    <div class="flex items-center gap-2 mb-1">
                        <i data-lucide="archive" class="w-4 h-4 text-slate-500"></i>
                        <span class="text-xs font-bold text-slate-700 dark:text-slate-200 truncate">${escapeHTML(id)}</span>
                        ${badge ? `<span class="px-1.5 py-0.5 rounded text-[9px] font-bold bg-${badgeColor}-100 dark:bg-${badgeColor}-900/30 text-${badgeColor}-700 dark:text-${badgeColor}-400">${badge}</span>` : ''}
                    </div>
                    <div class="text-[10px] text-slate-500">${escapeHTML(b.criacao || '')} · ${escapeHTML(String(b.tamanho_kb || 0))} KB</div>
                </div>
                <button class="btn-restore-backup px-3 py-1.5 rounded-lg bg-orange-600 hover:bg-orange-700 text-white text-[10px] font-bold inline-flex items-center gap-1.5 transition-colors"
                        data-id="${escapeHTML(id)}"
                        title="Restaurar este snapshot">
                    <i data-lucide="rotate-ccw" class="w-3 h-3 pointer-events-none"></i>
                    Restaurar
                </button>
            </div>
        `;
        list.appendChild(item);
    });

    list.querySelectorAll('.btn-restore-backup').forEach(btn => {
        btn.addEventListener('click', () => confirmRestoreBackup(btn.dataset.id));
    });

    safeRenderIcons();
}

async function createBackup() {
    if (state.isProcessing) return;

    state.isProcessing = true;
    showLoading('Criando snapshot...');

    try {
        const response = await apiFetch('/api/dev/backups', { method: 'POST' });
        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || 'Snapshot criado.', 'success');
            await fetchBackups();
        } else {
            showToast(res.message || 'Falha ao criar snapshot.', 'error');
        }
    } finally {
        state.isProcessing = false;
        hideLoading();
    }
}

async function confirmRestoreBackup(backupId) {
    if (state.isProcessing) return;

    const confirmacao = await showConfirm(
        `⚠️ ATENÇÃO: Restaurar "${backupId}" vai SOBRESCREVER a base atual. Um backup do estado atual será criado antes. Continuar?`,
        { confirmText: 'Sim, restaurar', cancelText: 'Cancelar', danger: true }
    );
    if (!confirmacao) return;

    state.isProcessing = true;
    showLoading('Restaurando base...');

    try {
        const response = await apiFetch('/api/dev/backups/restore', {
            method: 'POST',
            body: JSON.stringify({ id: backupId })
        });
        if (!response) return;

        const res = await response.json();
        if (res.success) {
            showToast(res.message || 'Base restaurada.', 'success', 8000);
            // Recarrega tudo
            await Promise.all([
                fetchDbStatus(),
                fetchDbHealth(),
                fetchPendingApprovals(),
                fetchLogs(),
                fetchBackups()
            ]);
        } else {
            showToast(res.message || 'Falha ao restaurar.', 'error');
        }
    } finally {
        state.isProcessing = false;
        hideLoading();
    }
}

// ==========================================
// DOWNLOADS
// ==========================================
function downloadForecastDB() {
    showToast('Iniciando download da planilha de forecast...', 'info');
    window.location.href = '/api/dev/download-db';
}

function downloadUsersDB() {
    showToast('Iniciando download da planilha de usuários...', 'info');
    window.location.href = '/api/dev/download-users-db';
}

// ==========================================
// TABS DO PAINEL DO DESENVOLVEDOR
// ==========================================
function switchDevTab(tab) {
    const tabs = ['dashboard', 'pending', 'users', 'scopes', 'backups', 'history', 'announce'];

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

    // Lazy load por aba
    if (tab === 'users' && state.users.length === 0) {
        fetchUsers();
    } else if (tab === 'scopes' && state.scopes.length === 0) {
        fetchScopes();
    } else if (tab === 'backups' && state.backups.length === 0) {
        fetchBackups();
    } else if (tab === 'history') {
        fetchLogs();
    } else if (tab === 'dashboard') {
        // Refresh do dashboard
        fetchDbStatus();
        fetchDbHealth();
    }

    safeRenderIcons();

    
}

// ==========================================
// FETCH DB-HEALTH — Popula cards de Integridade
// ==========================================
async function fetchDbHealth() {
    try {
        const response = await apiFetch('/api/dev/db-health');
        if (!response || !response.ok) return;
        const data = await response.json();

        const setText = (id, val) => {
            const el = document.getElementById(id);
            if (el) el.textContent = val;
        };

        setText('db-health-users', data.total_usuarios || 0);
        setText('db-health-cads', data.total_cads_ativos || 0);
        setText('db-health-orfaos', (data.orfaos_sem_supervisor || []).length);
        setText('db-health-sem-lanc', (data.supervisores_sem_lancamento || []).length);

        // Atualiza o hero (título + subtítulo + dot)
        const titleEl = document.getElementById('hero-health-title');
        const subEl = document.getElementById('hero-health-subtitle');
        const dotEl = document.getElementById('hero-health-dot');

        if (data.status === 'healthy') {
            if (titleEl) titleEl.textContent = '✓ Tudo operacional';
            if (subEl) subEl.textContent = `${data.total_usuarios} usuários · ${data.total_cads_ativos} CADs ativos`;
            if (dotEl) dotEl.className = 'w-3 h-3 rounded-full bg-emerald-500 mt-2 flex-shrink-0';
        } else {
            const orfaos = (data.orfaos_sem_supervisor || []).length;
            const semLanc = (data.supervisores_sem_lancamento || []).length;
            if (titleEl) titleEl.textContent = '⚠ Atenção necessária';
            if (subEl) subEl.textContent = `${orfaos} CADs órfãos · ${semLanc} supervisores sem lançamento`;
            if (dotEl) dotEl.className = 'w-3 h-3 rounded-full bg-amber-500 mt-2 flex-shrink-0';
        }

        if (typeof logToConsole === 'function') {
            logToConsole(data.status === 'healthy' ? 'success' : 'warning',
                `Integridade: ${data.total_usuarios} users · ${data.total_cads_ativos} CADs · ${(data.orfaos_sem_supervisor || []).length} órfãos`);
        }
    } catch (e) {
        console.error('fetchDbHealth falhou:', e);
    }
}

// ==========================================
// FETCH DB-STATUS — Popula card "Status da Planilha"
// ==========================================
async function fetchDbStatus() {
    try {
        const response = await apiFetch('/api/dev/db-status');
        if (!response || !response.ok) return;
        const data = await response.json();

        const setText = (id, val) => {
            const el = document.getElementById(id);
            if (el) el.textContent = val;
        };

        setText('db-status-status', data.status === 'online' ? '✓ Online' : '✗ Offline');
        setText('db-status-file', data.file_name || '—');
        setText('db-status-size', data.tamanho || '—');
        setText('db-status-mod', data.ultima_modificacao || '—');
        setText('db-status-lock', data.bloqueado_na_rede || 'Não');

        // Cor do status
        const statusEl = document.getElementById('db-status-status');
        if (statusEl) {
            statusEl.className = data.status === 'online'
                ? 'font-bold text-emerald-600 dark:text-emerald-400'
                : 'font-bold text-red-600 dark:text-red-400';
        }
    } catch (e) {
        console.error('fetchDbStatus falhou:', e);
    }
}

// ==========================================
// AUTO-INIT: chama no load + a cada 30s
// ==========================================
window.addEventListener('load', () => {
    setTimeout(() => {
        fetchDbStatus();
        fetchDbHealth();
    }, 800);

    setInterval(() => {
        fetchDbStatus();
        fetchDbHealth();
    }, 30000);
});

// ============================================================
// 📢 ANÚNCIO GLOBAL — Direcionado (todos/usuários/perfis)
// ============================================================
const TIPO_STYLES = {
    info:     { bg: 'bg-blue-50 dark:bg-blue-900/30',       text: 'text-blue-700 dark:text-blue-300',         icon: 'info',           label: 'INFORMAÇÃO' },
    success:  { bg: 'bg-emerald-50 dark:bg-emerald-900/30', text: 'text-emerald-700 dark:text-emerald-300',   icon: 'check-circle',   label: 'SUCESSO'    },
    warning:  { bg: 'bg-amber-50 dark:bg-amber-900/30',     text: 'text-amber-700 dark:text-amber-300',       icon: 'alert-triangle', label: 'ATENÇÃO'    },
    critical: { bg: 'bg-red-50 dark:bg-red-900/30',         text: 'text-red-700 dark:text-red-300',           icon: 'alert-octagon',  label: 'CRÍTICO'    },
};

let _announceUsersCache = [];

function getAnnounceFormData() {
    const titulo = (document.getElementById('announce-title')?.value || '').trim();
    const mensagem = (document.getElementById('announce-message')?.value || '').trim();
    const tipo = document.querySelector('input[name="announce-type"]:checked')?.value || 'info';
    const modo = document.querySelector('input[name="announce-mode"]:checked')?.value || 'todos';

    const emails = Array.from(document.querySelectorAll('input[name="announce-user"]:checked')).map(el => el.value);
    const perfis = Array.from(document.querySelectorAll('input[name="announce-perfil"]:checked')).map(el => el.value);

    return { titulo, mensagem, tipo, modo, emails, perfis };
}

function renderAnnouncePreview(targetEl) {
    if (!targetEl) return;
    const { titulo, mensagem, tipo } = getAnnounceFormData();
    if (!mensagem) {
        targetEl.className = 'rounded-2xl border-2 border-dashed border-slate-300 dark:border-slate-700 p-5 min-h-[200px] flex items-center justify-center text-center text-slate-400 text-sm';
        targetEl.innerHTML = 'Digite a mensagem para ver o preview...';
        return;
    }
    const s = TIPO_STYLES[tipo] || TIPO_STYLES.info;
    targetEl.className = `rounded-2xl p-5 min-h-[200px] ${s.bg} border border-current ${s.text}`;
    targetEl.innerHTML = `
        <div class="flex items-center gap-2 mb-2">
            <i data-lucide="${s.icon}" class="w-5 h-5"></i>
            <span class="text-[10px] font-black uppercase tracking-widest">${s.label}</span>
        </div>
        ${titulo ? `<h4 class="text-lg font-black mb-1">📌 ${escapeHTML(titulo)}</h4>` : ''}
        <p class="text-sm whitespace-pre-wrap">${escapeHTML(mensagem)}</p>
    `;
    safeRenderIcons();
}

function renderAnnounceTargetInfo() {
    const el = document.getElementById('announce-target-info');
    if (!el) return;
    const { modo, emails, perfis } = getAnnounceFormData();
    let html = '';

    if (modo === 'todos') {
        html = `<i data-lucide="globe" class="w-3 h-3 inline"></i> Será enviado para <strong>TODOS os usuários cadastrados</strong>.`;
    } else if (modo === 'usuarios') {
        if (!emails.length) {
            html = `<i data-lucide="alert-circle" class="w-3 h-3 inline text-amber-500"></i> Nenhum usuário selecionado.`;
        } else {
            html = `<i data-lucide="user-check" class="w-3 h-3 inline text-blue-500"></i> Será enviado para <strong>${emails.length} usuário(s)</strong>: ${emails.slice(0, 3).map(e => `<code>${escapeHTML(e)}</code>`).join(', ')}${emails.length > 3 ? ` e mais ${emails.length - 3}...` : ''}`;
        }
    } else if (modo === 'perfis') {
        if (!perfis.length) {
            html = `<i data-lucide="alert-circle" class="w-3 h-3 inline text-amber-500"></i> Nenhum perfil selecionado.`;
        } else {
            html = `<i data-lucide="users" class="w-3 h-3 inline text-emerald-500"></i> Será enviado a todos os usuários com nível: <strong>${perfis.map(escapeHTML).join(', ')}</strong>.`;
        }
    }

    el.innerHTML = html;
    safeRenderIcons();
}

function updateAnnounceMode() {
    const modo = document.querySelector('input[name="announce-mode"]:checked')?.value || 'todos';
    document.getElementById('announce-users-picker').classList.toggle('hidden', modo !== 'usuarios');
    document.getElementById('announce-perfis-picker').classList.toggle('hidden', modo !== 'perfis');

    if (modo === 'usuarios' && _announceUsersCache.length === 0) {
        loadAnnounceUsers();
    }
    renderAnnounceTargetInfo();
}

async function loadAnnounceUsers() {
    const list = document.getElementById('announce-users-list');
    if (!list) return;
    list.innerHTML = '<p class="text-xs text-slate-400 text-center py-4">Carregando...</p>';
    try {
        const resp = await apiFetch('/api/dev/users');
        if (!resp.ok) {
            list.innerHTML = '<p class="text-xs text-red-500 text-center py-4">Erro ao carregar usuários.</p>';
            return;
        }
        const users = await resp.json();
        _announceUsersCache = Array.isArray(users) ? users : [];
        renderAnnounceUsersList('');
    } catch (e) {
        console.error(e);
        list.innerHTML = '<p class="text-xs text-red-500 text-center py-4">Erro de rede.</p>';
    }
}

function renderAnnounceUsersList(filtro) {
    const list = document.getElementById('announce-users-list');
    if (!list) return;
    const q = (filtro || '').toLowerCase().trim();

    const filtrados = _announceUsersCache.filter(u => {
        const email = (u.email || '').toLowerCase();
        const nome = (u.nome || '').toLowerCase();
        return !q || email.includes(q) || nome.includes(q);
    });

    if (filtrados.length === 0) {
        list.innerHTML = '<p class="text-xs text-slate-400 text-center py-4">Nenhum usuário encontrado.</p>';
        return;
    }

    list.innerHTML = filtrados.map(u => {
        const email = escapeHTML(u.email || '');
        const nome = escapeHTML(u.nome || u.email || '');
        const nivel = escapeHTML(u.nivel || '');
        return `
            <label class="flex items-center gap-2 p-2 rounded-lg cursor-pointer hover:bg-slate-100 dark:hover:bg-slate-700/40 transition has-[:checked]:bg-blue-50 dark:has-[:checked]:bg-blue-900/30">
                <input type="checkbox" name="announce-user" value="${email}" class="text-blue-500" onchange="onUserChecked()">
                <div class="flex-1 min-w-0">
                    <div class="text-xs font-bold text-slate-700 dark:text-slate-200 truncate">${nome}</div>
                    <div class="text-[10px] text-slate-400 truncate">${email} · ${nivel}</div>
                </div>
            </label>
        `;
    }).join('');
}

function onUserChecked() {
    const count = document.querySelectorAll('input[name="announce-user"]:checked').length;
    const el = document.getElementById('announce-users-selected-count');
    if (el) el.textContent = count;
    renderAnnounceTargetInfo();
}

function bindAnnounceListeners() {
    const title = document.getElementById('announce-title');
    const msg = document.getElementById('announce-message');
    const titleCount = document.getElementById('announce-title-count');
    const msgCount = document.getElementById('announce-msg-count');
    const preview = document.getElementById('announce-preview');
    const search = document.getElementById('announce-users-search');

    const updateAll = () => {
        if (titleCount && title) titleCount.textContent = title.value.length;
        if (msgCount && msg) msgCount.textContent = msg.value.length;
        renderAnnouncePreview(preview);
        renderAnnounceTargetInfo();
    };

    title?.addEventListener('input', updateAll);
    msg?.addEventListener('input', updateAll);

    document.querySelectorAll('input[name="announce-type"]').forEach(r => r.addEventListener('change', updateAll));
    document.querySelectorAll('input[name="announce-mode"]').forEach(r => r.addEventListener('change', updateAnnounceMode));
    document.querySelectorAll('input[name="announce-perfil"]').forEach(r => r.addEventListener('change', renderAnnounceTargetInfo));

    search?.addEventListener('input', (e) => renderAnnounceUsersList(e.target.value));

    updateAll();
    updateAnnounceMode();
}

async function abrirConfirmacaoAnuncio() {
    const { titulo, mensagem, modo, emails, perfis } = getAnnounceFormData();

    if (!mensagem) {
        showToast('Mensagem é obrigatória.', 'warning');
        return;
    }
    if (modo === 'usuarios' && emails.length === 0) {
        showToast('Selecione ao menos um usuário.', 'warning');
        return;
    }
    if (modo === 'perfis' && perfis.length === 0) {
        showToast('Selecione ao menos um perfil.', 'warning');
        return;
    }

    // Calcula total estimado
    let totalUsuarios = '—';
    try {
        if (modo === 'todos') {
            const resp = await apiFetch('/api/dev/users');
            if (resp.ok) {
                const arr = await resp.json();
                if (Array.isArray(arr)) totalUsuarios = arr.length;
            }
        } else if (modo === 'usuarios') {
            totalUsuarios = emails.length;
        } else if (modo === 'perfis') {
            // Conta cache local se disponível
            if (_announceUsersCache.length === 0) {
                const resp = await apiFetch('/api/dev/users');
                if (resp.ok) {
                    const arr = await resp.json();
                    if (Array.isArray(arr)) _announceUsersCache = arr;
                }
            }
            totalUsuarios = _announceUsersCache.filter(u => perfis.includes(u.nivel)).length;
        }
    } catch (_) {}

    document.getElementById('announce-confirm-count').textContent = totalUsuarios;
    renderAnnouncePreview(document.getElementById('announce-confirm-preview'));
    document.getElementById('modal-confirm-announce').classList.remove('hidden');
    document.getElementById('modal-confirm-announce').classList.add('show');
}

function fecharConfirmacaoAnuncio() {
    document.getElementById('modal-confirm-announce').classList.add('hidden');
    document.getElementById('modal-confirm-announce').classList.remove('show');
}

async function confirmarEnviarAnuncio() {
    const btn = document.getElementById('btn-confirm-anuncio');
    const { titulo, mensagem, tipo, modo, emails, perfis } = getAnnounceFormData();

    if (!mensagem) {
        showToast('Mensagem é obrigatória.', 'warning');
        return;
    }

    btn.disabled = true;
    const txtOriginal = btn.innerHTML;
    btn.innerHTML = '<i data-lucide="loader" class="w-4 h-4 animate-spin inline"></i> Enviando...';
    safeRenderIcons();

    try {
        const resp = await apiFetch('/api/dev/anuncio-global', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ titulo, mensagem, tipo, modo, emails, perfis })
        });
        const data = await resp.json();

        if (!resp.ok || !data.ok) {
            showToast(data.error || 'Falha ao enviar anúncio.', 'error');
            return;
        }

        showToast(`✅ Enviado para ${data.total_destinatarios} usuário(s)!`, 'success', 6000);
        fecharConfirmacaoAnuncio();

        // Limpa formulário
        document.getElementById('announce-title').value = '';
        document.getElementById('announce-message').value = '';
        document.querySelector('input[name="announce-mode"][value="todos"]').checked = true;
        document.querySelector('input[name="announce-type"][value="info"]').checked = true;
        document.querySelectorAll('input[name="announce-user"]:checked').forEach(c => c.checked = false);
        document.querySelectorAll('input[name="announce-perfil"]:checked').forEach(c => c.checked = false);
        updateAnnounceMode();
    } catch (err) {
        console.error(err);
        showToast('Erro de rede.', 'error');
    } finally {
        btn.disabled = false;
        btn.innerHTML = txtOriginal;
        safeRenderIcons();
    }
}

// Inicializa
document.addEventListener('DOMContentLoaded', () => {
    bindAnnounceListeners();
});

// ==========================================
// Refresh dashboard completo
// ==========================================
window.refreshDashboard = function() {
    console.log('🔄 Refresh dashboard...');
    if (typeof fetchDbStatus === 'function') fetchDbStatus();
    if (typeof fetchDbHealth === 'function') fetchDbHealth();
    if (typeof fetchPendingApprovals === 'function') fetchPendingApprovals();
    if (window.showToast) window.showToast('🔄 Dashboard atualizado', 'info', 1500);
};

// Expõe pra refreshDashboard() do HTML chamar
window.fetchDbStatus = fetchDbStatus;
window.fetchDbHealth = fetchDbHealth;

