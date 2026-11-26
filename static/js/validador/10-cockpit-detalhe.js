/* Validador · cockpit-detalhe
   Tabela analítica do cockpit com paginação.
   Parte 10 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ==========================================
// TABELA DETALHADA DO COCKPIT
// ==========================================
function renderCockpitDetailTable() {
    const tbody      = document.getElementById('cockpit-detail-tbody');
    const thead      = document.getElementById('cockpit-detail-thead');
    const tfoot      = document.getElementById('cockpit-detail-tfoot');
    const countEl    = document.getElementById('cockpit-detail-count');
    const subtitleEl = document.getElementById('cockpit-detail-subtitle');
    if (!tbody || !thead) return;

    const dados = obterDadosCockpit();
    const meses = obterMesesFiltrados();
    const ehSap = state.viewType === 'sap';

    const searchInput = document.getElementById('cockpit-detail-search');
    const termo       = (searchInput?.value || '').toLowerCase().trim();
    const filtrados   = termo
        ? dados.filter(r => {
            const hay = [r['CLUSTER_SST'], r['CAD'], r['CATEGORIA'], r['SUB CATEGORIA'], r['Conta contábil'], r['Operador']].join(' ').toLowerCase();
            return hay.includes(termo);
        })
        : dados;

    if (countEl) countEl.textContent = `${filtrados.length.toLocaleString('pt-BR')} linhas`;

    const viewLabel = (typeof VIEW_META !== 'undefined' && VIEW_META[state.viewType]?.label) || 'Forecast';
    if (subtitleEl) {
        subtitleEl.textContent = `${viewLabel} · ${meses.length} ${meses.length === 1 ? 'mês' : 'meses'} (${meses[0] || '?'} → ${meses[meses.length - 1] || '?'})`;
    }

    if (ehSap) {
        thead.innerHTML = `
            <th class="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">Cluster</th>
            <th class="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">Tipo</th>
            <th class="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">Sub-Categoria</th>
            <th class="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">CAD</th>
            ${meses.map(m => `<th class="px-3 py-2 text-right text-[10px] font-bold uppercase tracking-wider text-slate-500 whitespace-nowrap">${escapeHTML(m)}</th>`).join('')}
            <th class="px-3 py-2 text-right text-[10px] font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400 whitespace-nowrap">Acumulado</th>
            <th class="px-3 py-2 text-right text-[10px] font-bold uppercase tracking-wider text-amber-600 dark:text-amber-400 whitespace-nowrap">Δ vs Forecast</th>
        `;
    } else {
        thead.innerHTML = `
            <th class="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">Cluster</th>
            <th class="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">CAD</th>
            <th class="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">Categoria</th>
            <th class="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">Sub-Categoria</th>
            <th class="px-3 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">Operador</th>
            ${meses.map(m => `<th class="px-3 py-2 text-right text-[10px] font-bold uppercase tracking-wider text-slate-500 whitespace-nowrap">${escapeHTML(m)}</th>`).join('')}
            <th class="px-3 py-2 text-right text-[10px] font-bold uppercase tracking-wider text-indigo-600 dark:text-indigo-400 whitespace-nowrap">Total</th>`;
    }

    if (!filtrados.length) {
        const colspan = 6 + meses.length;
        tbody.innerHTML = `<tr><td colspan="${colspan}" class="px-3 py-8 text-center text-slate-400 italic">Nenhuma linha encontrada com os filtros atuais.</td></tr>`;
        if (tfoot) tfoot.innerHTML = '';
        return;
    }

    const MAX_RENDER  = _cockpitDetailState.pageSize;
    const totalPages  = Math.ceil(filtrados.length / MAX_RENDER);
    if (_cockpitDetailState.page > totalPages) _cockpitDetailState.page = Math.max(1, totalPages);
    const pageStart   = (_cockpitDetailState.page - 1) * MAX_RENDER;
    const slice       = filtrados.slice(pageStart, pageStart + MAX_RENDER);

    const totaisMeses = {};
    meses.forEach(m => { totaisMeses[m] = 0; });
    let totalGeral = 0;
    filtrados.forEach(r => {
        if (ehSap && r._tipo !== 'SAP') return;
        meses.forEach(m => {
            const v = parseValorSeguro(r[m]) || 0;
            totaisMeses[m] += v;
            totalGeral     += v;
        });
    });

    if (ehSap) {
        tbody.innerHTML = slice.map(r => {
            const valoresMes = meses.map(m => parseValorSeguro(r[m]) || 0);
            const totalLinha = parseValorSeguro(r['ACUMULADO']) || valoresMes.reduce((a, b) => a + b, 0);

            // ✅ Badge + cores por tipo
            let badge, linhaClass, valCellClass, totalClass;

            if (r._tipo === 'Forecast') {
                badge = `<div class="flex flex-col items-start gap-0.5">
                            <span class="font-black text-slate-700 dark:text-white text-xs">${escapeHTML(String(r['CAD'] || ''))}</span>
                            <span class="inline-flex items-center px-1.5 py-0.5 rounded text-[9px] font-black uppercase bg-blue-600 text-white">FORECAST</span>
                         </div>`;
                linhaClass   = 'hover:bg-blue-50/40 dark:hover:bg-blue-900/10 transition-colors';
                valCellClass = 'text-right tabular-nums text-slate-600 dark:text-slate-300';
                totalClass   = 'text-right font-bold tabular-nums text-blue-600 dark:text-blue-400';

            } else if (r._tipo === 'SAP') {
                badge = `<div class="flex flex-col items-start gap-0.5">
                            <span class="inline-flex items-center px-1.5 py-0.5 rounded text-[9px] font-black uppercase bg-purple-600 text-white">SAP REALIZADO</span>
                         </div>`;
                linhaClass   = 'hover:bg-purple-50/40 dark:hover:bg-purple-900/10 bg-slate-50/40 dark:bg-slate-800/20 transition-colors';
                valCellClass = 'text-right tabular-nums text-purple-700 dark:text-purple-300 font-semibold';
                totalClass   = 'text-right font-bold tabular-nums text-purple-700 dark:text-purple-300';

            } else { // A_REALIZAR
                badge = `<div class="flex flex-col items-start gap-0.5">
                            <span class="inline-flex items-center px-1.5 py-0.5 rounded text-[9px] font-black uppercase bg-amber-600 text-white">SAP PROJETADO</span>
                         </div>`;
                linhaClass   = 'hover:bg-amber-50/40 dark:hover:bg-amber-900/10 transition-colors';
                valCellClass = 'text-right tabular-nums text-amber-700 dark:text-amber-300 font-semibold';
                totalClass   = 'text-right font-bold tabular-nums text-amber-700 dark:text-amber-300';
            }

            // ✅ Variação na linha SAP Projetado (A_REALIZAR vs Forecast)
            let celulaVariacao = '';
            if (r._tipo === 'A_REALIZAR') {
                // Recalcula delta usando apenas os meses filtrados
                const _cad = String(r['CAD'] || '').trim();
                const _sub = String(r['SUB CATEGORIA'] || r._sub || '').trim();
                // Busca linha Forecast correspondente nos dados filtrados
                const _linhaF = dados.find(x =>
                    x._tipo === 'Forecast' &&
                    String(x['CAD'] || '').trim() === _cad &&
                    String(x['SUB CATEGORIA'] || x._sub || '').trim() === _sub
                );
                const _totalA = meses.reduce((s, m) => s + (parseValorSeguro(r[m]) || 0), 0);
                const _totalF = _linhaF ? meses.reduce((s, m) => s + (parseValorSeguro(_linhaF[m]) || 0), 0) : 0;
                const abs    = _totalA - _totalF;
                const pct    = _totalF === 0 ? 0 : (abs / _totalF) * 100;
                const dentro = Math.abs(pct) <= 3;
                const corPct = dentro ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-600 dark:text-red-400';
                const sinal  = pct >= 0 ? '+' : '';
                const bgPct  = dentro ? 'bg-emerald-100 dark:bg-emerald-900/30' : 'bg-red-100 dark:bg-red-900/30';
                const arrow  = pct > 0 ? '▲' : pct < 0 ? '▼' : '';
                celulaVariacao = `<td class="px-3 py-2 text-right whitespace-nowrap">
                    <div class="inline-flex flex-col items-end gap-0.5">
                        <span class="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[9px] font-black ${bgPct} ${corPct}">
                            ${arrow} ${sinal}${pct.toFixed(2)}%
                        </span>
                        <span class="text-[9px] ${corPct} opacity-80">${sinal}${formatarNumeroBR(abs)}</span>
                    </div>
                </td>`;
            } else {
                celulaVariacao = '<td class="px-3 py-2 text-center text-slate-300 text-[10px]">—</td>';
            }

            return `
                <tr class="${linhaClass}">
                    <td class="px-3 py-2 font-mono text-[11px] text-slate-600 dark:text-slate-400">${escapeHTML(String(r['CLUSTER_SST'] || ''))}</td>
                    <td class="px-3 py-2">${badge}</td>
                    <td class="px-3 py-2 text-slate-600 dark:text-slate-300 font-semibold">${escapeHTML(String(r['SUB CATEGORIA'] || r._sub || ''))}</td>
                    <td class="px-3 py-2 font-mono text-[11px] text-slate-400">${escapeHTML(String(r['CAD'] || ''))}</td>
                    ${valoresMes.map(v => `<td class="px-3 py-2 ${valCellClass} ${v === 0 ? 'opacity-40' : ''}">${formatarNumeroBR(v)}</td>`).join('')}
                    <td class="px-3 py-2 ${totalClass}">${formatarNumeroBR(totalLinha)}</td>
                    ${celulaVariacao}
                </tr>`;
        }).join('');
    } else {
        tbody.innerHTML = slice.map(r => {
            const valoresMes = meses.map(m => parseValorSeguro(r[m]) || 0);
            const totalLinha = valoresMes.reduce((a, b) => a + b, 0);
            return `
                <tr class="hover:bg-indigo-50/40 dark:hover:bg-indigo-900/10 transition-colors">
                    <td class="px-3 py-2 font-mono text-[11px] text-slate-600 dark:text-slate-400">${escapeHTML(String(r['CLUSTER_SST'] || ''))}</td>
                    <td class="px-3 py-2 font-bold text-slate-700 dark:text-slate-200">${escapeHTML(String(r['CAD'] || ''))}</td>
                    <td class="px-3 py-2 text-slate-600 dark:text-slate-300">${escapeHTML(String(r['CATEGORIA'] || ''))}</td>
                    <td class="px-3 py-2 text-[11px] text-slate-500 italic">${escapeHTML(String(r['SUB CATEGORIA'] || ''))}</td>
                    <td class="px-3 py-2 text-[10px] text-slate-400">${escapeHTML(String(r['Operador'] || '—'))}</td>
                    ${valoresMes.map(v => `<td class="px-3 py-2 text-right tabular-nums ${v === 0 ? 'text-slate-300' : 'text-slate-600 dark:text-slate-300'}">${formatarNumeroBR(v)}</td>`).join('')}
                    <td class="px-3 py-2 text-right font-bold tabular-nums text-indigo-600 dark:text-indigo-400">${formatarNumeroBR(totalLinha)}</td>
                </tr>`;
        }).join('');
    }

    // ── Paginador ────────────────────────────────────────────────
    const pagerEl = document.getElementById('cockpit-detail-pager');
    if (pagerEl) {
        if (filtrados.length <= MAX_RENDER && totalPages <= 1) {
            pagerEl.innerHTML = '';
        } else {
            const hasPrev = _cockpitDetailState.page > 1;
            const hasNext = _cockpitDetailState.page < totalPages;
            const inicio  = pageStart + 1;
            const fim     = Math.min(pageStart + MAX_RENDER, filtrados.length);

            // Gera botões de página (máx 7 visíveis)
            let pageBtns = '';
            const maxBtns = 7;
            let startBtn  = Math.max(1, _cockpitDetailState.page - 3);
            let endBtn    = Math.min(totalPages, startBtn + maxBtns - 1);
            if (endBtn - startBtn < maxBtns - 1) startBtn = Math.max(1, endBtn - maxBtns + 1);

            if (startBtn > 1) {
                pageBtns += `<button onclick="cockpitDetailGoToPage(1)"
                    class="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800
                           hover:bg-indigo-100 dark:hover:bg-indigo-900/30
                           text-[10px] font-bold text-slate-600 dark:text-slate-400 transition-colors">
                    1
                </button>`;
                if (startBtn > 2) pageBtns += `<span class="text-slate-400 text-[10px]">…</span>`;
            }

            for (let p = startBtn; p <= endBtn; p++) {
                const isActive = p === _cockpitDetailState.page;
                pageBtns += `<button onclick="cockpitDetailGoToPage(${p})"
                    class="px-2.5 py-1 rounded-lg text-[10px] font-bold transition-colors
                           ${isActive
                               ? 'bg-indigo-600 text-white shadow-sm'
                               : 'bg-slate-100 dark:bg-slate-800 hover:bg-indigo-100 dark:hover:bg-indigo-900/30 text-slate-600 dark:text-slate-400'}">
                    ${p}
                </button>`;
            }

            if (endBtn < totalPages) {
                if (endBtn < totalPages - 1) pageBtns += `<span class="text-slate-400 text-[10px]">…</span>`;
                pageBtns += `<button onclick="cockpitDetailGoToPage(${totalPages})"
                    class="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800
                           hover:bg-indigo-100 dark:hover:bg-indigo-900/30
                           text-[10px] font-bold text-slate-600 dark:text-slate-400 transition-colors">
                    ${totalPages}
                </button>`;
            }

            pagerEl.innerHTML = `
                <div class="flex items-center justify-between flex-wrap gap-3 px-2 py-3
                            border-t border-slate-100 dark:border-slate-800">
                    <span class="text-[10px] text-slate-400">
                        Exibindo <strong class="text-slate-600 dark:text-slate-300">${inicio.toLocaleString('pt-BR')}–${fim.toLocaleString('pt-BR')}</strong>
                        de <strong class="text-slate-600 dark:text-slate-300">${filtrados.length.toLocaleString('pt-BR')}</strong> linhas
                        · Página <strong class="text-indigo-600">${_cockpitDetailState.page}</strong> de <strong>${totalPages}</strong>
                    </span>
                    <div class="flex items-center gap-1">
                        <button onclick="cockpitDetailPrevPage()" ${!hasPrev ? 'disabled' : ''}
                                class="px-3 py-1 rounded-lg bg-slate-100 dark:bg-slate-800
                                       hover:bg-indigo-100 dark:hover:bg-indigo-900/30
                                       disabled:opacity-40 disabled:cursor-not-allowed
                                       text-[10px] font-bold text-slate-600 dark:text-slate-400
                                       transition-colors flex items-center gap-1">
                            ‹ Ant.
                        </button>
                        <div class="flex items-center gap-1">
                            ${pageBtns}
                        </div>
                        <button onclick="cockpitDetailNextPage()" ${!hasNext ? 'disabled' : ''}
                                class="px-3 py-1 rounded-lg bg-slate-100 dark:bg-slate-800
                                       hover:bg-indigo-100 dark:hover:bg-indigo-900/30
                                       disabled:opacity-40 disabled:cursor-not-allowed
                                       text-[10px] font-bold text-slate-600 dark:text-slate-400
                                       transition-colors flex items-center gap-1">
                            Próx. ›
                        </button>
                    </div>
                </div>`;
        }
    }

    if (tfoot) {
        if (ehSap) {
            tfoot.innerHTML = `
                <td class="px-3 py-2.5 text-[10px] uppercase tracking-wider text-slate-700 dark:text-slate-200" colspan="4">Total SAP · ${filtrados.filter(r => r._tipo === 'SAP').length.toLocaleString('pt-BR')} pares</td>
                ${meses.map(m => `<td class="px-3 py-2.5 text-right tabular-nums text-purple-700 dark:text-purple-300">${formatarNumeroBR(totaisMeses[m])}</td>`).join('')}
                <td class="px-3 py-2.5 text-right tabular-nums text-purple-700 dark:text-purple-300">${formatarNumeroBR(totalGeral)}</td>
                <td class="px-3 py-2.5 text-center text-[9px] text-slate-400">—</td>`;
        } else {
            tfoot.innerHTML = `
                <td class="px-3 py-2.5 text-[10px] uppercase tracking-wider text-slate-700 dark:text-slate-200" colspan="5">Total Geral · ${filtrados.length.toLocaleString('pt-BR')} linhas</td>
                ${meses.map(m => `<td class="px-3 py-2.5 text-right tabular-nums text-slate-700 dark:text-slate-200">${formatarNumeroBR(totaisMeses[m])}</td>`).join('')}
                <td class="px-3 py-2.5 text-right tabular-nums text-indigo-700 dark:text-indigo-300">${formatarNumeroBR(totalGeral)}</td>`;
        }
    }

    if (typeof safeRenderIcons === 'function') safeRenderIcons();
}

// Busca textual da tabela detalhada (debounced)
document.addEventListener('DOMContentLoaded', () => {
    const searchInput = document.getElementById('cockpit-detail-search');
    if (searchInput) {
        let t;
        searchInput.addEventListener('input', () => {
            clearTimeout(t);
            t = setTimeout(() => {
                if (typeof renderCockpitDetailTable === 'function') {
                    _cockpitDetailState.page = 1; // reset ao buscar
                    renderCockpitDetailTable();
                }
            }, 200);
        });
    }
});

// ── Paginação do detalhamento ─────────────────────────────────
function cockpitDetailPrevPage() {
    if (_cockpitDetailState.page > 1) {
        _cockpitDetailState.page--;
        renderCockpitDetailTable();
        // Scroll suave até a tabela
        document.getElementById('cockpit-detail-tbody')
            ?.closest('table')
            ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
}

function cockpitDetailNextPage() {
    _cockpitDetailState.page++;
    renderCockpitDetailTable();
    document.getElementById('cockpit-detail-tbody')
        ?.closest('table')
        ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function cockpitDetailGoToPage(p) {
    _cockpitDetailState.page = p;
    renderCockpitDetailTable();
}

window.cockpitDetailPrevPage = cockpitDetailPrevPage;
window.cockpitDetailNextPage = cockpitDetailNextPage;
window.cockpitDetailGoToPage = cockpitDetailGoToPage;

// Alias — renderCockpit() chama esse nome
function renderCockpitClusterChart() {
    _cockpitDetailState.page = 1; // reset página ao recarregar cockpit
    renderCockpitDetailTable();
}
