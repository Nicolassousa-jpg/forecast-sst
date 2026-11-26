/**
 * ==========================================
 * SECURITY-UTILS.JS
 * Utilitários de segurança para o frontend
 * ==========================================
 */

/**
 * ✅ BUG PREVENTION: Validar e sanitizar input de usuário
 * Bloqueia patterns perigosos como <script>, javascript:, on*=
 */
function isSafeString(str) {
    if (!str) return true;
    const dangerous = /<script|javascript:|on\w+\s*=|onerror|onload|eval\(/gi;
    return !dangerous.test(String(str));
}

/**
 * ✅ BUG PREVENTION: Validar email format
 */
function isValidEmail(email) {
    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    return emailRegex.test(String(email).toLowerCase());
}

/**
 * ✅ BUG PREVENTION: Validar número com limites
 */
function isValidAmount(val, minInclusive = 0.01, maxInclusive = 999999999) {
    const num = parseFloat(val);
    if (isNaN(num)) return false;
    return num >= minInclusive && num <= maxInclusive;
}

/**
 * ✅ BUG PREVENTION: Sanitizar string para evitar CSV injection
 * Escapa aspas duplas e bloqueia patterns perigosos em CSV
 */
function sanitizeCSVField(str) {
    if (!str) return '';
    let sanitized = String(str);
    
    // Bloqueia CSV injection patterns
    if (/^[=+@-]/i.test(sanitized)) {
        sanitized = "'" + sanitized;
    }
    
    // Escapar aspas duplas
    sanitized = sanitized.replace(/"/g, '""');
    
    return sanitized;
}

/**
 * ✅ BUG PREVENTION: Escapar regex patterns para evitar DoS
 */
function escapeRegex(str) {
    return String(str).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * ✅ BUG PREVENTION: Validar que a string não excede tamanho máximo
 */
function validateStringLength(str, maxLength = 1000) {
    return String(str).length <= maxLength;
}

/**
 * ✅ BUG PREVENTION: Rate limiting simples no cliente
 * (Complementa rate limit no servidor)
 */
const clientRateLimits = {};

function checkClientRateLimit(key, maxAttempts = 10, windowMs = 60000) {
    const now = Date.now();
    if (!clientRateLimits[key]) {
        clientRateLimits[key] = [];
    }
    
    // Remover tentativas fora da janela
    clientRateLimits[key] = clientRateLimits[key].filter(t => now - t < windowMs);
    
    // Verificar limite
    if (clientRateLimits[key].length >= maxAttempts) {
        return false;
    }
    
    clientRateLimits[key].push(now);
    return true;
}

/**
 * ✅ BUG PREVENTION: Validar que números em arrays são válidos
 */
function validateNumericArray(arr, maxLength = 12) {
    if (!Array.isArray(arr)) return false;
    if (arr.length > maxLength) return false;
    return arr.every(v => !isNaN(parseFloat(v)) && isFinite(v));
}

/**
 * ✅ BUG PREVENTION: Safe JSON parse com fallback
 */
function safeJSONParse(str, fallback = null) {
    try {
        return JSON.parse(str);
    } catch (e) {
        console.warn('[Security] JSON parse failed:', e);
        return fallback;
    }
}

// Export para uso em outros módulos
if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
        isSafeString,
        isValidEmail,
        isValidAmount,
        sanitizeCSVField,
        escapeRegex,
        validateStringLength,
        checkClientRateLimit,
        validateNumericArray,
        safeJSONParse
    };
}
