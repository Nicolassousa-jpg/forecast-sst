/* Validador · página
   Scripts que estavam inline no validador.html (janela de edição e afins).
   Parte 13 de 13. */

let _janelaCacheLocal = null;

        function openJanelaModal() {
            const m = document.getElementById('modal-janela-edicao');
            if (!m) return;
            m.classList.remove('hidden');
            m.classList.add('flex');
            carregarJanelaEdicao();
            if (window.lucide) window.lucide.createIcons();
        }

        function closeJanelaModal() {
            const m = document.getElementById('modal-janela-edicao');
            if (!m) return;
            m.classList.add('hidden');
            m.classList.remove('flex');
        }

        async function carregarJanelaEdicao() {
            try {
                const r = await fetch('/api/janela-edicao', { credentials: 'include' });
                if (!r.ok) return;
                const j = await r.json();
                _janelaCacheLocal = j;
                renderJanelaEdicao(j);
                atualizarStatusHeaderJanela(j);
            } catch (e) {
                console.error('[janela] erro:', e);
            }
        }

        function atualizarStatusHeaderJanela(j) {
            const label     = document.getElementById('janela-header-status');
            const dot       = document.getElementById('janela-header-dot');
            const dotMobile = document.getElementById('janela-header-dot-mobile');
            if (!label) return;

            const statusMap = {
                ABERTA:   { txt: 'ABERTA',   cls: 'aberta'   },
                FECHADA:  { txt: 'FECHADA',  cls: 'fechada'  },
                AGENDADA: { txt: 'AGENDADA', cls: 'agendada' },
            };
            const s = statusMap[j.status] || statusMap.ABERTA;
            label.textContent = s.txt;

            [dot, dotMobile].forEach(d => {
                if (!d) return;
                d.classList.remove('aberta', 'fechada', 'agendada');
                d.classList.add(s.cls);
            });
        }

        function renderJanelaEdicao(j) {
            const header     = document.getElementById('janela-modal-header');
            const icon       = document.getElementById('janela-modal-icon');
            const statusTxt  = document.getElementById('janela-modal-status-txt');
            const badge      = document.getElementById('janela-modal-badge');
            const kpiStatus  = document.getElementById('janela-kpi-status');
            const kpiProxima = document.getElementById('janela-kpi-proxima');
            const kpiUltima  = document.getElementById('janela-kpi-ultima');
            const rodape     = document.getElementById('janela-rodape-info');
            const inpIni     = document.getElementById('janela-inicio');
            const inpFim     = document.getElementById('janela-fim');
            const inpMsg     = document.getElementById('janela-mensagem');

            if (!header) return;

            const cfg = {
                ABERTA: {
                    header: 'px-6 py-5 text-white transition-colors duration-500 bg-gradient-to-br from-emerald-600 via-teal-600 to-cyan-700',
                    icon: '🔓', label: 'Aberta',
                },
                FECHADA: {
                    header: 'px-6 py-5 text-white transition-colors duration-500 bg-gradient-to-br from-red-600 via-rose-600 to-pink-700',
                    icon: '🔒', label: 'Fechada',
                },
                AGENDADA: {
                    header: 'px-6 py-5 text-white transition-colors duration-500 bg-gradient-to-br from-amber-600 via-orange-600 to-red-600',
                    icon: '⏳', label: 'Agendada',
                },
            };
            const c = cfg[j.status] || cfg.ABERTA;

            header.className = c.header;
            if (icon) icon.textContent = c.icon;
            if (badge) badge.textContent = c.label;
            if (statusTxt) statusTxt.innerHTML = `<i data-lucide="info" class="w-3 h-3"></i> ${j.motivo || '—'}`;
            if (kpiStatus) kpiStatus.textContent = c.label;

            if (kpiProxima) {
                if (j.status === 'AGENDADA' && j.inicio) {
                    kpiProxima.textContent = 'Abre ' + new Date(j.inicio).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
                } else if (j.status === 'ABERTA' && j.fim) {
                    kpiProxima.textContent = 'Fecha ' + new Date(j.fim).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
                } else if (j.status === 'FECHADA') {
                    kpiProxima.textContent = 'Aguardando';
                } else {
                    kpiProxima.textContent = 'Sem prazo';
                }
            }

            if (kpiUltima) {
                kpiUltima.textContent = j.atualizado_em
                    ? new Date(j.atualizado_em).toLocaleString('pt-BR')
                    : 'Nunca';
            }
            if (inpIni) inpIni.value = (j.inicio || '').slice(0, 16);
            if (inpFim) inpFim.value = (j.fim    || '').slice(0, 16);
            if (inpMsg) inpMsg.value = j.mensagem || '';
            if (rodape) rodape.textContent = `Última alteração por ${j.atualizado_por || '—'}`;

            if (window.lucide) window.lucide.createIcons();
        }

        async function salvarJanelaEdicao() {
            const inicio   = document.getElementById('janela-inicio').value;
            const fim      = document.getElementById('janela-fim').value;
            const mensagem = document.getElementById('janela-mensagem').value;

            try {
                const r = await fetch('/api/janela-edicao', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({ inicio, fim, mensagem }),
                });
                const data = await r.json();
                if (!r.ok) { alert('⚠️ ' + (data.error || 'Erro ao salvar')); return; }
                renderJanelaEdicao(data.janela);
                atualizarStatusHeaderJanela(data.janela);
                if (window.showToast) window.showToast('✅ Configuração da janela salva!', 'success');
                else alert('✅ Janela atualizada!');
            } catch (e) {
                alert('Erro de conexão: ' + e.message);
            }
        }

        async function janelaAcaoRapida(endpoint, msg) {
            if (!confirm(msg)) return;
            try {
                const r = await fetch(`/api/janela-edicao/${endpoint}`, {
                    method: 'POST',
                    credentials: 'include',
                });
                const data = await r.json();
                if (!r.ok) { alert('⚠️ ' + (data.error || 'Erro')); return; }
                renderJanelaEdicao(data.janela);
                atualizarStatusHeaderJanela(data.janela);
                if (window.showToast) {
                    window.showToast(
                        endpoint === 'abrir-agora' ? '🔓 Janela aberta!' : '🔒 Janela fechada!',
                        'success'
                    );
                }
            } catch (e) {
                alert('Erro: ' + e.message);
            }
        }

        document.addEventListener('DOMContentLoaded', () => {
            carregarJanelaEdicao();
            setInterval(carregarJanelaEdicao, 30000);
        });

