/* Validador · pendentes
   Fila de aprovações pendentes: busca, badge, tabela e exportação.
   Parte 2 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ==========================================
// PENDING APPROVALS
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
    const badge       = document.getElementById('pending-count-badge');
    const headerCount = document.getElementById('pending-count-header');
    const total       = state.pendingApprovals.length;
    if (badge) {
        if (total > 0) { badge.textContent = total > 99 ? '99+' : String(total); badge.classList.remove('hidden'); }
        else badge.classList.add('hidden');
    }
    if (headerCount) headerCount.textContent = String(total);
}

function renderPendingTable() {
    const tbody      = document.getElementById('pending-table-body');
    const emptyState = document.getElementById('pending-empty-state');
    if (!tbody) return;

    if (state.pendingApprovals.length === 0) {
        tbody.innerHTML = '';
        if (emptyState) emptyState.classList.remove('hidden');
        updateHeroCounter();
        return;
    }

    if (emptyState) emptyState.classList.add('hidden');
    tbody.innerHTML = '';

    state.pendingApprovals.forEach(sol => {
        const tr = document.createElement('tr');
        tr.className = 'hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors border-b border-slate-100 dark:border-slate-800';

        const totalImpacto     = somarMesesDoJSON(sol.Valores_JSON);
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
            </td>`;
        tbody.appendChild(tr);
    });

    tbody.querySelectorAll('.btn-review-sol').forEach(btn => {
        btn.addEventListener('click', () => openSolicitacaoDetail(btn.dataset.id));
    });

    updateHeroCounter();
    safeRenderIcons();
}

function exportPendentesCSV() {
    const data = state.pendingApprovals;
    if (!data.length) { showToast('Nenhuma pendência para exportar.', 'warning'); return; }
    const headers = ['ID','Operador','Cluster','CAD','Categoria','Sub Categoria','Justificativa','Data Hora','Total Proposto (R$)'];
    const rows = data.map(sol => {
        const total = somarMesesDoJSON(sol.Valores_JSON);
        return [sol.ID, sol.Operador, sol.Cluster, sol.CAD, sol.Categoria, sol.Sub_Categoria, sol.Justificativa, sol.Data_Hora, formatarNumeroExport(total)];
    });
    downloadCSV('pendentes', headers, rows);
}
window.exportPendentesCSV = exportPendentesCSV;
