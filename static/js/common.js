/* ==========================================================================
   COMMON.JS — Infraestrutura compartilhada (Forecast SST)
   Carregar ANTES de app.js / validador.js / desenvolvedor.js
   ========================================================================== */

// ==========================================
// ESTADO GLOBAL COMPARTILHADO
// ==========================================
window.AppCommon = window.AppCommon || {
    currentUser: null,
    socket: null,
    socketStatus: 'disconnected', // 'connected' | 'connecting' | 'disconnected'
    eventHandlers: {}             // callbacks customizados por página
};

// ==========================================
// HELPERS — SANITIZAÇÃO (anti-XSS)
// ==========================================
function escapeHTML(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

function escapeAttr(str) {
    if (str === null || str === undefined) return '';
    return String(str).replace(/'/g, "\\'").replace(/"/g, '&quot;');
}

// ==========================================
// HELPERS — RENDER DE ÍCONES (Lucide)
// ==========================================
function safeRenderIcons() {
    try {
        if (typeof lucide !== 'undefined' && lucide && typeof lucide.createIcons === 'function') {
            lucide.createIcons();
        }
    } catch (err) {
        console.warn("Falha ao renderizar ícones Lucide:", err);
    }
}

// ==========================================
// HELPERS — DEBOUNCE
// ==========================================
function debounce(fn, delay = 250) {
    let timer = null;
    return (...args) => {
        clearTimeout(timer);
        timer = setTimeout(() => fn(...args), delay);
    };
}

// ==========================================
// HELPERS — FORMATAÇÃO
// ==========================================
function formatCurrency(val) {
    const n = parseValorSeguro(val);
    return n.toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
}

// ==========================================
// 🇧🇷 PARSE BR PURO — fonte única de verdade
// ==========================================
/**
 * Converte qualquer valor (string/número) para float JS, regra BR pura.
 *  - '.' = milhar (descartado)
 *  - ',' = decimal
 *  - sem pontuação = inteiro
 *
 * Exemplos:
 *   parseValorSeguro(1500)          → 1500
 *   parseValorSeguro('1500')        → 1500
 *   parseValorSeguro('1.500')       → 1500
 *   parseValorSeguro('1.500,75')    → 1500.75
 *   parseValorSeguro('123.456')     → 123456
 *   parseValorSeguro('R$ 2.000,00') → 2000
 *   parseValorSeguro('')            → 0
 *   parseValorSeguro(null)          → 0
 */
function parseValorSeguro(raw) {
    if (raw === null || raw === undefined || raw === '') return 0;

    // 🎯 NUMBER já vem do JS (Number nativo) — devolve direto
    if (typeof raw === 'number') return isFinite(raw) ? raw : 0;

    // 🇧🇷 STRING = formato BR puro:
    //   '.' = separador de milhar (sempre descartado)
    //   ',' = separador decimal
    let s = String(raw).trim();
    if (s === '') return 0;

    // Remove R$, espaços, etc
    s = s.replace(/[^\d.,\-]/g, '');
    if (s === '' || s === '-') return 0;

    // BR puro:
    //   1) Remove TODOS os pontos (são milhar)
    //   2) Vírgula vira ponto decimal
    s = s.replace(/\./g, '').replace(',', '.');

    const n = parseFloat(s);
    return isNaN(n) ? 0 : n;
}

window.parseValorSeguro = parseValorSeguro;


function formatNumber(val, decimals = 2) {
    const n = parseValorSeguro(val);
    return n.toLocaleString('pt-BR', {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals
    });
}

function formatCompactNumber(val) {
    const n = parseValorSeguro(val);
    if (Math.abs(n) >= 1_000_000) return (n / 1_000_000).toFixed(1) + 'M';
    if (Math.abs(n) >= 1_000) return (n / 1_000).toFixed(1) + 'K';
    return n.toFixed(0);
}

// ==========================================
// HELPERS — FETCH CENTRALIZADO (trata 401, 403, 423)
// ==========================================
async function apiFetch(url, options = {}) {
    try {
        const response = await fetch(url, {
            credentials: 'same-origin',
            ...options,
            headers: {
                'Content-Type': 'application/json',
                ...(options.headers || {})
            }
        });

        if (response.status === 401) {
            showToast('Sessão expirada. Redirecionando...', 'warning');
            setTimeout(() => { window.location.href = '/'; }, 1500);
            return null;
        }

        if (response.status === 403) {
            showToast('Acesso negado.', 'error');
            return null;
        }

        if (response.status === 423) {
            const data = await response.json().catch(() => ({}));
            showToast(data.message || 'Planilha bloqueada pelo Excel.', 'error');
            return null;
        }

        return response;
    } catch (err) {
        console.error(`Erro de rede em ${url}:`, err);
        showToast('Falha de conexão com o servidor.', 'error');
        return null;
    }
}

// Wrapper para FormData (uploads), sem Content-Type forçado
async function apiFetchForm(url, formData) {
    try {
        const response = await fetch(url, {
            method: 'POST',
            credentials: 'same-origin',
            body: formData
        });

        if (response.status === 401) {
            showToast('Sessão expirada. Redirecionando...', 'warning');
            setTimeout(() => { window.location.href = '/'; }, 1500);
            return null;
        }

        if (response.status === 403) {
            showToast('Acesso negado.', 'error');
            return null;
        }

        if (response.status === 413) {
            showToast('Arquivo muito grande (máx 16MB).', 'error');
            return null;
        }

        return response;
    } catch (err) {
        console.error(`Erro de upload em ${url}:`, err);
        showToast('Falha ao enviar arquivo.', 'error');
        return null;
    }
}

// ==========================================
// TOAST SYSTEM (substitui alert)
// ==========================================
function showToast(mensagem, tipo = 'info', duracao = 4000) {
    const container = ensureToastContainer();

    const cores = {
        info:    { bg: 'bg-indigo-600',  icon: 'info' },
        success: { bg: 'bg-emerald-600', icon: 'check-circle-2' },
        warning: { bg: 'bg-yellow-500',  icon: 'alert-triangle' },
        error:   { bg: 'bg-red-600',     icon: 'x-circle' }
    };
    const cfg = cores[tipo] || cores.info;

    const toast = document.createElement('div');
    toast.className = `${cfg.bg} text-white px-4 py-3 rounded-xl shadow-lg flex items-center gap-3 min-w-[280px] max-w-[420px] transform translate-x-full transition-transform duration-300`;
    toast.style.pointerEvents = 'auto';
    toast.innerHTML = `
        <i data-lucide="${cfg.icon}" class="w-5 h-5 flex-shrink-0"></i>
        <span class="text-sm font-semibold flex-1">${escapeHTML(mensagem)}</span>
        <button class="text-white/80 hover:text-white" aria-label="Fechar">
            <i data-lucide="x" class="w-4 h-4"></i>
        </button>
    `;

    container.appendChild(toast);
    safeRenderIcons();

    requestAnimationFrame(() => {
        toast.classList.remove('translate-x-full');
    });

    toast.querySelector('button').addEventListener('click', () => removeToast(toast));
    setTimeout(() => removeToast(toast), duracao);
}

function removeToast(toast) {
    if (!toast || !toast.parentNode) return;
    toast.classList.add('translate-x-full');
    setTimeout(() => toast.remove(), 300);
}

function ensureToastContainer() {
    let container = document.getElementById('toast-container');
    if (!container) {
        container = document.createElement('div');
        container.id = 'toast-container';
        container.className = 'fixed top-6 right-6 z-[9999] flex flex-col gap-3';
        container.style.pointerEvents = 'none';
        document.body.appendChild(container);
    }
    return container;
}

// ==========================================
// CONFIRM DIALOG (substitui confirm() bloqueante)
// ==========================================
function showConfirm(mensagem, { confirmText = 'Confirmar', cancelText = 'Cancelar', danger = false } = {}) {
    return new Promise((resolve) => {
        const overlay = document.createElement('div');
        overlay.className = 'fixed inset-0 z-[10000] bg-black/60 backdrop-blur-sm flex items-center justify-center p-4';
        overlay.style.opacity = '0';
        overlay.style.transition = 'opacity 0.2s';

        const confirmBtnClass = danger
            ? 'bg-red-600 hover:bg-red-700'
            : 'bg-indigo-600 hover:bg-indigo-700';

        overlay.innerHTML = `
            <div class="bg-white dark:bg-slate-900 rounded-2xl shadow-2xl max-w-md w-full p-6 transform scale-95 transition-transform">
                <div class="flex items-start gap-3 mb-4">
                    <div class="p-2 rounded-lg ${danger ? 'bg-red-100 text-red-600' : 'bg-indigo-100 text-indigo-600'} dark:bg-opacity-20">
                        <i data-lucide="${danger ? 'alert-triangle' : 'help-circle'}" class="w-5 h-5"></i>
                    </div>
                    <p class="text-sm font-semibold text-slate-700 dark:text-slate-200 flex-1">${escapeHTML(mensagem)}</p>
                </div>
                <div class="flex gap-2 justify-end">
                    <button class="confirm-cancel px-4 py-2 rounded-lg text-sm font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800">
                        ${escapeHTML(cancelText)}
                    </button>
                    <button class="confirm-ok px-4 py-2 rounded-lg text-sm font-bold text-white ${confirmBtnClass}">
                        ${escapeHTML(confirmText)}
                    </button>
                </div>
            </div>
        `;

        document.body.appendChild(overlay);
        safeRenderIcons();

        requestAnimationFrame(() => {
            overlay.style.opacity = '1';
            overlay.querySelector('.bg-white, .dark\\:bg-slate-900')?.classList.replace('scale-95', 'scale-100');
        });

        const cleanup = (result) => {
            overlay.style.opacity = '0';
            setTimeout(() => overlay.remove(), 200);
            resolve(result);
        };

        overlay.querySelector('.confirm-ok').addEventListener('click', () => cleanup(true));
        overlay.querySelector('.confirm-cancel').addEventListener('click', () => cleanup(false));
        overlay.addEventListener('click', (e) => { if (e.target === overlay) cleanup(false); });
    });
}

// ==========================================
// LOADING SPINNER (overlay durante operações longas)
// ==========================================
function showLoading(mensagem = 'Processando...') {
    if (document.getElementById('app-loading-overlay')) return;
    const overlay = document.createElement('div');
    overlay.id = 'app-loading-overlay';
    overlay.className = 'fixed inset-0 z-[10001] bg-black/40 backdrop-blur-sm flex items-center justify-center';
    overlay.innerHTML = `
        <div class="bg-white dark:bg-slate-900 rounded-2xl px-6 py-5 shadow-2xl flex items-center gap-4">
            <div class="w-6 h-6 border-3 border-indigo-200 border-t-indigo-600 rounded-full animate-spin"></div>
            <span class="text-sm font-bold text-slate-700 dark:text-slate-200">${escapeHTML(mensagem)}</span>
        </div>
    `;
    document.body.appendChild(overlay);
}

function hideLoading() {
    const overlay = document.getElementById('app-loading-overlay');
    if (overlay) overlay.remove();
}

// ==========================================
// ESTILOS INJETADOS (indicador socket + spinner)
// ==========================================
function injectCommonStyles() {
    if (document.getElementById('app-common-styles')) return;
    const style = document.createElement('style');
    style.id = 'app-common-styles';
    style.textContent = `
        /* Indicador de status do Socket.IO */
        #socket-status-indicator {
            position: fixed;
            bottom: 16px;
            right: 16px;
            z-index: 9998;
            display: flex;
            align-items: center;
            gap: 6px;
            padding: 6px 10px;
            border-radius: 999px;
            background: rgba(15, 23, 42, 0.85);
            backdrop-filter: blur(8px);
            font-size: 10px;
            font-weight: 700;
            color: white;
            letter-spacing: 0.05em;
            text-transform: uppercase;
            box-shadow: 0 4px 12px rgba(0,0,0,0.15);
            transition: all 0.3s ease;
            cursor: default;
            user-select: none;
        }
        #socket-status-indicator .ssi-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            transition: background 0.3s ease, box-shadow 0.3s ease;
        }
        #socket-status-indicator.connected .ssi-dot {
            background: #10b981;
            box-shadow: 0 0 8px rgba(16, 185, 129, 0.6);
            animation: ssiPulse 2s infinite;
        }
        #socket-status-indicator.connecting .ssi-dot {
            background: #f59e0b;
            box-shadow: 0 0 8px rgba(245, 158, 11, 0.6);
            animation: ssiPulse 1s infinite;
        }
        #socket-status-indicator.disconnected .ssi-dot {
            background: #ef4444;
            box-shadow: 0 0 8px rgba(239, 68, 68, 0.6);
        }
        @keyframes ssiPulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.4; }
        }

        /* Spinner do loading overlay */
        .border-3 { border-width: 3px; }

        /* Toast container reativo */
        #toast-container > * {
            pointer-events: auto;
        }
    `;
    document.head.appendChild(style);
}

// ==========================================
// INDICADOR DE STATUS DO SOCKET
// ==========================================
function injectSocketStatusIndicator() {
    if (document.getElementById('socket-status-indicator')) return;
    const el = document.createElement('div');
    el.id = 'socket-status-indicator';
    el.className = 'disconnected';
    el.innerHTML = `
        <span class="ssi-dot"></span>
        <span class="ssi-label">Offline</span>
    `;
    el.title = 'Status da conexão em tempo real';
    document.body.appendChild(el);
}

function updateSocketStatus(status) {
    window.AppCommon.socketStatus = status;
    const el = document.getElementById('socket-status-indicator');
    if (!el) return;
    el.classList.remove('connected', 'connecting', 'disconnected');
    el.classList.add(status);
    const label = el.querySelector('.ssi-label');
    if (label) {
        label.textContent = ({
            connected: 'Ao vivo',
            connecting: 'Conectando',
            disconnected: 'Offline'
        })[status] || 'Offline';
    }
}

// ==========================================
// SOCKET.IO — CONEXÃO GENÉRICA
// ==========================================
/**
 * Conecta ao Socket.IO e configura handlers padrão + customizáveis.
 *
 * @param {Object} eventHandlers - callbacks opcionais por página
 * @param {Function} eventHandlers.onNotification - chamada para cada notification_stream
 *                                                  (após o toast padrão ter sido exibido)
 * @param {Function} eventHandlers.onPendingQueueChanged - chamada quando fila pendente muda
 * @param {Function} eventHandlers.onConnect - chamada após tunnel_joined
 * @param {Function} eventHandlers.onDisconnect - chamada quando socket cai
 */
function connectSocket(eventHandlers = {}) {
    if (typeof io === 'undefined') {
        console.warn('Socket.IO client não carregado. Tempo real desativado.');
        updateSocketStatus('disconnected');
        return null;
    }

    if (!window.AppCommon.currentUser) {
        console.warn('connectSocket chamado sem currentUser definido.');
        return null;
    }

    window.AppCommon.eventHandlers = eventHandlers;
    updateSocketStatus('connecting');

    const socket = io({
        transports: ['websocket', 'polling'],
        reconnection: true,
        reconnectionAttempts: Infinity,
        reconnectionDelay: 1000,
        reconnectionDelayMax: 5000
    });

    window.AppCommon.socket = socket;

    socket.on('connect', () => {
        const transport = socket.io.engine.transport.name;
        console.log(`🔌 Socket conectado (transport=${transport}):`, socket.id);
        updateSocketStatus('connecting');
        socket.emit('join_tunnel', {
            email: window.AppCommon.currentUser.email,
            role: window.AppCommon.currentUser.nivel
        });
    });

    socket.on('tunnel_joined', (data) => {
        const transport = socket.io.engine.transport.name;
        console.log(`✅ Tunnel pronto (transport=${transport}):`, data);
        updateSocketStatus('connected');
        if (typeof eventHandlers.onConnect === 'function') {
            try { eventHandlers.onConnect(data); } catch (e) { console.error(e); }
        }
    });

    socket.on('tunnel_rejected', (data) => {
        console.warn('⛔ Tunnel rejeitado:', data);
        updateSocketStatus('disconnected');
        showToast('Falha na autenticação do canal em tempo real.', 'warning');
    });

    socket.on('disconnect', (reason) => {
        console.warn('🔌 Socket desconectado:', reason);
        updateSocketStatus('disconnected');
        if (typeof eventHandlers.onDisconnect === 'function') {
            try { eventHandlers.onDisconnect(reason); } catch (e) { console.error(e); }
        }
    });

    socket.on('reconnect_attempt', () => {
        updateSocketStatus('connecting');
    });

    socket.on('reconnect', () => {
        updateSocketStatus('connecting');
        socket.emit('join_tunnel', {
            email: window.AppCommon.currentUser.email,
            role: window.AppCommon.currentUser.nivel
        });
    });

    // ====== NOTIFICATION STREAM (toast padrão + popup chamativo p/ anúncio global) ======
    socket.on('notification_stream', (payload) => {
        console.log('🔔 Notificação recebida:', payload);

        // Filtro de segurança: ignora se for direcionada a outro email
        if (payload.email && payload.email !== window.AppCommon.currentUser?.email) {
            return;
        }

        const tipo = payload.tipo || 'info';

        // 📢 Anúncio global do Desenvolvedor → popup CHAMATIVO
        if (payload.category === 'anuncio_global') {
            showAnuncioGlobalPopup(payload);
        } else {
            // Demais notificações → toast normal
            showToast(payload.msg || 'Nova notificação.', tipo, 6000);
        }

        // Permite que a página customize o comportamento (ex: refetch notifications)
        if (typeof eventHandlers.onNotification === 'function') {
            try { eventHandlers.onNotification(payload); } catch (e) { console.error(e); }
        }
    });

    // ====== FILA PENDENTE MUDOU (apenas Validador/Desenvolvedor escutam) ======
    socket.on('pending_queue_changed', (payload) => {
        console.log('📋 Fila pendente atualizada:', payload);
        if (typeof eventHandlers.onPendingQueueChanged === 'function') {
            try { eventHandlers.onPendingQueueChanged(payload); } catch (e) { console.error(e); }
        }
    });

    return socket;
}

function disconnectSocket() {
    if (window.AppCommon.socket) {
        try { window.AppCommon.socket.disconnect(); } catch (_) {}
        window.AppCommon.socket = null;
    }
    updateSocketStatus('disconnected');
}

// ==========================================
// TEMA (claro / escuro)
// ==========================================
function initTheme() {
    const savedTheme = localStorage.getItem('theme');
    if (savedTheme === 'dark' || (!savedTheme && window.matchMedia('(prefers-color-scheme: dark)').matches)) {
        document.documentElement.classList.add('dark');
    } else {
        document.documentElement.classList.remove('dark');
    }
}

function toggleDarkMode() {
    if (document.documentElement.classList.contains('dark')) {
        document.documentElement.classList.remove('dark');
        localStorage.setItem('theme', 'light');
    } else {
        document.documentElement.classList.add('dark');
        localStorage.setItem('theme', 'dark');
    }
    safeRenderIcons();
}

// ==========================================
// SESSÃO (verificar e logout)
// ==========================================
/**
 * Verifica se há sessão ativa.
 * @param {string|null} requiredRole - se definido, redireciona caso o usuário não tenha esse nível
 * @param {boolean} redirectIfNotLogged - se false, retorna null sem redirecionar (útil para tela de login)
 * @returns {Promise<Object|null>} dados do usuário ou null
 */
async function checkSession(requiredRole = null, redirectIfNotLogged = true) {
    try {
        const response = await fetch('/api/session', { credentials: 'same-origin' });
        const data = await response.json();

        if (!data.logged_in || !data.user) {
            if (redirectIfNotLogged) {
                window.location.href = '/';
            }
            return null;
        }

        if (requiredRole && data.user.nivel !== requiredRole) {
            console.warn(`Acesso negado: nível esperado=${requiredRole}, atual=${data.user.nivel}`);
            window.location.href = '/';
            return null;
        }

        window.AppCommon.currentUser = data.user;

        const navName = document.getElementById('nav-user-name');
        const navRole = document.getElementById('nav-user-role');
        if (navName) navName.textContent = data.user.nome || '';
        if (navRole) navRole.textContent = data.user.cargo || '';

        return data.user;
    } catch (err) {
        console.error('Falha em checkSession:', err);
        if (redirectIfNotLogged) {
            window.location.href = '/';
        }
        return null;
    }
}

async function logout() {
    try {
        disconnectSocket();
        await apiFetch('/api/logout', { method: 'POST' });
    } finally {
        window.location.href = '/';
    }
}

// ==========================================
// BOOT COMUM (chamar no DOMContentLoaded de cada página)
// ==========================================
function initCommon() {
    initTheme();
    injectCommonStyles();
    injectSocketStatusIndicator();
}

// Auto-inicializa estilos e indicador assim que o DOM estiver pronto
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initCommon);
} else {
    initCommon();
}

