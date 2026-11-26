/* Validador · aprovacao
   Detalhe da solicitação, aprovar/rejeitar e comentário.
   Parte 6 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ==========================================
// MODAL DE DETALHE
// ==========================================
function openSolicitacaoDetail(solicitacaoId) {
    const sol = state.pendingApprovals.find(s => String(s.ID) === String(solicitacaoId));
    if (!sol) { showToast('Solicitação não encontrada.', 'warning'); fetchPendingApprovals(); return; }
    state.selectedSolicitacao = sol;

    const modal = document.getElementById('detail-modal');
    if (!modal) { showToast('Modal não encontrado.', 'error'); return; }

    setText('detail-modal-subtitle', sol.Sub_Categoria || '');
    const titleEl = document.getElementById('detail-modal-title');
    if (titleEl) titleEl.innerHTML = `${escapeHTML(sol.CAD || '')} <span class="text-yellow-400">|</span> ${escapeHTML(sol.Categoria || '')}`;

    const operadorEl = document.getElementById('detail-modal-operador');
    if (operadorEl) operadorEl.innerHTML = `<strong>${escapeHTML(sol.Operador || '')}</strong> · ${escapeHTML(sol.Cluster || '')}`;

    setText('detail-modal-data',          sol.Data_Hora    || '');
    setText('detail-modal-justificativa', sol.Justificativa || '');
    renderComparativoTable(sol);
    modal.classList.remove('hide', 'hidden');
    modal.classList.add('show');
    safeRenderIcons();
}

function closeSolicitacaoDetail() {
    const modal = document.getElementById('detail-modal');
    if (modal) { modal.classList.remove('show'); modal.classList.add('hide', 'hidden'); }
    state.selectedSolicitacao = null;
}

function renderComparativoTable(sol) {
    const container = document.getElementById('detail-comparativo');
    if (!container) return;

    const linhaOriginal = state.allForecastData.find(r =>
        String(r['CAD']          || '').trim() === String(sol.CAD          || '').trim()
        && String(r['CATEGORIA'] || '').trim() === String(sol.Categoria    || '').trim()
        && String(r['SUB CATEGORIA'] || '').trim() === String(sol.Sub_Categoria || '').trim()
    );

    let valoresNovos = {};
    try { valoresNovos = JSON.parse(sol.Valores_JSON || '{}'); }
    catch (e) { container.innerHTML = `<div class="text-center py-6 text-red-500 text-sm font-bold">⚠️ Valores corrompidos.</div>`; return; }

    if (!state.colunasMeses.length) { container.innerHTML = `<div class="text-center py-6 text-slate-500 text-sm">Aguardando dados...</div>`; return; }

    let totalAntigo = 0, totalNovo = 0;
    let html = `<table class="w-full text-sm"><thead><tr class="text-xs uppercase font-semibold text-slate-500 dark:text-slate-400 border-b border-slate-200 dark:border-slate-700"><th class="py-2 px-3 text-left">Mês</th><th class="py-2 px-3 text-right">Atual</th><th class="py-2 px-3 text-right">Proposto</th><th class="py-2 px-3 text-right">Variação</th></tr></thead><tbody>`;

    state.colunasMeses.forEach(mes => {
        const valAntigo    = linhaOriginal ? (parseValorSeguro(linhaOriginal[mes]) || 0) : 0;
        const valNovo      = parseValorSeguro(valoresNovos[mes]);
        const temNovo      = !isNaN(valNovo);
        const valNovoFinal = temNovo ? valNovo : valAntigo;
        const variacao     = valNovoFinal - valAntigo;
        totalAntigo += valAntigo; totalNovo += valNovoFinal;
        const vc = variacao > 0 ? 'text-emerald-600' : variacao < 0 ? 'text-red-600' : 'text-slate-400';
        const vs = variacao > 0 ? '+' : '';
        const hl = temNovo && variacao !== 0 ? 'bg-yellow-50 dark:bg-yellow-900/10 font-bold' : '';
        html += `<tr class="border-b border-slate-100 dark:border-slate-800 ${hl}"><td class="py-2 px-3 font-semibold">${escapeHTML(mes)}</td><td class="py-2 px-3 text-right text-slate-600 dark:text-slate-400">${formatNumber(valAntigo)}</td><td class="py-2 px-3 text-right ${temNovo ? 'text-indigo-600 dark:text-indigo-400 font-bold' : 'text-slate-400'}">${formatNumber(valNovoFinal)}</td><td class="py-2 px-3 text-right ${vc} font-semibold">${vs}${formatNumber(variacao)}</td></tr>`;
    });

    const varTotal = totalNovo - totalAntigo;
    const vtc = varTotal > 0 ? 'text-emerald-600' : varTotal < 0 ? 'text-red-600' : 'text-slate-400';
    const vts = varTotal > 0 ? '+' : '';
    html += `</tbody><tfoot><tr class="border-t-2 border-slate-300 dark:border-slate-600 font-black"><td class="py-3 px-3 text-xs uppercase">Total Anual</td><td class="py-3 px-3 text-right">${formatCurrency(totalAntigo)}</td><td class="py-3 px-3 text-right text-indigo-600 dark:text-indigo-400">${formatCurrency(totalNovo)}</td><td class="py-3 px-3 text-right ${vtc}">${vts}${formatCurrency(varTotal)}</td></tr></tfoot></table>`;
    container.innerHTML = html;

    setText('detail-kpi-antigo', formatCurrency(totalAntigo));
    setText('detail-kpi-novo',   formatCurrency(totalNovo));
    const vEl = document.getElementById('detail-kpi-variacao');
    if (vEl) { vEl.textContent = `${vts}${formatCurrency(varTotal)}`; vEl.className = `text-base font-black ${vtc} mt-0.5`; }
}

// ==========================================
// AÇÕES
// ==========================================
async function approveSolicitacao() {
    if (state.isProcessing) return;
    if (!state.selectedSolicitacao) { showToast('Nenhuma solicitação selecionada.', 'warning'); return; }
    openComentarioModal('APPROVE', state.selectedSolicitacao);
}

async function rejectSolicitacao() {
    if (state.isProcessing) return;
    if (!state.selectedSolicitacao) { showToast('Nenhuma solicitação selecionada.', 'warning'); return; }
    openComentarioModal('REJECT', state.selectedSolicitacao);
}

function openComentarioModal(action, sol) {
    const modal = document.getElementById('comentario-modal');
    if (!modal) {
        const c = prompt(action === 'APPROVE' ? '✅ Comentário (obrigatório):' : '❌ Motivo (obrigatório):');
        if (!c || c.trim().length < 5) { showToast('Comentário muito curto (mínimo 5).', 'warning'); return; }
        processAction(sol.ID, action, c.trim());
        return;
    }
    const isApprove = action === 'APPROVE';
    setText('comentario-modal-title',    isApprove ? '✅ Confirmar Aprovação' : '❌ Confirmar Rejeição');
    setText('comentario-modal-subtitle', `${sol.CAD} | ${sol.Sub_Categoria || sol.Categoria}`);
    setText('comentario-modal-label',    isApprove ? 'Comentário da aprovação' : 'Motivo da rejeição');

    const btn = document.getElementById('comentario-modal-confirm');
    if (btn) {
        btn.textContent = isApprove ? 'Aprovar' : 'Rejeitar';
        btn.className   = isApprove
            ? 'px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-sm'
            : 'px-4 py-2 rounded-lg bg-red-600 hover:bg-red-700 text-white font-bold text-sm';
    }

    const ta = document.getElementById('comentario-modal-textarea');
    if (ta) {
        ta.value       = '';
        ta.placeholder = isApprove
            ? 'Ex: Aprovado conforme solicitado, dentro do orçamento.'
            : 'Ex: Valor extrapola o teto trimestral. Reveja com a controladoria.';
    }

    state.comentarioModalContext = { action, solId: sol.ID };
    modal.classList.remove('hide');
    modal.classList.add('show');
    setTimeout(() => { if (ta) ta.focus(); }, 100);
    safeRenderIcons();
}

function closeComentarioModal() {
    const modal = document.getElementById('comentario-modal');
    if (modal) { modal.classList.remove('show'); modal.classList.add('hide'); }
    state.comentarioModalContext = null;
}

async function submitComentarioModal() {
    const ctx = state.comentarioModalContext;
    if (!ctx) return;
    const ta = document.getElementById('comentario-modal-textarea');
    const c  = (ta ? ta.value : '').trim();
    if (c.length < 5) { showToast('Comentário muito curto (mínimo 5).', 'warning'); if (ta) ta.focus(); return; }
    closeComentarioModal();
    await processAction(ctx.solId, ctx.action, c);
}

async function processAction(solicitacaoId, action, comentario) {
    if (state.isProcessing) return;
    if (!comentario) {
        comentario = window.prompt(
            action === 'APPROVE'
                ? 'Comentário para o operador (mín. 5 caracteres):'
                : 'Motivo da rejeição (mín. 5 caracteres):'
        );
    }
    if (!comentario || comentario.trim().length < 5) {
        showToast('Comentário obrigatório (mínimo 5 caracteres).', 'warning');
        return;
    }

    state.isProcessing = true;
    showLoading(action === 'APPROVE' ? 'Aprovando solicitação...' : 'Rejeitando solicitação...');

    try {
        const response = await apiFetch('/api/approvals/action', {
            method: 'POST',
            body: JSON.stringify({ id: solicitacaoId, action, comentario: comentario.trim() })
        });
        if (!response) return;
        const res = await response.json();
        if (res.success) {
            showToast(
                action === 'APPROVE' ? '🟢 Aprovado com sucesso.' : '🔴 Rejeitado com sucesso.',
                action === 'APPROVE' ? 'success' : 'warning'
            );
            closeSolicitacaoDetail();
            await fetchPendingApprovals();
            await fetchLogs();
            if (action === 'APPROVE') await fetchAllForecast();
        } else {
            showToast(res.message || 'Falha ao processar.', 'error');
        }
    } catch (err) {
        console.error('processAction erro:', err);
        showToast('Erro inesperado ao processar.', 'error');
    } finally {
        state.isProcessing = false;
        hideLoading();
    }
}
