// ===========================================================================
// reporte_custos.js v5 — GRÁFICOS INTERATIVOS + CUSTO/HC + EDIÇÃO HC/VOLUME
// ===========================================================================

(function () {
  'use strict';

  const MESES = ['JAN','FEV','MAR','ABR','MAI','JUN','JUL','AGO','SET','OUT','NOV','DEZ'];
  const API = '/api/reporte-custos';

  let dados = null;
  let charts = {
    main: null,
    hc: null,
    vol: null,
    cpi: null,
    drilldown: null
  };

  let editando = { cad: null, sub: null, mes: null, tipo: 'realizado' };
  let drilldownData = null;
  let realSomado = [];  // Real somado das subcategorias
  let filtroArea = 'all';
  let debounceTimer = null;
  let _clusterMap = {};      // { "Capital + Leste": ["RX01","NP18",...], ... }
  let _todasAbas  = [];      // todos os CADs disponíveis

  const $ = id => document.getElementById(id);

  // ═══════════════════════════════════════════════════════════════════════
  // INIT
  // ═══════════════════════════════════════════════════════════════════════

  function init() {
    populaMeses();
    carregarClusters();
    setupEventListeners();
    setupChartDefaults();
  }

  function setupEventListeners() {
    $('sel-cad').addEventListener('change', e => carregar(e.target.value));
    $('sel-mes').addEventListener('change', () => { if (dados) render(); });
    $('filtro-busca').addEventListener('input', () => {
      clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => render(), 300);
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') {
        fecharModal();
        fecharDrilldown();
      }
    });

    const modalInput = $('modal-input');
    if (modalInput) {
      modalInput.addEventListener('keydown', e => {
        if (e.key === 'Enter') salvarEdicao();
      });
      modalInput.addEventListener('input', e => formatarInputValor(e.target));
    }

    // Select de CAD do modal
    const selModalCad = $('reporte-modal-sel-cad');
    if (selModalCad) {
      selModalCad.addEventListener('change', e => {
        const selOculto = $('sel-cad');
        if (selOculto) selOculto.value = e.target.value;
        carregar(e.target.value);
      });
    }

    // Select de Cluster do modal
    const selCluster = $('reporte-modal-sel-cluster');
    if (selCluster) {
      selCluster.addEventListener('change', () => {
        const cluster  = selCluster.value;
        const cadAtual = $('reporte-modal-sel-cad')?.value || '';

        const filtrados = cluster && _clusterMap[cluster]
          ? _todasAbas.filter(c => _clusterMap[cluster].includes(c))
          : _todasAbas;

        _popularSelCad(filtrados);

        // Se CAD atual não está no cluster selecionado, limpa
        if (cadAtual && filtrados.length > 0 && !filtrados.includes(cadAtual)) {
          const selOculto = $('sel-cad');
          if (selOculto) selOculto.value = '';
        }

        // Carrega agregado automaticamente ao trocar cluster
        // (a menos que um CAD específico ainda esteja selecionado)
        const cadSelecionado = $('reporte-modal-sel-cad')?.value || '';
        if (!cadSelecionado || !filtrados.includes(cadSelecionado)) {
          const cads = filtrados;
          if (cads.length > 0) {
            carregarAgregadoDireto(cads, cluster ? cluster : 'Total Brasil');
          } else {
            mostrarPlaceholder();
          }
        }
      });
    }
  }

  async function carregarAgregadoDireto(cads, label) {
    mostrarLoading();
    try {
        const qs = cads.join(',');
        const r  = await fetch(`${API}/agregado?cads=${qs}`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        dados = await r.json();
        if (!dados || !dados.subcategorias) throw new Error('Dados incompletos');
        dados.budget = null;
        buildAreaFilters();
        render();
        $('reporte-content').classList.remove('hidden');
        $('reporte-placeholder').classList.add('hidden');
        toast(`✅ ${label} carregado — ${cads.length} CADs`, 'success');
    } catch(e) {
        toast(`❌ Erro ao carregar agregado: ${e.message}`, 'error');
        mostrarPlaceholder();
    }
  }

  function setupChartDefaults() {
    Chart.defaults.plugins.legend.onClick = handleLegendClick;
    Chart.defaults.interaction.mode = 'index';
    Chart.defaults.interaction.intersect = false;
  }

  function populaMeses() {
    const sel = $('sel-mes');
    MESES.forEach((m, i) => {
      const o = document.createElement('option');
      o.value = i;
      o.textContent = m;
      sel.appendChild(o);
    });
  }

  // ═══════════════════════════════════════════════════════════════════════
  // CARREGAR DADOS
  // ═══════════════════════════════════════════════════════════════════════

  async function carregarClusters() {
    try {
        const [rAbas, rClusters] = await Promise.all([
            fetch(`${API}/abas`),
            fetch(`${API}/clusters`)
        ]);

        if (!rAbas.ok) throw new Error('Erro ao carregar CADs');
        const { abas } = await rAbas.json();
        _todasAbas = abas;

        if (rClusters.ok) {
            const data = await rClusters.json();
            _clusterMap = data.cads_por_cluster || {};
        }

        // Popula select de cluster do modal
        const selCluster = $('reporte-modal-sel-cluster');
        if (selCluster) {
            Object.keys(_clusterMap).forEach(nome => {
                const o = document.createElement('option');
                o.value = nome;
                o.textContent = nome;
                selCluster.appendChild(o);
            });
        }

        // Popula CADs (todos inicialmente)
        _popularSelCad(_todasAbas);

        if (_todasAbas.length === 0) {
            toast('⚠️ Nenhum CAD disponível para seu perfil', 'warn');
        } else {
            mostrarPlaceholder();
        }

    } catch (e) {
        console.error('[REPORTE]', e);
        toast('❌ Erro ao carregar lista de CADs', 'error');
    }
}

function _popularSelCad(abas) {
    ['reporte-modal-sel-cad', 'sel-cad'].forEach(id => {
        const sel = $(id);
        if (!sel) return;
        const valorAtual = sel.value;
        sel.innerHTML = `<option value="">🏭 Selecione um CAD...</option>`;
        abas.forEach(c => {
            const o = document.createElement('option');
            o.value = c;
            o.textContent = c;
            sel.appendChild(o);
        });
        if (valorAtual && abas.includes(valorAtual)) sel.value = valorAtual;
    });
}

  async function carregarAgregado(modo) {
    // modo = 'brasil' (todos os CADs) ou 'cluster' (CADs do cluster selecionado)
    let cads = [];
    if (modo === 'brasil') {
        cads = _todasAbas;
    } else {
        const cluster = document.getElementById('reporte-modal-sel-cluster')?.value || '';
        if (!cluster) { toast('⚠️ Selecione um Cluster primeiro', 'warn'); return; }
        cads = (_clusterMap[cluster] || []).filter(c => _todasAbas.includes(c));
        if (!cads.length) { toast('⚠️ Nenhum CAD disponível neste Cluster', 'warn'); return; }
    }

    // Destaca botão ativo
    ['btn-total-brasil','btn-total-cluster'].forEach(id => {
        const b = document.getElementById(id);
        if (b) b.classList.remove('bg-brand-blue','bg-indigo-600','text-white');
    });
    const btnId = modo === 'brasil' ? 'btn-total-brasil' : 'btn-total-cluster';
    const btnEl = document.getElementById(btnId);
    if (btnEl) btnEl.classList.add(modo === 'brasil' ? 'bg-brand-blue' : 'bg-indigo-600', 'text-white');

    mostrarLoading();
    try {
        const qs = cads.join(',');
        const r  = await fetch(`${API}/agregado?cads=${qs}`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        dados = await r.json();
        if (!dados || !dados.subcategorias) throw new Error('Dados incompletos');
        dados.budget = null;
        buildAreaFilters();
        render();
        document.getElementById('reporte-content').classList.remove('hidden');
        document.getElementById('reporte-placeholder').classList.add('hidden');
        const label = modo === 'brasil' ? 'Total Brasil' : 'Total Cluster';
        toast(`✅ ${label} carregado — ${cads.length} CADs`, 'success');
    } catch(e) {
        toast(`❌ Erro ao carregar agregado: ${e.message}`, 'error');
        mostrarPlaceholder();
    }
  }

  async function carregar(cad) {
    if (!cad) { mostrarPlaceholder(); return; }
    mostrarLoading();
    try {
      const [rDados, rBudget] = await Promise.all([
        fetch(`${API}/${cad}`),
        fetch(`${API}/${cad}/budget`)
      ]);

      if (!rDados.ok) {
        const errData = await rDados.json().catch(() => ({}));
        throw new Error(errData.error || `HTTP ${rDados.status}`);
      }

      dados = await rDados.json();
      if (!dados || !dados.subcategorias || !dados.areas)
        throw new Error('Dados incompletos recebidos do servidor');

      if (rBudget.ok) {
        const budgetJson = await rBudget.json();
        dados.budget = budgetJson.budget || null;
      } else {
        dados.budget = null;
        console.warn('[REPORTE] Budget não encontrado para', cad);
      }

      buildAreaFilters();
      render();
      $('reporte-content').classList.remove('hidden');
      $('reporte-placeholder').classList.add('hidden');
      toast(`✅ Dados de ${cad} carregados com sucesso`, 'success');

      const btnComp = $('btn-comparar');
      if (btnComp) btnComp.disabled = false;

    } catch (e) {
      console.error('[REPORTE] Erro ao carregar:', e);
      toast('❌ ' + e.message, 'error');
      mostrarPlaceholder();
    } finally {
      $('reporte-loading').classList.add('hidden');
    }
  }

  // ═══════════════════════════════════════════════════════════════════════
  // RENDER PRINCIPAL
  // ═══════════════════════════════════════════════════════════════════════

  function render() {
    if (!dados) return;
    const meses = getMeses();
    // Recalcula realSomado (soma das subcategorias) — disponível globalmente no módulo
    const _n = (dados.custo_total?.projetado || []).length;
    realSomado = Array.from({ length: _n }, (_, i) =>
        (dados.subcategorias || []).reduce((s, sub) => s + (sub.realizado[i] || 0), 0)
    );
    renderHC(meses);
    renderVolume(meses);
    renderCPI(meses);
    renderKPIs(meses);
    renderChartInterativo(meses);
    renderTabela(meses);
  }

  function getMeses() {
    const v = $('sel-mes').value;
    return v === 'all' ? [...Array(12).keys()] : [parseInt(v)];
  }

  // ═══════════════════════════════════════════════════════════════════════
  // GRÁFICO PRINCIPAL
  // ═══════════════════════════════════════════════════════════════════════

  function renderChartInterativo(meses) {
    const ctx = $('chart-custos')?.getContext('2d');
    if (!ctx) return;
    if (charts.main) { charts.main.destroy(); charts.main = null; }

    const ct = dados.custo_total;

    // realSomado calculado em render() — disponível no escopo do módulo
    const isDark = document.documentElement.classList.contains('dark');

    charts.main = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: meses.map(i => MESES[i]),
        datasets: [
          {
            label: 'Projetado',
            data: meses.map(i => ct.projetado[i] || 0),
            backgroundColor: 'rgba(52,131,250,0.7)',
            borderColor: '#2563EB',
            borderWidth: 2,
            borderRadius: 8,
            hoverBackgroundColor: 'rgba(52,131,250,0.9)',
            hoverBorderWidth: 3,
            mesIndices: meses
          },
          {
            label: 'Realizado',
            data: meses.map(i => realSomado[i] || 0),
            backgroundColor: 'rgba(16,185,129,0.7)',
            borderColor: '#10b981',
            borderWidth: 2,
            borderRadius: 8,
            hoverBackgroundColor: 'rgba(16,185,129,0.9)',
            hoverBorderWidth: 3,
            mesIndices: meses
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        onClick: (event, elements) => {
          if (elements.length > 0) {
            const mesIdx = meses[elements[0].index];
            const tipo = elements[0].datasetIndex === 0 ? 'projetado' : 'realizado';
            abrirDrilldownMes(mesIdx, tipo);
          }
        },
        onHover: (event, elements) => {
          event.native.target.style.cursor = elements.length > 0 ? 'pointer' : 'default';
        },
        plugins: {
          legend: {
            position: 'top',
            onClick: handleLegendClick,
            labels: {
              color: isDark ? '#94a3b8' : '#64748b',
              font: { size: 11, weight: 'bold' },
              padding: 15,
              usePointStyle: true,
              pointStyle: 'circle',
              generateLabels: (chart) => {
                const labels = Chart.defaults.plugins.legend.labels.generateLabels(chart);
                labels.forEach(label => { label.text = `${label.text} (clique para filtrar)`; });
                return labels;
              }
            },
            onHover: (e) => { e.native.target.style.cursor = 'pointer'; },
            onLeave: (e) => { e.native.target.style.cursor = 'default'; }
          },
          tooltip: {
            enabled: true,
            backgroundColor: 'rgba(15, 23, 42, 0.95)',
            padding: 15,
            cornerRadius: 12,
            titleFont: { size: 13, weight: 'bold' },
            bodyFont: { size: 12 },
            footerFont: { size: 10, style: 'italic' },
            displayColors: true,
            boxWidth: 12,
            boxHeight: 12,
            boxPadding: 6,
            callbacks: {
              title: (items) => `📅 ${items[0].label}`,
             // POR ISSO:
label: (context) => {
    const label = context.dataset.label || '';
    const value = fmtBR(context.raw);
    const mesIdx = meses[context.dataIndex];
    const proj = ct.projetado[mesIdx] || 0;
    const real = realSomado[mesIdx] || 0;
    if (proj <= 0 && real <= 0) return `${label}: ${value}`;

    if (context.datasetIndex === 0) {
        return `${label}: ${value}`;
    } else {
        const delta = real - proj;
        const pct   = proj > 0 ? ((delta / proj) * 100) : 0;
        const pctFmt = (pct >= 0 ? '+' : '') + pct.toFixed(1) + '%';
        // ✅ dentro da margem ±3% | ⚠️ fora da margem
        const icone = Math.abs(pct) <= 3 ? '✅' : '⚠️';
        return `${label}: ${value} ${icone} ${pctFmt}`;
    }
},
              footer: () => '💡 Clique para ver detalhes'
            }
          }
        },
        scales: {
          y: {
            beginAtZero: true,
            grid: { color: isDark ? 'rgba(51,65,85,0.3)' : 'rgba(0,0,0,0.05)', drawBorder: false },
            ticks: { color: isDark ? '#64748b' : '#94a3b8', font: { size: 11, weight: '600' }, callback: v => 'R$ ' + (v / 1000).toFixed(0) + 'k' },
            border: { display: false }
          },
          x: {
            grid: { display: false },
            ticks: { color: isDark ? '#64748b' : '#94a3b8', font: { weight: 'bold', size: 11 } },
            border: { display: false }
          }
        },
        animation: { duration: 800, easing: 'easeInOutCubic' }
      }
    });
  }

  // ═══════════════════════════════════════════════════════════════════════
  // MINI CHARTS
  // ═══════════════════════════════════════════════════════════════════════

  function renderHC(meses) {
    const hc = dados.hc;
    const sumP = meses.reduce((s, i) => s + (hc.projetado[i] || 0), 0);
    const sumR = meses.reduce((s, i) => s + (hc.real[i] || 0), 0);
    const avg = v => meses.length > 1 ? Math.round(v / meses.length) : v;

    $('hc-proj').textContent = avg(sumP).toLocaleString('pt-BR');
    $('hc-real').textContent = avg(sumR).toLocaleString('pt-BR');

    const d = avg(sumP) - avg(sumR);
    const elD = $('hc-delta');
    elD.textContent = (d >= 0 ? '+' : '') + d.toLocaleString('pt-BR');
    elD.className = `text-sm font-black ${d > 0 ? 'text-emerald-600 dark:text-emerald-400' : d < 0 ? 'text-red-600 dark:text-red-400' : 'text-slate-500'}`;

    renderMiniChartInterativo('chart-hc', 'hc', charts.hc, c => { charts.hc = c; }, meses.map(i => MESES[i]), [
      { data: meses.map(i => hc.projetado[i] || 0), color: '#6366f1', label: 'Proj' },
      { data: meses.map(i => hc.real[i] || 0), color: '#f59e0b', label: 'Real' }
    ], meses, 'HC');
  }

  function renderVolume(meses) {
    const vol = dados.volume;
    const sumP = meses.reduce((s, i) => s + (vol.projetado[i] || 0), 0);
    const sumR = meses.reduce((s, i) => s + (vol.real[i] || 0), 0);
    $('vol-proj').textContent = sumP.toLocaleString('pt-BR');
    $('vol-real').textContent = sumR > 0 ? sumR.toLocaleString('pt-BR') : '—';

    renderMiniChartInterativo('chart-vol', 'volume', charts.vol, c => { charts.vol = c; }, meses.map(i => MESES[i]), [
      { data: meses.map(i => vol.projetado[i] || 0), color: '#14b8a6', label: 'Proj' },
      { data: meses.map(i => vol.real[i] || 0), color: '#f97316', label: 'Real' }
    ], meses, 'Volume');
  }

  function renderCPI(meses) {
    const cpi  = dados.cpi;
    const vol  = dados.volume;
    const busca = ($('filtro-busca')?.value || '').toLowerCase().trim();

    const cpiPVals = meses.filter(i => (cpi.projetado[i] || 0) > 0);
    const avgP = cpiPVals.length
        ? cpiPVals.reduce((s, i) => s + cpi.projetado[i], 0) / cpiPVals.length
        : 0;

    let custoFiltradoTotal = 0;
    Object.values(dados.areas).forEach(area => {
        if (filtroArea !== 'all' && area.nome !== filtroArea) return;
        area.subcategorias
            .filter(sub => busca === '' || sub.nome.toLowerCase().includes(busca))
            .forEach(sub => {
                meses.forEach(i => {
                    custoFiltradoTotal += sub.realizado[i] || 0;
                });
            });
    });

    const volTotalReal = meses.reduce((s, i) => s + (vol.real[i] || 0), 0);
    const avgR = volTotalReal > 0 ? custoFiltradoTotal / volTotalReal : 0;

    $('cpi-proj').textContent = 'R$ ' + avgP.toFixed(2).replace('.', ',');
    $('cpi-real').textContent = avgR > 0 ? 'R$ ' + avgR.toFixed(2).replace('.', ',') : '—';

    const d = avgP - avgR;
    const elD = $('cpi-delta');
    elD.textContent = avgR > 0
        ? ((d >= 0 ? '+' : '') + 'R$ ' + d.toFixed(2).replace('.', ','))
        : '—';
    elD.className = `text-sm font-black ${
        d > 0 ? 'text-emerald-600 dark:text-emerald-400' :
        d < 0 ? 'text-red-600 dark:text-red-400' :
                'text-slate-500'
    }`;

    renderMiniChartInterativo('chart-cpi', 'cpi', charts.cpi, c => { charts.cpi = c; },
        meses.map(i => MESES[i]),
        [
            { data: meses.map(i => cpi.projetado[i] || 0), color: '#8b5cf6', label: 'Proj' },
            { data: meses.map(i => cpi.real[i] || 0),      color: '#ec4899', label: 'Real' }
        ],
        meses, 'CPI'
    );
  }

  function renderMiniChartInterativo(canvasId, tipo, existing, setter, labels, datasets, mesesIndices, nome) {
    const ctx = $(canvasId)?.getContext('2d');
    if (!ctx) return;
    if (existing) { existing.destroy(); }
    const c = new Chart(ctx, {
      type: 'line',
      data: {
        labels,
        datasets: datasets.map(d => ({
          data: d.data,
          borderColor: d.color,
          backgroundColor: d.color + '20',
          fill: true,
          tension: 0.4,
          borderWidth: 2.5,
          pointRadius: 0,
          pointHoverRadius: 5,
          pointHoverBackgroundColor: d.color,
          pointHoverBorderColor: '#fff',
          pointHoverBorderWidth: 2
        }))
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        onClick: (event, elements) => {
          if (elements.length > 0) {
            const mesIdx = mesesIndices[elements[0].index];
            abrirDrilldownMetrica(tipo, mesIdx, nome);
          }
        },
        onHover: (event, elements) => {
          event.native.target.style.cursor = elements.length > 0 ? 'pointer' : 'default';
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            enabled: true,
            backgroundColor: 'rgba(15, 23, 42, 0.95)',
            padding: 10,
            cornerRadius: 8,
            displayColors: false,
            callbacks: {
              title: (items) => `📊 ${nome} - ${items[0].label}`,
              label: (c) => `${datasets[c.datasetIndex].label}: ${fmtBR(c.raw)}`,
              footer: () => '💡 Clique para detalhes'
            }
          }
        },
        scales: { x: { display: false }, y: { display: false } },
        animation: { duration: 600, easing: 'easeInOutCubic' },
        interaction: { intersect: false, mode: 'index' }
      }
    });
    setter(c);
  }

  // ═══════════════════════════════════════════════════════════════════════
  // DRILLDOWN
  // ═══════════════════════════════════════════════════════════════════════

  function abrirDrilldownMes(mesIdx, tipo) {
    drilldownData = { tipo: 'mes', mesIdx, tipoValor: tipo, mes: MESES[mesIdx] };
    $('drilldown-title').textContent = `${MESES[mesIdx]} - Análise por Categoria`;
    $('drilldown-subtitle').textContent = `${dados.cad} · ${tipo === 'projetado' ? 'Valores Projetados' : 'Valores Realizados'}`;

    const totalMes = dados.subcategorias.reduce((s, sub) =>
      s + (tipo === 'projetado'
        ? (sub.real_only ? 0 : sub.projetado[mesIdx])
        : sub.realizado[mesIdx] || 0), 0);
    const top3 = dados.subcategorias
      .map(sub => ({ nome: sub.nome, valor: tipo === 'projetado' ? sub.projetado[mesIdx] : sub.realizado[mesIdx] || 0 }))
      .filter(s => s.valor > 0)
      .sort((a, b) => b.valor - a.valor)
      .slice(0, 3);

    $('drilldown-kpis').innerHTML = `
      <div class="glass-card rounded-xl p-4">
        <p class="text-[9px] font-bold uppercase text-slate-500 mb-1">Projetado do Mês</p>
        <p class="text-2xl font-black text-brand-blue dark:text-white">${fmtBR(totalMes)}</p>
      </div>
      ${top3.map((item, i) => `
        <div class="glass-card rounded-xl p-4">
          <p class="text-[9px] font-bold uppercase text-slate-500 mb-1">#${i + 1} - ${item.nome}</p>
          <p class="text-xl font-black text-slate-800 dark:text-white">${fmtBR(item.valor)}</p>
          <p class="text-[10px] font-semibold text-slate-500">${((item.valor / totalMes) * 100).toFixed(1)}%</p>
        </div>
      `).join('')}
    `;

    renderDrilldownChart(mesIdx, tipo);
    renderDrilldownTabela(mesIdx);
    $('drilldown-modal').classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function abrirDrilldownMetrica(metrica, mesIdx, nome) {
    drilldownData = { tipo: 'metrica', metrica, mesIdx, nome };
    $('drilldown-title').textContent = `${nome} - ${MESES[mesIdx]}`;
    $('drilldown-subtitle').textContent = `${dados.cad} · Análise Detalhada`;

    const dadosMetrica = dados[metrica];
    const proj    = dadosMetrica.projetado[mesIdx];
    const real    = dadosMetrica.real[mesIdx];
    const delta   = real - proj;
    const percent = proj > 0 ? ((delta / proj) * 100) : 0;

    $('drilldown-kpis').innerHTML = `
      <div class="glass-card rounded-xl p-4">
        <p class="text-[9px] font-bold uppercase text-slate-500 mb-1">Projetado</p>
        <p class="text-2xl font-black text-blue-600 dark:text-blue-400">${fmtBR(proj)}</p>
      </div>
      <div class="glass-card rounded-xl p-4">
        <p class="text-[9px] font-bold uppercase text-slate-500 mb-1">Realizado</p>
        <p class="text-2xl font-black text-emerald-600 dark:text-emerald-400">${fmtBR(real)}</p>
      </div>
      <div class="glass-card rounded-xl p-4">
        <p class="text-[9px] font-bold uppercase text-slate-500 mb-1">Delta</p>
        <p class="text-2xl font-black ${delta <= 0 ? 'text-emerald-600' : 'text-red-600'}">${delta >= 0 ? '+' : ''}${fmtBR(delta)}</p>
      </div>
      <div class="glass-card rounded-xl p-4">
        <p class="text-[9px] font-bold uppercase text-slate-500 mb-1">Variação %</p>
        <p class="text-2xl font-black ${percent <= 0 ? 'text-emerald-600' : 'text-red-600'}">${percent >= 0 ? '+' : ''}${percent.toFixed(1)}%</p>
      </div>
    `;

    renderDrilldownChartMetrica(metrica);
    renderDrilldownTabelaMetrica(metrica);
    $('drilldown-modal').classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

  function renderDrilldownChart(mesIdx, tipo) {
    const ctx = $('chart-drilldown')?.getContext('2d');
    if (!ctx) return;
    if (charts.drilldown) { charts.drilldown.destroy(); charts.drilldown = null; }

    const categorias = dados.subcategorias
      .map(sub => ({ nome: sub.nome, valor: tipo === 'projetado' ? sub.projetado[mesIdx] : sub.realizado[mesIdx] || 0, area: sub.area }))
      .filter(c => c.valor > 0)
      .sort((a, b) => b.valor - a.valor);

    const cores = categorias.map((_, i) => `hsl(${(i * 137.5) % 360}, 70%, 60%)`);

    charts.drilldown = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: categorias.map(c => c.nome),
        datasets: [{
          label: tipo === 'projetado' ? 'Projetado' : 'Realizado',
          data: categorias.map(c => c.valor),
          backgroundColor: cores.map(c => c + '80'),
          borderColor: cores,
          borderWidth: 2,
          borderRadius: 8
        }]
      },
      options: {
        indexAxis: 'y',
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: 'rgba(15, 23, 42, 0.95)',
            padding: 12,
            callbacks: {
              label: (c) => `${fmtBR(c.raw)} (${((c.raw / categorias.reduce((s, cat) => s + cat.valor, 0)) * 100).toFixed(1)}%)`
            }
          }
        },
        scales: { x: { beginAtZero: true, ticks: { callback: v => 'R$ ' + (v / 1000).toFixed(0) + 'k' } } }
      }
    });
  }

  function renderDrilldownChartMetrica(metrica) {
    const ctx = $('chart-drilldown')?.getContext('2d');
    if (!ctx) return;
    if (charts.drilldown) { charts.drilldown.destroy(); charts.drilldown = null; }

    const dadosMetrica = dados[metrica];
    charts.drilldown = new Chart(ctx, {
      type: 'line',
      data: {
        labels: MESES,
        datasets: [
          { label: 'Projetado', data: dadosMetrica.projetado, borderColor: '#2563EB', backgroundColor: 'rgba(52,131,250,0.1)', fill: true, tension: 0.4, borderWidth: 3, pointRadius: 4, pointHoverRadius: 6 },
          { label: 'Realizado', data: dadosMetrica.real, borderColor: '#10b981', backgroundColor: 'rgba(16,185,129,0.1)', fill: true, tension: 0.4, borderWidth: 3, pointRadius: 4, pointHoverRadius: 6 }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { tooltip: { mode: 'index', intersect: false } },
        scales: { y: { beginAtZero: true, ticks: { callback: v => fmtBR(v) } } }
      }
    });
  }

  function renderDrilldownTabela(mesIdx) {
    const tbody = $('drilldown-tbody');

    let totalProj = 0;
    let totalReal = 0;

    const linhas = dados.subcategorias.map(sub => {
      const proj    = sub.real_only ? null : sub.projetado[mesIdx];
      const real    = sub.realizado[mesIdx] || 0;
      const delta   = proj !== null ? real - proj : null;
      const percent = proj ? ((real - proj) / proj * 100) : null;
      const status  = percent === null ? 'ok'
                    : Math.abs(percent) <= 5 ? 'ok'
                    : percent > 0 ? 'acima' : 'abaixo';

      totalProj += proj || 0;
      totalReal += real;

      return `
        <tr class="border-b border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/30">
          <td class="px-4 py-3 text-sm font-semibold text-slate-700 dark:text-slate-300">${sub.nome}</td>
          <td class="px-4 py-3 text-right text-sm font-mono text-slate-600 dark:text-slate-400">${proj !== null ? fmtBR(proj) : '—'}</td>
          <td class="px-4 py-3 text-right text-sm font-mono font-semibold text-slate-800 dark:text-slate-200">${fmtBR(real)}</td>
          <td class="px-4 py-3 text-right text-sm font-mono font-bold ${delta !== null && delta <= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-600 dark:text-red-400'}">${delta !== null ? (delta >= 0 ? '+' : '') + fmtBR(delta) : '—'}</td>
          <td class="px-4 py-3 text-right text-sm font-bold ${percent !== null && percent <= 0 ? 'text-emerald-600' : 'text-red-600'}">${percent !== null ? (percent >= 0 ? '+' : '') + percent.toFixed(1) + '%' : '—'}</td>
          <td class="px-4 py-3 text-center">
            <span class="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-bold uppercase ${
              status === 'ok'    ? 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-700 dark:text-emerald-400' :
              status === 'acima' ? 'bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400' :
                                   'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400'}">
              ${status === 'ok' ? '✓ OK' : status === 'acima' ? '↑ Acima' : '↓ Abaixo'}
            </span>
          </td>
        </tr>`;
    }).join('');

    const totalDelta   = totalReal - totalProj;
    const totalPercent = totalProj > 0 ? ((totalDelta / totalProj) * 100) : 0;
    const totalStatus  = Math.abs(totalPercent) <= 5 ? 'ok' : totalPercent > 0 ? 'acima' : 'abaixo';

    const linhaTotais = `
      <tr class="border-t-2 border-slate-300 dark:border-slate-600 bg-slate-100 dark:bg-slate-800/60">
        <td class="px-4 py-3 text-sm font-black text-slate-800 dark:text-white uppercase tracking-wide">Total</td>
        <td class="px-4 py-3 text-right text-sm font-black font-mono text-blue-600 dark:text-blue-400">${fmtBR(totalProj)}</td>
        <td class="px-4 py-3 text-right text-sm font-black font-mono text-emerald-600 dark:text-emerald-400">${fmtBR(totalReal)}</td>
        <td class="px-4 py-3 text-right text-sm font-black font-mono ${totalDelta <= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-600 dark:text-red-400'}">
          ${totalDelta >= 0 ? '+' : ''}${fmtBR(totalDelta)}
        </td>
        <td class="px-4 py-3 text-right text-sm font-black ${totalPercent <= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-600 dark:text-red-400'}">
          ${totalPercent >= 0 ? '+' : ''}${totalPercent.toFixed(1)}%
        </td>
        <td class="px-4 py-3 text-center">
          <span class="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-bold uppercase ${
            totalStatus === 'ok'    ? 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-700 dark:text-emerald-400' :
            totalStatus === 'acima' ? 'bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400' :
                                      'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400'}">
            ${totalStatus === 'ok' ? '✓ OK' : totalStatus === 'acima' ? '↑ Acima' : '↓ Abaixo'}
          </span>
        </td>
      </tr>`;

    tbody.innerHTML = linhas + linhaTotais;
}

  function renderDrilldownTabelaMetrica(metrica) {
    const tbody = $('drilldown-tbody');
    const dadosMetrica = dados[metrica];
    tbody.innerHTML = MESES.map((mes, i) => {
      const proj    = dadosMetrica.projetado[i];
      const real    = dadosMetrica.real[i];
      const delta   = real - proj;
      const percent = proj > 0 ? ((delta / proj) * 100) : 0;
      const status  = Math.abs(percent) <= 5 ? 'ok' : percent > 0 ? 'acima' : 'abaixo';
      return `
        <tr class="border-b border-slate-100 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800/30">
          <td class="px-4 py-3 text-sm font-bold text-slate-700 dark:text-slate-300">${mes}</td>
          <td class="px-4 py-3 text-right text-sm font-mono text-slate-600 dark:text-slate-400">${fmtBR(proj)}</td>
          <td class="px-4 py-3 text-right text-sm font-mono font-semibold text-slate-800 dark:text-slate-200">${fmtBR(real)}</td>
          <td class="px-4 py-3 text-right text-sm font-mono font-bold ${delta <= 0 ? 'text-emerald-600 dark:text-emerald-400' : 'text-red-600 dark:text-red-400'}">${delta >= 0 ? '+' : ''}${fmtBR(delta)}</td>
          <td class="px-4 py-3 text-right text-sm font-bold ${percent <= 0 ? 'text-emerald-600' : 'text-red-600'}">${percent >= 0 ? '+' : ''}${percent.toFixed(1)}%</td>
          <td class="px-4 py-3 text-center">
            <span class="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[9px] font-bold uppercase ${
              status === 'ok'    ? 'bg-emerald-100 dark:bg-emerald-900/30 text-emerald-700 dark:text-emerald-400' :
              status === 'acima' ? 'bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400' :
                                   'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400'}">
              ${status === 'ok' ? '✓ OK' : status === 'acima' ? '↑ Acima' : '↓ Abaixo'}
            </span>
          </td>
        </tr>`;
    }).join('');
}

  function fecharDrilldown() {
    $('drilldown-modal').classList.add('hidden');
    drilldownData = null;
    if (charts.drilldown) { charts.drilldown.destroy(); charts.drilldown = null; }
  }

  // ═══════════════════════════════════════════════════════════════════════
  // EXPORTAR DRILLDOWN — CSV / PDF / PPTX
  // ═══════════════════════════════════════════════════════════════════════

  function toggleExportMenu() {
    const menu = $('drilldown-export-menu');
    menu.classList.toggle('hidden');
    if (!menu.classList.contains('hidden')) {
      setTimeout(() => {
        document.addEventListener('click', function handler(e) {
          if (!$('drilldown-export-wrapper').contains(e.target)) {
            menu.classList.add('hidden');
            document.removeEventListener('click', handler);
          }
        });
      }, 0);
    }
  }

  function exportarDrilldown(formato = 'csv') {
    if (!drilldownData) return;
    $('drilldown-export-menu').classList.add('hidden');
    const handlers = {
      csv: _exportDrilldownCSV,
      pdf: _exportDrilldownPDF,
    };
    const fn = handlers[formato];
    if (fn) fn();
    else toast('⚠️ Formato não suportado', 'warn');
  }

  function _exportDrilldownCSV() {
    toast('📥 Gerando CSV...', 'info');
    const rows = _getDrilldownRows();
    const header = ['Subcategoria', 'Projetado', 'Realizado', 'Delta', '% Variação', 'Status'];
    const csvContent = [
      '\uFEFF',
      `Reporte Mensal de Custos - ${dados.cad}`,
      drilldownData.tipo === 'mes' ? `Mês: ${drilldownData.mes}` : `Métrica: ${drilldownData.nome}`,
      '',
      header.join(';'),
      ...rows.map(r => [
        r.nome,
        r.proj !== null ? r.proj.toFixed(2).replace('.', ',') : '',
        r.real.toFixed(2).replace('.', ','),
        r.delta !== null ? r.delta.toFixed(2).replace('.', ',') : '',
        r.percent !== null ? r.percent.toFixed(1).replace('.', ',') + '%' : '',
        r.status
      ].join(';'))
    ].join('\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    _downloadBlob(blob, `Drilldown_${dados.cad}_${drilldownData.mes || drilldownData.nome}_${_dataHoje()}.csv`);
    toast('✅ CSV exportado!', 'success');
  }

  function _exportDrilldownPDF() {
    if (typeof window.jspdf === 'undefined') {
      toast('❌ Biblioteca jsPDF não carregada', 'error');
      return;
    }
    toast('📥 Gerando PDF...', 'info');
    try {
      const { jsPDF } = window.jspdf;
      const pdf = new jsPDF({ orientation: 'landscape', unit: 'mm', format: 'a4' });
      const rows   = _getDrilldownRows();
      const titulo = drilldownData.tipo === 'mes'
        ? `${drilldownData.mes} — Análise por Subcategoria`
        : `${drilldownData.nome} — Análise Mensal`;
      const dataHoje = new Date().toLocaleDateString('pt-BR');

      pdf.setFillColor(52, 131, 250);
      pdf.rect(0, 0, 297, 25, 'F');
      pdf.setTextColor(255, 255, 255);
      pdf.setFontSize(14);
      pdf.setFont('helvetica', 'bold');
      pdf.text(`${dados.cad} — ${titulo}`, 14, 11);
      pdf.setFontSize(8);
      pdf.setFont('helvetica', 'normal');
      pdf.text(`Gerado em: ${dataHoje} · SST Forecast`, 14, 20);

      const totalProj  = rows.reduce((s, r) => s + (r.proj || 0), 0);
      const totalReal  = rows.reduce((s, r) => s + r.real, 0);
      const totalDelta = totalProj - totalReal;

      pdf.setFillColor(248, 250, 252);
      pdf.rect(0, 25, 297, 22, 'F');

      const kpis = [
        { label: 'Projetado', valor: fmtBR(totalProj),  cor: [52, 131, 250] },
        { label: 'Realizado', valor: fmtBR(totalReal),  cor: [16, 185, 129] },
        { label: 'Delta',     valor: fmtBR(totalDelta), cor: totalDelta >= 0 ? [16, 185, 129] : [239, 68, 68] },
      ];

      kpis.forEach((kpi, i) => {
        const x = 14 + i * 70;
        pdf.setFillColor(255, 255, 255);
        pdf.roundedRect(x, 28, 64, 15, 2, 2, 'F');
        pdf.setFontSize(6.5);
        pdf.setTextColor(100, 116, 139);
        pdf.text(kpi.label.toUpperCase(), x + 3, 34);
        pdf.setFontSize(9);
        pdf.setTextColor(...kpi.cor);
        pdf.setFont('helvetica', 'bold');
        pdf.text(kpi.valor, x + 3, 41);
      });

      let y = 53;
      pdf.setFillColor(30, 41, 59);
      pdf.rect(0, y, 297, 7, 'F');
      pdf.setTextColor(255, 255, 255);
      pdf.setFontSize(6.5);
      pdf.setFont('helvetica', 'bold');
      pdf.text('SUBCATEGORIA', 14,  y + 4.5);
      pdf.text('PROJETADO',    120, y + 4.5, { align: 'right' });
      pdf.text('REALIZADO',    170, y + 4.5, { align: 'right' });
      pdf.text('DELTA',        220, y + 4.5, { align: 'right' });
      pdf.text('% VAR',        260, y + 4.5, { align: 'right' });
      pdf.text('STATUS',       290, y + 4.5, { align: 'right' });
      y += 7;

      rows.forEach((r, idx) => {
        if (y > 190) { pdf.addPage(); y = 15; }
        pdf.setFillColor(idx % 2 === 0 ? 255 : 248, idx % 2 === 0 ? 255 : 250, idx % 2 === 0 ? 255 : 252);
        pdf.rect(0, y, 297, 6, 'F');
        pdf.setFontSize(6.5);
        pdf.setTextColor(71, 85, 105);
        pdf.setFont('helvetica', 'normal');
        pdf.text(r.nome, 14, y + 4);
        pdf.text(r.proj !== null ? fmtBR(r.proj) : '—', 120, y + 4, { align: 'right' });
        pdf.setTextColor(16, 185, 129);
        pdf.setFont('helvetica', 'bold');
        pdf.text(fmtBR(r.real), 170, y + 4, { align: 'right' });
        const corDelta = r.delta === null ? [148, 163, 184] : r.delta >= 0 ? [16, 185, 129] : [239, 68, 68];
        pdf.setTextColor(...corDelta);
        pdf.text(r.delta !== null ? (r.delta >= 0 ? '+' : '') + fmtBR(r.delta) : '—', 220, y + 4, { align: 'right' });
        pdf.setTextColor(100, 116, 139);
        pdf.setFont('helvetica', 'normal');
        pdf.text(r.percent !== null ? (r.percent >= 0 ? '+' : '') + r.percent.toFixed(1) + '%' : '—', 260, y + 4, { align: 'right' });
        const corStatus = r.status === 'ok' ? [16, 185, 129] : r.status === 'acima' ? [239, 68, 68] : [52, 131, 250];
        pdf.setTextColor(...corStatus);
        pdf.setFont('helvetica', 'bold');
        pdf.text(r.status === 'ok' ? '✓ OK' : r.status === 'acima' ? '↑ Acima' : '↓ Abaixo', 290, y + 4, { align: 'right' });
        y += 6;
      });

      const totalPages = pdf.internal.getNumberOfPages();
      for (let p = 1; p <= totalPages; p++) {
        pdf.setPage(p);
        pdf.setFillColor(248, 250, 252);
        pdf.rect(0, 200, 297, 10, 'F');
        pdf.setFontSize(7);
        pdf.setTextColor(148, 163, 184);
        pdf.setFont('helvetica', 'normal');
        pdf.text(`SST Forecast · ${dados.cad} · ${dataHoje}`, 14, 206);
        pdf.text(`Página ${p} de ${totalPages}`, 283, 206, { align: 'right' });
      }

      pdf.save(`Drilldown_${dados.cad}_${drilldownData.mes || drilldownData.nome}_${_dataHoje()}.pdf`);
      toast('✅ PDF exportado!', 'success');
    } catch(e) {
      console.error('[DRILLDOWN PDF]', e);
      toast('❌ Erro ao gerar PDF: ' + e.message, 'error');
    }
  }

  async function _exportDrilldownPPTX() {
    if (typeof PptxGenJS === 'undefined') {
      toast('❌ Biblioteca PptxGenJS não carregada', 'error');
      return;
    }
    toast('📊 Gerando PowerPoint...', 'info');
    try {
      const pptx  = new PptxGenJS();
      const rows  = _getDrilldownRows();
      const titulo = drilldownData.tipo === 'mes'
        ? `${drilldownData.mes} — Análise por Subcategoria`
        : `${drilldownData.nome} — Análise Mensal`;
      const dataHoje = new Date().toLocaleDateString('pt-BR');

      const COR_AZUL     = '3483FA';
      const COR_VERDE    = '10b981';
      const COR_VERMELHO = 'ef4444';
      const COR_CINZA    = '64748b';
      const COR_ESCURO   = '1e293b';
      const COR_AMARELO  = 'FFE600';

      pptx.layout  = 'LAYOUT_WIDE';
      pptx.author  = 'SST Forecast';
      pptx.company = 'Acme Logística';

      const slide1 = pptx.addSlide();
      slide1.addShape(pptx.ShapeType.rect, { x: 0, y: 0, w: '100%', h: '100%', fill: { color: COR_ESCURO } });
      slide1.addShape(pptx.ShapeType.rect, { x: 0, y: 0, w: '60%', h: '100%', fill: { color: '0f172a' } });
      slide1.addShape(pptx.ShapeType.rect, { x: 0, y: '70%', w: '100%', h: '30%', fill: { color: COR_AZUL, transparency: 85 } });
      slide1.addShape(pptx.ShapeType.rect, { x: 0.4, y: 1.2, w: 0.08, h: 1.8, fill: { color: COR_AMARELO } });
      slide1.addText('SST FORECAST', { x: 0.7, y: 1.2, w: 8, h: 0.5, fontSize: 13, bold: true, color: COR_AMARELO, charSpacing: 4 });
      slide1.addText(`${dados.cad}`, { x: 0.7, y: 1.8, w: 8, h: 1.2, fontSize: 52, bold: true, color: 'FFFFFF' });
      slide1.addText('Reporte Mensal de Custos', { x: 0.7, y: 3.1, w: 8, h: 0.5, fontSize: 18, color: 'CBD5E1' });
      slide1.addText(titulo, { x: 0.7, y: 3.7, w: 8, h: 0.5, fontSize: 14, color: '94A3B8', italic: true });
      slide1.addText(`Gerado em ${dataHoje}`, { x: 0.7, y: 5.0, w: 8, h: 0.4, fontSize: 11, color: '475569' });

      const slide2 = pptx.addSlide();
      slide2.addShape(pptx.ShapeType.rect, { x: 0, y: 0, w: '100%', h: 1.2, fill: { color: COR_AZUL } });
      slide2.addText('📊 Resumo Executivo', { x: 0.4, y: 0.15, w: 9, h: 0.5, fontSize: 11, bold: true, color: COR_AMARELO, charSpacing: 2 });
      slide2.addText(`${dados.cad} · ${titulo}`, { x: 0.4, y: 0.6, w: 9, h: 0.5, fontSize: 18, bold: true, color: 'FFFFFF' });

      const totalProj  = rows.reduce((s, r) => s + (r.proj  || 0), 0);
      const totalReal  = rows.reduce((s, r) => s + r.real, 0);
      const totalDelta = totalProj - totalReal;
      const totalPct   = totalProj > 0 ? ((totalDelta / totalProj) * 100) : 0;

      const kpiCards = [
        { label: 'BUDGET',    valor: fmtBR(totalProj),  cor: COR_AZUL,  icon: '🎯' },
        { label: 'REALIZADO', valor: fmtBR(totalReal),  cor: COR_VERDE, icon: '✅' },
        { label: 'DELTA',     valor: (totalDelta >= 0 ? '+' : '') + fmtBR(totalDelta), cor: totalDelta >= 0 ? COR_VERDE : COR_VERMELHO, icon: totalDelta >= 0 ? '⬇️' : '⬆️' },
        { label: '% VARIAÇÃO', valor: (totalPct >= 0 ? '+' : '') + totalPct.toFixed(1) + '%', cor: totalPct >= 0 ? COR_VERDE : COR_VERMELHO, icon: '📈' },
      ];

      kpiCards.forEach((kpi, i) => {
        const x = 0.3 + i * 2.9;
        slide2.addShape(pptx.ShapeType.roundRect, { x, y: 1.5, w: 2.6, h: 2.8, fill: { color: 'F8FAFC' }, line: { color: 'E2E8F0', width: 1 }, rectRadius: 0.1 });
        slide2.addShape(pptx.ShapeType.rect, { x, y: 1.5, w: 2.6, h: 0.15, fill: { color: kpi.cor } });
        slide2.addText(kpi.icon, { x: x + 0.15, y: 1.7, w: 0.6, h: 0.6, fontSize: 22 });
        slide2.addText(kpi.label, { x: x + 0.15, y: 2.4, w: 2.3, h: 0.4, fontSize: 9, bold: true, color: '94A3B8', charSpacing: 1 });
        slide2.addText(kpi.valor, { x: x + 0.15, y: 2.85, w: 2.3, h: 0.7, fontSize: 16, bold: true, color: kpi.cor, shrinkText: true });
      });

      const top3 = [...rows].filter(r => r.real > 0).sort((a, b) => b.real - a.real).slice(0, 3);
      slide2.addText('🏆 Top 3 — Maior Realizado', { x: 0.3, y: 4.5, w: 6, h: 0.4, fontSize: 11, bold: true, color: COR_ESCURO });
      top3.forEach((r, i) => {
        slide2.addShape(pptx.ShapeType.roundRect, { x: 0.3 + i * 3.9, y: 5.0, w: 3.6, h: 0.8, fill: { color: 'F8FAFC' }, line: { color: 'E2E8F0', width: 1 }, rectRadius: 0.08 });
        slide2.addText(`#${i + 1}  ${r.nome}`, { x: 0.5 + i * 3.9, y: 5.05, w: 3.2, h: 0.35, fontSize: 9, bold: true, color: COR_ESCURO, shrinkText: true });
        slide2.addText(fmtBR(r.real), { x: 0.5 + i * 3.9, y: 5.45, w: 3.2, h: 0.3, fontSize: 11, bold: true, color: COR_VERDE });
      });

      const slide3 = pptx.addSlide();
      slide3.addShape(pptx.ShapeType.rect, { x: 0, y: 0, w: '100%', h: 1.2, fill: { color: COR_ESCURO } });
      slide3.addText('📋 Detalhamento por Subcategoria', { x: 0.4, y: 0.15, w: 9, h: 0.5, fontSize: 11, bold: true, color: COR_AMARELO, charSpacing: 2 });
      slide3.addText(`${dados.cad} · ${titulo}`, { x: 0.4, y: 0.65, w: 9, h: 0.45, fontSize: 16, bold: true, color: 'FFFFFF' });

      const tableRows = [
        [
          { text: 'SUBCATEGORIA', options: { bold: true, color: 'FFFFFF', fill: { color: COR_AZUL }, fontSize: 8 } },
          { text: 'PROJETADO',    options: { bold: true, color: 'FFFFFF', fill: { color: COR_AZUL }, fontSize: 8, align: 'right' } },
          { text: 'REALIZADO',    options: { bold: true, color: 'FFFFFF', fill: { color: COR_AZUL }, fontSize: 8, align: 'right' } },
          { text: 'DELTA',        options: { bold: true, color: 'FFFFFF', fill: { color: COR_AZUL }, fontSize: 8, align: 'right' } },
          { text: '% VAR',        options: { bold: true, color: 'FFFFFF', fill: { color: COR_AZUL }, fontSize: 8, align: 'right' } },
          { text: 'STATUS',       options: { bold: true, color: 'FFFFFF', fill: { color: COR_AZUL }, fontSize: 8, align: 'center' } },
        ],
        ...rows.map((r, idx) => {
          const bgColor  = idx % 2 === 0 ? 'FFFFFF' : 'F8FAFC';
          const corDelta = r.delta === null ? COR_CINZA : r.delta >= 0 ? COR_VERDE : COR_VERMELHO;
          const corPct   = r.percent === null ? COR_CINZA : r.percent >= 0 ? COR_VERDE : COR_VERMELHO;
          const statusTxt = r.status === 'ok' ? '✓ OK' : r.status === 'acima' ? '↑ Acima' : '↓ Abaixo';
          const corStatus = r.status === 'ok' ? COR_VERDE : r.status === 'acima' ? COR_VERMELHO : COR_AZUL;
          return [
            { text: r.nome, options: { fontSize: 7.5, color: COR_ESCURO, fill: { color: bgColor }, bold: r.status !== 'ok' } },
            { text: r.proj !== null ? fmtBR(r.proj) : '—', options: { fontSize: 7.5, color: COR_CINZA, fill: { color: bgColor }, align: 'right' } },
            { text: fmtBR(r.real), options: { fontSize: 7.5, bold: true, color: COR_VERDE, fill: { color: bgColor }, align: 'right' } },
            { text: r.delta !== null ? (r.delta >= 0 ? '+' : '') + fmtBR(r.delta) : '—', options: { fontSize: 7.5, bold: true, color: corDelta, fill: { color: bgColor }, align: 'right' } },
            { text: r.percent !== null ? (r.percent >= 0 ? '+' : '') + r.percent.toFixed(1) + '%' : '—', options: { fontSize: 7.5, bold: true, color: corPct, fill: { color: bgColor }, align: 'right' } },
            { text: statusTxt, options: { fontSize: 7.5, bold: true, color: corStatus, fill: { color: bgColor }, align: 'center' } },
          ];
        })
      ];

      slide3.addTable(tableRows, { x: 0.3, y: 1.35, w: 12.1, rowH: 0.32, border: { type: 'solid', color: 'E2E8F0', pt: 0.5 }, autoPage: true, autoPageRepeatHeader: true, autoPageHeaderRows: 1 });

      const slide4 = pptx.addSlide();
      slide4.addShape(pptx.ShapeType.rect, { x: 0, y: 0, w: '100%', h: '100%', fill: { color: COR_ESCURO } });
      slide4.addShape(pptx.ShapeType.rect, { x: 0, y: '75%', w: '100%', h: '25%', fill: { color: COR_AZUL, transparency: 80 } });
      slide4.addText('M', { x: 5.5, y: 1.2, w: 1.5, h: 1.5, fontSize: 60, bold: true, color: COR_AMARELO, align: 'center' });
      slide4.addText('Acme Logística SST', { x: 0, y: 2.8, w: '100%', h: 0.6, fontSize: 20, bold: true, color: 'FFFFFF', align: 'center' });
      slide4.addText('Segurança e Saúde no Trabalho', { x: 0, y: 3.4, w: '100%', h: 0.5, fontSize: 13, color: '94A3B8', align: 'center' });
      slide4.addText(dataHoje, { x: 0, y: 4.2, w: '100%', h: 0.4, fontSize: 11, color: '475569', align: 'center' });
      slide4.addText('Gerado automaticamente pelo SST Forecast', { x: 0, y: 5.3, w: '100%', h: 0.35, fontSize: 9, color: '334155', align: 'center', italic: true });

      await pptx.writeFile({ fileName: `Reporte_${dados.cad}_${drilldownData.mes || drilldownData.nome}_${_dataHoje()}.pptx` });
      toast('✅ PowerPoint exportado com sucesso!', 'success');
    } catch(e) {
      console.error('[DRILLDOWN PPTX]', e);
      toast('❌ Erro ao gerar PowerPoint: ' + e.message, 'error');
    }
  }

  function _getDrilldownRows() {
    if (!drilldownData) return [];
    if (drilldownData.tipo === 'mes') {
      const mesIdx = drilldownData.mesIdx;
      return dados.subcategorias.map(sub => {
        const proj    = sub.real_only ? null : (sub.projetado[mesIdx] || 0);
        const real    = sub.realizado[mesIdx] || 0;
        const delta   = proj !== null ? proj - real : null;
        const percent = proj ? ((delta / proj) * 100) : null;
        const status  = percent === null ? 'ok'
                      : Math.abs(percent) <= 5 ? 'ok'
                      : percent < 0 ? 'acima' : 'abaixo';
        return { nome: sub.nome, proj, real, delta, percent, status };
      });
    } else {
      const dadosMetrica = dados[drilldownData.metrica];
      return MESES.map((mes, i) => {
        const proj    = dadosMetrica.projetado[i] || 0;
        const real    = dadosMetrica.real[i] || 0;
        const delta   = proj - real;
        const percent = proj > 0 ? ((delta / proj) * 100) : null;
        const status  = percent === null ? 'ok'
                      : Math.abs(percent) <= 5 ? 'ok'
                      : percent < 0 ? 'acima' : 'abaixo';
        return { nome: mes, proj, real, delta, percent, status };
      });
    }
  }

  function _downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a   = document.createElement('a');
    a.href     = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  function _dataHoje() {
    return new Date().toISOString().slice(0, 10);
  }
  
  // ═══════════════════════════════════════════════════════════════════════
  // LEGENDA CLICK
  // ═══════════════════════════════════════════════════════════════════════

  function handleLegendClick(e, legendItem, legend) {
    const index = legendItem.datasetIndex;
    const chart = legend.chart;
    const meta = chart.getDatasetMeta(index);
    meta.hidden = meta.hidden === null ? !chart.data.datasets[index].hidden : null;
    chart.update('active');
    toast(`${legendItem.text.split('(')[0].trim()} ${meta.hidden ? 'ocultado' : 'exibido'}`, 'info');
  }

  // ═══════════════════════════════════════════════════════════════════════
  // FILTROS E ÁREA
  // ═══════════════════════════════════════════════════════════════════════

  function buildAreaFilters() {
    if (!dados) return;
    const container = $('filtro-areas');
    const areas = Object.keys(dados.areas);
    container.innerHTML = `<button data-area="all" onclick="window.ReporteCustos.filtrarArea('all')" class="filter-chip active px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-[10px] font-bold cursor-pointer transition-all">Todas</button>`;
    areas.forEach(a => {
      const count = dados.areas[a].subcategorias.length;
      const badge = a === 'Outros'
        ? `<span class="ml-1 px-1.5 py-0.5 rounded-full bg-amber-200 dark:bg-amber-800 text-amber-800 dark:text-amber-200 text-[8px] font-bold">NEW</span>`
        : `<span class="opacity-60">(${count})</span>`;
      container.innerHTML += `<button data-area="${a}" onclick="window.ReporteCustos.filtrarArea('${a}')" class="filter-chip px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-[10px] font-bold cursor-pointer transition-all" title="${count} subcategorias">${a} ${badge}</button>`;
    });
  }

  function filtrarArea(area) {
    filtroArea = area;
    document.querySelectorAll('#filtro-areas .filter-chip').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.area === area);
    });
    render();
  }

  function aplicarFiltros() { render(); }

  // ═══════════════════════════════════════════════════════════════════════
  // KPIs
  // ═══════════════════════════════════════════════════════════════════════

  function renderKPIs(meses) {
    const hc    = dados.hc;
    const busca = ($('filtro-busca')?.value || '').toLowerCase().trim();

    let proj   = 0;
    let real   = 0;
    let budget = 0;

Object.values(dados.areas).forEach(area => {
  if (filtroArea !== 'all' && area.nome !== filtroArea) return;
  area.subcategorias
    .filter(sub => busca === '' || sub.nome.toLowerCase().includes(busca))
    .forEach(sub => {
      meses.forEach(i => {
        proj += sub.projetado[i] || 0;
        real += sub.realizado[i] || 0;
      });
    });
});

// Budget: usa dados.budget.total se disponível, senão usa proj
if (dados.budget && dados.budget.total) {
  meses.forEach(i => {
    budget += dados.budget.total[i] || 0;
  });
} else {
  budget = proj;
}

    const delta    = budget - real;
    const pctDelta = budget > 0 ? ((delta / budget) * 100) : 0;

    const hcMedioReal = meses.length > 0
      ? meses.reduce((s, i) => s + (hc.real[i] || 0), 0) / meses.length
      : 0;
    const custoHC = hcMedioReal > 0 ? real / hcMedioReal : 0;

    const elProj = $('kpi-proj');
    if (elProj) {
      elProj.textContent = fmtBR(budget);
      if (dados.budget && Math.abs(budget - proj) > 0.01) {
        elProj.title = `Projetado (planilha): ${fmtBR(proj)}\nBudget: ${fmtBR(budget)}`;
      }
    }

    $('kpi-real').textContent = fmtBR(real);

    const kd = $('kpi-delta');
    kd.innerHTML = `
  <span class="block">${fmtBR(delta)}</span>
  <span class="block text-sm font-bold mt-1 opacity-75">
    ${pctDelta.toFixed(1)}% do budget
  </span>`;
    kd.className = `text-3xl font-black mt-1 ${
        delta > 0  ? 'text-emerald-600 dark:text-emerald-400' :
        delta < 0  ? 'text-red-600 dark:text-red-400' :
                     'text-slate-700 dark:text-white'
    }`;

    $('kpi-custo-hc').textContent = custoHC > 0 ? fmtBR(custoHC) : '—';
  }

  // ═══════════════════════════════════════════════════════════════════════
  // TABELA PRINCIPAL
  // ═══════════════════════════════════════════════════════════════════════

  function renderTabela(meses) {
    const busca     = ($('filtro-busca')?.value || '').toLowerCase().trim();
    const showProj  = $('show-proj')?.checked  ?? true;
    const showReal  = $('show-real')?.checked  ?? true;
    const showDelta = $('show-delta')?.checked ?? true;

    let th = `
      <tr>
        <th class="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 sticky left-0 bg-slate-50 dark:bg-slate-800/70 z-10 border-r border-slate-200 dark:border-slate-700">Subcategoria</th>
        <th class="px-2 py-3 text-center text-[10px] font-bold uppercase text-slate-600 dark:text-slate-400">Tipo</th>`;
    meses.forEach(i => {
      th += `<th class="px-3 py-3 text-right text-[10px] font-bold uppercase text-slate-600 dark:text-slate-400 min-w-[100px]">${MESES[i]}</th>`;
    });
    th += `
        <th class="px-4 py-3 text-right text-[10px] font-bold uppercase text-slate-600 dark:text-slate-400 min-w-[120px] bg-slate-100 dark:bg-slate-900/50">TOTAL</th>
        <th class="px-4 py-3 text-right text-[10px] font-bold uppercase text-orange-600 dark:text-orange-400 min-w-[110px] bg-orange-50 dark:bg-orange-900/20">R$/HC</th>
      </tr>`;
    $('reporte-thead').innerHTML = th;

    let html = renderLinhasHCVolume(meses);
    let count = 0;

    Object.values(dados.areas).forEach(area => {
      if (filtroArea !== 'all' && area.nome !== filtroArea) return;
      const subsFiltered = area.subcategorias.filter(sub =>
        busca === '' || sub.nome.toLowerCase().includes(busca)
      );
      if (subsFiltered.length === 0) return;

      html += `
        <tr class="bg-gradient-to-r from-blue-50 to-indigo-50 dark:from-blue-900/20 dark:to-indigo-900/20 border-t-2 border-blue-200 dark:border-blue-800/40">
          <td colspan="${meses.length + 4}" class="px-4 py-3 text-xs font-black text-blue-800 dark:text-blue-300 uppercase tracking-wider sticky left-0 bg-gradient-to-r from-blue-50 to-indigo-50 dark:from-blue-900/20 dark:to-indigo-900/20 flex items-center gap-2">
            <span class="w-1 h-4 rounded-full bg-blue-600"></span>
            ${area.nome}
            <span class="ml-auto px-2 py-0.5 rounded-full bg-blue-200 dark:bg-blue-800 text-blue-800 dark:text-blue-200 text-[9px] font-bold">${subsFiltered.length} ${subsFiltered.length === 1 ? 'item' : 'itens'}</span>
          </td>
        </tr>`;

      subsFiltered.forEach(sub => {
        count++;
        if (showProj)  html += renderLinhaProj(sub, meses);
        if (showReal)  html += renderLinhaReal(sub, meses);
        if (showDelta) html += renderLinhaDelta(sub, meses);
        html += renderLinhaCustoHC(sub, meses);
      });
    });

    const ct = dados.custo_total;
    const hc = dados.hc;

    if (showProj) {
      const totGP = meses.reduce((s, i) => s + (ct.projetado[i] || 0), 0);
      html += `
        <tr class="bg-gradient-to-r from-slate-800 to-slate-900 dark:from-slate-900 dark:to-slate-950 text-white border-t-4 border-slate-600">
          <td class="px-4 py-4 font-black text-sm sticky left-0 bg-gradient-to-r from-slate-800 to-slate-900 dark:from-slate-900 dark:to-slate-950 flex items-center gap-2">
            <i data-lucide="sigma" class="w-4 h-4"></i>CUSTO TOTAL
          </td>
          <td class="px-2 py-4 text-center text-[9px] font-bold opacity-70">PROJ</td>`;
      meses.forEach(i => {
        html += `<td class="px-3 py-4 text-right text-sm font-mono font-bold">${fmtBR(ct.projetado[i])}</td>`;
      });
      html += `
          <td class="px-4 py-4 text-right text-base font-mono font-black bg-slate-700 dark:bg-slate-900">${fmtBR(totGP)}</td>
          <td class="px-4 py-4 text-right text-[10px] text-slate-400 bg-orange-900/20">—</td>
        </tr>`;
    }

    if (showReal) {
      const totGR = meses.reduce((s, i) => s + (realSomado[i] || 0), 0);
      const hcMedio = meses.length > 0
        ? meses.reduce((s, i) => s + (hc.real[i] || 0), 0) / meses.length
        : 0;
      const custoHCTotal = hcMedio > 0 ? totGR / hcMedio : 0;

      html += `
        <tr class="bg-gradient-to-r from-slate-700 to-slate-800 dark:from-slate-800 dark:to-slate-900 text-slate-200">
          <td class="px-4 py-4 sticky left-0 bg-gradient-to-r from-slate-700 to-slate-800 dark:from-slate-800 dark:to-slate-900"></td>
          <td class="px-2 py-4 text-center text-[9px] font-bold opacity-70">REAL</td>`;
      meses.forEach(i => {
        html += `<td class="px-3 py-4 text-right text-sm font-mono font-bold">${fmtBR(realSomado[i])}</td>`;
      });
      html += `
          <td class="px-4 py-4 text-right text-base font-mono font-black bg-slate-600 dark:bg-slate-800">${fmtBR(totGR)}</td>
          <td class="px-4 py-4 text-right text-sm font-mono font-black text-orange-300 bg-orange-900/30">${custoHCTotal > 0 ? fmtBR(custoHCTotal) : '—'}</td>
        </tr>`;
    }

    $('reporte-tbody').innerHTML = html;
    $('filtro-count').innerHTML = `
      <i data-lucide="layers" class="w-3 h-3"></i>
      ${count} ${count === 1 ? 'item' : 'itens'}`;
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  // ═══════════════════════════════════════════════════════════════════════
  // LINHAS HC e VOLUME — editáveis no topo da tabela
  // ═══════════════════════════════════════════════════════════════════════

  function renderLinhasHCVolume(meses) {
    const hc  = dados.hc;
    const vol = dados.volume;
    let html  = '';

    // ── Bloco HC ────────────────────────────────────────────────────────
    html += `
      <tr class="bg-gradient-to-r from-indigo-50 to-purple-50 dark:from-indigo-900/20 dark:to-purple-900/20 border-t-2 border-indigo-200 dark:border-indigo-800/40">
        <td colspan="${meses.length + 4}" class="px-4 py-3 text-xs font-black text-indigo-800 dark:text-indigo-300 uppercase tracking-wider sticky left-0 bg-gradient-to-r from-indigo-50 to-purple-50 dark:from-indigo-900/20 dark:to-purple-900/20 flex items-center gap-2">
          <span class="w-1 h-4 rounded-full bg-indigo-600"></span>
          Headcount (HC)
          <span class="ml-2 px-2 py-0.5 rounded-full bg-indigo-200 dark:bg-indigo-800 text-indigo-800 dark:text-indigo-200 text-[9px] font-bold">✏️ Clique no Real para editar</span>
        </td>
      </tr>`;

    // HC Projetado
    const totalHCProj = meses.reduce((s, i) => s + (hc.projetado[i] || 0), 0);
    html += `<tr class="border-b border-slate-100 dark:border-slate-800/40 hover:bg-slate-50/50 dark:hover:bg-slate-800/30 transition-colors">`;
    html += `<td class="px-4 py-2 text-[11px] font-semibold text-slate-700 dark:text-slate-300 sticky left-0 bg-white dark:bg-slate-900 border-r border-slate-100 dark:border-slate-800">Headcount</td>`;
    html += `<td class="px-2 py-2 text-center"><span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[9px] font-bold uppercase bg-gradient-to-r from-blue-100 to-indigo-100 dark:from-blue-900/40 dark:to-indigo-900/40 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800/40"><i data-lucide="target" class="w-2.5 h-2.5"></i>Proj</span></td>`;
    meses.forEach(i => {
      html += `<td class="px-3 py-2 text-right text-[11px] font-mono text-slate-600 dark:text-slate-400">${(hc.projetado[i] || 0).toLocaleString('pt-BR')}</td>`;
    });
    html += `<td class="px-4 py-2 text-right text-sm font-mono font-bold text-slate-800 dark:text-slate-200 bg-slate-50 dark:bg-slate-900/50">${totalHCProj.toLocaleString('pt-BR')}</td>`;
    html += `<td class="px-4 py-2 bg-orange-50/30 dark:bg-orange-900/10"></td>`;
    html += `</tr>`;

    // HC Real — editável
    const totalHCReal = meses.reduce((s, i) => s + (hc.real[i] || 0), 0);
    html += `<tr class="border-b border-slate-200/60 dark:border-slate-700/40 hover:bg-slate-50/50 dark:hover:bg-slate-800/30 transition-colors">`;
    html += `<td class="px-4 py-2 text-[11px] font-semibold text-slate-500 dark:text-slate-400 sticky left-0 bg-white dark:bg-slate-900 border-r border-slate-100 dark:border-slate-800"></td>`;
    html += `<td class="px-2 py-2 text-center"><span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[9px] font-bold uppercase bg-gradient-to-r from-emerald-100 to-teal-100 dark:from-emerald-900/40 dark:to-teal-900/40 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/40"><i data-lucide="check-circle" class="w-2.5 h-2.5"></i>Real</span></td>`;
    meses.forEach(i => {
      const val = hc.real[i] || 0;
      html += `<td class="px-3 py-2 text-right text-[11px] font-mono font-semibold text-slate-800 dark:text-slate-200 editable-cell" onclick="window.ReporteCustos.editarHC(${i})" title="Clique para editar HC Real de ${MESES[i]}">${val.toLocaleString('pt-BR')}</td>`;
    });
    html += `<td class="px-4 py-2 text-right text-sm font-mono font-bold text-slate-800 dark:text-slate-200 bg-slate-50 dark:bg-slate-900/50">${totalHCReal.toLocaleString('pt-BR')}</td>`;
    html += `<td class="px-4 py-2 bg-orange-50/30 dark:bg-orange-900/10"></td>`;
    html += `</tr>`;

    // HC Delta
    html += `<tr class="border-b-2 border-indigo-200 dark:border-indigo-800/40 bg-slate-50/40 dark:bg-slate-800/20">`;
    html += `<td class="px-4 py-1.5 sticky left-0 bg-slate-50/40 dark:bg-slate-800/20 border-r border-slate-100 dark:border-slate-800"></td>`;
    html += `<td class="px-2 py-1.5 text-center"><span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg text-[9px] font-bold bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-400 border border-slate-300 dark:border-slate-600"><i data-lucide="trending-up" class="w-2.5 h-2.5"></i>Δ</span></td>`;
    meses.forEach(i => {
      const d = (hc.projetado[i] || 0) - (hc.real[i] || 0);
      const hasData = (hc.real[i] || 0) > 0;
      if (!hasData) {
        html += `<td class="px-3 py-1.5 text-right text-[10px] text-slate-300 dark:text-slate-600">—</td>`;
      } else {
        html += `<td class="px-3 py-1.5 text-right text-[10px] font-mono ${d > 0 ? 'text-emerald-600 dark:text-emerald-400' : d < 0 ? 'text-red-600 dark:text-red-400' : 'text-slate-400'} font-bold">${d > 0 ? '+' : ''}${d.toLocaleString('pt-BR')}</td>`;
      }
    });
    const dHCTotal = totalHCProj - totalHCReal;
    html += `<td class="px-4 py-1.5 text-right text-sm font-mono font-bold ${dHCTotal > 0 ? 'text-emerald-600 dark:text-emerald-400' : dHCTotal < 0 ? 'text-red-600 dark:text-red-400' : 'text-slate-400'} bg-slate-100 dark:bg-slate-900/50">${dHCTotal !== 0 ? (dHCTotal > 0 ? '+' : '') + dHCTotal.toLocaleString('pt-BR') : '—'}</td>`;
    html += `<td class="px-4 py-1.5 bg-orange-50/30 dark:bg-orange-900/10"></td>`;
    html += `</tr>`;

    // ── Bloco Volume ─────────────────────────────────────────────────────
    html += `
      <tr class="bg-gradient-to-r from-teal-50 to-cyan-50 dark:from-teal-900/20 dark:to-cyan-900/20 border-t-2 border-teal-200 dark:border-teal-800/40">
        <td colspan="${meses.length + 4}" class="px-4 py-3 text-xs font-black text-teal-800 dark:text-teal-300 uppercase tracking-wider sticky left-0 bg-gradient-to-r from-teal-50 to-cyan-50 dark:from-teal-900/20 dark:to-cyan-900/20 flex items-center gap-2">
          <span class="w-1 h-4 rounded-full bg-teal-600"></span>
          Volume (SI Out)
          <span class="ml-2 px-2 py-0.5 rounded-full bg-teal-200 dark:bg-teal-800 text-teal-800 dark:text-teal-200 text-[9px] font-bold">✏️ Clique no Real para editar</span>
        </td>
      </tr>`;

    // Volume Projetado
    const totalVolProj = meses.reduce((s, i) => s + (vol.projetado[i] || 0), 0);
    html += `<tr class="border-b border-slate-100 dark:border-slate-800/40 hover:bg-slate-50/50 dark:hover:bg-slate-800/30 transition-colors">`;
    html += `<td class="px-4 py-2 text-[11px] font-semibold text-slate-700 dark:text-slate-300 sticky left-0 bg-white dark:bg-slate-900 border-r border-slate-100 dark:border-slate-800">Volume SI Out</td>`;
    html += `<td class="px-2 py-2 text-center"><span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[9px] font-bold uppercase bg-gradient-to-r from-blue-100 to-indigo-100 dark:from-blue-900/40 dark:to-indigo-900/40 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800/40"><i data-lucide="target" class="w-2.5 h-2.5"></i>Proj</span></td>`;
    meses.forEach(i => {
      html += `<td class="px-3 py-2 text-right text-[11px] font-mono text-slate-600 dark:text-slate-400">${(vol.projetado[i] || 0).toLocaleString('pt-BR')}</td>`;
    });
    html += `<td class="px-4 py-2 text-right text-sm font-mono font-bold text-slate-800 dark:text-slate-200 bg-slate-50 dark:bg-slate-900/50">${totalVolProj.toLocaleString('pt-BR')}</td>`;
    html += `<td class="px-4 py-2 bg-orange-50/30 dark:bg-orange-900/10"></td>`;
    html += `</tr>`;

    // Volume Real — editável
    const totalVolReal = meses.reduce((s, i) => s + (vol.real[i] || 0), 0);
    html += `<tr class="border-b border-slate-200/60 dark:border-slate-700/40 hover:bg-slate-50/50 dark:hover:bg-slate-800/30 transition-colors">`;
    html += `<td class="px-4 py-2 text-[11px] font-semibold text-slate-500 dark:text-slate-400 sticky left-0 bg-white dark:bg-slate-900 border-r border-slate-100 dark:border-slate-800"></td>`;
    html += `<td class="px-2 py-2 text-center"><span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[9px] font-bold uppercase bg-gradient-to-r from-emerald-100 to-teal-100 dark:from-emerald-900/40 dark:to-teal-900/40 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/40"><i data-lucide="check-circle" class="w-2.5 h-2.5"></i>Real</span></td>`;
    meses.forEach(i => {
      const val = vol.real[i] || 0;
      html += `<td class="px-3 py-2 text-right text-[11px] font-mono font-semibold text-slate-800 dark:text-slate-200 editable-cell" onclick="window.ReporteCustos.editarVolume(${i})" title="Clique para editar Volume Real de ${MESES[i]}">${val > 0 ? val.toLocaleString('pt-BR') : '—'}</td>`;
    });
    html += `<td class="px-4 py-2 text-right text-sm font-mono font-bold text-slate-800 dark:text-slate-200 bg-slate-50 dark:bg-slate-900/50">${totalVolReal > 0 ? totalVolReal.toLocaleString('pt-BR') : '—'}</td>`;
    html += `<td class="px-4 py-2 bg-orange-50/30 dark:bg-orange-900/10"></td>`;
    html += `</tr>`;

    // Volume Delta
    html += `<tr class="border-b-2 border-teal-200 dark:border-teal-800/40 bg-slate-50/40 dark:bg-slate-800/20">`;
    html += `<td class="px-4 py-1.5 sticky left-0 bg-slate-50/40 dark:bg-slate-800/20 border-r border-slate-100 dark:border-slate-800"></td>`;
    html += `<td class="px-2 py-1.5 text-center"><span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg text-[9px] font-bold bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-400 border border-slate-300 dark:border-slate-600"><i data-lucide="trending-up" class="w-2.5 h-2.5"></i>Δ</span></td>`;
    meses.forEach(i => {
      const d = (vol.projetado[i] || 0) - (vol.real[i] || 0);
      const hasData = (vol.real[i] || 0) > 0;
      if (!hasData) {
        html += `<td class="px-3 py-1.5 text-right text-[10px] text-slate-300 dark:text-slate-600">—</td>`;
      } else {
        html += `<td class="px-3 py-1.5 text-right text-[10px] font-mono ${d > 0 ? 'text-emerald-600 dark:text-emerald-400' : d < 0 ? 'text-red-600 dark:text-red-400' : 'text-slate-400'} font-bold">${d > 0 ? '+' : ''}${d.toLocaleString('pt-BR')}</td>`;
      }
    });
    const dVolTotal = totalVolProj - totalVolReal;
    html += `<td class="px-4 py-1.5 text-right text-sm font-mono font-bold ${dVolTotal > 0 ? 'text-emerald-600 dark:text-emerald-400' : dVolTotal < 0 ? 'text-red-600 dark:text-red-400' : 'text-slate-400'} bg-slate-100 dark:bg-slate-900/50">${dVolTotal !== 0 ? (dVolTotal > 0 ? '+' : '') + dVolTotal.toLocaleString('pt-BR') : '—'}</td>`;
    html += `<td class="px-4 py-1.5 bg-orange-50/30 dark:bg-orange-900/10"></td>`;
    html += `</tr>`;

    return html;
  }

  // ═══════════════════════════════════════════════════════════════════════
  // LINHAS DA TABELA — SUBCATEGORIAS
  // ═══════════════════════════════════════════════════════════════════════

  function renderLinhaProj(sub, meses) {
    if (sub.real_only) return '';
    const total = meses.reduce((s, i) => s + (sub.projetado[i] || 0), 0);
    let h = `<tr class="border-b border-slate-100 dark:border-slate-800/40 hover:bg-slate-50/50 dark:hover:bg-slate-800/30 transition-colors">`;
    h += `<td class="px-4 py-2 text-[11px] font-semibold text-slate-700 dark:text-slate-300 sticky left-0 bg-white dark:bg-slate-900 border-r border-slate-100 dark:border-slate-800">${sub.nome}</td>`;
    h += `<td class="px-2 py-2 text-center"><span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[9px] font-bold uppercase bg-gradient-to-r from-blue-100 to-indigo-100 dark:from-blue-900/40 dark:to-indigo-900/40 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800/40"><i data-lucide="target" class="w-2.5 h-2.5"></i>Proj</span></td>`;
    meses.forEach(i => {
      h += `<td class="px-3 py-2 text-right text-[11px] font-mono text-slate-600 dark:text-slate-400">${fmtBR(sub.projetado[i])}</td>`;
    });
    h += `<td class="px-4 py-2 text-right text-sm font-mono font-bold text-slate-800 dark:text-slate-200 bg-slate-50 dark:bg-slate-900/50">${fmtBR(total)}</td>`;
    h += `<td class="px-4 py-2 bg-orange-50/30 dark:bg-orange-900/10"></td>`;
    h += `</tr>`;
    return h;
  }

  function renderLinhaReal(sub, meses) {
    const total = meses.reduce((s, i) => s + (sub.realizado[i] || 0), 0);
    let h = `<tr class="border-b border-slate-100 dark:border-slate-800/40 hover:bg-slate-50/50 dark:hover:bg-slate-800/30 transition-colors">`;
    if (sub.real_only) {
      h += `<td class="px-4 py-2 text-[11px] font-semibold text-slate-700 dark:text-slate-300 sticky left-0 bg-white dark:bg-slate-900 border-r border-slate-100 dark:border-slate-800">${sub.nome}</td>`;
    } else {
      h += `<td class="px-4 py-2 text-[11px] font-semibold text-slate-600 dark:text-slate-400 sticky left-0 bg-white dark:bg-slate-900 border-r border-slate-100 dark:border-slate-800"></td>`;
    }
    h += `<td class="px-2 py-2 text-center"><span class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[9px] font-bold uppercase bg-gradient-to-r from-emerald-100 to-teal-100 dark:from-emerald-900/40 dark:to-teal-900/40 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/40"><i data-lucide="check-circle" class="w-2.5 h-2.5"></i>Real</span></td>`;
    meses.forEach(i => {
      const val = sub.realizado[i] || 0;
      h += `<td class="px-3 py-2 text-right text-[11px] font-mono font-semibold text-slate-800 dark:text-slate-200 editable-cell" onclick="window.ReporteCustos.editar('${sub.nome}',${i})" title="Clique para editar">${fmtBR(val)}</td>`;
    });
    h += `<td class="px-4 py-2 text-right text-sm font-mono font-bold text-slate-800 dark:text-slate-200 bg-slate-50 dark:bg-slate-900/50">${fmtBR(total)}</td>`;
    h += `<td class="px-4 py-2 bg-orange-50/30 dark:bg-orange-900/10"></td>`;
    h += `</tr>`;
    return h;
  }

  function renderLinhaDelta(sub, meses) {
    const total = meses.reduce((s, i) => s + (sub.delta[i] || 0), 0);
    let h = `<tr class="border-b border-slate-200/60 dark:border-slate-700/40 bg-slate-50/40 dark:bg-slate-800/20">`;
    h += `<td class="px-4 py-1.5 text-[11px] text-slate-400 sticky left-0 bg-slate-50/40 dark:bg-slate-800/20 border-r border-slate-100 dark:border-slate-800"></td>`;
    h += `<td class="px-2 py-1.5 text-center"><span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg text-[9px] font-bold bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-400 border border-slate-300 dark:border-slate-600"><i data-lucide="trending-up" class="w-2.5 h-2.5"></i>Δ</span></td>`;
    meses.forEach(i => {
      const d = sub.delta[i];
      if (d === null || d === undefined || (sub.realizado[i] || 0) === 0) {
        h += `<td class="px-3 py-1.5 text-right text-[10px] text-slate-300 dark:text-slate-600">—</td>`;
      } else {
        h += `<td class="px-3 py-1.5 text-right text-[10px] font-mono ${d > 0 ? 'delta-positive' : d < 0 ? 'delta-negative' : 'text-slate-400'}">${d > 0 ? '+' : ''}${fmtBR(d)}</td>`;
      }
    });
    const cls = total > 0 ? 'delta-positive' : total < 0 ? 'delta-negative' : 'text-slate-400';
    h += `<td class="px-4 py-1.5 text-right text-sm font-mono font-bold ${cls} bg-slate-100 dark:bg-slate-900/50">${total !== 0 ? (total > 0 ? '+' : '') + fmtBR(total) : '—'}</td>`;
    h += `<td class="px-4 py-1.5 bg-orange-50/30 dark:bg-orange-900/10"></td>`;
    h += `</tr>`;
    return h;
  }

  function renderLinhaCustoHC(sub, meses) {
    const hc = dados.hc;
    const valoresPorMes = meses.map(i => {
      const real  = sub.realizado[i] || 0;
      const hcVal = hc.real[i] || 0;
      return hcVal > 0 && real > 0 ? real / hcVal : null;
    });
    const mesesComValor = valoresPorMes.filter(v => v !== null);
    const totalHC = mesesComValor.length > 0
      ? mesesComValor.reduce((s, v) => s + v, 0) / mesesComValor.length
      : null;

    let h = `
      <tr class="border-b-2 border-slate-200 dark:border-slate-700 bg-orange-50/40 dark:bg-orange-900/10">
        <td class="px-4 py-1.5 text-[10px] text-orange-500 dark:text-orange-400 sticky left-0 bg-orange-50/40 dark:bg-orange-900/10 border-r border-slate-100 dark:border-slate-800"></td>
        <td class="px-2 py-1.5 text-center">
          <span class="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-lg text-[9px] font-bold bg-orange-100 dark:bg-orange-900/40 text-orange-700 dark:text-orange-300 border border-orange-200 dark:border-orange-800/40">
            <i data-lucide="user" class="w-2.5 h-2.5"></i>R$/HC
          </span>
        </td>`;
    valoresPorMes.forEach(val => {
      if (val === null) {
        h += `<td class="px-3 py-1.5 text-right text-[10px] text-slate-300 dark:text-slate-600">—</td>`;
      } else {
        h += `<td class="px-3 py-1.5 text-right text-[10px] font-mono font-bold text-orange-600 dark:text-orange-400">${fmtBR(val)}</td>`;
      }
    });
    h += `<td class="px-4 py-1.5 text-right text-sm font-mono font-black text-orange-700 dark:text-orange-300 bg-orange-100 dark:bg-orange-900/40">${totalHC !== null ? fmtBR(totalHC) : '—'}</td>`;
    h += `</tr>`;
    return h;
  }

  // ═══════════════════════════════════════════════════════════════════════
  // MODAL DE EDIÇÃO — Realizado / HC / Volume
  // ═══════════════════════════════════════════════════════════════════════

  function editar(sub, mes) {
    editando = { cad: dados.cad, sub, mes, tipo: 'realizado' };
    const atual = dados.subcategorias.find(s => s.nome === sub);
    const valorAtual = atual?.realizado[mes] || 0;
    _abrirModal({
      title: sub,
      subtitle: `${dados.cad} · ${MESES[mes]}`,
      context: `Informe o valor Realizado para "${sub}" no mês de ${MESES[mes]}`,
      valorAtual,
      label: 'Valor Realizado (R$)',
      placeholder: '0,00'
    });
  }

  function editarHC(mes) {
    editando = { cad: dados.cad, sub: null, mes, tipo: 'hc' };
    const valorAtual = dados.hc.real[mes] || 0;
    _abrirModal({
      title: `Headcount Real — ${MESES[mes]}`,
      subtitle: `${dados.cad} · HC Real`,
      context: `Informe o HC Real para o mês de ${MESES[mes]}`,
      valorAtual,
      label: 'Headcount Real (pessoas)',
      placeholder: '0',
      isCurrency: false
    });
  }

  function editarVolume(mes) {
    editando = { cad: dados.cad, sub: null, mes, tipo: 'volume' };
    const valorAtual = dados.volume.real[mes] || 0;
    _abrirModal({
      title: `Volume Real (SI Out) — ${MESES[mes]}`,
      subtitle: `${dados.cad} · Volume Real`,
      context: `Informe o Volume Real (SI Out) para o mês de ${MESES[mes]}`,
      valorAtual,
      label: 'Volume Real (unidades)',
      placeholder: '0',
      isCurrency: false
    });
  }

  function _abrirModal({ title, subtitle, context, valorAtual, label, placeholder, isCurrency = true }) {
    $('modal-title').textContent = title;
    $('modal-subtitle').innerHTML = `<i data-lucide="calendar" class="w-3 h-3"></i><span>${subtitle}</span>`;
    $('modal-context').textContent = context;

    const labelEl = $('edit-modal').querySelector('label');
    if (labelEl) {
      labelEl.innerHTML = `<i data-lucide="coins" class="w-3.5 h-3.5"></i>${label}`;
    }

    const input = $('modal-input');
    input.placeholder = placeholder;

    if (isCurrency) {
      input.value = valorAtual > 0 ? formatarValorBR(valorAtual) : '';
    } else {
      input.value = valorAtual > 0 ? valorAtual.toLocaleString('pt-BR') : '';
    }

    $('edit-modal').classList.remove('hidden');
    setTimeout(() => { input.focus(); input.select(); }, 150);
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function fecharModal() {
    $('edit-modal').classList.add('hidden');
    editando = { cad: null, sub: null, mes: null, tipo: 'realizado' };
  }

  async function salvarEdicao() {
    const raw = $('modal-input').value.trim();
    if (!raw) { toast('⚠️ Digite um valor', 'warn'); $('modal-input').focus(); return; }

    const valorFloat = parseFloat(raw.replace(/\./g, '').replace(',', '.'));
    if (isNaN(valorFloat)) { toast('⚠️ Valor inválido. Use formato: 1.234,56', 'warn'); $('modal-input').focus(); $('modal-input').select(); return; }
    if (valorFloat < 0)    { toast('⚠️ Valor não pode ser negativo', 'warn'); $('modal-input').focus(); $('modal-input').select(); return; }

    const btnSalvar = $('edit-modal').querySelector('button[onclick]') ||
                      Array.from($('edit-modal').querySelectorAll('button'))
                           .find(b => b.textContent.toLowerCase().includes('salvar') ||
                                      b.getAttribute('onclick')?.includes('salvar'));

    let btnOriginal = null;
    if (btnSalvar) {
      btnOriginal = btnSalvar.innerHTML;
      btnSalvar.disabled = true;
      btnSalvar.innerHTML = `<svg class="animate-spin w-3.5 h-3.5" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle><path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path></svg><span>Salvando...</span>`;
    }

    let endpoint, body;
    if (editando.tipo === 'hc') {
      endpoint = `${API}/update-hc`;
      body = { cad: editando.cad, mes_idx: editando.mes, valor: raw };
    } else if (editando.tipo === 'volume') {
      endpoint = `${API}/update-volume`;
      body = { cad: editando.cad, mes_idx: editando.mes, valor: raw };
    } else {
      endpoint = `${API}/update`;
      body = { cad: editando.cad, subcategoria: editando.sub, mes_idx: editando.mes, valor: raw };
    }

    const labelTipo = editando.tipo === 'hc' ? 'HC Real'
                    : editando.tipo === 'volume' ? 'Volume Real'
                    : editando.sub;

    try {
      const r = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body)
      });
      const res = await r.json();
      if (!r.ok) throw new Error(res.error || `HTTP ${r.status}`);
      toast(`✅ ${labelTipo} / ${MESES[editando.mes]} atualizado com sucesso!`, 'success');
      fecharModal();
      await carregar(dados.cad);
    } catch (e) {
      console.error('[REPORTE] Erro ao salvar:', e);
      toast('❌ ' + e.message, 'error');
    } finally {
      if (btnSalvar && btnOriginal) {
        btnSalvar.disabled = false;
        btnSalvar.innerHTML = btnOriginal;
        if (typeof lucide !== 'undefined') lucide.createIcons();
      }
    }
  }

  // ═══════════════════════════════════════════════════════════════════════
  // EXPORTAR CSV
  // ═══════════════════════════════════════════════════════════════════════

  function exportarCSV() {
    if (!dados) { toast('⚠️ Selecione um CAD primeiro', 'warn'); return; }
    const cad = dados.cad;
    const btn = document.querySelector('button[onclick*="exportarCSV"]');
    const original = btn ? btn.innerHTML : null;
    if (btn) {
      btn.disabled = true;
      btn.innerHTML = `<svg class="animate-spin w-3.5 h-3.5" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24"><circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle><path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path></svg><span class="hidden sm:inline">Exportando...</span>`;
    }
    toast(`📥 Preparando export de ${cad}...`, 'info');
    fetch(`/api/reporte-custos/${cad}/exportar`)
      .then(r => {
        if (!r.ok) return r.json().then(e => { throw new Error(e.error || `HTTP ${r.status}`); });
        return r.blob();
      })
      .then(blob => {
        const url = URL.createObjectURL(blob);
        const a   = document.createElement('a');
        a.href     = url;
        a.download = `Reporte_${cad}_${new Date().toISOString().slice(0, 10)}.xlsx`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        URL.revokeObjectURL(url);
        toast(`✅ Reporte de ${cad} exportado com sucesso!`, 'success');
      })
      .catch(e => {
        console.error('[REPORTE EXPORT]', e);
        toast('❌ ' + e.message, 'error');
      })
      .finally(() => {
        if (btn && original) {
          btn.disabled = false;
          btn.innerHTML = original;
          if (typeof lucide !== 'undefined') lucide.createIcons();
        }
      });
  }

  // ═══════════════════════════════════════════════════════════════════════
  // HELPERS
  // ═══════════════════════════════════════════════════════════════════════

  function fmtBR(v) {
    if (v === null || v === undefined || isNaN(v)) return '—';
    return v.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL', minimumFractionDigits: 2 });
  }

  function formatarValorBR(v) {
    if (!v) return '';
    return v.toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function formatarInputValor(input) {
    let val = input.value.replace(/[^\d,]/g, '');
    const parts = val.split(',');
    if (parts.length > 2) val = parts[0] + ',' + parts.slice(1).join('');
    input.value = val;
  }

  function mostrarLoading() {
    $('reporte-loading').classList.remove('hidden');
    $('reporte-placeholder').classList.add('hidden');
    $('reporte-content').classList.add('hidden');
  }

  function mostrarPlaceholder() {
    $('reporte-content').classList.add('hidden');
    $('reporte-loading').classList.add('hidden');
    $('reporte-placeholder').classList.remove('hidden');
    const btnComp = $('btn-comparar');
    if (btnComp) btnComp.disabled = true;
  }

  function toast(msg, type = 'info') {
    const container = $('toast-container');
    if (!container) return;
    const icons = {
      success: `<svg class="w-4 h-4" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clip-rule="evenodd"/></svg>`,
      error:   `<svg class="w-4 h-4" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zM8.707 7.293a1 1 0 00-1.414 1.414L8.586 10l-1.293 1.293a1 1 0 101.414 1.414L10 11.414l1.293 1.293a1 1 0 001.414-1.414L11.414 10l1.293-1.293a1 1 0 00-1.414-1.414L10 8.586 8.707 7.293z" clip-rule="evenodd"/></svg>`,
      warn:    `<svg class="w-4 h-4" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M8.257 3.099c.765-1.36 2.722-1.36 3.486 0l5.58 9.92c.75 1.334-.213 2.98-1.742 2.98H4.42c-1.53 0-2.493-1.646-1.743-2.98l5.58-9.92zM11 13a1 1 0 11-2 0 1 1 0 012 0zm-1-8a1 1 0 00-1 1v3a1 1 0 002 0V6a1 1 0 00-1-1z" clip-rule="evenodd"/></svg>`,
      info:    `<svg class="w-4 h-4" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zm-7-4a1 1 0 11-2 0 1 1 0 012 0zM9 9a1 1 0 000 2v3a1 1 0 001 1h1a1 1 0 100-2v-3a1 1 0 00-1-1H9z" clip-rule="evenodd"/></svg>`
    };
    const colors = {
      success: 'bg-gradient-to-r from-emerald-600 to-teal-600',
      error:   'bg-gradient-to-r from-red-600 to-rose-600',
      warn:    'bg-gradient-to-r from-amber-600 to-orange-600',
      info:    'bg-gradient-to-r from-blue-600 to-indigo-600'
    };
    const el = document.createElement('div');
    el.className = `${colors[type] || colors.info} text-white px-5 py-3 rounded-xl shadow-2xl text-sm font-bold animate-slide-up flex items-center gap-3 min-w-[300px]`;
    el.innerHTML = `<span class="flex-shrink-0">${icons[type] || icons.info}</span><span class="flex-1">${msg}</span><button onclick="this.parentElement.remove()" class="flex-shrink-0 p-1 hover:bg-white/20 rounded-lg transition-colors"><svg class="w-3.5 h-3.5" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M4.293 4.293a1 1 0 011.414 0L10 8.586l4.293-4.293a1 1 0 111.414 1.414L11.414 10l4.293 4.293a1 1 0 01-1.414 1.414L10 11.414l-4.293 4.293a1 1 0 01-1.414-1.414L8.586 10 4.293 5.707a1 1 0 010-1.414z" clip-rule="evenodd"/></svg></button>`;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transform = 'translateX(100%)';
      el.style.transition = 'all 0.4s cubic-bezier(0.16, 1, 0.3, 1)';
      setTimeout(() => el.remove(), 400);
    }, 4000);
  }

  // ═══════════════════════════════════════════════════════════════════════
  // EXPORTAR PDF
  // ═══════════════════════════════════════════════════════════════════════

  function _sanitizePDF(str) {
    return String(str || '')
      .normalize('NFD')
      .replace(/[\u0300-\u036f]/g, '')
      .replace(/ç/g, 'c').replace(/Ç/g, 'C')
      .replace(/ã/g, 'a').replace(/Ã/g, 'A')
      .replace(/õ/g, 'o').replace(/Õ/g, 'O')
      .replace(/ø/g, 'o').replace(/Ø/g, 'O')
      .replace(/[^\x00-\x7F]/g, '');
  }

  function _fmtPDF(v, comSinal = false) {
    if (v === null || v === undefined || isNaN(v) || v === 0) return '-';
    const n   = Number(v);
    const abs = Math.abs(n);
    let s;
    if (abs >= 1000000)   s = (n / 1000000).toFixed(1).replace('.', ',') + 'M';
    else if (abs >= 1000) s = (n / 1000).toFixed(1).replace('.', ',') + 'k';
    else                  s = n.toFixed(2).replace('.', ',');
    if (comSinal && n > 0) s = '+' + s;
    return s;
  }

  async function exportarPDF() {
    if (!dados) { toast('⚠️ Selecione um CAD primeiro', 'warn'); return; }

    const btn      = document.getElementById('btn-exportar-pdf');
    const original = btn ? btn.innerHTML : null;

    if (btn) {
      btn.disabled = true;
      btn.innerHTML = `<svg class="animate-spin w-3.5 h-3.5" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
        <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
        <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
        </svg><span class="hidden sm:inline">Gerando PDF...</span>`;
    }

    toast(`Gerando PDF de ${dados.cad}...`, 'info');

    try {
      const { jsPDF }   = window.jspdf;
      const pdf         = new jsPDF({ orientation: 'landscape', unit: 'mm', format: 'a4' });
      const dataHoje    = new Date().toLocaleDateString('pt-BR');
      const selMesEl    = $('sel-mes');
      const mesFiltro   = _sanitizePDF(
        selMesEl?.options[selMesEl.selectedIndex]?.text || 'Todos os meses'
      );
      const meses       = getMeses();
      const MESES_LABEL = ['JAN','FEV','MAR','ABR','MAI','JUN','JUL','AGO','SET','OUT','NOV','DEZ'];
      const startColX   = 95;
      const colWidth    = meses.length > 1 ? Math.min(20, (190 / meses.length)) : 20;

      // ── Header ──────────────────────────────────────────────────────
      pdf.setFillColor(52, 131, 250);
      pdf.rect(0, 0, 297, 30, 'F');
      pdf.setTextColor(255, 255, 255);
      pdf.setFontSize(18);
      pdf.setFont('helvetica', 'bold');
      pdf.text(`Reporte Mensal de Custos - ${dados.cad}`, 14, 13);
      pdf.setFontSize(9);
      pdf.setFont('helvetica', 'normal');
      pdf.text(`Periodo: ${mesFiltro}  |  Gerado em: ${dataHoje}  |  SST Forecast`, 14, 23);

      // ── KPIs ────────────────────────────────────────────────────────
      const ct      = dados.custo_total;
      const hc      = dados.hc;
      const proj    = meses.reduce((s, i) => s + (ct.projetado[i] || 0), 0);
      const real    = meses.reduce((s, i) => s + (realSomado[i]      || 0), 0);
      const delta   = proj - real;
      const hcMedio = meses.length > 0
        ? meses.reduce((s, i) => s + (hc.real[i] || 0), 0) / meses.length
        : 0;
      const custoHC = hcMedio > 0 ? real / hcMedio : 0;

      pdf.setFillColor(248, 250, 252);
      pdf.rect(0, 30, 297, 28, 'F');

      const kpis = [
        { label: 'Custo Projetado', valor: fmtBR(proj),    cor: [52,  131, 250] },
        { label: 'Custo Real',      valor: fmtBR(real),    cor: [16,  185, 129] },
        { label: 'Delta',           valor: fmtBR(delta),   cor: delta >= 0 ? [16, 185, 129] : [239, 68, 68] },
        { label: 'Custo / HC',      valor: fmtBR(custoHC), cor: [245, 158, 11] },
      ];

      kpis.forEach((kpi, i) => {
        const x = 14 + i * 68;
        pdf.setFillColor(255, 255, 255);
        pdf.roundedRect(x, 33, 62, 20, 3, 3, 'F');
        pdf.setFontSize(7);
        pdf.setTextColor(100, 116, 139);
        pdf.setFont('helvetica', 'normal');
        pdf.text(_sanitizePDF(kpi.label).toUpperCase(), x + 4, 40);
        pdf.setFontSize(11);
        pdf.setTextColor(...kpi.cor);
        pdf.setFont('helvetica', 'bold');
        pdf.text(_sanitizePDF(kpi.valor), x + 4, 49);
      });

      // ── Cabeçalho da tabela ─────────────────────────────────────────
      let y = 65;
      pdf.setFillColor(30, 41, 59);
      pdf.rect(0, y, 297, 8, 'F');
      pdf.setTextColor(255, 255, 255);
      pdf.setFontSize(7);
      pdf.setFont('helvetica', 'bold');
      pdf.text('SUBCATEGORIA', 14, y + 5.5);
      pdf.text('TIPO', 75, y + 5.5);
      meses.forEach((mesIdx, i) => {
        pdf.text(MESES_LABEL[mesIdx], startColX + i * colWidth, y + 5.5, { align: 'right' });
      });
      pdf.text('TOTAL', startColX + meses.length * colWidth, y + 5.5, { align: 'right' });
      y += 8;

      // ── Linhas das subcategorias ────────────────────────────────────
      let areaAtual = '';

      dados.subcategorias.forEach(sub => {
        if (sub.area !== areaAtual) {
          areaAtual = sub.area;
          if (y > 185) { pdf.addPage(); y = 15; }
          pdf.setFillColor(239, 246, 255);
          pdf.rect(0, y, 297, 6, 'F');
          pdf.setTextColor(52, 131, 250);
          pdf.setFontSize(7);
          pdf.setFont('helvetica', 'bold');
          pdf.text(`> ${_sanitizePDF(sub.area)}`, 14, y + 4.5);
          y += 6;
        }

        // Linha PROJETADO
        if (y > 185) { pdf.addPage(); y = 15; }
        pdf.setFillColor(255, 255, 255);
        pdf.rect(0, y, 297, 5.5, 'F');
        pdf.setFontSize(6.5);
        pdf.setFont('helvetica', 'normal');
        pdf.setTextColor(71, 85, 105);
        pdf.text(_sanitizePDF(sub.nome), 16, y + 4);
        pdf.setTextColor(52, 131, 250);
        pdf.setFont('helvetica', 'bold');
        pdf.text('PROJ', 75, y + 4);
        pdf.setFont('helvetica', 'normal');
        pdf.setTextColor(71, 85, 105);
        let totalProj = 0;
        meses.forEach((mesIdx, i) => {
          const v = sub.projetado[mesIdx] || 0;
          totalProj += v;
          pdf.text(_fmtPDF(v), startColX + i * colWidth, y + 4, { align: 'right' });
        });
        pdf.setFont('helvetica', 'bold');
        pdf.text(_fmtPDF(totalProj), startColX + meses.length * colWidth, y + 4, { align: 'right' });
        y += 5.5;

        // Linha REALIZADO
        if (y > 185) { pdf.addPage(); y = 15; }
        pdf.setFillColor(248, 250, 252);
        pdf.rect(0, y, 297, 5.5, 'F');
        pdf.setFontSize(6.5);
        pdf.setTextColor(16, 185, 129);
        pdf.setFont('helvetica', 'bold');
        pdf.text('REAL', 75, y + 4);
        pdf.setFont('helvetica', 'normal');
        pdf.setTextColor(71, 85, 105);
        let totalReal = 0;
        meses.forEach((mesIdx, i) => {
          const v = sub.realizado[mesIdx] || 0;
          totalReal += v;
          pdf.text(_fmtPDF(v), startColX + i * colWidth, y + 4, { align: 'right' });
        });
        pdf.setFont('helvetica', 'bold');
        pdf.text(_fmtPDF(totalReal), startColX + meses.length * colWidth, y + 4, { align: 'right' });
        y += 5.5;

        // Linha DELTA
        if (y > 185) { pdf.addPage(); y = 15; }
        pdf.setFillColor(255, 255, 255);
        pdf.rect(0, y, 297, 5, 'F');
        pdf.setFontSize(6);
        pdf.setTextColor(148, 163, 184);
        pdf.setFont('helvetica', 'normal');
        pdf.text('D', 75, y + 3.5);
        let totalDeltaSub = 0;
        meses.forEach((mesIdx, i) => {
          const d   = (sub.projetado[mesIdx] || 0) - (sub.realizado[mesIdx] || 0);
          totalDeltaSub += d;
          const cor = d > 0 ? [16, 185, 129] : d < 0 ? [239, 68, 68] : [148, 163, 184];
          pdf.setTextColor(...cor);
          pdf.text(_fmtPDF(d, true), startColX + i * colWidth, y + 3.5, { align: 'right' });
        });
        const corT = totalDeltaSub > 0 ? [16, 185, 129] : totalDeltaSub < 0 ? [239, 68, 68] : [148, 163, 184];
        pdf.setTextColor(...corT);
        pdf.setFont('helvetica', 'bold');
        pdf.text(_fmtPDF(totalDeltaSub, true), startColX + meses.length * colWidth, y + 3.5, { align: 'right' });
        y += 5;

        // Linha R$/HC
        if (y > 185) { pdf.addPage(); y = 15; }
        pdf.setFillColor(255, 251, 235);
        pdf.rect(0, y, 297, 5, 'F');
        pdf.setFontSize(6);
        pdf.setTextColor(245, 158, 11);
        pdf.setFont('helvetica', 'bold');
        pdf.text('R$/HC', 75, y + 3.5);
        pdf.setFont('helvetica', 'normal');
        let totalCustoHC = 0;
        let countMesesHC = 0;
        meses.forEach((mesIdx, i) => {
          const v = sub.custo_hc?.[mesIdx] ?? 0;
          if (v > 0) { totalCustoHC += v; countMesesHC++; }
          pdf.setTextColor(v > 0 ? 245 : 203, v > 0 ? 158 : 213, v > 0 ? 11 : 225);
          pdf.text(v > 0 ? _fmtPDF(v) : '-', startColX + i * colWidth, y + 3.5, { align: 'right' });
        });
        const mediaHC = countMesesHC > 0 ? totalCustoHC / countMesesHC : 0;
        pdf.setTextColor(245, 158, 11);
        pdf.setFont('helvetica', 'bold');
        pdf.text(mediaHC > 0 ? _fmtPDF(mediaHC) : '-', startColX + meses.length * colWidth, y + 3.5, { align: 'right' });
        y += 5;
        y += 1;
      });

      // ── Totais gerais ───────────────────────────────────────────────
      if (y > 180) { pdf.addPage(); y = 15; }
      y += 3;

      let totalProjGeral = 0;
      pdf.setFillColor(30, 41, 59);
      pdf.rect(0, y, 297, 7, 'F');
      pdf.setTextColor(255, 255, 255);
      pdf.setFontSize(7.5);
      pdf.setFont('helvetica', 'bold');
      pdf.text('CUSTO TOTAL', 14, y + 5);
      pdf.text('PROJ', 75, y + 5);
      meses.forEach((mesIdx, i) => {
        const v = ct.projetado[mesIdx] || 0;
        totalProjGeral += v;
        pdf.text(_fmtPDF(v), startColX + i * colWidth, y + 5, { align: 'right' });
      });
      pdf.text(_fmtPDF(totalProjGeral), startColX + meses.length * colWidth, y + 5, { align: 'right' });
      y += 7;

      let totalRealGeral = 0;
      pdf.setFillColor(15, 23, 42);
      pdf.rect(0, y, 297, 7, 'F');
      pdf.setTextColor(16, 185, 129);
      pdf.setFont('helvetica', 'bold');
      pdf.text('REAL', 75, y + 5);
      meses.forEach((mesIdx, i) => {
        const v = realSomado[mesIdx] || 0;
        totalRealGeral += v;
        pdf.text(_fmtPDF(v), startColX + i * colWidth, y + 5, { align: 'right' });
      });
      pdf.text(_fmtPDF(totalRealGeral), startColX + meses.length * colWidth, y + 5, { align: 'right' });
      y += 7;

      pdf.setFillColor(20, 30, 50);
      pdf.rect(0, y, 297, 7, 'F');
      const deltaGeral = totalProjGeral - totalRealGeral;
      const corDeltaG  = deltaGeral >= 0 ? [16, 185, 129] : [239, 68, 68];
      pdf.setTextColor(...corDeltaG);
      pdf.setFont('helvetica', 'bold');
      pdf.text('D', 75, y + 5);
      pdf.text(_fmtPDF(deltaGeral, true), startColX + meses.length * colWidth, y + 5, { align: 'right' });
      y += 7;

      // ── Rodapé ──────────────────────────────────────────────────────
      const totalPages = pdf.internal.getNumberOfPages();
      for (let p = 1; p <= totalPages; p++) {
        pdf.setPage(p);
        pdf.setFillColor(248, 250, 252);
        pdf.rect(0, 200, 297, 10, 'F');
        pdf.setFontSize(7);
        pdf.setTextColor(148, 163, 184);
        pdf.setFont('helvetica', 'normal');
        pdf.text(`SST Forecast  |  ${dados.cad}  |  ${dataHoje}`, 14, 206);
        pdf.text(`Pagina ${p} de ${totalPages}`, 283, 206, { align: 'right' });
      }

      pdf.save(`Reporte_${dados.cad}_${new Date().toISOString().slice(0, 10)}.pdf`);
      toast(`✅ PDF de ${dados.cad} gerado com sucesso!`, 'success');

    } catch (e) {
      console.error('[REPORTE PDF]', e);
      toast('❌ Erro ao gerar PDF: ' + e.message, 'error');
    } finally {
      if (btn && original) {
        btn.disabled = false;
        btn.innerHTML = original;
        if (typeof lucide !== 'undefined') lucide.createIcons();
      }
    }
  }

  // ═══════════════════════════════════════════════════════════════════════
  // COMPARADOR DE MESES
  // ═══════════════════════════════════════════════════════════════════════

  let mesesSelecionados = [];
  let chartComparador = null;

  const CORES_MESES = [
    '#2563EB', '#10b981', '#f59e0b', '#ef4444',
    '#8b5cf6', '#06b6d4', '#f97316', '#84cc16',
    '#ec4899', '#14b8a6', '#6366f1', '#a855f7'
  ];

  function abrirComparador() {
    if (!dados) { toast('⚠️ Selecione um CAD primeiro', 'warn'); return; }
    mesesSelecionados = [];
    $('comparador-title').textContent = `Comparar Meses — ${dados.cad}`;
    $('comparador-subtitle').textContent = `${dados.cad} · Selecione os meses que deseja comparar`;
    _renderComparadorPills();
    _atualizarEstadoComparador();
    $('comparador-result').classList.add('hidden');
    $('comparador-empty').classList.remove('hidden');
    $('comparador-modal').classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function fecharComparador() {
    $('comparador-modal').classList.add('hidden');
    if (chartComparador) { chartComparador.destroy(); chartComparador = null; }
    mesesSelecionados = [];
  }

  function _renderComparadorPills() {
    const container = $('comparador-pills');
    container.innerHTML = MESES.map((mes, i) => `
      <button
        data-mes="${i}"
        onclick="window.ReporteCustos.toggleMesComparador(${i})"
        class="comp-pill"
        title="${mes}"
      >
        ${mes}
      </button>
    `).join('');
  }

  function toggleMesComparador(idx) {
    const pos = mesesSelecionados.indexOf(idx);
    if (pos === -1) {
      mesesSelecionados.push(idx);
      mesesSelecionados.sort((a, b) => a - b);
    } else {
      mesesSelecionados.splice(pos, 1);
    }
    document.querySelectorAll('#comparador-pills .comp-pill').forEach(btn => {
      const m = parseInt(btn.dataset.mes);
      btn.classList.toggle('selected', mesesSelecionados.includes(m));
    });
    _atualizarEstadoComparador();
  }

  function limparMesesComparador() {
    mesesSelecionados = [];
    document.querySelectorAll('#comparador-pills .comp-pill').forEach(btn => {
      btn.classList.remove('selected');
    });
    _atualizarEstadoComparador();
    $('comparador-result').classList.add('hidden');
    $('comparador-empty').classList.remove('hidden');
  }

  function _atualizarEstadoComparador() {
    const n = mesesSelecionados.length;
    $('comparador-count').textContent = `${n} ${n === 1 ? 'mês selecionado' : 'meses selecionados'}`;
    const btn = $('btn-renderizar-comparador');
    btn.disabled = n < 2;
  }

  function renderizarComparador() {
    if (mesesSelecionados.length < 2) {
      toast('⚠️ Selecione ao menos 2 meses', 'warn');
      return;
    }
    $('comparador-empty').classList.add('hidden');
    $('comparador-result').classList.remove('hidden');
    _renderComparadorKPIs();
    _renderComparadorChart();
    _renderComparadorTabela();
    if (typeof lucide !== 'undefined') lucide.createIcons();
  }

  function _renderComparadorKPIs() {
    const ct = dados.custo_total;
    const hc = dados.hc;
    const n  = mesesSelecionados.length;
    const cols = Math.min(n, 4);
    const grid = $('comparador-kpis');
    grid.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;

    grid.innerHTML = mesesSelecionados.map((i, idx) => {
      const cor   = CORES_MESES[i];
      const proj  = ct.projetado[i] || 0;
      const real  = realSomado[i]      || 0;
      const delta = proj - real;
      const hcVal = hc.real[i] || 0;
      const cHC   = hcVal > 0 ? real / hcVal : null;
      const pct   = proj > 0 ? ((delta / proj) * 100).toFixed(1) : '—';
      const clsDelta = delta > 0 ? 'text-emerald-500 dark:text-emerald-400'
                     : delta < 0 ? 'text-red-500 dark:text-red-400'
                     : 'text-slate-400';
      return `
        <div class="glass-card rounded-2xl p-4 border-t-4" style="border-top-color:${cor}">
          <div class="flex items-center justify-between mb-3">
            <span class="text-base font-black" style="color:${cor}">${MESES[i]}</span>
            <span class="text-[9px] font-bold px-2 py-0.5 rounded-full text-white" style="background:${cor}">#${idx + 1}</span>
          </div>
          <div class="space-y-2">
            <div class="flex justify-between items-center">
              <span class="text-[9px] font-bold uppercase text-slate-500 dark:text-slate-400">Projetado</span>
              <span class="text-xs font-black text-slate-700 dark:text-slate-200">${fmtBR(proj)}</span>
            </div>
            <div class="flex justify-between items-center">
              <span class="text-[9px] font-bold uppercase text-slate-500 dark:text-slate-400">Realizado</span>
              <span class="text-xs font-black text-slate-700 dark:text-slate-200">${fmtBR(real)}</span>
            </div>
            <div class="flex justify-between items-center border-t border-slate-100 dark:border-slate-800 pt-2">
              <span class="text-[9px] font-bold uppercase text-slate-500 dark:text-slate-400">Delta</span>
              <span class="text-xs font-black ${clsDelta}">${delta >= 0 ? '+' : ''}${fmtBR(delta)} <span class="text-[9px] opacity-70">(${pct}%)</span></span>
            </div>
            <div class="flex justify-between items-center">
              <span class="text-[9px] font-bold uppercase text-slate-500 dark:text-slate-400">R$/HC</span>
              <span class="text-xs font-bold text-orange-500 dark:text-orange-400">${cHC ? fmtBR(cHC) : '—'}</span>
            </div>
          </div>
        </div>
      `;
    }).join('');
  }

  function _renderComparadorChart() {
    const ctx = $('chart-comparador')?.getContext('2d');
    if (!ctx) return;
    if (chartComparador) { chartComparador.destroy(); chartComparador = null; }

    const isDark    = document.documentElement.classList.contains('dark');
    const ct        = dados.custo_total;
    const showProj  = $('comp-show-proj')?.checked  ?? true;
    const showReal  = $('comp-show-real')?.checked  ?? true;
    const showDelta = $('comp-show-delta')?.checked ?? false;

    const labels   = mesesSelecionados.map(i => MESES[i]);
    const datasets = [];

    if (showProj) {
      datasets.push({
        label: 'Projetado',
        data: mesesSelecionados.map(i => ct.projetado[i] || 0),
        backgroundColor: 'rgba(52,131,250,0.75)',
        borderColor: '#2563EB',
        borderWidth: 2,
        borderRadius: 8,
        hoverBackgroundColor: 'rgba(52,131,250,0.9)'
      });
    }
    if (showReal) {
      datasets.push({
        label: 'Realizado',
        data: mesesSelecionados.map(i => realSomado[i] || 0),
        backgroundColor: 'rgba(16,185,129,0.75)',
        borderColor: '#10b981',
        borderWidth: 2,
        borderRadius: 8,
        hoverBackgroundColor: 'rgba(16,185,129,0.9)'
      });
    }
    if (showDelta) {
      datasets.push({
        label: 'Delta',
        data: mesesSelecionados.map(i => (ct.projetado[i] || 0) - (realSomado[i] || 0)),
        backgroundColor: mesesSelecionados.map(i => {
          const d = (ct.projetado[i] || 0) - (realSomado[i] || 0);
          return d >= 0 ? 'rgba(16,185,129,0.7)' : 'rgba(239,68,68,0.7)';
        }),
        borderColor: mesesSelecionados.map(i => {
          const d = (ct.projetado[i] || 0) - (realSomado[i] || 0);
          return d >= 0 ? '#10b981' : '#ef4444';
        }),
        borderWidth: 2,
        borderRadius: 8
      });
    }

    chartComparador = new Chart(ctx, {
      type: 'bar',
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            position: 'top',
            labels: {
              color: isDark ? '#94a3b8' : '#64748b',
              font: { size: 11, weight: 'bold' },
              usePointStyle: true,
              pointStyle: 'circle',
              padding: 15
            }
          },
          tooltip: {
            backgroundColor: 'rgba(15,23,42,0.95)',
            padding: 14,
            cornerRadius: 12,
            titleFont: { size: 12, weight: 'bold' },
            bodyFont: { size: 11 },
            callbacks: {
              title: items => `📅 ${items[0].label}`,
              label: ctx => {
                const v    = ctx.raw;
                const proj = ct.projetado[mesesSelecionados[ctx.dataIndex]] || 0;
                const real = realSomado[mesesSelecionados[ctx.dataIndex]]      || 0;
                const pct  = proj > 0 ? (((proj - real) / proj) * 100).toFixed(1) : '—';
                return ctx.dataset.label === 'Delta'
                  ? ` Delta: ${fmtBR(v)}`
                  : ` ${ctx.dataset.label}: ${fmtBR(v)}  (${pct}% var)`;
              }
            }
          }
        },
        scales: {
          y: {
            beginAtZero: true,
            grid:  { color: isDark ? 'rgba(51,65,85,0.3)' : 'rgba(0,0,0,0.05)', drawBorder: false },
            ticks: { color: isDark ? '#64748b' : '#94a3b8', font: { size: 11 }, callback: v => 'R$ ' + (v / 1000).toFixed(0) + 'k' },
            border: { display: false }
          },
          x: {
            grid:  { display: false },
            ticks: { color: isDark ? '#64748b' : '#94a3b8', font: { weight: 'bold', size: 11 } },
            border: { display: false }
          }
        },
        animation: { duration: 700, easing: 'easeInOutCubic' }
      }
    });
  }

  function _renderComparadorTabela() {
    const showProj  = $('comp-tab-proj')?.checked  ?? true;
    const showReal  = $('comp-tab-real')?.checked  ?? true;
    const showDelta = $('comp-tab-delta')?.checked ?? false;
    const hc        = dados.hc;

    let th = `<tr>
      <th class="px-4 py-3 text-left text-[10px] font-bold uppercase tracking-wider text-slate-600 dark:text-slate-400 sticky left-0 bg-slate-50 dark:bg-slate-800/70 z-10 border-r border-slate-200 dark:border-slate-700 min-w-[160px]">Subcategoria</th>
      <th class="px-2 py-3 text-center text-[10px] font-bold uppercase text-slate-600 dark:text-slate-400 min-w-[50px]">Tipo</th>`;
    mesesSelecionados.forEach(i => {
      const cor = CORES_MESES[i];
      th += `<th class="px-3 py-3 text-right text-[10px] font-bold uppercase min-w-[100px]" style="color:${cor}">${MESES[i]}</th>`;
    });
    th += `<th class="px-4 py-3 text-right text-[10px] font-bold uppercase text-slate-600 dark:text-slate-400 min-w-[110px] bg-slate-100 dark:bg-slate-900/50">MELHOR MÊS</th></tr>`;
    $('comparador-thead').innerHTML = th;

    const ct = dados.custo_total;

    const _badgeTipo = (tipo) => {
      const cfgs = {
        proj:  { bg: 'from-blue-100 to-indigo-100 dark:from-blue-900/40 dark:to-indigo-900/40', text: 'text-blue-700 dark:text-blue-300', border: 'border-blue-200 dark:border-blue-800/40', label: 'PROJ' },
        real:  { bg: 'from-emerald-100 to-teal-100 dark:from-emerald-900/40 dark:to-teal-900/40', text: 'text-emerald-700 dark:text-emerald-300', border: 'border-emerald-200 dark:border-emerald-800/40', label: 'REAL' },
        delta: { bg: 'bg-slate-200 dark:bg-slate-700', text: 'text-slate-600 dark:text-slate-400', border: 'border-slate-300 dark:border-slate-600', label: 'Δ' }
      };
      const c = cfgs[tipo];
      if (tipo === 'delta') return `<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[9px] font-bold ${c.bg} ${c.text} border ${c.border}">${c.label}</span>`;
      return `<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[9px] font-bold bg-gradient-to-r ${c.bg} ${c.text} border ${c.border}">${c.label}</span>`;
    };

    let html = '';

    // Linha CUSTO TOTAL
    html += `<tr class="bg-gradient-to-r from-slate-800 to-slate-900 dark:from-slate-900 dark:to-slate-950 text-white border-t-4 border-slate-600">
      <td colspan="${mesesSelecionados.length + 3}" class="px-4 py-2 text-xs font-black uppercase tracking-wider text-slate-300 sticky left-0 bg-slate-800 dark:bg-slate-900">
        <span class="flex items-center gap-2"><i data-lucide="sigma" class="w-3.5 h-3.5"></i>CUSTO TOTAL DO MÊS</span>
      </td>
    </tr>`;

    if (showProj) {
      const vals    = mesesSelecionados.map(i => ct.projetado[i] || 0);
      const best    = Math.min(...vals);
      const bestMes = MESES[mesesSelecionados[vals.indexOf(best)]];
      html += `<tr class="border-b border-slate-800 bg-slate-800/80 text-slate-200">
        <td class="px-4 py-2 text-[11px] font-semibold sticky left-0 bg-slate-800 border-r border-slate-700"></td>
        <td class="px-2 py-2 text-center">${_badgeTipo('proj')}</td>
        ${mesesSelecionados.map((i, idx) => `<td class="px-3 py-2 text-right text-[11px] font-mono font-semibold">${fmtBR(vals[idx])}</td>`).join('')}
        <td class="px-4 py-2 text-right text-[10px] font-bold text-blue-400 bg-slate-900/50">${bestMes}</td>
      </tr>`;
    }
    if (showReal) {
      const vals    = mesesSelecionados.map(i => realSomado[i] || 0);
      const best    = Math.min(...vals);
      const bestMes = MESES[mesesSelecionados[vals.indexOf(best)]];
      html += `<tr class="border-b border-slate-700 bg-slate-700/80 text-slate-200">
        <td class="px-4 py-2 sticky left-0 bg-slate-700 border-r border-slate-600"></td>
        <td class="px-2 py-2 text-center">${_badgeTipo('real')}</td>
        ${mesesSelecionados.map((i, idx) => `<td class="px-3 py-2 text-right text-[11px] font-mono font-bold">${fmtBR(vals[idx])}</td>`).join('')}
        <td class="px-4 py-2 text-right text-[10px] font-bold text-emerald-400 bg-slate-900/50">${bestMes}</td>
      </tr>`;
    }
    if (showDelta) {
      const vals    = mesesSelecionados.map(i => (ct.projetado[i] || 0) - (realSomado[i] || 0));
      const best    = Math.max(...vals);
      const bestMes = MESES[mesesSelecionados[vals.indexOf(best)]];
      html += `<tr class="border-b-2 border-slate-600 bg-slate-900/60 text-slate-300">
        <td class="px-4 py-1.5 sticky left-0 bg-slate-900/60 border-r border-slate-700"></td>
        <td class="px-2 py-1.5 text-center">${_badgeTipo('delta')}</td>
        ${vals.map(d => `<td class="px-3 py-1.5 text-right text-[10px] font-mono font-bold ${d > 0 ? 'text-emerald-400' : d < 0 ? 'text-red-400' : 'text-slate-500'}">${d !== 0 ? (d > 0 ? '+' : '') + fmtBR(d) : '—'}</td>`).join('')}
        <td class="px-4 py-1.5 text-right text-[10px] font-bold text-amber-400 bg-slate-900/80">${bestMes}</td>
      </tr>`;
    }

    // Subcategorias por área
    Object.values(dados.areas).forEach(area => {
      html += `<tr class="bg-gradient-to-r from-blue-50 to-indigo-50 dark:from-blue-900/20 dark:to-indigo-900/20 border-t-2 border-blue-200 dark:border-blue-800/40">
        <td colspan="${mesesSelecionados.length + 3}" class="px-4 py-2.5 text-xs font-black text-blue-800 dark:text-blue-300 uppercase tracking-wider sticky left-0 bg-gradient-to-r from-blue-50 to-indigo-50 dark:from-blue-900/20 dark:to-indigo-900/20 flex items-center gap-2">
          <span class="w-1 h-4 rounded-full bg-blue-600"></span>
          ${area.nome}
          <span class="ml-auto px-2 py-0.5 rounded-full bg-blue-200 dark:bg-blue-800 text-blue-800 dark:text-blue-200 text-[9px] font-bold">${area.subcategorias.length} itens</span>
        </td>
      </tr>`;

      area.subcategorias.forEach(sub => {
        if (showProj) {
          const vals    = mesesSelecionados.map(i => sub.projetado[i] || 0);
          const valsPos = vals.filter(v => v > 0);
          const best    = valsPos.length ? Math.min(...valsPos) : null;
          const bestIdx = best !== null ? vals.indexOf(best) : -1;
          const bestMes = bestIdx >= 0 ? MESES[mesesSelecionados[bestIdx]] : '—';
          html += `<tr class="border-b border-slate-100 dark:border-slate-800/40 hover:bg-slate-50/50 dark:hover:bg-slate-800/30">
            <td class="px-4 py-2 text-[11px] font-semibold text-slate-700 dark:text-slate-300 sticky left-0 bg-white dark:bg-slate-900 border-r border-slate-100 dark:border-slate-800">${sub.nome}</td>
            <td class="px-2 py-2 text-center">${_badgeTipo('proj')}</td>
            ${vals.map((v, idx) => {
              const isMin = v === best && v > 0;
              return `<td class="px-3 py-2 text-right text-[11px] font-mono text-slate-600 dark:text-slate-400 ${isMin ? 'font-bold' : ''}">${fmtBR(v)}</td>`;
            }).join('')}
            <td class="px-4 py-2 text-right text-[10px] font-semibold text-blue-500 bg-slate-50 dark:bg-slate-900/50">${bestMes}</td>
          </tr>`;
        }

        if (showReal) {
          const vals    = mesesSelecionados.map(i => sub.realizado[i] || 0);
          const valsPos = vals.filter(v => v > 0);
          const best    = valsPos.length ? Math.min(...valsPos) : null;
          const bestIdx = best !== null ? vals.indexOf(best) : -1;
          const bestMes = bestIdx >= 0 ? MESES[mesesSelecionados[bestIdx]] : '—';
          html += `<tr class="border-b border-slate-100 dark:border-slate-800/40 hover:bg-slate-50/50 dark:hover:bg-slate-800/30">
            <td class="px-4 py-2 text-[11px] font-semibold text-slate-500 dark:text-slate-400 sticky left-0 bg-white dark:bg-slate-900 border-r border-slate-100 dark:border-slate-800"></td>
            <td class="px-2 py-2 text-center">${_badgeTipo('real')}</td>
            ${vals.map((v, idx) => {
              const isMin = v === best && v > 0;
              return `<td class="px-3 py-2 text-right text-[11px] font-mono font-semibold text-slate-800 dark:text-slate-200 ${isMin ? 'bg-emerald-50/60 dark:bg-emerald-900/10' : ''}">${fmtBR(v)}</td>`;
            }).join('')}
            <td class="px-4 py-2 text-right text-[10px] font-semibold text-emerald-500 bg-slate-50 dark:bg-slate-900/50">${bestMes}</td>
          </tr>`;
        }

        if (showDelta) {
          const vals = mesesSelecionados.map(i => {
            const p = sub.projetado[i] || 0;
            const r = sub.realizado[i] || 0;
            return p > 0 || r > 0 ? p - r : null;
          });
          html += `<tr class="border-b-2 border-slate-200 dark:border-slate-700 bg-slate-50/40 dark:bg-slate-800/20">
            <td class="px-4 py-1.5 sticky left-0 bg-slate-50/40 dark:bg-slate-800/20 border-r border-slate-100 dark:border-slate-800"></td>
            <td class="px-2 py-1.5 text-center">${_badgeTipo('delta')}</td>
            ${vals.map(d => {
              if (d === null) return `<td class="px-3 py-1.5 text-right text-[10px] text-slate-300 dark:text-slate-600">—</td>`;
              return `<td class="px-3 py-1.5 text-right text-[10px] font-mono font-bold ${d > 0 ? 'delta-positive' : d < 0 ? 'delta-negative' : 'text-slate-400'}">${d !== 0 ? (d > 0 ? '+' : '') + fmtBR(d) : '—'}</td>`;
            }).join('')}
            <td class="px-4 py-1.5 bg-slate-100 dark:bg-slate-900/50"></td>
          </tr>`;
        }
      });
    });

    $('comparador-tbody').innerHTML = html;
  }

  // ═══════════════════════════════════════════════════════════════════════
  // API PÚBLICA
  // ═══════════════════════════════════════════════════════════════════════

  window.ReporteCustos = {
    carregarAgregadoDireto,
    carregarAgregado,
    editar,
    editarHC,
    editarVolume,
    fecharModal,
    salvarEdicao,
    exportarCSV,
    exportarPDF,
    filtrarArea,
    aplicarFiltros,
    abrirDrilldownMes,
    abrirDrilldownMetrica,
    fecharDrilldown,
    exportarDrilldown,
    toggleExportMenu,
    abrirComparador,
    fecharComparador,
    toggleMesComparador,
    limparMesesComparador,
    renderizarComparador
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

})();