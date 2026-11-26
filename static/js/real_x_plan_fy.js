;(function () {
  'use strict';

  const _state = {
    raw: [], filtered: [],
    sortCol: 'cad', sortDir: 'asc',
    loading: false,
  };

  // ─── Helpers DOM ──────────────────────────────────────────────────────────

  function _show(id, flex = false) {
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.remove('hidden');
    if (flex) el.classList.add('flex');
  }

  function _hide(id) {
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.add('hidden');
    el.classList.remove('flex');
  }

  function _setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  function _escapeHtml(str) {
    return String(str)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;')
      .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function _setRefreshSpinning(spinning) {
    const icon = document.getElementById('rxp-icon-refresh');
    const btn  = document.getElementById('rxp-btn-refresh');
    if (!icon || !btn) return;
    if (spinning) {
      icon.classList.add('animate-spin');
      btn.disabled = true;
      btn.classList.add('opacity-60', 'cursor-not-allowed');
    } else {
      icon.classList.remove('animate-spin');
      btn.disabled = false;
      btn.classList.remove('opacity-60', 'cursor-not-allowed');
    }
  }

  function _setLastUpdate(isoDate) {
    const badge = document.getElementById('rxp-last-update');
    const text  = document.getElementById('rxp-last-update-text');
    if (!badge || !text) return;
    if (!isoDate) { badge.classList.add('hidden'); badge.classList.remove('inline-flex'); return; }
    try {
      const fmt = new Intl.DateTimeFormat('pt-BR', {
        day: '2-digit', month: '2-digit', year: 'numeric',
        hour: '2-digit', minute: '2-digit',
      });
      text.textContent = `Atualizado em ${fmt.format(new Date(isoDate))}`;
    } catch { text.textContent = isoDate; }
    badge.classList.remove('hidden');
    badge.classList.add('inline-flex');
  }

  // ─── Formatação ───────────────────────────────────────────────────────────

  function _fmtPct(pct) {
    if (!isFinite(pct)) return '—';
    const sign = pct > 0 ? '+' : '';
    return `${sign}${(pct * 100).toFixed(2)}%`;
  }

  function _fmtDelta(v) {
    if (!isFinite(v)) return '—';
    const sign = v > 0 ? '+' : '';
    return `${sign}${formatCurrency(v)}`;
  }

  function _deltaColors(delta) {
    if (delta < 0) return {
      text:    'text-emerald-600 dark:text-emerald-400',
      badge:   'bg-emerald-50 dark:bg-emerald-900/30 text-emerald-700 dark:text-emerald-400',
      icon:    'trending-down',
      kpiIcon: 'bg-emerald-100 dark:bg-emerald-900/40',
    };
    if (delta > 0) return {
      text:    'text-red-600 dark:text-red-400',
      badge:   'bg-red-50 dark:bg-red-900/30 text-red-700 dark:text-red-400',
      icon:    'trending-up',
      kpiIcon: 'bg-red-100 dark:bg-red-900/40',
    };
    return {
      text:    'text-gray-500 dark:text-gray-400',
      badge:   'bg-gray-100 dark:bg-gray-700/50 text-gray-600 dark:text-gray-400',
      icon:    'minus',
      kpiIcon: 'bg-gray-100 dark:bg-gray-700/50',
    };
  }

  // ─── KPIs (refletem _state.filtered) ──────────────────────────────────────

  function _updateKPIs() {
    const rows = _state.filtered;
    const totalReal  = rows.reduce((s, r) => s + (r.real || 0), 0);
    const totalPlan  = rows.reduce((s, r) => s + (r.plan || 0), 0);
    const totalDelta = totalReal - totalPlan;
    const totalPct   = totalPlan !== 0 ? totalDelta / totalPlan : 0;

    _setText('rxp-kpi-real',      formatCurrency(totalReal));
    _setText('rxp-kpi-plan',      formatCurrency(totalPlan));
    _setText('rxp-kpi-delta',     _fmtDelta(totalDelta));
    _setText('rxp-kpi-delta-pct', `${_fmtPct(totalPct)} em relação ao plan`);

    const colors  = _deltaColors(totalDelta);
    const deltaEl = document.getElementById('rxp-kpi-delta');
    const wrapEl  = document.getElementById('rxp-kpi-delta-icon-wrap');
    const iconEl  = document.getElementById('rxp-kpi-delta-icon');
    if (deltaEl) { deltaEl.className = deltaEl.className.replace(/text-\S+/g, '').trim(); deltaEl.classList.add(...colors.text.split(' ')); }
    if (wrapEl)  { wrapEl.className  = wrapEl.className.replace(/bg-\S+/g, '').trim();   wrapEl.classList.add(...colors.kpiIcon.split(' ')); }
    if (iconEl)  { iconEl.setAttribute('data-lucide', colors.icon); if (typeof lucide !== 'undefined') lucide.createIcons(); }
  }

  // ─── Render tabela ────────────────────────────────────────────────────────

  function renderRealXPlanFY(rows) {
    const tbody = document.getElementById('rxp-tbody');
    const tfoot = document.getElementById('rxp-tfoot');
    const count = document.getElementById('rxp-row-count');
    if (!tbody || !tfoot) return;

    if (!rows.length) {
      tbody.innerHTML = ''; tfoot.innerHTML = '';
      _show('rxp-empty', true);
      if (count) count.textContent = '0 CADs';
      return;
    }
    _hide('rxp-empty');

    const frag = document.createDocumentFragment();
    rows.forEach((row) => {
      const delta    = (row.real || 0) - (row.plan || 0);
      const deltaPct = (row.plan && row.plan !== 0) ? delta / row.plan : (row.real ? Infinity : 0);
      const colors   = _deltaColors(delta);
      const dotClass = delta < 0 ? 'bg-emerald-500' : delta > 0 ? 'bg-red-500' : 'bg-gray-400';
      const tr = document.createElement('tr');
      tr.className = 'group hover:bg-gray-50/70 dark:hover:bg-gray-700/30 transition-colors duration-100';
      tr.innerHTML = `
        <td class="px-4 py-3 font-medium text-gray-800 dark:text-gray-200 whitespace-nowrap">
          <span class="inline-flex items-center gap-2">
            <span class="w-1.5 h-1.5 rounded-full flex-shrink-0 ${dotClass}"></span>
            ${_escapeHtml(row.cad)}
          </span>
        </td>
        <td class="px-4 py-3 text-xs text-slate-400 dark:text-slate-500 whitespace-nowrap">${_escapeHtml(row.cluster || '—')}</td>
        <td class="px-4 py-3 text-right tabular-nums text-gray-700 dark:text-gray-300 whitespace-nowrap">${formatCurrency(row.real || 0)}</td>
        <td class="px-4 py-3 text-right tabular-nums text-gray-700 dark:text-gray-300 whitespace-nowrap">${formatCurrency(row.plan || 0)}</td>
        <td class="px-4 py-3 text-right tabular-nums font-medium whitespace-nowrap ${colors.text}">${_fmtDelta(delta)}</td>
        <td class="px-4 py-3 text-right whitespace-nowrap">
          <span class="inline-block px-2 py-0.5 rounded-full text-xs font-semibold ${colors.badge}">${_fmtPct(deltaPct)}</span>
        </td>`;
      frag.appendChild(tr);
    });
    tbody.innerHTML = '';
    tbody.appendChild(frag);

    const totReal  = rows.reduce((s, r) => s + (r.real || 0), 0);
    const totPlan  = rows.reduce((s, r) => s + (r.plan || 0), 0);
    const totDelta = totReal - totPlan;
    const totPct   = totPlan !== 0 ? totDelta / totPlan : 0;
    const totC     = _deltaColors(totDelta);
    tfoot.innerHTML = `
      <tr class="border-t-2 border-gray-300 dark:border-gray-600 bg-gray-50 dark:bg-gray-800/70 font-semibold text-sm">
        <td class="px-4 py-3 text-gray-700 dark:text-gray-200">Total (${rows.length} CAD${rows.length !== 1 ? 's' : ''})</td>
        <td class="px-4 py-3"></td>
        <td class="px-4 py-3 text-right tabular-nums text-gray-700 dark:text-gray-200">${formatCurrency(totReal)}</td>
        <td class="px-4 py-3 text-right tabular-nums text-gray-700 dark:text-gray-200">${formatCurrency(totPlan)}</td>
        <td class="px-4 py-3 text-right tabular-nums ${totC.text}">${_fmtDelta(totDelta)}</td>
        <td class="px-4 py-3 text-right">
          <span class="inline-block px-2 py-0.5 rounded-full text-xs font-bold ${totC.badge}">${_fmtPct(totPct)}</span>
        </td>
      </tr>`;

    if (count) count.textContent = `${rows.length} CAD${rows.length !== 1 ? 's' : ''}`;
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  // ─── Filtro (CAD + Cluster) ────────────────────────────────────────────────

  function filterRealXPlan() {
    const term    = (document.getElementById('rxp-search')?.value || '').toLowerCase().trim();
    const cluster = (document.getElementById('rxp-filter-cluster')?.value || '').trim();

    const emptyTermEl = document.getElementById('rxp-empty-term');
    if (emptyTermEl) emptyTermEl.textContent = term || cluster;

    _state.filtered = _state.raw.filter((r) => {
      const matchCAD     = !term    || r.cad.toLowerCase().includes(term);
      const cadCluster   = (r.cluster || '').trim();
      const semCluster   = !cadCluster || cadCluster === '—';
      const matchCluster = !cluster
        || (cluster === '__SEM_CLUSTER__' ? semCluster : cadCluster === cluster);
      return matchCAD && matchCluster;
    });

    _applySortToFiltered();
    renderRealXPlanFY(_state.filtered);
    _updateKPIs();
  }

  // ─── Ordenação ────────────────────────────────────────────────────────────

  function sortRealXPlan(col) {
    _state.sortDir = (_state.sortCol === col && _state.sortDir === 'asc') ? 'desc' : 'asc';
    _state.sortCol = col;
    _applySortToFiltered();
    renderRealXPlanFY(_state.filtered);
    _updateSortIcons();
  }

  function _applySortToFiltered() {
    const { sortCol, sortDir } = _state;
    const mult = sortDir === 'asc' ? 1 : -1;
    _state.filtered.sort((a, b) => {
      switch (sortCol) {
        case 'cad':      return mult * a.cad.localeCompare(b.cad, 'pt-BR', { sensitivity: 'base' });
        case 'cluster':  return mult * (a.cluster || '').localeCompare(b.cluster || '', 'pt-BR', { sensitivity: 'base' });
        case 'real':     return mult * ((a.real || 0) - (b.real || 0));
        case 'plan':     return mult * ((a.plan || 0) - (b.plan || 0));
        case 'delta':    return mult * (((a.real||0)-(a.plan||0)) - ((b.real||0)-(b.plan||0)));
        case 'deltaPct': { const dp = (r) => r.plan ? ((r.real||0)-r.plan)/r.plan : (r.real ? Infinity : 0); return mult * (dp(a) - dp(b)); }
        default: return 0;
      }
    });
  }

  function _updateSortIcons() {
    ['cad', 'cluster', 'real', 'plan', 'delta', 'deltaPct'].forEach((col) => {
      const wrap = document.getElementById(`rxp-sort-${col}`);
      if (!wrap) return;
      const icon = wrap.querySelector('[data-lucide]');
      if (col === _state.sortCol) {
        if (icon) icon.setAttribute('data-lucide', _state.sortDir === 'asc' ? 'chevron-up' : 'chevron-down');
        wrap.classList.remove('opacity-0');
        wrap.classList.add('opacity-100', 'text-blue-600', 'dark:text-blue-400');
      } else {
        if (icon) icon.setAttribute('data-lucide', 'chevrons-up-down');
        wrap.classList.remove('opacity-100', 'text-blue-600', 'dark:text-blue-400');
        wrap.classList.add('opacity-0');
      }
    });
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  // ─── Export CSV ───────────────────────────────────────────────────────────

  function exportRealXPlanCSV() {
    const rows = _state.filtered;
    if (!rows.length) { showToast('Nenhum dado para exportar.', 'warning'); return; }

    const clusterAtivo = (document.getElementById('rxp-filter-cluster')?.value || '').trim();
    const searchAtivo  = (document.getElementById('rxp-search')?.value || '').trim();

    const headers = ['CAD', 'Cluster', 'Real FY (R$)', 'Plan FY (R$)', 'Delta (R$)', 'Delta (%)'];
    const lines   = [headers.join(',')];

    rows.forEach((r) => {
      const delta    = (r.real || 0) - (r.plan || 0);
      const deltaPct = r.plan ? (delta / r.plan * 100) : null;
      const fmtNum   = (v) => isFinite(v) ? String(v).replace('.', ',') : '0';
      const fmtPct   = (v) => v !== null && isFinite(v) ? `${v >= 0 ? '+' : ''}${v.toFixed(2)}%` : '—';
      lines.push([
        `"${r.cad}"`,
        `"${r.cluster || '—'}"`,
        fmtNum(r.real || 0),
        fmtNum(r.plan || 0),
        fmtNum(delta),
        `"${fmtPct(deltaPct)}"`,
      ].join(','));
    });

    const totReal  = rows.reduce((s, r) => s + (r.real || 0), 0);
    const totPlan  = rows.reduce((s, r) => s + (r.plan || 0), 0);
    const totDelta = totReal - totPlan;
    const totPct   = totPlan ? (totDelta / totPlan * 100) : null;
    const fmtN     = (v) => isFinite(v) ? String(v).replace('.', ',') : '0';
    const fmtP     = (v) => v !== null && isFinite(v) ? `${v >= 0 ? '+' : ''}${v.toFixed(2)}%` : '—';
    lines.push([
      `"TOTAL (${rows.length} CADs)"`,
      `"${clusterAtivo || 'Todos'}"`,
      fmtN(totReal), fmtN(totPlan), fmtN(totDelta),
      `"${fmtP(totPct)}"`,
    ].join(','));

    const bom  = '\uFEFF';
    const blob = new Blob([bom + lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement('a');
    const suffix = clusterAtivo ? `_${clusterAtivo.replace(/\s+/g, '_')}` : searchAtivo ? `_${searchAtivo}` : '';
    a.href     = url;
    a.download = `RealXPlan_FY${suffix}_${new Date().toISOString().slice(0,10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    showToast(`CSV exportado (${rows.length} CADs).`, 'success');
  }

  // ─── Load principal ───────────────────────────────────────────────────────

  async function loadRealXPlanFY() {
    if (_state.loading) return;
    _state.loading = true;
    _hide('rxp-content'); _hide('rxp-error');
    _show('rxp-loading', true);
    _setRefreshSpinning(true);
    try {
      const resp = await apiFetch('/api/real-x-plan-fy');
      if (!resp.ok) throw new Error(`HTTP ${resp.status} — ${resp.statusText}`);
      const json = await resp.json();
      if (!json || !Array.isArray(json.data)) throw new Error('Resposta da API em formato inesperado.');

      _state.raw      = json.data;
      _state.filtered = [...json.data];
      _state.sortCol  = 'cad';
      _state.sortDir  = 'asc';

      const searchEl  = document.getElementById('rxp-search');
      const clusterEl = document.getElementById('rxp-filter-cluster');
      if (searchEl)  searchEl.value  = '';
      if (clusterEl) {
        clusterEl.value = '';
        // Popula clusters dinamicamente com base nos dados
        const clustersUnicos = [...new Set(
          json.data
            .map(r => (r.cluster || '').trim())
            .filter(c => c && c !== '—')
        )].sort();
        const semClusterCount = json.data.filter(r => !r.cluster || r.cluster === '—').length;
        clusterEl.innerHTML = '<option value="">Todos os clusters</option>';
        clustersUnicos.forEach(c => {
          const opt = document.createElement('option');
          opt.value = c;
          opt.textContent = c;
          clusterEl.appendChild(opt);
        });
        if (semClusterCount > 0) {
          const opt = document.createElement('option');
          opt.value = '__SEM_CLUSTER__';
          opt.textContent = `Sem cluster (${semClusterCount})`;
          clusterEl.appendChild(opt);
        }
      }

      _applySortToFiltered();
      renderRealXPlanFY(_state.filtered);
      _updateKPIs();
      _updateSortIcons();
      _setLastUpdate(json.updated_at || null);
      _hide('rxp-loading');
      _show('rxp-content');
      showToast('Dados atualizados com sucesso.', 'success');
    } catch (err) {
      console.error('[RealXPlanFY] Erro ao carregar:', err);
      _hide('rxp-loading');
      _setText('rxp-error-msg', `Erro ao carregar dados: ${err.message}`);
      _show('rxp-error', true);
      showToast('Falha ao carregar Real x Plan FY.', 'error');
    } finally {
      _state.loading = false;
      _setRefreshSpinning(false);
    }
  }

  // ─── Exports globais ──────────────────────────────────────────────────────

  window.loadRealXPlanFY    = loadRealXPlanFY;
  window.renderRealXPlanFY  = renderRealXPlanFY;
  window.sortRealXPlan      = sortRealXPlan;
  window.filterRealXPlan    = filterRealXPlan;
  window.exportRealXPlanCSV = exportRealXPlanCSV;

})();
