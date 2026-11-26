/* Validador · edicao
   Aba Editar Forecast: tabela, edição direta e exportações.
   Parte 8 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ============================================================
// 🛡️ EDIÇÃO DIRETA
// ============================================================
let _editTabState = {
    todasLinhas: [], colunasMeses: [], linhaAtual: null, inicializou: false,
};

async function loadEditTab() {
    const tbody = document.getElementById('edit-table-body');
    if (!tbody) return;
    if (_editTabState.inicializou) { renderEditTable(); return; }

    tbody.innerHTML = '<tr><td colspan="7" class="text-center py-8 text-slate-400">Carregando forecasts...</td></tr>';
    try {
        const resp = await apiFetch('/api/forecast/global');
        if (!resp || !resp.ok) { tbody.innerHTML = '<tr><td colspan="7" class="text-center py-8 text-red-500">Erro ao carregar.</td></tr>'; return; }
        const data = await resp.json();
        _editTabState.todasLinhas  = Array.isArray(data.dados)         ? data.dados         : [];
        _editTabState.colunasMeses = Array.isArray(data.colunas_meses) ? data.colunas_meses : [];
        populateEditFilters(data);
        bindEditFilterListeners();
        renderEditTable();
        _editTabState.inicializou = true;
    } catch (err) {
        console.error('loadEditTab falhou:', err);
        tbody.innerHTML = '<tr><td colspan="7" class="text-center py-8 text-red-500">Erro de rede.</td></tr>';
    }
}

function populateEditFilters(data) {
    const fillSelect = (id, items) => {
        const sel = document.getElementById(id);
        if (!sel) return;
        const current = sel.value;
        sel.innerHTML = '<option value="">Todos</option>';
        (items || []).forEach(item => { const opt = document.createElement('option'); opt.value = item; opt.textContent = item; sel.appendChild(opt); });
        if (current) sel.value = current;
    };
    fillSelect('edit-filter-cluster',  data.todos_clusters);
    fillSelect('edit-filter-cad',      data.todos_cads);
    fillSelect('edit-filter-categoria',data.todas_categorias);
}

function bindEditFilterListeners() {
    ['edit-filter-cluster','edit-filter-cad','edit-filter-categoria'].forEach(id => {
        document.getElementById(id)?.addEventListener('change', renderEditTable);
    });
    document.getElementById('edit-filter-search')?.addEventListener('input', renderEditTable);
}

function _getEditFiltradas() {
    const fCluster   = document.getElementById('edit-filter-cluster')?.value   || '';
    const fCad       = document.getElementById('edit-filter-cad')?.value       || '';
    const fCategoria = document.getElementById('edit-filter-categoria')?.value || '';
    const fSearch    = (document.getElementById('edit-filter-search')?.value   || '').toLowerCase().trim();
    return _editTabState.todasLinhas.filter(r => {
        if (fCluster   && String(r.CLUSTER_SST || '').trim() !== fCluster)   return false;
        if (fCad       && String(r.CAD         || '').trim() !== fCad)       return false;
        if (fCategoria && String(r.CATEGORIA   || '').trim() !== fCategoria) return false;
        if (fSearch) {
            const sub = String(r['SUB CATEGORIA'] || '').toLowerCase();
            const op  = String(r.Operador         || '').toLowerCase();
            if (!sub.includes(fSearch) && !op.includes(fSearch)) return false;
        }
        return true;
    });
}

function renderEditTable() {
    const tbody   = document.getElementById('edit-table-body');
    const countEl = document.getElementById('edit-table-count');
    if (!tbody) return;

    const filtradas = _getEditFiltradas();
    if (countEl) countEl.textContent = `${filtradas.length} linha(s)`;

    if (!filtradas.length) {
        tbody.innerHTML = '<tr><td colspan="7" class="text-center py-8 text-slate-400">Nenhuma linha encontrada.</td></tr>';
        return;
    }

    const mesesTodos   = _editTabState.colunasMeses;
    const mesesFuturos = getMesesFuturos().filter(m => mesesTodos.includes(m));

    tbody.innerHTML = filtradas.slice(0, 500).map(r => {
        const total      = somarLinhaPorMeses(r, mesesFuturos);
        const idxGlobal  = _editTabState.todasLinhas.indexOf(r);
        return `
            <tr class="border-t border-slate-100 dark:border-slate-800 hover:bg-emerald-50/40 dark:hover:bg-emerald-900/10">
                <td class="px-4 py-2 font-mono text-[11px]">${escapeHTML(String(r.CLUSTER_SST || ''))}</td>
                <td class="px-4 py-2 font-bold">${escapeHTML(String(r.CAD || ''))}</td>
                <td class="px-4 py-2">${escapeHTML(String(r.CATEGORIA || ''))}</td>
                <td class="px-4 py-2 text-slate-500">${escapeHTML(String(r['SUB CATEGORIA'] || ''))}</td>
                <td class="px-4 py-2 text-[10px] text-slate-400">${escapeHTML(String(r.Operador || '—'))}</td>
                <td class="px-4 py-2 text-right font-bold">R$ ${formatarNumeroBR(total)}</td>
                <td class="px-4 py-2 text-center">
                    <button onclick="openEditDirectModal(${idxGlobal})"
                            class="inline-flex items-center justify-center w-8 h-8 rounded-lg bg-emerald-50 dark:bg-emerald-900/30 text-emerald-600 hover:bg-emerald-100 transition" title="Editar">
                        <i data-lucide="edit-3" class="w-3.5 h-3.5"></i>
                    </button>
                </td>
            </tr>`;
    }).join('');

    if (filtradas.length > 500) {
        tbody.innerHTML += `<tr><td colspan="7" class="text-center py-3 text-[10px] text-slate-400 italic">Mostrando 500 de ${filtradas.length} linhas. Use os filtros para refinar.</td></tr>`;
    }
    safeRenderIcons();
}

function exportEditCSV() {
    const filtradas   = _getEditFiltradas();
    if (!filtradas.length) { showToast('Nenhum dado para exportar.', 'warning'); return; }
    const mesesTodos  = _editTabState.colunasMeses;
    const meses       = getMesesFuturos().filter(m => mesesTodos.includes(m));
    const porCad      = {};
    filtradas.forEach(r => {
        const cad     = String(r.CAD || '').trim() || 'Sem CAD';
        const cluster = String(r.CLUSTER_SST || '').trim();
        if (!porCad[cad]) porCad[cad] = { cluster, cad, linhas: 0, meses: {} };
        porCad[cad].linhas++;
        meses.forEach(m => { porCad[cad].meses[m] = (porCad[cad].meses[m] || 0) + (parseValorSeguro(r[m]) || 0); });
    });
    const headers = ['Cluster','CAD','Linhas',...meses,'Total Anual (R$)'];
    const rows    = Object.values(porCad).map(item => {
        const vals  = meses.map(m => formatarNumeroExport(item.meses[m] || 0));
        const total = meses.reduce((a, m) => a + (item.meses[m] || 0), 0);
        return [item.cluster, item.cad, item.linhas, ...vals, formatarNumeroExport(total)];
    });
    downloadCSV('forecast_por_cad', headers, rows);
}

function exportEditCSVDetalhado() {
    const filtradas = _getEditFiltradas();
    if (!filtradas.length) { showToast('Nenhum dado para exportar.', 'warning'); return; }
    const mesesTodos = _editTabState.colunasMeses;
    // Na visão SAP exporta todos os meses disponíveis (inclui passados)
    // Nas demais visões mantém só os futuros
    const isSap = (window._validadorState?.visaoAtiva || state?.visaoAtiva || '') === 'SAP';
    const meses = isSap
        ? mesesTodos
        : getMesesFuturos().filter(m => mesesTodos.includes(m));
    const headers    = ['Cluster','CAD','Categoria','Sub Categoria','Conta Contábil','Operador',...meses,'Total Anual (R$)'];
    const rows       = filtradas.map(r => {
        const vals  = meses.map(m => parseValorSeguro(r[m]) || 0);
        const total = meses.reduce((a, m) => a + (parseValorSeguro(r[m]) || 0), 0);
        return [r['CLUSTER_SST'], r['CAD'], r['CATEGORIA'], r['SUB CATEGORIA'], r['Conta contábil'], r['Operador'], ...vals, total];
    });
    downloadCSV('forecast_detalhado', headers, rows);
}

window.exportEditCSV          = exportEditCSV;
window.exportEditCSVDetalhado = exportEditCSVDetalhado;

function openEditDirectModal(idxGlobal) {
    const linha = _editTabState.todasLinhas[idxGlobal];
    if (!linha) return;
    _editTabState.linhaAtual = linha;

    const cad = String(linha.CAD        || '').trim();
    const cat = String(linha.CATEGORIA  || '').trim();
    const sub = String(linha['SUB CATEGORIA'] || '').trim();

    document.getElementById('edit-direct-title').textContent = `${cad} · ${cat} · ${sub}`;
    document.getElementById('edit-direct-operator').innerHTML =
        `<i data-lucide="user" class="w-3 h-3"></i> CAD: ${escapeHTML(cad)} · Cluster: ${escapeHTML(String(linha.CLUSTER_SST || '—'))}`;

    const mesAtualIdx    = new Date().getMonth();
    const mesesEditaveis = MESES_ORDEM.slice(mesAtualIdx).filter(m => _editTabState.colunasMeses.includes(m));

    const inputsEl = document.getElementById('edit-direct-inputs');
    inputsEl.innerHTML = mesesEditaveis.map(mes => {
        const val = parseValorSeguro(linha[mes]) || 0;
        return `<div class="flex flex-col"><label class="text-[10px] font-bold uppercase text-slate-500 mb-1">${escapeHTML(mes)}</label><input type="text" inputmode="decimal" data-mes="${escapeHTML(mes)}" value="${formatNumber(val)}" class="edit-direct-input bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg px-2 py-2 text-xs font-bold focus:outline-none focus:ring-2 focus:ring-emerald-500"/></div>`;
    }).join('');

    const commentEl = document.getElementById('edit-direct-comment');
    const countEl   = document.getElementById('edit-direct-comment-count');
    if (commentEl) { commentEl.value = ''; commentEl.oninput = (e) => { if (countEl) countEl.textContent = e.target.value.length; }; }
    if (countEl) countEl.textContent = '0';

    const modal = document.getElementById('modal-edit-direct');
    modal.classList.remove('hidden','hide');
    modal.classList.add('show','flex');
    modal.style.alignItems     = 'center';
    modal.style.justifyContent = 'center';
    safeRenderIcons();
}

function closeEditDirectModal() {
    const modal = document.getElementById('modal-edit-direct');
    modal.classList.add('hidden');
    modal.classList.remove('show','flex');
    _editTabState.linhaAtual = null;
}

async function confirmarEdicaoDireta() {
    const linha = _editTabState.linhaAtual;
    if (!linha) return;

    const comentario = (document.getElementById('edit-direct-comment')?.value || '').trim();
    if (!comentario) { showToast('Comentário é obrigatório.', 'warning'); return; }

    const valores = {};
    document.querySelectorAll('.edit-direct-input').forEach(inp => {
        const mes = inp.dataset.mes;
        const v   = parseValorSeguro(inp.value);
        if (!isNaN(v)) valores[mes] = v;
    });

    const payload = {
        cluster:       String(linha.CLUSTER_SST      || '').trim(),
        cad:           String(linha.CAD              || '').trim(),
        categoria:     String(linha.CATEGORIA        || '').trim(),
        sub_categoria: String(linha['SUB CATEGORIA'] || '').trim(),
        valores, comentario,
    };

    const btn         = document.getElementById('btn-confirm-edit-direct');
    btn.disabled      = true;
    const txtOriginal = btn.innerHTML;
    btn.innerHTML     = '<i data-lucide="loader" class="w-3.5 h-3.5 animate-spin"></i> Aplicando...';
    safeRenderIcons();

    try {
        const resp = await apiFetch('/api/validador/edit-direct', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload)
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) { showToast(data.message || 'Falha ao aplicar edição.', 'error'); return; }
        showToast(`✅ ${data.message}`, 'success');
        closeEditDirectModal();
        _editTabState.inicializou = false;
        loadEditTab();
    } catch (err) {
        console.error(err);
        showToast('Erro de rede.', 'error');
    } finally {
        btn.disabled  = false;
        btn.innerHTML = txtOriginal;
        safeRenderIcons();
    }
}

window.openEditDirectModal   = openEditDirectModal;
window.closeEditDirectModal  = closeEditDirectModal;
window.confirmarEdicaoDireta = confirmarEdicaoDireta;
window.loadEditTab           = loadEditTab;

// Export — Cockpit
function exportCockpitCSV() {
    const dados      = obterDadosCockpit();
    const meses      = obterMesesFiltrados();
    if (!dados.length) { showToast('Nenhum dado para exportar.', 'warning'); return; }
    const viewLabel  = VIEW_META[state.viewType]?.label || 'Forecast';
    const ehSapExport = state.viewType === 'sap';
    const headers    = ehSapExport
        ? ['Cluster','Tipo','Sub Categoria','CAD',...meses,'Acumulado','Δ vs Forecast (%)','Δ vs Forecast (R$)']
        : ['Cluster','CAD','Categoria','Sub Categoria','Conta Contábil','Operador',...meses,'Total (R$)'];

    const rows = dados.map(r => {
        const rowMeses = meses.map(m => parseValorSeguro(r[m]) || 0);
        const total    = rowMeses.reduce((a, b) => a + b, 0);
        if (ehSapExport) {
            const acumulado = parseValorSeguro(r['ACUMULADO']) || total;
            const varPctNum = r._variacao_pct != null ? Number(r._variacao_pct) : null;
            const varAbs    = r._variacao_abs != null ? Number(r._variacao_abs) : '';
            // Formata % como string para preservar o símbolo no CSV
            const varPct    = varPctNum != null
                ? `${varPctNum >= 0 ? '+' : ''}${varPctNum.toFixed(2)}%`
                : '';
            // Tipo legível
            const tipoLabel = r._tipo === 'Forecast'   ? 'FORECAST'
                            : r._tipo === 'SAP'        ? 'SAP REALIZADO'
                            : r._tipo === 'A_REALIZAR' ? 'SAP PROJETADO'
                            : String(r['CATEGORIA'] || '');
            return [
                r['CLUSTER_SST'], tipoLabel, r['SUB CATEGORIA'], r['CAD'],
                ...rowMeses, acumulado,
                varPct !== '' ? varPct : '',
                varAbs !== '' ? varAbs : ''
            ];
        }
        return [r['CLUSTER_SST'], r['CAD'], r['CATEGORIA'], r['SUB CATEGORIA'],
                r['Conta contábil'], r['Operador'], ...rowMeses, total];
    });
    downloadCSV(`cockpit_${viewLabel.toLowerCase()}`, headers, rows);
}
window.exportCockpitCSV = exportCockpitCSV;
