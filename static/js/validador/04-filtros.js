/* Validador · filtros
   Filtros do cockpit: cluster, período, dropdowns inteligentes e chips.
   Parte 4 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ==========================================
// FILTROS INTELIGENTES
// ==========================================
function getOpcoesDisponiveis(coluna, ignorarFiltro = null) {
    let dados = state.allForecastData;
    const f   = state.filters;
    if (ignorarFiltro !== 'cluster'       && f.cluster !== 'ALL')  dados = dados.filter(r => String(r['CLUSTER_SST'] || '').trim() === f.cluster);
    if (ignorarFiltro !== 'cads'          && f.cads.length > 0)    dados = dados.filter(r => f.cads.includes(String(r['CAD'] || '').trim()));
    if (ignorarFiltro !== 'categorias'    && f.categorias.length > 0) dados = dados.filter(r => f.categorias.includes(String(r['CATEGORIA'] || '').trim()));
    if (ignorarFiltro !== 'subcategorias' && f.subcategorias.length > 0) dados = dados.filter(r => f.subcategorias.includes(String(r['SUB CATEGORIA'] || '').trim()));
    if (ignorarFiltro !== 'contas' && f.contas.length > 0) {
        dados = dados.filter(r => {
            const viewType = state.viewType || 'forecast';
            const cat = String(r['CATEGORIA']    || '').trim();
            const sub = String(r['SUB CATEGORIA'] || '').trim();
            let contaRow = '710013';
            if (viewType === 'forecast') {
                if (sub === 'Equipo de proteccion personal' || sub === 'Equipos de protección coletiva') contaRow = '710007';
            } else if (viewType === 'sap') {
                if (cat.toUpperCase().includes('EPI')) contaRow = '710007';
            } else {
                if (cat === '2. Equipo de proteccion' || cat === 'Outros 710007') contaRow = '710007';
            }
            return f.contas.includes(contaRow);
        });
    }
    const set = new Set();
    dados.forEach(r => { const v = String(r[coluna] || '').trim(); if (v) set.add(v); });
    if (coluna === 'Conta contábil') return ['710007', '710013'];
    return [...set].sort();
}

function inicializarFiltros() {
    renderClusterDropdown();
    renderRangeMeses();
    renderSmartDropdown('cads',          'CAD');
    renderSmartDropdown('categorias',    'CATEGORIA');
    renderSmartDropdown('subcategorias', 'SUB CATEGORIA');
    renderSmartDropdown('contas',        'Conta contábil');
    atualizarChipsFiltrosAtivos();
    atualizarContadorLinhas();
}

function renderClusterDropdown() {
    const sel = document.getElementById('filter-cluster');
    if (!sel) return;
    sel.innerHTML = '<option value="ALL">Todos os Clusters</option>';
    state.todosClusters.forEach(c => {
        const o = document.createElement('option');
        o.value = c; o.textContent = c;
        if (c === state.filters.cluster) o.selected = true;
        sel.appendChild(o);
    });
    // Opção: CADs sem cluster mapeado
    const semClusterCount = (state.allForecastData || []).filter(
        r => !r['CLUSTER_SST'] || String(r['CLUSTER_SST']).trim() === ''
    ).length;
    if (semClusterCount > 0) {
        const o = document.createElement('option');
        o.value = '__SEM_CLUSTER__';
        o.textContent = `Sem cluster (${semClusterCount})`;
        if (state.filters.cluster === '__SEM_CLUSTER__') o.selected = true;
        sel.appendChild(o);
    }
}

function renderRangeMeses() {
    const container      = document.getElementById('filter-mes-range');
    const ticksContainer = document.getElementById('mes-ticks-container');
    if (!container) return;
    const meses = state.colunasMeses;
    if (meses.length === 0) {
        container.innerHTML = '<p class="text-xs text-slate-400">Aguardando dados...</p>';
        if (ticksContainer) ticksContainer.innerHTML = '';
        return;
    }
    _atualizarLabelPeriodo();
    container.innerHTML = `
        <div class="flex items-center gap-3">
            <span class="text-[10px] font-bold text-slate-500 w-10 text-center">${escapeHTML(meses[0] || '')}</span>
            <div class="flex-1 relative" style="height: 36px;">
                <div class="absolute left-0 right-0 top-1/2 -translate-y-1/2 h-2 rounded-full bg-slate-200 dark:bg-slate-700"></div>
                <div id="range-track-active" class="absolute top-1/2 -translate-y-1/2 h-2 rounded-full bg-gradient-to-r from-indigo-500 to-purple-500 pointer-events-none"></div>
                <input type="range" id="range-start" min="0" max="${meses.length - 1}" step="1"
                       value="${state.filters.mesStart}" oninput="onRangeChange()"
                       class="absolute inset-x-0 top-0 w-full range-input">
                <input type="range" id="range-end" min="0" max="${meses.length - 1}" step="1"
                       value="${state.filters.mesEnd}" oninput="onRangeChange()"
                       class="absolute inset-x-0 top-0 w-full range-input">
            </div>
            <span class="text-[10px] font-bold text-slate-500 w-10 text-center">${escapeHTML(meses[meses.length - 1] || '')}</span>
        </div>`;
    atualizarTrackAtivo();
    renderMesTicks();
}

function renderMesTicks() {
    const container = document.getElementById('mes-ticks-container');
    if (!container) return;
    const meses = state.colunasMeses;
    if (!meses.length) return;
    container.innerHTML = meses.map((mes, idx) => {
        let cls = 'mes-tick';
        if (idx === state.filters.mesStart)       cls += ' edge-start';
        else if (idx === state.filters.mesEnd)    cls += ' edge-end';
        else if (idx > state.filters.mesStart && idx < state.filters.mesEnd) cls += ' in-range';
        return `<span class="${cls}" onclick="jumpToMes(${idx})" title="Ir para ${mes}">${escapeHTML(mes)}</span>`;
    }).join('');
}

function jumpToMes(idx) {
    const meses = state.colunasMeses;
    if (!meses.length) return;
    const mid = Math.floor((state.filters.mesStart + state.filters.mesEnd) / 2);
    if (idx <= mid) {
        state.filters.mesStart = idx;
        const startInput = document.getElementById('range-start');
        if (startInput) startInput.value = idx;
    } else {
        state.filters.mesEnd = idx;
        const endInput = document.getElementById('range-end');
        if (endInput) endInput.value = idx;
    }
    _atualizarLabelPeriodo();
    atualizarTrackAtivo();
    renderMesTicks();
    clearTimeout(window.__rangeTimer);
    window.__rangeTimer = setTimeout(() => renderCockpit(), 150);
}
window.jumpToMes = jumpToMes;

function _atualizarLabelPeriodo() {
    const meses   = state.colunasMeses;
    const labelEl = document.getElementById('filter-mes-label');
    if (!labelEl || !meses.length) return;
    const s   = meses[state.filters.mesStart] || '?';
    const e   = meses[state.filters.mesEnd]   || '?';
    const qtd = state.filters.mesEnd - state.filters.mesStart + 1;
    labelEl.textContent = s === e ? s : `${s} → ${e} (${qtd} meses)`;
}

function atualizarTrackAtivo() {
    const meses = state.colunasMeses;
    if (!meses.length) return;
    const track = document.getElementById('range-track-active');
    if (!track) return;
    const max = meses.length - 1;
    if (max === 0) { track.style.left = '0%'; track.style.width = '100%'; return; }
    const startPct = (state.filters.mesStart / max) * 100;
    const endPct   = (state.filters.mesEnd   / max) * 100;
    track.style.left  = `${startPct}%`;
    track.style.width = `${endPct - startPct}%`;
    const colors = { forecast: 'from-indigo-500 to-purple-500', realizado: 'from-emerald-500 to-teal-500', orcamento: 'from-amber-400 to-orange-500' };
    const colorClass = colors[state.viewType] || colors.forecast;
    track.className = `absolute top-1/2 -translate-y-1/2 h-2 rounded-full bg-gradient-to-r ${colorClass} pointer-events-none`;
}

function onRangeChange() {
    const startInput = document.getElementById('range-start');
    const endInput   = document.getElementById('range-end');
    if (!startInput || !endInput) return;
    let s = parseInt(startInput.value, 10);
    let e = parseInt(endInput.value, 10);
    if (s > e) {
        if (document.activeElement === startInput) { s = e; startInput.value = s; }
        else { e = s; endInput.value = e; }
    }
    state.filters.mesStart = s;
    state.filters.mesEnd   = e;
    _atualizarLabelPeriodo();
    atualizarTrackAtivo();
    renderMesTicks();
    clearTimeout(window.__rangeTimer);
    window.__rangeTimer = setTimeout(() => renderCockpit(), 200);
}

// ==========================================
// SMART DROPDOWN
// ==========================================
function renderSmartDropdown(filtroKey, coluna) {
    const btn   = document.getElementById(`dd-btn-${filtroKey}`);
    const panel = document.getElementById(`dd-panel-${filtroKey}`);
    if (!btn || !panel) return;

    const disponiveis = getOpcoesDisponiveis(coluna, filtroKey);
    const selecionados = state.filters[filtroKey];
    const labels = { cads: 'CAD', categorias: 'Categoria', subcategorias: 'Sub-Categoria', contas: 'Conta Contábil' };
    const labelText = labels[filtroKey] || filtroKey;

    _setDropdownBtnLabel(btn, labelText, selecionados);

    const searchHtml = `
        <div class="px-3 py-2 border-b border-slate-100 dark:border-slate-800 sticky top-0 bg-white dark:bg-slate-900">
            <div class="relative">
                <i data-lucide="search" class="w-3 h-3 absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400"></i>
                <input type="text" id="dd-search-${filtroKey}" placeholder="Buscar..."
                       oninput="filterDropdownOptions('${filtroKey}')"
                       class="w-full pl-7 pr-2 py-1.5 text-xs rounded-md bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 focus:outline-none focus:border-indigo-500">
            </div>
            <div class="flex items-center gap-2 mt-2">
                <button onclick="selectAllDropdown('${filtroKey}', '${escapeAttr(coluna)}')" class="text-[10px] font-bold text-indigo-600 hover:text-indigo-700">Selecionar todos</button>
                <span class="text-slate-300">·</span>
                <button onclick="clearDropdown('${filtroKey}')" class="text-[10px] font-bold text-slate-500 hover:text-red-600">Limpar</button>
                <span class="ml-auto text-[10px] text-slate-400">${disponiveis.length} opções</span>
            </div>
        </div>`;

    let optionsHtml = '';
    if (disponiveis.length === 0) {
        optionsHtml = `<div class="px-3 py-6 text-center text-xs text-slate-400">Nenhuma opção com os filtros atuais.</div>`;
    } else {
        optionsHtml = `<div class="max-h-56 overflow-y-auto" id="dd-list-${filtroKey}">`;
        disponiveis.forEach(opt => {
            const checked = selecionados.includes(opt);
            optionsHtml += `
                <label class="dd-option flex items-center gap-2 px-3 py-1.5 hover:bg-indigo-50 dark:hover:bg-indigo-900/20 cursor-pointer text-xs">
                    <input type="checkbox" value="${escapeAttr(opt)}" ${checked ? 'checked' : ''}
                           onchange="toggleDropdownOption('${filtroKey}', this.value, this.checked)"
                           class="rounded text-indigo-600 focus:ring-indigo-500">
                    <span class="truncate" data-text="${escapeAttr(opt.toLowerCase())}">${escapeHTML(opt)}</span>
                </label>`;
        });
        optionsHtml += '</div>';
    }

    panel.innerHTML = searchHtml + optionsHtml;
    safeRenderIcons();
}

function _setDropdownBtnLabel(btn, labelText, selecionados) {
    if (selecionados.length === 0) {
        btn.innerHTML = `<span class="flex items-center gap-2 truncate"><span class="text-slate-500">${labelText}: <span class="font-bold">Todos</span></span></span><i data-lucide="chevron-down" class="w-3.5 h-3.5 text-slate-400 flex-shrink-0"></i>`;
    } else {
        btn.innerHTML = `<span class="flex items-center gap-2 truncate"><span class="text-slate-500">${labelText}:</span><span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-indigo-100 dark:bg-indigo-900/40 text-indigo-700 dark:text-indigo-300 text-[10px] font-black">${selecionados.length} selecionado${selecionados.length > 1 ? 's' : ''}</span></span><i data-lucide="chevron-down" class="w-3.5 h-3.5 text-slate-400 flex-shrink-0"></i>`;
    }
}

function toggleDropdownOption(filtroKey, value, checked) {
    const arr = state.filters[filtroKey];
    if (checked) { if (!arr.includes(value)) arr.push(value); }
    else { const idx = arr.indexOf(value); if (idx > -1) arr.splice(idx, 1); }
    renderSmartDropdownBtn(filtroKey);
    atualizarChipsFiltrosAtivos();
    atualizarContadorLinhas();
    renderCockpit();
}

function renderSmartDropdownBtn(filtroKey) {
    const btn = document.getElementById(`dd-btn-${filtroKey}`);
    if (!btn) return;
    const labels = { cads: 'CAD', categorias: 'Categoria', subcategorias: 'Sub-Categoria', contas: 'Conta Contábil' };
    _setDropdownBtnLabel(btn, labels[filtroKey] || filtroKey, state.filters[filtroKey]);
    safeRenderIcons();
}

function toggleDropdown(filtroKey) {
    const btn   = document.getElementById(`dd-btn-${filtroKey}`);
    const panel = document.getElementById(`dd-panel-${filtroKey}`);
    if (!btn || !panel) return;
    if (state.openDropdown === filtroKey) {
        panel.classList.add('hidden');
        state.openDropdown = null;
        return;
    }
    closeAllDropdowns();
    if (panel.parentElement !== document.body) document.body.appendChild(panel);
    const rect = btn.getBoundingClientRect();
    panel.style.position = 'fixed';
    panel.style.top      = `${rect.bottom + 4}px`;
    panel.style.left     = `${rect.left}px`;
    panel.style.width    = `${Math.max(rect.width, 260)}px`;
    panel.style.minWidth = '260px';
    panel.classList.remove('hidden');
    state.openDropdown = filtroKey;
    setTimeout(() => { const s = document.getElementById(`dd-search-${filtroKey}`); if (s) s.focus(); }, 50);
}

function closeAllDropdowns() {
    ['cads', 'categorias', 'subcategorias', 'contas'].forEach(k => {
        const p = document.getElementById(`dd-panel-${k}`);
        if (p) p.classList.add('hidden');
    });
    state.openDropdown = null;
}

function filterDropdownOptions(filtroKey) {
    const search = document.getElementById(`dd-search-${filtroKey}`);
    const list   = document.getElementById(`dd-list-${filtroKey}`);
    if (!search || !list) return;
    const term = search.value.toLowerCase().trim();
    list.querySelectorAll('.dd-option').forEach(label => {
        const span = label.querySelector('[data-text]');
        if (!span) return;
        label.style.display = (!term || span.dataset.text.includes(term)) ? '' : 'none';
    });
}

function selectAllDropdown(filtroKey, coluna) {
    state.filters[filtroKey] = [...getOpcoesDisponiveis(coluna, filtroKey)];
    refreshFiltrosERender();
}

function clearDropdown(filtroKey) {
    state.filters[filtroKey] = [];
    refreshFiltrosERender();
}

function refreshFiltrosERender() {
    ['cads', 'categorias', 'subcategorias', 'contas'].forEach(k => {
        const panel   = document.getElementById(`dd-panel-${k}`);
        const btn     = document.getElementById(`dd-btn-${k}`);
        const wrapper = btn ? btn.closest('.smart-dropdown') : null;
        if (panel && wrapper && panel.parentElement !== wrapper) {
            panel.style.cssText = '';
            panel.classList.add('hidden');
            wrapper.appendChild(panel);
        } else if (panel) {
            panel.style.cssText = '';
            panel.classList.add('hidden');
        }
    });

    const aberto = state.openDropdown;
    state.openDropdown = null;

    renderSmartDropdown('cads',          'CAD');
    renderSmartDropdown('categorias',    'CATEGORIA');
    renderSmartDropdown('subcategorias', 'SUB CATEGORIA');
    renderSmartDropdown('contas',        'Conta contábil');

    atualizarChipsFiltrosAtivos();
    atualizarContadorLinhas();
    renderCockpit();

    if (aberto) toggleDropdown(aberto);
}

function handleClusterChange() {
    const sel = document.getElementById('filter-cluster');
    if (!sel) return;
    state.filters.cluster = sel.value;
    refreshFiltrosERender();
}

function limparFiltros() {
    const [_rStart, _rEnd] = (typeof getRangeIndicesPorView === 'function' && state.colunasMeses.length > 0)
        ? getRangeIndicesPorView(state.viewType, state.colunasMeses)
        : [0, state.colunasMeses.length - 1];
    state.filters = {
        cluster: 'ALL',
        mesStart: _rStart,
        mesEnd: _rEnd,
        cads: [], categorias: [], subcategorias: [], contas: [],
    };
    const sel = document.getElementById('filter-cluster');
    if (sel) sel.value = 'ALL';
    renderRangeMeses();
    renderSmartDropdown('cads',          'CAD');
    renderSmartDropdown('categorias',    'CATEGORIA');
    renderSmartDropdown('subcategorias', 'SUB CATEGORIA');
    renderSmartDropdown('contas',        'Conta contábil');
    atualizarChipsFiltrosAtivos();
    atualizarContadorLinhas();
    renderCockpit();
    showToast('Filtros limpos.', 'info');
}

// ==========================================
// CHIPS DE FILTROS ATIVOS
// ==========================================
function atualizarChipsFiltrosAtivos() {
    const container = document.getElementById('filtros-ativos-chips');
    if (!container) return;
    const chips = [];
    const f     = state.filters;
    const meses = state.colunasMeses;

    if (f.cluster && f.cluster !== 'ALL')
        chips.push({ label: `Cluster: ${f.cluster}`, action: () => { f.cluster = 'ALL'; const s = document.getElementById('filter-cluster'); if (s) s.value = 'ALL'; refreshFiltrosERender(); } });
    if (meses.length > 0 && (f.mesStart !== 0 || f.mesEnd !== meses.length - 1))
        chips.push({ label: `Período: ${meses[f.mesStart]} → ${meses[f.mesEnd]}`, action: () => { f.mesStart = 0; f.mesEnd = meses.length - 1; renderRangeMeses(); refreshFiltrosERender(); } });
    if (f.cads.length > 0)          chips.push({ label: `CADs: ${f.cads.length}`,              action: () => clearDropdown('cads') });
    if (f.categorias.length > 0)    chips.push({ label: `Categorias: ${f.categorias.length}`,  action: () => clearDropdown('categorias') });
    if (f.subcategorias.length > 0) chips.push({ label: `Sub-Categorias: ${f.subcategorias.length}`, action: () => clearDropdown('subcategorias') });
    if (f.contas.length > 0)        chips.push({ label: `Contas: ${f.contas.length}`,          action: () => clearDropdown('contas') });

    if (chips.length === 0) {
        const viewLabel = VIEW_META[state.viewType]?.label || 'Forecast';
        container.innerHTML = `<span class="text-xs text-slate-400 italic">Nenhum filtro ativo · mostrando ${viewLabel} nacional completo</span>`;
        return;
    }

    container.innerHTML = '';
    chips.forEach(chip => {
        const el = document.createElement('button');
        el.className = 'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-indigo-100 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300 text-[11px] font-bold hover:bg-indigo-200 dark:hover:bg-indigo-900/60 transition-colors';
        el.innerHTML = `${escapeHTML(chip.label)} <span class="text-indigo-500">×</span>`;
        el.onclick = chip.action;
        container.appendChild(el);
    });
}

function atualizarContadorLinhas() {
    const filtradas = obterDadosCockpit().length;
    const total     = state.allForecastData.length;
    setText('contador-linhas-filtradas', `${filtradas.toLocaleString('pt-BR')} de ${total.toLocaleString('pt-BR')} linhas`);
    const pct = total > 0 ? ((filtradas / total) * 100).toFixed(1) : 0;
    setText('contador-linhas-pct', `${pct}% do dataset`);
}