/* ---------------------------------------------------------------- */

document.addEventListener('DOMContentLoaded', () => {
            if (typeof lucide !== 'undefined') lucide.createIcons();
        });

        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape') {
                // 1. drilldown heatmap
                const mHeatmap = document.getElementById('heatmap-drilldown-modal');
                if (mHeatmap && !mHeatmap.classList.contains('hidden')) {
                    fecharHeatmapDrilldown(); return;
                }
                // 2. drilldown do reporte
                const mDrill = document.getElementById('drilldown-modal');
                if (mDrill && !mDrill.classList.contains('hidden')) {
                    if (window.ReporteCustos) window.ReporteCustos.fecharDrilldown();
                    return;
                }
                // 3. edit modal do reporte
                const mEdit = document.getElementById('edit-modal');
                if (mEdit && !mEdit.classList.contains('hidden')) {
                    if (window.ReporteCustos) window.ReporteCustos.fecharModal();
                    return;
                }
                // 4. modal reporte
                const mReporte = document.getElementById('modal-reporte-custos');
                if (mReporte && !mReporte.classList.contains('hidden')) {
                    closeReporteModal(); return;
                }
                // 5. modal janela
                const mJanela = document.getElementById('modal-janela-edicao');
                if (mJanela && !mJanela.classList.contains('hidden')) {
                    closeJanelaModal(); return;
                }
                // 6. modal aprovação
                const modal = document.getElementById('detail-modal');
                if (modal && modal.classList.contains('show')) {
                    closeSolicitacaoDetail(); return;
                }
                // 7. modal comentário
                const cm = document.getElementById('comentario-modal');
                if (cm && cm.classList.contains('show')) {
                    closeComentarioModal(); return;
                }
                // 8. dropdowns
                if (typeof closeAllDropdowns === 'function') closeAllDropdowns();
                return;
            }

            // Atalhos A/R só no modal de aprovação
            const modal = document.getElementById('detail-modal');
            if (!modal || !modal.classList.contains('show')) return;
            const target = e.target;
            if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT')) return;
            if (window.state && window.state.openDropdown) return;

            if (e.key === 'a' || e.key === 'A') { e.preventDefault(); if (typeof approveSolicitacao === 'function') approveSolicitacao(); }
            else if (e.key === 'r' || e.key === 'R') { e.preventDefault(); if (typeof rejectSolicitacao === 'function') rejectSolicitacao(); }
        });

        function updateFooterSync() {
            const el = document.getElementById('footer-last-sync');
            if (!el) return;
            const status = (window.AppCommon && window.AppCommon.socketStatus) || 'connected';
            const icons  = { connected: '⚡', connecting: '◌', disconnected: '⚠' };
            const labels = { connected: 'Tempo real ativo', connecting: 'Conectando...', disconnected: 'Modo offline' };
            el.textContent = `${icons[status] || '⚡'} ${labels[status] || 'Tempo real ativo'}`;
        }
        setInterval(updateFooterSync, 3000);
        updateFooterSync();

