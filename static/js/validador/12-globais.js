/* Validador · globais
   Escape de atributos e funções expostas ao HTML (onclick).
   Parte 12 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ==========================================
// HELPER ESCAPE ATRIBUTOS
// ==========================================
function escapeAttr(str) {
    return String(str || '')
        .replace(/&/g,  '&amp;')
        .replace(/"/g,  '&quot;')
        .replace(/'/g,  '&#39;')
        .replace(/</g,  '&lt;')
        .replace(/>/g,  '&gt;');
}

// ==========================================
// EXPÕE FUNÇÕES PRO ESCOPO GLOBAL
// ==========================================
window.state                    = state;
window.toggleDropdown           = toggleDropdown;
window.toggleDropdownOption     = toggleDropdownOption;
window.selectAllDropdown        = selectAllDropdown;
window.clearDropdown            = clearDropdown;
window.filterDropdownOptions    = filterDropdownOptions;
window.handleClusterChange      = handleClusterChange;
window.limparFiltros            = limparFiltros;
window.onRangeChange            = onRangeChange;
window.switchValidadorTab       = switchValidadorTab;
window.switchViewType           = switchViewType;
window.openSolicitacaoDetail    = openSolicitacaoDetail;
window.closeSolicitacaoDetail   = closeSolicitacaoDetail;
window.approveSolicitacao       = approveSolicitacao;
window.rejectSolicitacao        = rejectSolicitacao;
window.closeComentarioModal     = closeComentarioModal;
window.submitComentarioModal    = submitComentarioModal;
window.updateHeroCounter        = updateHeroCounter;
window.renderCockpitDetailTable = renderCockpitDetailTable;