// ============================================================
// 📢 POPUP CHAMATIVO — Anúncio Global do Desenvolvedor
// ============================================================
function showAnuncioGlobalPopup(payload) {
    // Evita acúmulo de popups
    document.querySelectorAll('.anuncio-global-overlay').forEach(el => el.remove());

    const tipo = payload.tipo || 'info';
    const titulo = payload.titulo || '';
    const mensagem = payload.msg || '';
    const autor = payload.autor || 'Equipe';
    const timestamp = payload.timestamp || '';

    const ESTILO = {
        info:     { ring: 'ring-blue-400',    grad: 'from-blue-500 to-cyan-500',       icon: 'info',           label: 'INFORMAÇÃO' },
        success:  { ring: 'ring-emerald-400', grad: 'from-emerald-500 to-teal-500',    icon: 'check-circle',   label: 'NOVIDADE'   },
        warning:  { ring: 'ring-amber-400',   grad: 'from-amber-500 to-orange-500',    icon: 'alert-triangle', label: 'ATENÇÃO'    },
        critical: { ring: 'ring-red-400',     grad: 'from-red-500 to-pink-600',        icon: 'alert-octagon',  label: 'URGENTE'    },
    };
    const s = ESTILO[tipo] || ESTILO.info;

    // Limpa título se mensagem já vem com "📌 título\n..."
    let mensagemLimpa = mensagem;
    if (mensagem.startsWith('📌 ')) {
        const idxQuebra = mensagem.indexOf('\n');
        if (idxQuebra > -1) mensagemLimpa = mensagem.substring(idxQuebra + 1).trim();
    }

    const overlay = document.createElement('div');
    overlay.className = 'anuncio-global-overlay fixed inset-0 z-[100] bg-slate-950/80 backdrop-blur-md flex items-center justify-center p-4 animate-fade-in';
    overlay.innerHTML = `
        <div class="relative max-w-lg w-full bg-white dark:bg-slate-900 rounded-3xl shadow-2xl ring-4 ${s.ring}/40 overflow-hidden animate-slide-up">
            <div class="bg-gradient-to-r ${s.grad} p-6 text-white">
                <div class="flex items-center gap-3 mb-2">
                    <div class="w-12 h-12 rounded-2xl bg-white/20 backdrop-blur flex items-center justify-center">
                        <i data-lucide="${s.icon}" class="w-6 h-6"></i>
                    </div>
                    <div>
                        <p class="text-[10px] font-black uppercase tracking-widest opacity-90">${s.label}</p>
                        <p class="text-[10px] opacity-80">Anúncio Global · Forecast SST</p>
                    </div>
                </div>
                ${titulo ? `<h2 class="text-2xl font-black leading-tight mt-3">${escapeHTML(titulo)}</h2>` : ''}
            </div>

            <div class="p-6">
                <p class="text-sm text-slate-700 dark:text-slate-200 leading-relaxed whitespace-pre-wrap">${escapeHTML(mensagemLimpa)}</p>

                <div class="mt-5 pt-4 border-t border-slate-100 dark:border-slate-800 flex items-center justify-between text-[10px] text-slate-400">
                    <span class="flex items-center gap-1.5"><i data-lucide="user" class="w-3 h-3"></i> ${escapeHTML(autor)}</span>
                    <span class="font-mono">${escapeHTML(timestamp)}</span>
                </div>

                <button onclick="fecharAnuncioGlobal(this)"
                        class="mt-5 w-full px-4 py-3 rounded-xl bg-gradient-to-r ${s.grad} hover:opacity-90 text-white text-sm font-black uppercase tracking-wider shadow-lg transition-all flex items-center justify-center gap-2">
                    <i data-lucide="check" class="w-4 h-4"></i>
                    Entendi
                </button>
            </div>
        </div>
    `;

    document.body.appendChild(overlay);
    overlay.addEventListener('click', (e) => {
        if (e.target === overlay) fecharAnuncioGlobal(overlay);
    });

    safeRenderIcons();
}

function fecharAnuncioGlobal(el) {
    const overlay = el.closest('.anuncio-global-overlay') || el;
    if (overlay) overlay.remove();
}

window.showAnuncioGlobalPopup = showAnuncioGlobalPopup;
window.fecharAnuncioGlobal = fecharAnuncioGlobal;

// ==========================================
// EXPORTAÇÕES IMPLÍCITAS NO ESCOPO GLOBAL
// (todas as functions já estão visíveis para os outros JS)
// ==========================================
console.log('✅ common.js carregado.');

