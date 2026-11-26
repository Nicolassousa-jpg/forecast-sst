# ============================================================================
# rate_limit.py
# Sistema simples de rate-limit em memória (thread-safe).
# Armazena contadores em RAM com janela deslizante + cleanup automático.
#
# Uso:
#   from rate_limit import check_rate_limit, register_attempt
#
#   ok, info = check_rate_limit('ip:192.168.1.5', max_attempts=5, window_seconds=900)
#   if not ok:
#       return {'error': 'rate-limited', 'retry_in': info['retry_in']}
#   register_attempt('ip:192.168.1.5')
# ============================================================================

import time
import threading
from collections import defaultdict, deque

# Lock pra acesso concorrente seguro
_lock = threading.RLock()

# Estrutura: { 'chave': deque([timestamp1, timestamp2, ...]) }
_attempts = defaultdict(deque)

# Último cleanup completo (pra evitar varrer toda hora)
_last_cleanup = 0
_CLEANUP_INTERVAL = 300  # 5 min


def _cleanup_expired(now=None):
    """Remove chaves vazias e timestamps antigos."""
    global _last_cleanup
    now = now or time.time()
    if now - _last_cleanup < _CLEANUP_INTERVAL:
        return
    _last_cleanup = now

    # Limita o overhead: máximo 24h de janela
    MAX_AGE = 24 * 3600
    keys_to_delete = []
    for key, timestamps in _attempts.items():
        # Tira timestamps antigos
        while timestamps and (now - timestamps[0]) > MAX_AGE:
            timestamps.popleft()
        if not timestamps:
            keys_to_delete.append(key)
    for key in keys_to_delete:
        del _attempts[key]


def check_rate_limit(key: str, max_attempts: int, window_seconds: int):
    """
    Verifica se a chave ainda pode fazer requisições.

    Args:
        key: identificador único (ex: 'ip:192.168.1.5' ou 'email:joao@acme.example')
        max_attempts: número máximo de tentativas permitidas
        window_seconds: janela de tempo em segundos

    Returns:
        (ok, info)
        ok: True se pode prosseguir, False se ultrapassou o limite
        info: {
            'attempts_used': int,
            'max_attempts': int,
            'retry_in': int (segundos até liberar)
        }
    """
    with _lock:
        now = time.time()
        _cleanup_expired(now)

        timestamps = _attempts[key]

        # Remove timestamps fora da janela
        cutoff = now - window_seconds
        while timestamps and timestamps[0] < cutoff:
            timestamps.popleft()

        attempts_used = len(timestamps)

        if attempts_used >= max_attempts:
            # Já estourou — calcula quando libera
            oldest = timestamps[0]
            retry_in = max(0, int((oldest + window_seconds) - now))
            return False, {
                'attempts_used': attempts_used,
                'max_attempts': max_attempts,
                'retry_in': retry_in
            }

        return True, {
            'attempts_used': attempts_used,
            'max_attempts': max_attempts,
            'retry_in': 0
        }


def register_attempt(key: str):
    """Registra uma tentativa na chave informada."""
    with _lock:
        _attempts[key].append(time.time())


def reset_counter(key: str):
    """Limpa o contador de uma chave (uso em testes ou casos especiais)."""
    with _lock:
        if key in _attempts:
            del _attempts[key]


def get_stats():
    """Debug: retorna estatísticas atuais."""
    with _lock:
        return {
            'total_keys': len(_attempts),
            'total_attempts': sum(len(v) for v in _attempts.values())
        }