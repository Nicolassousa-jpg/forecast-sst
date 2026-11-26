/* Validador · cockpit
   Cockpit nacional: KPIs, gráficos e mapa de calor.
   Parte 5 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ==========================================
// DADOS FILTRADOS + COCKPIT
// ==========================================
function obterDadosCockpit() {
    let dados = state.allForecastData;
    const f   = state.filters;
        if (f.cluster && f.cluster !== 'ALL') {
        if (f.cluster === '__SEM_CLUSTER__') {
            dados = dados.filter(r => !r['CLUSTER_SST'] || String(r['CLUSTER_SST']).trim() === '');
        } else {
            dados = dados.filter(r => String(r['CLUSTER_SST'] || '').trim() === f.cluster);
        }
    }
    if (f.cads.length > 0)          dados = dados.filter(r => f.cads.includes(String(r['CAD'] || '').trim()));
    if (f.categorias.length > 0)    dados = dados.filter(r => f.categorias.includes(String(r['CATEGORIA'] || '').trim()));
    if (f.subcategorias.length > 0) dados = dados.filter(r => f.subcategorias.includes(String(r['SUB CATEGORIA'] || '').trim()));
    if (f.contas.length > 0) {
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
    return dados;
}

function obterMesesFiltrados() {
    const meses = state.colunasMeses;
    if (!meses.length) return [];
    return meses.slice(state.filters.mesStart, state.filters.mesEnd + 1);
}

function renderCockpit() {
    const dados = obterDadosCockpit();
    const meses = obterMesesFiltrados();


    renderCockpitKPIs(dados, meses);
    renderCockpitTrendChart(dados);
    renderCockpitCategoryChart(dados, meses);
    // renderCockpitHeatmap(dados, meses);    // heatmap interativo v2 — DESABILITADO TEMPORARIAMENTE
    renderCockpitClusterChart();              // tabela detalhada
    safeRenderIcons();
}

function _renderKPIProjetado(dados) {
    const cadsAtivos = new Set(dados.map(r => String(r['CAD'] || '').trim()).filter(Boolean));
    let total = 0;
    Object.entries(window._projetadoPorCad || {}).forEach(([cad, val]) => {
        if (cadsAtivos.has(cad)) total += val;
    });
    setText('cockpit-kpi-projetado-reporte', formatCurrency(total));
}

function renderCockpitKPIs(dados, meses) {
    const ehSap = state.viewType === 'sap';

    if (ehSap) {
        // KPI1=Total SAP (Real+Projetado), KPI2=SAP Realizado, KPI3=SAP Projetado, KPI4=Delta Forecast x SAP Projetado
        let totalSapReal = 0, totalSapProj = 0, totalForecast = 0;
        dados.forEach(row => {
            const tipo = row._tipo || '';
            meses.forEach(mes => {
                const v = parseValorSeguro(row[mes]) || 0;
                if (tipo === 'SAP')        totalSapReal  += v;
                if (tipo === 'A_REALIZAR') totalSapProj  += v;
                if (tipo === 'Forecast')   totalForecast += v;
            });
        });
        const totalSap   = totalSapReal + totalSapProj;
        const delta      = totalSapProj - totalForecast;
        const cadsUnicos = new Set(dados.map(r => String(r['CAD'] || '').trim())).size;

        setText('cockpit-kpi-total',     formatCurrency(totalSap));
        setText('cockpit-kpi-realizado', formatCurrency(totalSapReal));
        setText('cockpit-kpi-projetado', formatCurrency(totalSapProj));
        const deltaPct   = totalForecast > 0 ? ((delta / totalForecast) * 100) : 0;
        const deltaSinal = deltaPct >= 0 ? '+' : '';
        setText('cockpit-kpi-linhas', formatCurrency(delta));
        // Injeta badge de % logo abaixo do valor
        const _elDeltaKpi = document.getElementById('cockpit-kpi-linhas');
        if (_elDeltaKpi) {
            let _badge = document.getElementById('cockpit-kpi-linhas-pct');
            if (!_badge) {
                _badge = document.createElement('span');
                _badge.id = 'cockpit-kpi-linhas-pct';
                _badge.className = 'block text-[11px] font-bold mt-0.5';
                _elDeltaKpi.parentNode.insertBefore(_badge, _elDeltaKpi.nextSibling);
            }
            const _dentro = Math.abs(deltaPct) <= 3;
            _badge.className = 'block text-[11px] font-bold mt-0.5 ' + (_dentro ? 'text-emerald-500' : 'text-red-500');
            _badge.textContent = deltaSinal + deltaPct.toFixed(1) + '%';
        }
        setText('cockpit-kpi-cads',      String(cadsUnicos));

        // Labels dinamicos SAP
        const _elTotalLabel     = document.getElementById('kpi-label-total');
        const _elPassadoLabel   = document.getElementById('kpi-label-passado');
        const _elPassadoSub     = document.getElementById('kpi-sub-passado');
        const _elProjetadoLabel = document.getElementById('cockpit-kpi-projetado-label');
        const _elProjetadoSub   = document.getElementById('kpi-sub-futuro');
        const _elLinhasLabel    = document.getElementById('kpi-label-registros');
        const _elLinhasSub      = document.getElementById('kpi-sub-registros');
        if (_elTotalLabel)     _elTotalLabel.textContent     = 'BUDGET';
        if (_elPassadoLabel)   _elPassadoLabel.textContent   = 'SAP REALIZADO';
        if (_elPassadoSub)     _elPassadoSub.textContent     = '';
        if (_elProjetadoLabel) _elProjetadoLabel.textContent = 'PROJETADO SAP';
        if (_elProjetadoSub)   _elProjetadoSub.textContent   = '';
        if (_elLinhasLabel)    _elLinhasLabel.textContent    = 'FORECAST × SAP PROJ';
        if (_elLinhasSub)      _elLinhasSub.textContent      = '';
        const _elForecastLabel = document.getElementById('kpi-label-forecast-sap');
        const _elForecastSub2  = document.getElementById('kpi-sub-forecast-sap');
        if (_elForecastLabel) _elForecastLabel.textContent = 'FORECAST';
        if (_elForecastSub2)  _elForecastSub2.textContent  = '';
        const _elTotalSub = document.getElementById('cockpit-kpi-total-label');
        if (_elTotalSub) _elTotalSub.textContent = '';

        // Exibe card Forecast e popula valor
        const _forecastWrap = document.getElementById('cockpit-kpi-forecast-wrap');
        if (_forecastWrap) _forecastWrap.classList.remove('hidden');
        setText('cockpit-kpi-forecast-sap', formatCurrency(totalForecast));
        const _elForecastSub = document.getElementById('kpi-sub-forecast-sap');
        if (_elForecastSub) _elForecastSub.textContent = 'Total previsto';

        // Colorir KPI Projetado (SAP Proj)
        const elProj = document.getElementById('cockpit-kpi-projetado');
        if (elProj) {
            elProj.classList.remove('text-emerald-600','text-red-500','text-slate-800',
                                    'dark:text-emerald-400','dark:text-red-400','dark:text-white');
            elProj.classList.add('text-slate-800','dark:text-white');
        }

        // Colorir KPI Delta (Registros) — regra +-3%
        const elDelta = document.getElementById('cockpit-kpi-linhas');
        if (elDelta) {
            elDelta.classList.remove('text-emerald-600','text-red-500','text-slate-800',
                                     'dark:text-emerald-400','dark:text-red-400','dark:text-white');
            const pct = totalForecast > 0 ? ((delta / totalForecast) * 100) : 0;
            const dentro = Math.abs(pct) <= 3;
            if (dentro) {
                elDelta.classList.add('text-emerald-600','dark:text-emerald-400');
            } else {
                elDelta.classList.add('text-red-500','dark:text-red-400');
            }
        }
        return;
    }

    // Esconde card Forecast SAP nas outras views
    const _fWrap = document.getElementById('cockpit-kpi-forecast-wrap');
    if (_fWrap) _fWrap.classList.add('hidden');

    // Reseta card Registros (labels e badge do SAP)
    const _lblReg = document.getElementById('kpi-label-registros');
    if (_lblReg) _lblReg.textContent = 'REGISTROS';
    const _subReg = document.getElementById('kpi-sub-registros');
    if (_subReg) _subReg.textContent = 'Linhas no dataset';
    const _badgeReg = document.getElementById('cockpit-kpi-linhas-pct');
    if (_badgeReg) _badgeReg.textContent = '';
    const _elLin = document.getElementById('cockpit-kpi-linhas');
    if (_elLin) {
        _elLin.classList.remove('text-emerald-600','text-red-500','dark:text-emerald-400','dark:text-red-400');
        _elLin.classList.add('text-slate-700','dark:text-slate-200');
    }

    // ── Views normais (Forecast, Orçamento, Realizado) ──
    // Na view forecast, usa Realizado YTD real (dados reais, não forecast)
    if (state.viewType === 'forecast' && window._realizadoYTD !== null && window._realizadoYTD !== undefined) {
        let totalForecast = 0;
        dados.forEach(row => {
            meses.forEach(mes => { totalForecast += parseValorSeguro(row[mes]) || 0; });
        });
        const cadsUnicos = new Set(dados.map(r => String(r['CAD'] || '').trim())).size;
        setText('cockpit-kpi-total',     formatCurrency(totalForecast));
        setText('cockpit-kpi-realizado', formatCurrency(window._realizadoYTD));
        setText('cockpit-kpi-projetado', formatCurrency(totalForecast));
        setText('cockpit-kpi-linhas',    String(dados.length));
        setText('cockpit-kpi-cads',      String(cadsUnicos));
        const elDelta = document.getElementById('cockpit-kpi-projetado');
        if (elDelta) {
            elDelta.classList.remove('text-emerald-600','text-red-500','dark:text-emerald-400','dark:text-red-400');
            elDelta.classList.add('text-slate-800','dark:text-white');
        }
        return;
    }
    let totalFiltrado = 0, totalPassado = 0, totalFuturo = 0;
    const _MESES_ANO = ['JAN','FEV','MAR','ABR','MAI','JUN','JUL','AGO','SET','OUT','NOV','DEZ'];
    // Usa mês de corte da planilha se disponível, senão usa mês atual do sistema
    const _mesCortaNome = (window._mesCortaRealizado && _MESES_ANO.includes(window._mesCortaRealizado))
        ? window._mesCortaRealizado
        : _MESES_ANO[new Date().getMonth()];
    // Índice do mês de corte DENTRO de colunasMeses (não no ano todo)
    const mesAtualIdx = state.colunasMeses.indexOf(_mesCortaNome);
    dados.forEach(row => {
        meses.forEach(mes => {
            const v   = parseValorSeguro(row[mes]) || 0;
            totalFiltrado += v;
            const idx = state.colunasMeses.indexOf(mes);
            if (idx < mesAtualIdx) totalPassado += v;
            else totalFuturo += v;
        });
    });
    const cadsUnicos = new Set(dados.map(r => String(r['CAD'] || '').trim())).size;
    setText('cockpit-kpi-total',     formatCurrency(totalFiltrado));
    setText('cockpit-kpi-realizado', formatCurrency(totalPassado));
    setText('cockpit-kpi-projetado', formatCurrency(totalFuturo));
    setText('cockpit-kpi-linhas',    String(dados.length));
    setText('cockpit-kpi-cads',      String(cadsUnicos));

    // Labels dinâmicos por view
    const _elTotalLabel     = document.getElementById('cockpit-kpi-total-label');
    const _elProjetadoLabel = document.getElementById('cockpit-kpi-projetado-label');
    const _elProjetadoSub   = document.getElementById('cockpit-kpi-projetado-sub');
    const _elReporteWrap    = document.getElementById('cockpit-kpi-projetado-reporte-wrap');

    if (state.viewType === 'orcamento') {
        if (_elTotalLabel)     _elTotalLabel.textContent     = 'BUDGET';
        if (_elProjetadoLabel) _elProjetadoLabel.textContent = 'PROJETADO (FUTURO)';
        if (_elProjetadoSub)   _elProjetadoSub.textContent   = 'Meses restantes';
        if (_elReporteWrap)    _elReporteWrap.classList.remove('hidden');
    } else {
        if (_elTotalLabel)     _elTotalLabel.textContent     = 'TOTAL FILTRADO';
        if (_elProjetadoLabel) _elProjetadoLabel.textContent = 'PROJETADO';
        if (_elProjetadoSub)   _elProjetadoSub.textContent   = 'A executar';
        if (_elReporteWrap)    _elReporteWrap.classList.add('hidden');
    }

    // Limpa cor do delta ao sair da view SAP
    const elDelta = document.getElementById('cockpit-kpi-projetado');
    if (elDelta) {
        elDelta.classList.remove('text-emerald-600','text-red-500',
                                 'dark:text-emerald-400','dark:text-red-400');
        elDelta.classList.add('text-slate-800','dark:text-white');
    }
}

function renderCockpitTrendChart(dados) {
    if (typeof Chart === 'undefined') return;
    const canvas = document.getElementById('cockpit-trend-chart');
    if (!canvas) return;
    try {
        if (cockpitTrendChart) { try { cockpitTrendChart.destroy(); } catch (_) {} cockpitTrendChart = null; }
        const meta  = VIEW_META[state.viewType] || VIEW_META.forecast;
        const ehSap = state.viewType === 'sap';

        if (ehSap) {
            const MESES_SAP = ['JUL','AGO','SET','OUT','NOV','DEZ'];
            const agregado  = {};
            dados.forEach(r => {
                const sub  = String(r['SUB CATEGORIA'] || r._sub || '').trim();
                const tipo = r._tipo || (String(r['CATEGORIA'] || '').toUpperCase().startsWith('SAP ') ? 'SAP' : 'Forecast');
                if (!sub) return;
                if (!agregado[sub]) agregado[sub] = { Forecast: {}, SAP: {}, A_REALIZAR: {} };
                MESES_SAP.forEach(mes => {
                    const v = parseValorSeguro(r[mes]) || 0;
                    agregado[sub][tipo][mes] = (agregado[sub][tipo][mes] || 0) + v;
                });
            });

            const PALETA_SUB   = ['#2563EB','#1E2A5A','#10B981','#F59E0B','#64748B','#06B6D4'];
            const subsOrdenadas = Object.keys(agregado).sort();
            const datasets      = [];
            subsOrdenadas.forEach((sub, idx) => {
                const cor = PALETA_SUB[idx % PALETA_SUB.length];
                datasets.push({
                    label: `Forecast ${sub}`,
                    data: MESES_SAP.map(m => agregado[sub].Forecast[m] || 0),
                    borderColor: cor, backgroundColor: cor + '20', fill: false,
                    tension: 0.3, borderWidth: 2.5, pointRadius: 3, pointHoverRadius: 6,
                    pointBackgroundColor: cor, pointBorderColor: '#fff', pointBorderWidth: 1.5,
                });
                datasets.push({
                    label: `SAP ${sub}`,
                    data: MESES_SAP.map(m => agregado[sub].SAP[m] || 0),
                    borderColor: cor, backgroundColor: cor + '20', fill: false,
                    tension: 0.3, borderWidth: 2, borderDash: [8,4], pointRadius: 3, pointHoverRadius: 6,
                    pointBackgroundColor: cor, pointBorderColor: '#fff', pointBorderWidth: 1.5,
                });
            });

            cockpitTrendChart = new Chart(canvas, {
                type: 'line',
                data: { labels: MESES_SAP, datasets },
                options: {
                    responsive: true, maintainAspectRatio: false,
                    interaction: { mode: 'index', intersect: false },
                    plugins: {
                        legend: { display: true, position: 'top', align: 'end', labels: { boxWidth: 14, boxHeight: 3, padding: 8, font: { size: 10, weight: 'bold' } } },
                        tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: R$ ${(ctx.parsed.y || 0).toLocaleString('pt-BR', { maximumFractionDigits: 0 })}` } }
                    },
                    scales: { y: { ticks: { callback: (v) => 'R$ ' + Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 0 }) } } }
                }
            });
            return;
        }

        const monthlyTotals = {};
        state.colunasMeses.forEach(mes => { monthlyTotals[mes] = 0; });
        dados.forEach(row => { state.colunasMeses.forEach(mes => { monthlyTotals[mes] += parseValorSeguro(row[mes]) || 0; }); });

        const mesAtualIdx  = new Date().getMonth();
        const pointColors  = state.colunasMeses.map((_, idx) => {
            const inRange = idx >= state.filters.mesStart && idx <= state.filters.mesEnd;
            if (!inRange) return '#cbd5e1';
            return idx < mesAtualIdx ? '#94a3b8' : meta.trendColor;
        });
        const pointRadii = state.colunasMeses.map((_, idx) =>
            (idx >= state.filters.mesStart && idx <= state.filters.mesEnd) ? 6 : 3
        );

        cockpitTrendChart = new Chart(canvas, {
            type: 'line',
            data: {
                labels: state.colunasMeses,
                datasets: [{
                    label: `${meta.label} Mensal (R$)`,
                    data: Object.values(monthlyTotals),
                    borderColor: meta.trendColor, backgroundColor: `${meta.trendColor}14`,
                    fill: true, tension: 0.3, borderWidth: 3,
                    pointRadius: pointRadii, pointHoverRadius: 9,
                    pointBackgroundColor: pointColors, pointBorderColor: pointColors
                }]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: { callbacks: { label: (ctx) => 'R$ ' + Number(ctx.parsed.y).toLocaleString('pt-BR', { minimumFractionDigits: 2 }) } }
                },
                scales: { y: { ticks: { callback: (v) => 'R$ ' + Number(v).toLocaleString('pt-BR') } } }
            }
        });
    } catch (err) { console.error("Falha trend chart:", err); }
}

function renderCockpitCategoryChart(dados, meses) {
    if (typeof Chart === 'undefined') return;
    const canvas = document.getElementById('cockpit-category-chart');
    if (!canvas) return;
    try {
        const viewType = state.viewType || 'forecast';

        function _isVariavel(row) {
            const cat = String(row['CATEGORIA']    || '').trim();
            const sub = String(row['SUB CATEGORIA'] || '').trim();
            if (viewType === 'forecast') {
                return sub === 'Equipo de proteccion personal' ||
                       sub === 'Equipos de protección coletiva';
            }
            if (viewType === 'sap') {
                return cat.toUpperCase().includes('EPI');
            }
            return cat === '2. Equipo de proteccion' || cat === 'Outros 710007';
        }

        let totalFixo = 0, totalVariavel = 0;
        dados.forEach(row => {
            let rowSum = 0;
            meses.forEach(mes => rowSum += parseValorSeguro(row[mes]) || 0);
            if (_isVariavel(row)) totalVariavel += rowSum;
            else                  totalFixo     += rowSum;
        });

        const labels = ['Custo Fixo (710013)', 'Custo Variável (EPI/710007)'];
        const values = [totalFixo, totalVariavel];

        if (cockpitCategoryChart) { try { cockpitCategoryChart.destroy(); } catch (_) {} cockpitCategoryChart = null; }
        cockpitCategoryChart = new Chart(canvas, {
            type: 'doughnut',
            data: {
                labels,
                datasets: [{ data: values, backgroundColor: ['#2563EB', '#5EEAD4'], borderColor: ['#2563EB','#D97706'], borderWidth: 2 }]
            },
            options: {
                responsive: true, maintainAspectRatio: false,
                plugins: {
                    legend: { position: 'right', labels: { font: { size: 11 }, boxWidth: 14 } },
                    tooltip: { callbacks: { label: (ctx) => {
                        const total = values.reduce((a, b) => a + b, 0);
                        const pct   = total > 0 ? ((ctx.parsed / total) * 100).toFixed(1) : 0;
                        return `${ctx.label}: ${formatCurrency(ctx.parsed)} (${pct}%)`;
                    }}}
                }
            }
        });
    } catch (err) { console.error("Falha category chart:", err); }
}




// ============================================================
// HEATMAP INTERATIVO — Cockpit Nacional (v2)
// ============================================================

const _hmState = {
    eixo: 'cluster',
    filtroAtivo: null,
};

function setHeatmapEixo(eixo) {
    _hmState.eixo = eixo;
    _hmState.filtroAtivo = null;
    _atualizarBotoesHeatmap();
    renderCockpitHeatmap(obterDadosCockpit(), obterMesesFiltrados());
}

function _atualizarBotoesHeatmap() {
    ['cluster','cad','categoria'].forEach(e => {
        const btn = document.getElementById(`hm-eixo-${e}`);
        if (!btn) return;
        btn.className = btn.className
            .replace(/bg-indigo-600 text-white|bg-white dark:bg-slate-800 text-slate-500/g, '')
            .trim();
        btn.className += e === _hmState.eixo
            ? ' bg-indigo-600 text-white'
            : ' bg-white dark:bg-slate-800 text-slate-500';
    });
    const btnLimpar = document.getElementById('hm-btn-limpar');
    if (btnLimpar) btnLimpar.classList.toggle('hidden', !_hmState.filtroAtivo);
}

function _hmGetColor(ratio) {
    if (ratio === 0) return { bg: '#f1f5f9', text: '#94a3b8' };
    const r = Math.pow(ratio, 0.5);
    const stops = [
        [219, 234, 254],
        [254, 215, 170],
        [251, 146,  60],
        [239,  68,  68],
    ];
    const seg = r * (stops.length - 1);
    const idx = Math.min(Math.floor(seg), stops.length - 2);
    const t   = seg - idx;
    const [r1,g1,b1] = stops[idx];
    const [r2,g2,b2] = stops[idx + 1];
    const rv = Math.round(r1 + (r2-r1)*t);
    const gv = Math.round(g1 + (g2-g1)*t);
    const bv = Math.round(b1 + (b2-b1)*t);
    const brightness = (rv*299 + gv*587 + bv*114) / 1000;
    return {
        bg:   `rgb(${rv},${gv},${bv})`,
        text: brightness > 140 ? '#1e293b' : '#ffffff',
    };
}

function _hmFmtValor(v) {
    if (!v || v === 0) return '—';
    return 'R$ ' + Math.round(v).toLocaleString('pt-BR');
}

function filtrarPorHeatmap(valor) {
    const eixo = _hmState.eixo;
    if (_hmState.filtroAtivo === valor) {
        limparFiltroHeatmap();
        return;
    }
    _hmState.filtroAtivo = valor;
    _atualizarBotoesHeatmap();
    if (eixo === 'cluster') {
        state.filters.cluster = valor;
        const sel = document.getElementById('filter-cluster');
        if (sel) sel.value = valor;
    } else if (eixo === 'cad') {
        state.filters.cads = [valor];
    } else if (eixo === 'categoria') {
        state.filters.categorias = [valor];
    }
    refreshFiltrosERender();
    showToast(`🔍 Filtrando por: ${valor}`, 'info');
}

function limparFiltroHeatmap() {
    const eixo = _hmState.eixo;
    _hmState.filtroAtivo = null;
    _atualizarBotoesHeatmap();
    if (eixo === 'cluster') {
        state.filters.cluster = 'ALL';
        const sel = document.getElementById('filter-cluster');
        if (sel) sel.value = 'ALL';
    } else if (eixo === 'cad') {
        state.filters.cads = [];
    } else if (eixo === 'categoria') {
        state.filters.categorias = [];
    }
    refreshFiltrosERender();
    showToast('Filtro removido.', 'info');
}

function renderCockpitHeatmap(dados, meses) {
    const container = document.getElementById('cockpit-heatmap-grid');
    if (!container) return;

    const IGNORAR   = ['Testes', 'SEM_CLUSTER', ''];
    const campoEixo = {
        cluster:   'CLUSTER_SST',
        cad:       'CAD',
        categoria: 'CATEGORIA',
    }[_hmState.eixo] || 'CLUSTER_SST';

    const mapa = {};
    dados.forEach(row => {
        const chave = String(row[campoEixo] || '').trim();
        if (!chave || IGNORAR.includes(chave)) return;
        if (!mapa[chave]) mapa[chave] = {};
        meses.forEach(mes => {
            mapa[chave][mes] = (mapa[chave][mes] || 0) + (parseValorSeguro(row[mes]) || 0);
        });
    });

    const linhas = Object.keys(mapa).sort();

    if (!linhas.length) {
        container.innerHTML = '<p class="text-xs text-slate-400 text-center py-6">Nenhum dado com os filtros atuais.</p>';
        return;
    }

    const totaisLinha = {};
    const totaisMes   = {};
    let   totalGeral  = 0;

    linhas.forEach(l => {
        totaisLinha[l] = meses.reduce((s, m) => s + (mapa[l][m] || 0), 0);
        totalGeral += totaisLinha[l];
    });
    meses.forEach(m => {
        totaisMes[m] = linhas.reduce((s, l) => s + (mapa[l][m] || 0), 0);
    });

    const maxGlobal = Math.max(
        ...linhas.flatMap(l => meses.map(m => mapa[l][m] || 0))
    ) || 1;

    const badge = document.getElementById('cockpit-heatmap-badge');
    if (badge) badge.textContent = `${linhas.length} ${_hmState.eixo}s · Total: ${_hmFmtValor(totalGeral)}`;

    const colDefs = `180px repeat(${meses.length}, minmax(80px,1fr)) 100px`;
    let html = `<div class="grid gap-0.5 min-w-[600px]" style="grid-template-columns:${colDefs}">`;

    const labelEixo = { cluster: 'Cluster', cad: 'CAD', categoria: 'Categoria' }[_hmState.eixo];
    html += `<div class="px-3 py-2 text-[10px] font-bold uppercase tracking-widest text-slate-400">${labelEixo}</div>`;

    meses.forEach(mes => {
        const idxMes   = MESES_ORDEM.indexOf(mes);
        const mesAtual = new Date().getMonth();
        const isAtual  = idxMes === mesAtual;
        html += `<div class="text-center py-2 text-[10px] font-bold uppercase
                            ${isAtual ? 'text-indigo-600 dark:text-indigo-400 font-black' : 'text-slate-400'}">
            ${mes}${isAtual ? '<span class="block text-[7px] text-indigo-500">●</span>' : ''}
        </div>`;
    });

    html += `<div class="text-center py-2 text-[10px] font-bold uppercase text-slate-400">Total</div>`;

    linhas.forEach(chave => {
        const isFiltered = _hmState.filtroAtivo === chave;
        const hasFilter  = !!_hmState.filtroAtivo;
        const dimmed     = hasFilter && !isFiltered;

        html += `<div class="flex items-center px-3 py-2 text-[11px] font-black
                        text-slate-700 dark:text-slate-200 leading-tight truncate
                        rounded-l-lg cursor-pointer transition-all
                        ${isFiltered
                            ? 'bg-indigo-50 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300'
                            : 'bg-white/40 dark:bg-slate-800/40 hover:bg-indigo-50/60'}
                        ${dimmed ? 'opacity-30' : ''}"
             onclick="filtrarPorHeatmap('${escapeAttr(chave)}')"
             title="${escapeAttr(chave)}">
            ${isFiltered ? '<span class="mr-1 text-indigo-500 flex-shrink-0">▶</span>' : ''}
            <span class="truncate">${escapeHTML(chave)}</span>
        </div>`;

        meses.forEach(mes => {
            const val   = mapa[chave][mes] || 0;
            const ratio = val / maxGlobal;
            const { bg, text } = _hmGetColor(ratio);

            html += `<div class="relative group/hc rounded transition-all duration-150
                            cursor-pointer hover:scale-[1.06] hover:z-20 hover:shadow-xl
                            ${dimmed ? 'opacity-20' : ''}"
                     style="background:${bg}; min-height:52px;"
                     onclick="filtrarPorHeatmap('${escapeAttr(chave)}')"
                     title="${escapeAttr(chave)} · ${mes}">
                <div class="flex items-center justify-center h-full p-2 text-center" style="min-height:52px;">
                    <span class="text-[11px] font-black leading-tight" style="color:${text}">
                        ${_hmFmtValor(val)}
                    </span>
                </div>
                <div class="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 z-50
                            hidden group-hover/hc:flex flex-col gap-1
                            bg-slate-900/95 text-white text-[11px] rounded-xl
                            px-3 py-2.5 shadow-2xl whitespace-nowrap pointer-events-none
                            border border-slate-700">
                    <div class="font-black text-[12px] border-b border-slate-700 pb-1 mb-1">
                        ${escapeHTML(chave)} · ${mes}
                    </div>
                    <div class="flex justify-between gap-6">
                        <span class="text-slate-400">Valor</span>
                        <span class="font-bold">${_hmFmtValor(val)}</span>
                    </div>
                    <div class="text-center text-[9px] text-slate-500 mt-1 pt-1 border-t border-slate-700">
                        ${isFiltered ? '🔴 Clique para remover filtro' : '🔵 Clique para filtrar'}
                    </div>
                </div>
            </div>`;
        });

        const total = totaisLinha[chave];
        const { bg: bgT, text: textT } = _hmGetColor(total / (maxGlobal * meses.length || 1));
        html += `<div class="flex flex-col items-center justify-center rounded-r-lg
                        cursor-pointer transition-all hover:scale-105 hover:shadow-lg
                        ${dimmed ? 'opacity-20' : ''}"
                 style="background:${bgT}; min-height:52px;"
                 onclick="filtrarPorHeatmap('${escapeAttr(chave)}')"
                 title="Total de ${escapeAttr(chave)}">
            <span class="text-[11px] font-black text-center px-1 leading-tight" style="color:${textT}">
                ${_hmFmtValor(total)}
            </span>
        </div>`;
    });

    // Linha de totais
    html += `<div class="px-3 py-2 text-[10px] font-bold uppercase text-slate-500
                    flex items-center rounded-l-lg mt-0.5 bg-white/80 dark:bg-slate-900/80">
        Total
    </div>`;

    meses.forEach(mes => {
        const soma = totaisMes[mes] || 0;
        const { bg, text } = soma > 0
            ? _hmGetColor(soma / (maxGlobal * linhas.length * 0.4 || 1))
            : { bg: '#f8fafc', text: '#94a3b8' };
        html += `<div class="flex items-center justify-center rounded mt-0.5 py-2"
                     style="background:${bg}; opacity:0.85;">
            <span class="text-[10px] font-black" style="color:${text}">${_hmFmtValor(soma)}</span>
        </div>`;
    });

    html += `<div class="flex items-center justify-center rounded-r-lg mt-0.5 py-2
                    bg-indigo-100 dark:bg-indigo-900/40">
        <span class="text-[10px] font-black text-indigo-700 dark:text-indigo-300">
            ${_hmFmtValor(totalGeral)}
        </span>
    </div>`;

    html += '</div>';
    container.innerHTML = html;
}

window.filtrarPorHeatmap    = filtrarPorHeatmap;
window.limparFiltroHeatmap  = limparFiltroHeatmap;
window.setHeatmapEixo       = setHeatmapEixo;
window.renderCockpitHeatmap = renderCockpitHeatmap;


// ==========================================
// GRÁFICO — Forecast por Cluster (barras)
// ==========================================
let cockpitClusterBarChart = null;

function renderCockpitClusterBarChart(dados, meses) {
    if (typeof Chart === 'undefined') return;
    const canvas = document.getElementById('cockpit-cluster-chart');
    if (!canvas) return;

    try {
        if (cockpitClusterBarChart) {
            try { cockpitClusterBarChart.destroy(); } catch (_) {}
            cockpitClusterBarChart = null;
        }

        // ── Agrupa por cluster ──────────────────────────────
        const clusterMap = {};
        dados.forEach(row => {
            const cluster = String(row['CLUSTER_SST'] || 'Sem Cluster').trim() || 'Sem Cluster';
            if (!clusterMap[cluster]) clusterMap[cluster] = 0;
            meses.forEach(mes => {
                clusterMap[cluster] += parseValorSeguro(row[mes]) || 0;
            });
        });

        // ── Remove clusters irrelevantes ────────────────────
        const IGNORAR = ['Testes', 'SEM_CLUSTER'];
        const entries = Object.entries(clusterMap)
            .filter(([k]) => !IGNORAR.includes(k))
            .sort((a, b) => b[1] - a[1]);

        const labels = entries.map(([k]) => k);
        const values = entries.map(([, v]) => v);

        // ── Paleta de cores ─────────────────────────────────
        const CORES = [
            '#2563EB', '#1E2A5A', '#10B981',
            '#F59E0B', '#64748B', '#06B6D4', '#F43F5E'
        ];
        const bgColors    = labels.map((_, i) => CORES[i % CORES.length] + 'CC');
        const borderColors = labels.map((_, i) => CORES[i % CORES.length]);

        // ── Badge ───────────────────────────────────────────
        const badge = document.getElementById('cockpit-cluster-badge');
        if (badge) {
            const total = values.reduce((a, b) => a + b, 0);
            badge.textContent = `Total: ${formatCurrency(total)}`;
        }

        // ── Chart ───────────────────────────────────────────
        const isDark = document.documentElement.classList.contains('dark');
        const gridColor = isDark ? 'rgba(255,255,255,0.06)' : 'rgba(0,0,0,0.06)';
        const labelColor = isDark ? '#94a3b8' : '#64748b';

        cockpitClusterBarChart = new Chart(canvas, {
            type: 'bar',
            data: {
                labels,
                datasets: [{
                    label: `${VIEW_META[state.viewType]?.label || 'Forecast'} por Cluster (R$)`,
                    data: values,
                    backgroundColor: bgColors,
                    borderColor: borderColors,
                    borderWidth: 2,
                    borderRadius: 8,
                    borderSkipped: false,
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                indexAxis: 'y',   // barras horizontais — mais legível com nomes longos
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: (ctx) => {
                                const total = values.reduce((a, b) => a + b, 0);
                                const pct   = total > 0
                                    ? ((ctx.parsed.x / total) * 100).toFixed(1)
                                    : 0;
                                return ` ${formatCurrency(ctx.parsed.x)} (${pct}%)`;
                            }
                        }
                    }
                },
                scales: {
                    x: {
                        grid: { color: gridColor },
                        ticks: {
                            color: labelColor,
                            font: { size: 9 },
                            callback: (v) => {
                                if (v >= 1_000_000) return 'R$ ' + (v / 1_000_000).toFixed(1) + 'M';
                                if (v >= 1_000)     return 'R$ ' + (v / 1_000).toFixed(0) + 'k';
                                return 'R$ ' + v;
                            }
                        }
                    },
                    y: {
                        grid: { display: false },
                        ticks: {
                            color: labelColor,
                            font: { size: 10, weight: 'bold' }
                        }
                    }
                }
            }
        });

    } catch (err) {
        console.error('[COCKPIT CLUSTER CHART]', err);
    }
}
