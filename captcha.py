# ============================================================================
# captcha.py
# CAPTCHA matemático simples (sem dependências externas).
# Gera pergunta, armazena resposta em memória com TTL de 5min e uso único.
#
# Uso:
#   from captcha import generate_captcha, verify_captcha
#
#   captcha = generate_captcha()
#   # {'id': 'abc123', 'question': 'Quanto é 7 + 3?'}
#
#   ok = verify_captcha(captcha_id='abc123', answer='10')
# ============================================================================

import time
import secrets
import threading
import random

_lock = threading.RLock()

# Estrutura: { captcha_id: {'answer': int, 'created_at': float} }
_captchas = {}

# TTL e cleanup
_TTL_SECONDS = 300  # 5 minutos
_last_cleanup = 0
_CLEANUP_INTERVAL = 60  # 1 min


def _cleanup_expired(now=None):
    """Remove captchas expirados."""
    global _last_cleanup
    now = now or time.time()
    if now - _last_cleanup < _CLEANUP_INTERVAL:
        return
    _last_cleanup = now

    expired = [
        cid for cid, data in _captchas.items()
        if (now - data['created_at']) > _TTL_SECONDS
    ]
    for cid in expired:
        del _captchas[cid]


def generate_captcha() -> dict:
    """
    Gera um novo CAPTCHA matemático simples.

    Returns:
        {
            'id': 'token_url_safe',
            'question': 'Quanto é 7 + 3?'
        }
    """
    with _lock:
        _cleanup_expired()

        # Sorteia operação simples (adição ou subtração com resultado >= 0)
        a = random.randint(1, 9)
        b = random.randint(1, 9)
        op = random.choice(['+', '-'])

        if op == '-' and b > a:
            a, b = b, a  # garante resultado >= 0

        if op == '+':
            answer = a + b
        else:
            answer = a - b

        question = f"Quanto é {a} {op} {b}?"
        captcha_id = secrets.token_urlsafe(16)

        _captchas[captcha_id] = {
            'answer': answer,
            'created_at': time.time()
        }

        return {
            'id': captcha_id,
            'question': question
        }


def verify_captcha(captcha_id: str, answer) -> bool:
    """
    Verifica se a resposta está correta.
    CAPTCHA é de uso único: independente do resultado, é removido após uso.

    Args:
        captcha_id: ID retornado por generate_captcha
        answer: resposta do usuário (string ou int)

    Returns:
        True se correto e dentro do prazo, False caso contrário
    """
    with _lock:
        _cleanup_expired()

        if not captcha_id or captcha_id not in _captchas:
            return False

        data = _captchas.pop(captcha_id)  # remove independente do resultado

        # Verifica TTL
        if (time.time() - data['created_at']) > _TTL_SECONDS:
            return False

        # Tenta converter resposta pra int
        try:
            answer_int = int(str(answer).strip())
        except (ValueError, TypeError):
            return False

        return answer_int == data['answer']


def get_stats():
    """Debug: retorna estatísticas."""
    with _lock:
        return {'active_captchas': len(_captchas)}