/* Validador · navegacao
   Troca de abas, logs e contador do resumo da fila.
   Parte 7 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ==========================================
// LOGS / AUDITORIA
// ==========================================
async function fetchLogs() {
    return loadAuditFull();
}

// ==========================================
// ✅ TABS — atualizado com heatmap
// ==========================================
function switchValidadorTab(tab) {
    const tabs = ['pending', 'cockpit', 'realxplan', 'history', 'edit'];
    tabs.forEach(t => {
        const panel = document.getElementById(`tab-panel-${t}`);
        const btn   = document.getElementById(`tab-btn-${t}`);
        if (!panel || !btn) return;
        if (t === tab) {
            panel.classList.remove('hidden');
            btn.classList.add('active', 'text-indigo-600', 'dark:text-indigo-400');
            btn.classList.remove('text-slate-500');
        } else {
            panel.classList.add('hidden');
            btn.classList.remove('active', 'text-indigo-600', 'dark:text-indigo-400');
            btn.classList.add('text-slate-500');
        }
    });

    if (tab === 'cockpit')    renderCockpit();
    else if (tab === 'realxplan') loadRealXPlanFY();
    else if (tab === 'history') fetchLogs();
    else if (tab === 'edit')    loadEditTab();

    safeRenderIcons();
}

// ==========================================
// HERO COUNTER
// ==========================================
function updateHeroCounter() {
    const pending    = state.pendingApprovals || [];
    const total      = pending.length;
    const counterEl  = document.getElementById('hero-pending-counter');
    const labelEl    = document.getElementById('hero-pending-label');
    const subtitleEl = document.getElementById('hero-pending-subtitle');

    if (counterEl) {
        const current = parseInt(counterEl.textContent, 10) || 0;
        if (current !== total) { counterEl.classList.remove('animate-count-up'); void counterEl.offsetWidth; counterEl.classList.add('animate-count-up'); }
        counterEl.textContent = total;
    }
    if (labelEl)    labelEl.textContent    = total === 1 ? 'solicitação' : 'solicitações';
    if (subtitleEl) {
        if (total === 0)      subtitleEl.textContent = 'Nenhuma análise pendente no momento.';
        else if (total === 1) subtitleEl.textContent = 'Há 1 solicitação aguardando sua decisão.';
        else                  subtitleEl.textContent = `Há ${total} solicitações aguardando sua decisão.`;
    }

    const agora           = Date.now();
    const operadoresUnicos = new Set(pending.map(p => String(p.Operador || '').trim())).size;
    const cadsUnicos       = new Set(pending.map(p => String(p.CAD      || '').trim())).size;
    const urgentes         = pending.filter(p => {
        try {
            const m  = String(p.Data_Hora || '').match(/^(\d{2})\/(\d{2})\/(\d{4})\s+(\d{2}):(\d{2}):(\d{2})$/);
            if (!m) return false;
            const dt = new Date(+m[3], +m[2]-1, +m[1], +m[4], +m[5], +m[6]);
            return (agora - dt.getTime()) > 24*60*60*1000;
        } catch (_) { return false; }
    }).length;

    if (document.getElementById('hero-stat-operadores')) setText('hero-stat-operadores', operadoresUnicos);
    const urgEl = document.getElementById('hero-stat-urgentes');
    if (urgEl) {
        urgEl.textContent = urgentes;
        if (urgentes > 0) urgEl.classList.add('animate-urgent-pulse','px-2','rounded-md');
        else urgEl.classList.remove('animate-urgent-pulse');
    }
    if (document.getElementById('hero-stat-cads-pending')) setText('hero-stat-cads-pending', cadsUnicos);
}
