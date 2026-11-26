/* Validador · reporte
   Modal do Reporte Mensal de Custos.
   Parte 11 de 12 — carregar na ordem numérica (escopo global compartilhado). */

// ============================================================
// 📊 REPORTE MENSAL DE CUSTOS
// ============================================================
function openReporteModal() {
    const modal = document.getElementById('modal-reporte-custos');
    if (!modal) return;
    modal.classList.remove('hidden');
    modal.classList.add('flex');
    _initReporteModalSelects();
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function closeReporteModal() {
    const modal = document.getElementById('modal-reporte-custos');
    if (!modal) return;
    modal.classList.add('hidden');
    modal.classList.remove('flex');
}

async function _initReporteModalSelects() {
    const selCad = document.getElementById('reporte-modal-sel-cad');
    const selMes = document.getElementById('reporte-modal-sel-mes');
    if (!selCad) return;

    try {
        const r = await fetch('/api/reporte-custos/abas', { credentials: 'include' });
        if (r.ok) {
            const { abas } = await r.json();
            selCad.innerHTML = '<option value="">🏭 Selecione um CAD...</option>';
            (abas || []).forEach(cad => {
                const o = document.createElement('option');
                o.value = cad; o.textContent = cad;
                selCad.appendChild(o);
            });
        }
    } catch (e) {
        console.warn('[REPORTE MODAL] /api/reporte-custos/abas falhou, usando state.todosCads');
        const cads = state.todosCads.length ? state.todosCads : derivarUnicos('CAD');
        selCad.innerHTML = '<option value="">🏭 Selecione um CAD...</option>';
        cads.forEach(cad => {
            const o = document.createElement('option');
            o.value = cad; o.textContent = cad;
            selCad.appendChild(o);
        });
    }

    if (selMes) {
        const MESES_R = ['JAN','FEV','MAR','ABR','MAI','JUN','JUL','AGO','SET','OUT','NOV','DEZ'];
        selMes.innerHTML = '<option value="all">📅 Todos os meses</option>';
        MESES_R.forEach((m, i) => {
            const o = document.createElement('option');
            o.value = i; o.textContent = m;
            selMes.appendChild(o);
        });
    }

    selCad.addEventListener('change', (e) => {
        const selOriginal = document.getElementById('sel-cad');
        if (selOriginal && e.target.value) {
            selOriginal.innerHTML = '';
            const o = document.createElement('option');
            o.value = e.target.value; o.textContent = e.target.value; o.selected = true;
            selOriginal.appendChild(o);
            selOriginal.dispatchEvent(new Event('change'));
        }
    });

    if (selMes) {
        selMes.addEventListener('change', (e) => {
            const selOriginal = document.getElementById('sel-mes');
            if (selOriginal) {
                selOriginal.value = e.target.value;
                selOriginal.dispatchEvent(new Event('change'));
            }
        });
    }
}

window.openReporteModal  = openReporteModal;
window.closeReporteModal = closeReporteModal;