/* ---------------------------------------------------------------- */

(function() {
        async function aplicarModoReadonly() {
            try {
                const resp = await fetch('/api/session', { credentials: 'same-origin' });
                if (!resp.ok) return;
                const data = await resp.json();
                const user = data.user || {};
                if (user.cargo !== 'Gerente Nacional') return;

                // ── 1. CSS — esconde tudo editável ───────────────────────
                const style = document.createElement('style');
                style.textContent = `
                    .action-btn                          { display: none !important; }
                    #tab-btn-pending                     { display: none !important; }
                    #tab-btn-edit                        { display: none !important; }
                    #tab-btn-history                     { display: none !important; }
                    #btn-open-janela                     { display: none !important; }
                    button[onclick*="openJanelaModal"]   { display: none !important; }
                    .editable-cell                       { pointer-events: none !important; cursor: default !important; }
                    .editable-cell:hover                 { background: none !important; transform: none !important; }
                    .editable-cell:hover::after          { display: none !important; }
                    #modal-edit-direct                   { display: none !important; }
                    #edit-modal                          { display: none !important; }
                    #btn-confirm-edit-direct             { display: none !important; }
                    button[onclick*="janelaAcaoRapida"]  { display: none !important; }
                    button[onclick*="salvarJanelaEdicao"]{ display: none !important; }
                    #janela-inicio, #janela-fim,
                    #janela-mensagem                     { pointer-events: none !important; opacity: 0.5; }
                `;
                document.head.appendChild(style);
                document.body.classList.add('gerente-nacional');

                // ── 2. Esconde contador de pendentes no header ────────────
                const pendingHeader = document.querySelector('.flex-1.max-w-xs');
                if (pendingHeader) pendingHeader.style.display = 'none';

                // ── 3. Bloqueia abertura da janela de edição ──────────────
                window.openJanelaModal = function() {
                    console.warn('[Gerente Nacional] Acesso à janela de edição bloqueado.');
                };


                // ── 5. Bloqueia edição no ReporteCustos ───────────────────
                const bloquearReporte = () => {
                    if (window.ReporteCustos) {
                        window.ReporteCustos.abrirModal   = () => {};
                        window.ReporteCustos.salvarEdicao = () => {};
                    }
                };
                bloquearReporte();
                setTimeout(bloquearReporte, 1000);
                setTimeout(bloquearReporte, 3000);

                // ── 6. Força aba Cockpit ──────────────────────────────────
                const forceCockpit = () => {
                    if (typeof window.switchValidadorTab === 'function') {
                        window.switchValidadorTab('cockpit');
                        return true;
                    }
                    return false;
                };
                if (!forceCockpit()) {
                    let tentativas = 0;
                    const interval = setInterval(() => {
                        tentativas++;
                        if (forceCockpit() || tentativas > 30) clearInterval(interval);
                    }, 100);
                }

                // ── 7. Atualiza título e role no header ───────────────────
                document.title = document.title.replace('Validador', 'Gerente Nacional');
                const navRole = document.getElementById('nav-user-role');
                if (navRole) navRole.textContent = 'Gerente Nacional';

                // ── 8. Badge 🔒 Modo Leitura ──────────────────────────────
                const badge = document.createElement('div');
                badge.innerHTML = '🔒 Modo Leitura';
                badge.style.cssText = `
                    position: fixed; bottom: 20px; right: 20px;
                    background: linear-gradient(135deg, #7c3aed, #ec4899);
                    color: white; padding: 8px 16px; border-radius: 12px;
                    font-size: 11px; font-weight: 900;
                    box-shadow: 0 4px 20px rgba(124,58,237,0.4);
                    z-index: 9999; letter-spacing: 0.5px;
                    pointer-events: none;
                `;
                document.body.appendChild(badge);

                console.log('%c🔒 MODO GERENTE NACIONAL ATIVO', 'color:purple;font-weight:bold;font-size:14px');

            } catch(e) {
                console.warn('Erro ao verificar modo readonly:', e);
            }
        }

        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', aplicarModoReadonly);
        } else {
            aplicarModoReadonly();
        }
    })();

