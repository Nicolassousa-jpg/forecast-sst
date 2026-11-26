/* Validador · auditoria
   Aba Histórico: auditoria completa, filtros, gráficos e detalhe.
   Parte 9 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ============================================================
// 📊 AUDITORIA AVANÇADA
// ============================================================
const _auditState = {
    eventos: [], counts: {}, counts_30d: {}, counts_7d: {},
    serie_temporal: {}, heatmap: [], ranking: [], alertas: [],
    filtros: { validadores: [], cads: [] },
    page: 1, pageSize: 50,
    charts: { timeline: null, donut: null, ranking: null },
};

// Paginação do detalhamento analítico
const _cockpitDetailState = {
    page: 1,
    pageSize: 250,
};

const TIPO_META = {
    aprovado:      { label: 'Aprovado',      cor: 'emerald', icon: 'check-circle', emoji: '✅' },
    rejeitado:     { label: 'Rejeitado',     cor: 'red',     icon: 'x-circle',     emoji: '❌' },
    edicao_direta: { label: 'Edição Direta', cor: 'amber',   icon: 'edit-3',       emoji: '✏️' },
    submissao:     { label: 'Submissão',     cor: 'indigo',  icon: 'send',         emoji: '📤' },
};

async function loadAuditFull() {
    try {
        const resp = await apiFetch('/api/validador/audit/full');
        if (!resp || !resp.ok) { showToast('Erro ao carregar auditoria.', 'error'); return; }
        const data = await resp.json();
        if (!data.ok) { showToast(data.error || 'Erro na auditoria.', 'error'); return; }

        _auditState.eventos        = data.eventos        || [];
        _auditState.counts         = data.counts         || {};
        _auditState.counts_30d     = data.counts_30d     || {};
        _auditState.counts_7d      = data.counts_7d      || {};
        _auditState.serie_temporal = data.serie_temporal || {};
        _auditState.heatmap        = data.heatmap        || [];
        _auditState.ranking        = data.ranking        || [];
        _auditState.alertas        = data.alertas        || [];
        _auditState.filtros        = data.filtros        || { validadores: [], cads: [] };
        state.logs = _auditState.eventos;

        renderAuditStats();
        renderAuditAlerts();
        renderAuditCharts();
        renderAuditHeatmap();
        populateAuditFilters();
        bindAuditFilters();
        renderAuditTable();
        safeRenderIcons();
    } catch (err) {
        console.error('loadAuditFull falhou:', err);
        showToast('Erro de rede.', 'error');
    }
}

function renderAuditStats() {
    const c = _auditState.counts_30d;
    setText('audit-stat-aprovado',  c.aprovado      || 0);
    setText('audit-stat-rejeitado', c.rejeitado     || 0);
    setText('audit-stat-edicao',    c.edicao_direta || 0);
    setText('audit-stat-total',     c.total         || 0);

    const trend = (val30, val7) => {
        const base = (val30 / 30) * 7;
        if (base === 0) return '';
        const diff = ((val7 - base) / base) * 100;
        if (Math.abs(diff) < 5) return '→';
        return diff > 0 ? `↑ ${Math.round(diff)}%` : `↓ ${Math.abs(Math.round(diff))}%`;
    };
    const c7 = _auditState.counts_7d;
    setText('audit-stat-aprovado-trend',  trend(c.aprovado      || 0, c7.aprovado      || 0));
    setText('audit-stat-rejeitado-trend', trend(c.rejeitado     || 0, c7.rejeitado     || 0));
    setText('audit-stat-edicao-trend',    trend(c.edicao_direta || 0, c7.edicao_direta || 0));
}

function renderAuditAlerts() {
    const wrapper = document.getElementById('audit-alerts-wrapper');
    const list    = document.getElementById('audit-alerts-list');
    const count   = document.getElementById('audit-alerts-count');
    if (!wrapper || !list) return;
    if (!_auditState.alertas.length) { wrapper.classList.add('hidden'); return; }
    wrapper.classList.remove('hidden');
    if (count) count.textContent = _auditState.alertas.length;
    list.innerHTML = _auditState.alertas.map(a => {
        const cor = a.severidade === 'warning' ? 'amber' : 'indigo';
        return `<div class="flex items-start gap-2 p-2 rounded-lg bg-white/60 dark:bg-slate-900/40 border border-${cor}-200 dark:border-${cor}-900/30">
            <i data-lucide="${a.icone}" class="w-3.5 h-3.5 mt-0.5 text-${cor}-600"></i>
            <div class="flex-1 min-w-0">
                <p class="text-[11px] font-bold text-slate-700 dark:text-slate-200">${escapeHTML(a.mensagem)}</p>
                <p class="text-[10px] text-slate-400 truncate">${escapeHTML(a.detalhe || '')} · ${escapeHTML(a.data_hora || '')}</p>
            </div>
        </div>`;
    }).join('');
    safeRenderIcons();
}

function renderAuditCharts() {
    Object.values(_auditState.charts).forEach(c => { try { c?.destroy(); } catch (_) {} });

    const ctxTimeline = document.getElementById('audit-chart-timeline');
    if (ctxTimeline && _auditState.serie_temporal.labels) {
        const s = _auditState.serie_temporal;
        _auditState.charts.timeline = new Chart(ctxTimeline, {
            type: 'line',
            data: { labels: s.labels, datasets: [
                { label: '✅ Aprovado',   data: s.aprovado,      borderColor: '#10b981', backgroundColor: '#10b98120', tension: 0.3, fill: true, borderWidth: 2 },
                { label: '❌ Rejeitado',  data: s.rejeitado,     borderColor: '#ef4444', backgroundColor: '#ef444420', tension: 0.3, fill: true, borderWidth: 2 },
                { label: '✏️ Edição',    data: s.edicao_direta, borderColor: '#f59e0b', backgroundColor: '#f59e0b20', tension: 0.3, fill: true, borderWidth: 2 },
                { label: '📤 Submissão', data: s.submissao,     borderColor: '#1E2A5A', backgroundColor: '#1E2A5A20', tension: 0.3, fill: true, borderWidth: 2 },
            ]},
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: { legend: { position: 'bottom', labels: { boxWidth: 10, font: { size: 9 } } } },
                scales: {
                    y: { beginAtZero: true, ticks: { precision: 0, font: { size: 9 } } },
                    x: { ticks: { font: { size: 8 }, maxRotation: 45 } }
                }
            }
        });
    }

    const ctxDonut = document.getElementById('audit-chart-donut');
    if (ctxDonut) {
        const c = _auditState.counts_30d;
        _auditState.charts.donut = new Chart(ctxDonut, {
            type: 'doughnut',
            data: {
                labels: ['✅ Aprovado','❌ Rejeitado','✏️ Edição','📤 Submissão'],
                datasets: [{ data: [c.aprovado||0, c.rejeitado||0, c.edicao_direta||0, c.submissao||0],
                    backgroundColor: ['#10b981','#ef4444','#f59e0b','#1E2A5A'],
                    borderWidth: 2, borderColor: '#ffffff' }]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: { legend: { position: 'bottom', labels: { boxWidth: 10, font: { size: 9 }, padding: 8 } } }
            }
        });
    }
}

function renderAuditHeatmap() {
    const wrap = document.getElementById('audit-heatmap-container');
    if (!wrap) return;
    const dias    = ['Dom','Seg','Ter','Qua','Qui','Sex','Sáb'];
    const heatmap = _auditState.heatmap;
    if (!heatmap || !heatmap.length) { wrap.innerHTML = '<p class="text-xs text-slate-400 text-center py-8">Sem dados</p>'; return; }
    let max = 0;
    heatmap.forEach(linha => linha.forEach(v => { if (v > max) max = v; }));
    if (max === 0) max = 1;

    let html = '<div class="text-[9px]"><div class="flex items-center gap-1 mb-1"><div class="w-8"></div>';
    for (let h = 0; h < 24; h++) html += `<div class="flex-1 text-center text-slate-400">${h}</div>`;
    html += '</div>';
    for (let d = 0; d < 7; d++) {
        html += `<div class="flex items-center gap-1 mb-0.5"><div class="w-8 text-right font-bold text-slate-500">${dias[d]}</div>`;
        for (let h = 0; h < 24; h++) {
            const v     = heatmap[d][h] || 0;
            const alpha = v === 0 ? 0 : 0.15 + (v / max) * 0.85;
            const title = v > 0 ? `${dias[d]} ${h}h — ${v} ações` : `${dias[d]} ${h}h`;
            html += `<div class="flex-1 aspect-square rounded-sm" style="background-color:rgba(99,102,241,${alpha});min-width:14px;" title="${title}"></div>`;
        }
        html += '</div>';
    }
    html += '<div class="flex items-center gap-2 mt-3 justify-end text-[9px] text-slate-400"><span>Menos</span>';
    [0.15, 0.4, 0.7, 1].forEach(a => { html += `<div class="w-3 h-3 rounded-sm" style="background-color:rgba(99,102,241,${a});"></div>`; });
    html += '<span>Mais</span></div></div>';
    wrap.innerHTML = html;
}

function populateAuditFilters() {
    const fillSelect = (id, items) => {
        const sel = document.getElementById(id);
        if (!sel) return;
        const cur      = sel.value;
        const optsBase = sel.querySelector('option[value=""]')?.outerHTML || '<option value="">Todos</option>';
        sel.innerHTML  = optsBase;
        items.forEach(item => { const o = document.createElement('option'); o.value = item; o.textContent = item; sel.appendChild(o); });
        if (cur) sel.value = cur;
    };
    fillSelect('audit-f-validador', _auditState.filtros.validadores || []);
    fillSelect('audit-f-cad',       _auditState.filtros.cads        || []);
}

let _auditFiltersBound = false;
function bindAuditFilters() {
    if (_auditFiltersBound) return;
    _auditFiltersBound = true;
    ['audit-f-periodo','audit-f-tipo','audit-f-validador','audit-f-cad'].forEach(id => {
        document.getElementById(id)?.addEventListener('change', () => { _auditState.page = 1; renderAuditTable(); });
    });
    document.getElementById('audit-f-search')?.addEventListener('input', debounce(() => { _auditState.page = 1; renderAuditTable(); }, 250));
}

function debounce(fn, ms) { let t; return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); }; }

function _filtrarEventos() {
    const periodo   = document.getElementById('audit-f-periodo')?.value  || 'all';
    const tipo      = document.getElementById('audit-f-tipo')?.value      || '';
    const validador = document.getElementById('audit-f-validador')?.value || '';
    const cad       = document.getElementById('audit-f-cad')?.value       || '';
    const q         = (document.getElementById('audit-f-search')?.value   || '').toLowerCase().trim();

    const now = new Date();
    const cutoffMap = {
        today: new Date(now.getFullYear(), now.getMonth(), now.getDate()),
        '7d':  new Date(now - 7  * 24 * 3600 * 1000),
        '30d': new Date(now - 30 * 24 * 3600 * 1000),
    };
    const cutoff = cutoffMap[periodo] || null;

    return _auditState.eventos.filter(ev => {
        if (tipo      && ev.tipo      !== tipo)      return false;
        if (validador && ev.validador !== validador) return false;
        if (cad       && ev.cad       !== cad)       return false;
        if (cutoff    && ev.data_iso  && new Date(ev.data_iso) < cutoff) return false;
        if (q) {
            const hay = (ev.categoria_sub + ' ' + ev.justificativa + ' ' + ev.alteracao + ' ' + ev.cad + ' ' + ev.validador).toLowerCase();
            if (!hay.includes(q)) return false;
        }
        return true;
    });
}

function renderAuditTable() {
    const tbody   = document.getElementById('audit-table-body');
    const countEl = document.getElementById('audit-table-count');
    const pager   = document.getElementById('audit-table-pager');
    if (!tbody) return;

    const filtrados = _filtrarEventos();
    if (countEl) countEl.textContent = `(${filtrados.length})`;

    if (!filtrados.length) {
        tbody.innerHTML = '<tr><td colspan="7" class="text-center py-8 text-slate-400">Nenhum evento.</td></tr>';
        if (pager) pager.innerHTML = '';
        return;
    }

    const total      = filtrados.length;
    const totalPages = Math.ceil(total / _auditState.pageSize);
    if (_auditState.page > totalPages) _auditState.page = totalPages;
    const start = (_auditState.page - 1) * _auditState.pageSize;
    const slice = filtrados.slice(start, start + _auditState.pageSize);

    tbody.innerHTML = slice.map(ev => {
        const meta        = TIPO_META[ev.tipo] || TIPO_META.submissao;
        const idxGlobal   = _auditState.eventos.indexOf(ev);
        const motivoCurto = (ev.justificativa || '').slice(0, 60) + ((ev.justificativa?.length > 60) ? '...' : '');
        return `
            <tr class="border-t border-slate-100 dark:border-slate-800 hover:bg-${meta.cor}-50/40">
                <td class="px-3 py-2 text-[10px] text-slate-500 whitespace-nowrap">${escapeHTML(ev.data_hora)}</td>
                <td class="px-3 py-2">
                    <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-${meta.cor}-100 dark:bg-${meta.cor}-900/40 text-${meta.cor}-700 text-[10px] font-bold">
                        ${meta.emoji} ${meta.label}
                    </span>
                </td>
                <td class="px-3 py-2 font-bold text-slate-700 dark:text-slate-200">${escapeHTML(ev.validador)}</td>
                <td class="px-3 py-2 text-[11px]">${escapeHTML(ev.cad)}</td>
                <td class="px-3 py-2 text-slate-500 text-[11px]">${escapeHTML(ev.categoria_sub)}</td>
                <td class="px-3 py-2 text-[10px] text-slate-400 italic">${escapeHTML(motivoCurto)}</td>
                <td class="px-3 py-2 text-center">
                    <button onclick="openAuditDetailModal(${idxGlobal})"
                            class="inline-flex items-center justify-center w-7 h-7 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 hover:bg-${meta.cor}-100">
                        <i data-lucide="eye" class="w-3 h-3"></i>
                    </button>
                </td>
            </tr>`;
    }).join('');

    if (pager) {
        pager.innerHTML = `
            <span>Pág. <strong>${_auditState.page}</strong> de <strong>${totalPages}</strong> · ${total} eventos</span>
            <div class="flex gap-1">
                <button onclick="auditPrevPage()" ${_auditState.page <= 1 ? 'disabled' : ''}
                        class="px-3 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 disabled:opacity-40 text-[10px] font-bold">‹ Ant.</button>
                <button onclick="auditNextPage()" ${_auditState.page >= totalPages ? 'disabled' : ''}
                        class="px-3 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 disabled:opacity-40 text-[10px] font-bold">Próx. ›</button>
            </div>`;
    }
    safeRenderIcons();
}

function auditPrevPage() { if (_auditState.page > 1) { _auditState.page--; renderAuditTable(); } }
function auditNextPage() { _auditState.page++; renderAuditTable(); }

function openAuditDetailModal(idxGlobal) {
    const ev   = _auditState.eventos[idxGlobal];
    if (!ev) return;
    const meta = TIPO_META[ev.tipo] || TIPO_META.submissao;

    const header = document.getElementById('audit-detail-header');
    const body   = document.getElementById('audit-detail-body');
    header.className = `px-6 py-5 text-white bg-gradient-to-br from-${meta.cor}-600 to-${meta.cor}-700`;
    header.innerHTML = `
        <div class="flex items-start justify-between gap-4">
            <div>
                <p class="text-[10px] font-bold uppercase tracking-widest text-yellow-300 mb-1 flex items-center gap-1.5">
                    <i data-lucide="${meta.icon}" class="w-3 h-3"></i> ${meta.label}
                </p>
                <h2 class="text-xl font-black">${meta.emoji} ${escapeHTML(ev.cad)} · ${escapeHTML(ev.categoria_sub)}</h2>
                <p class="text-xs text-white/80 mt-1">${escapeHTML(ev.data_hora)} · ${escapeHTML(ev.validador)}</p>
            </div>
            <button onclick="closeAuditDetailModal()" class="p-2 rounded-xl bg-white/10 hover:bg-white/20">
                <i data-lucide="x" class="w-5 h-5"></i>
            </button>
        </div>`;

    body.innerHTML = `
        <div>
            <p class="text-[10px] font-bold uppercase tracking-wider text-slate-500 mb-1">Operador (raw)</p>
            <p class="text-xs text-slate-700 dark:text-slate-200 font-mono">${escapeHTML(ev.operador_raw)}</p>
        </div>
        <div>
            <p class="text-[10px] font-bold uppercase tracking-wider text-slate-500 mb-1">Alterações Numéricas</p>
            <div class="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-3 text-[11px] font-mono whitespace-pre-wrap">${escapeHTML(ev.alteracao || '— Sem alterações numéricas —')}</div>
        </div>
        <div>
            <p class="text-[10px] font-bold uppercase tracking-wider text-slate-500 mb-1">Motivo / Justificativa</p>
            <div class="rounded-xl bg-slate-50 dark:bg-slate-800/60 p-3 text-xs">${escapeHTML(ev.justificativa || '—')}</div>
        </div>
        ${ev.max_change_pct >= 50 ? `
        <div class="rounded-xl bg-amber-50 dark:bg-amber-900/20 border border-amber-200 p-3 text-[11px] text-amber-700 flex items-start gap-2">
            <i data-lucide="alert-triangle" class="w-3.5 h-3.5 mt-0.5"></i>
            <span><strong>Mudança significativa:</strong> ${ev.max_change_pct.toFixed(0)}% de variação detectada.</span>
        </div>` : ''}`;

    const modal = document.getElementById('modal-audit-detail');
    modal.classList.remove('hidden');
    modal.classList.add('flex');
    modal.style.alignItems     = 'center';
    modal.style.justifyContent = 'center';
    safeRenderIcons();
}

function closeAuditDetailModal() {
    const modal = document.getElementById('modal-audit-detail');
    modal.classList.add('hidden');
    modal.classList.remove('flex');
}

function exportAuditCSV() {
    const filtrados = _filtrarEventos();
    if (!filtrados.length) { showToast('Nada para exportar.', 'warning'); return; }
    const headers = ['Data/Hora','Tipo','Validador','CAD','Categoria/Sub','Alteração','Motivo'];
    const rows    = filtrados.map(ev => [
        ev.data_hora, (TIPO_META[ev.tipo]?.label) || ev.tipo, ev.validador,
        ev.cad, ev.categoria_sub, ev.alteracao || '', ev.justificativa || ''
    ]);
    downloadCSV('auditoria', headers, rows);
}

window.loadAuditFull         = loadAuditFull;
window.openAuditDetailModal  = openAuditDetailModal;
window.closeAuditDetailModal = closeAuditDetailModal;
window.exportAuditCSV        = exportAuditCSV;
window.auditPrevPage         = auditPrevPage;
window.auditNextPage         = auditNextPage;