/* ---------------------------------------------------------------- */

// 🆕 ÚLTIMA ATUALIZAÇÃO — Validador
    async function fetchUltimaAtualizacaoValidador() {
        try {
            const r = await fetch('/api/ultima_atualizacao_orcamento', { credentials: 'include' });
            if (!r || !r.ok) return;
            const data = await r.json();
            window._ultimaAtualizacaoData = data;
            renderUltimaAtualizacaoValidador(data);
        } catch (e) {
            console.warn('[ultima_atualizacao_validador]', e);
        }
    }

    function renderUltimaAtualizacaoValidador(data) {
        if (!data) return;
        const orc  = data.orcamento || '';
        const fc   = data.forecast  || '';
        const real = data.realizado || '';
        const sap  = data.sap       || '';
        const reporte = data.reporte || '';

        // Footer — usa a view ativa do cockpit
        const viewAtiva = (window.state && window.state.viewType) || 'forecast';
        const textoFooter = {
            'forecast':  fc   ? `Forecast: ${fc}`   : '',
            'realizado': real ? `Realizado: ${real}` : '',
            'orcamento': orc  ? `Orçamento: ${orc}`  : '',
            'sap':       sap  ? `SAP: ${sap}`        : '',
            'reporte':   reporte ? `Reporte: ${reporte}` : '',
        }[viewAtiva] || (orc ? `Orçamento: ${orc}` : '');

        const elFooterTexto   = document.getElementById('footer-ultima-atualizacao-texto');
        const elFooterWrapper = document.getElementById('footer-ultima-atualizacao');
        if (elFooterTexto) elFooterTexto.textContent = textoFooter || '—';
        if (elFooterWrapper) {
            textoFooter
                ? elFooterWrapper.classList.remove('hidden')
                : elFooterWrapper.classList.add('hidden');
        }

        // Badges
        const elBadges   = document.getElementById('ultima-atualizacao-badges');
        const elBadgeFc  = document.getElementById('badge-ult-forecast');
        const elBadgeOrc = document.getElementById('badge-ult-orcamento');
        const elBadgeRl  = document.getElementById('badge-ult-realizado');
        const elBadgeSap = document.getElementById('badge-ult-sap');
        const elBadgeRep    = document.getElementById('badge-ult-reporte');

        if (elBadgeFc)  elBadgeFc.textContent  = fc   || '—';
        if (elBadgeOrc) elBadgeOrc.textContent = orc  || '—';
        if (elBadgeRl)  elBadgeRl.textContent  = real || '—';
        if (elBadgeSap) elBadgeSap.textContent = sap  || '—';
        if (elBadgeRep) elBadgeRep.textContent = reporte || '—';
        if (elBadges && (fc || orc || real || sap || reporte)) elBadges.classList.remove('hidden');
    }

    // Chama ao carregar e a cada 60s
    document.addEventListener('DOMContentLoaded', () => {
        fetchUltimaAtualizacaoValidador();
        setInterval(fetchUltimaAtualizacaoValidador, 60000);
    });

    // Rebate o footer ao trocar de visão no cockpit
    const _origSwitchViewType = window.switchViewType;
    window.switchViewType = function(view) {
        if (typeof _origSwitchViewType === 'function') _origSwitchViewType(view);
        if (window._ultimaAtualizacaoData) renderUltimaAtualizacaoValidador(window._ultimaAtualizacaoData);
    };
