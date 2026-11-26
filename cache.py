"""
Cache em memória com TTL, proteção thundering herd e stale-while-revalidate.

Melhorias em relação ao original:
  - Thundering herd: quando o cache está frio, apenas UMA thread recomputa;
    as demais aguardam o resultado em vez de disparar N chamadas ao Sheets.
  - Stale-while-revalidate: retorna o valor antigo imediatamente enquanto
    atualiza em background (zero downtime no vencimento do TTL).
  - warm(): pré-aquece o cache chamando funções decoradas na inicialização.
  - stats() expandido com informação de entries stale e in-flight.
"""

import threading
import time
import logging
from functools import wraps

logger = logging.getLogger("forecast_sst.cache")

# ─── Armazenamento ────────────────────────────────────────────────────────────
_cache: dict = {}
_cache_lock = threading.RLock()

# Controla quais chaves estão sendo recomputadas agora
# key -> threading.Event  (as threads esperantes fazem .wait())
_computing: dict = {}

# ─── Decorator principal ──────────────────────────────────────────────────────

def cached(
    ttl_seconds: int = 60,
    key_prefix: str = "",
    stale_ttl_seconds: int = 0,   # se > 0, retorna stale enquanto atualiza em bg
):
    """
    Decorator de cache com proteção thundering herd.

    Parâmetros:
        ttl_seconds       — tempo de vida "fresco" do valor.
        key_prefix        — prefixo para agrupar entradas relacionadas.
        stale_ttl_seconds — janela extra (após ttl_seconds) em que o valor
                            vencido ainda pode ser servido enquanto a atualização
                            ocorre em background.  Ex: stale_ttl_seconds=120
                            serve o dado antigo por até 2 min enquanto atualiza.

    Uso:
        @cached(ttl_seconds=120, key_prefix="users", stale_ttl_seconds=300)
        def carregar_usuarios_base():
            ...
    """
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            key = (key_prefix or fn.__name__, args, tuple(sorted(kwargs.items())))
            return _get_or_compute(key, fn, args, kwargs, ttl_seconds, stale_ttl_seconds)
        return wrapper
    return decorator


def _get_or_compute(key, fn, args, kwargs, ttl, stale_ttl):
    """Lógica central: hit, stale-while-revalidate, ou compute-with-dedup."""
    now = time.time()

    # ── Leitura do cache (hot path) ───────────────────────────────────────────
    with _cache_lock:
        entry = _cache.get(key)
        if entry:
            age = now - entry["ts"]

            # Ainda fresco → retorna direto
            if age < ttl:
                return entry["value"]

            # Stale-while-revalidate: serve o dado velho e atualiza em background
            if stale_ttl and age < (ttl + stale_ttl):
                # Só dispara background se não houver outra thread já fazendo
                if key not in _computing:
                    evt = threading.Event()
                    _computing[key] = evt
                    t = threading.Thread(
                        target=_bg_refresh,
                        args=(key, fn, args, kwargs, ttl, evt),
                        daemon=True,
                    )
                    t.start()
                return entry["value"]   # retorna stale imediatamente

    # ── Sem cache válido: precisa computar ────────────────────────────────────
    #    Proteção thundering herd: apenas a 1ª thread computa,
    #    as demais aguardam seu Event.
    event_to_wait = None
    we_compute = False

    with _cache_lock:
        # Checa novamente (outra thread pode ter populado enquanto chegávamos aqui)
        entry = _cache.get(key)
        if entry and (time.time() - entry["ts"] < ttl):
            return entry["value"]

        if key in _computing:
            event_to_wait = _computing[key]
        else:
            evt = threading.Event()
            _computing[key] = evt
            we_compute = True

    if event_to_wait is not None:
        # Espera até 30s pela thread que está computando
        event_to_wait.wait(timeout=30)
        with _cache_lock:
            entry = _cache.get(key)
            if entry:
                return entry["value"]
        # Fallback: computa de qualquer jeito se o evento não resolveu
        return fn(*args, **kwargs)

    # Esta thread é a responsável pelo cálculo
    try:
        value = fn(*args, **kwargs)
        with _cache_lock:
            _cache[key] = {"ts": time.time(), "value": value}
            evt = _computing.pop(key, None)
        if evt:
            evt.set()
        return value
    except Exception:
        with _cache_lock:
            evt = _computing.pop(key, None)
        if evt:
            evt.set()
        raise


def _bg_refresh(key, fn, args, kwargs, ttl, evt):
    """Atualiza o cache em background (usado pelo stale-while-revalidate)."""
    try:
        value = fn(*args, **kwargs)
        with _cache_lock:
            _cache[key] = {"ts": time.time(), "value": value}
            _computing.pop(key, None)
        logger.debug(f"[cache] bg_refresh OK: {key[0]}")
    except Exception as e:
        with _cache_lock:
            _computing.pop(key, None)
        logger.warning(f"[cache] bg_refresh falhou para {key[0]}: {e}")
    finally:
        evt.set()


# ─── Controle manual ──────────────────────────────────────────────────────────

def invalidate(key_prefix: str = None):
    """Invalida todo o cache ou apenas entradas com determinado prefixo."""
    with _cache_lock:
        if key_prefix is None:
            _cache.clear()
            logger.debug("[cache] invalidate: cache completamente limpo")
        else:
            keys_to_remove = [k for k in _cache if k[0] == key_prefix]
            for k in keys_to_remove:
                _cache.pop(k, None)
            logger.debug(f"[cache] invalidate: {len(keys_to_remove)} entradas removidas (prefix={key_prefix})")


def get_raw(key_prefix: str, *args, **kwargs):
    """Lê um valor do cache sem recomputar (retorna None se ausente/vencido)."""
    key = (key_prefix, args, tuple(sorted(kwargs.items())))
    with _cache_lock:
        entry = _cache.get(key)
        return entry["value"] if entry else None


def warm(funcs_and_args: list):
    """
    Pré-aquece o cache chamando funções em paralelo.

    Parâmetro:
        funcs_and_args — lista de (fn, args, kwargs)

    Exemplo no bootstrap:
        from cache import warm
        warm([
            (carregar_usuarios_base, (), {}),
            (ler_aba_realizado,      (), {}),
            (ler_aba_orcamento,      (), {}),
        ])
    """
    threads = []
    for fn, args, kwargs in funcs_and_args:
        t = threading.Thread(
            target=_safe_call,
            args=(fn, args, kwargs),
            daemon=True,
        )
        threads.append(t)
        t.start()
    for t in threads:
        t.join(timeout=60)   # não trava o bootstrap mais de 60s por função
    logger.info(f"[cache] warm: {len(funcs_and_args)} funções pré-aquecidas")


def _safe_call(fn, args, kwargs):
    try:
        fn(*args, **kwargs)
    except Exception as e:
        logger.warning(f"[cache] warm: falha em {fn.__name__}: {e}")


# ─── Background auto-refresh ──────────────────────────────────────────────────

def start_background_refresher(funcs_and_args: list, interval_seconds: int = 55):
    """
    Dispara uma thread daemon que reaquece o cache periodicamente.

    🆕 Agora com staggering: as funções são chamadas espalhadas no tempo
    em vez de todas juntas, evitando pico de reads no Sheets a cada ciclo.
    """
    def _loop():
        # Espera tempo inicial aleatório antes do 1º ciclo
        # (evita que 2 instâncias do Render façam refresh no mesmo segundo)
        time.sleep(_random.uniform(0, interval_seconds * 0.5))

        n = max(1, len(funcs_and_args))
        # Espalha as N funções dentro da janela de interval_seconds
        # Ex: 7 funções em 55s → 1 a cada ~7.8s
        spacing = max(0.5, interval_seconds / (n + 1))

        while True:
            for fn, args, kwargs in funcs_and_args:
                _safe_call(fn, args, kwargs)
                time.sleep(spacing)
            # Pequena pausa adicional + jitter ao final do ciclo
            time.sleep(_random.uniform(0, spacing))

    t = threading.Thread(target=_loop, daemon=True, name="cache-auto-refresh")
    t.start()
    logger.info(
        f"[cache] auto-refresh iniciado "
        f"(intervalo={interval_seconds}s, funções={len(funcs_and_args)}, "
        f"spacing≈{max(0.5, interval_seconds/(len(funcs_and_args)+1)):.1f}s/fn)"
    )
    

# ─── Diagnóstico ──────────────────────────────────────────────────────────────

def stats():
    """Retorna estatísticas do cache para o endpoint /api/dev/cache."""
    with _cache_lock:
        now = time.time()
        entries = []
        for k, v in _cache.items():
            age = round(now - v["ts"], 1)
            entries.append({
                "key":          str(k[0]),
                "args":         str(k[1]) if k[1] else None,
                "kwargs":       dict(k[2]) if k[2] else None,
                "age_seconds":  age,
                "in_flight":    k in _computing,
            })
        return {
            "total_entries":    len(_cache),
            "total_in_flight":  len(_computing),
            "keys":             entries,
        }
    
# ─── Retry com backoff para quota 429 ─────────────────────────────────────────

import random as _random

def sheets_retry(max_attempts: int = 5, base_delay: float = 1.0):
    """
    Decorator de retry com backoff exponencial + jitter para erros 429/503
    do Google Sheets API.

    Uso:
        @sheets_retry(max_attempts=5)
        @cached(ttl_seconds=60)
        def ler_aba_realizado():
            ...

    Comportamento:
        - Tentativa 1: imediata
        - Tentativa 2: ~1-2s
        - Tentativa 3: ~2-3s
        - Tentativa 4: ~4-5s
        - Tentativa 5: ~8-9s
        Total máx ~17s antes de propagar a falha.
    """
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            attempt = 0
            last_exc = None
            while attempt < max_attempts:
                try:
                    return fn(*args, **kwargs)
                except Exception as e:
                    last_exc = e
                    status = _extract_status_code(e)
                    msg = str(e)

                    # Só faz retry em erros recuperáveis
                    is_quota = (
                        status in (429, 503, 500, 502, 504)
                        or "Quota exceeded" in msg
                        or "RATE_LIMIT_EXCEEDED" in msg
                        or "rateLimitExceeded" in msg
                        or "userRateLimitExceeded" in msg
                    )

                    if not is_quota:
                        raise

                    attempt += 1
                    if attempt >= max_attempts:
                        logger.error(
                            f"[sheets_retry] {fn.__name__} falhou após "
                            f"{max_attempts} tentativas (último status={status})"
                        )
                        raise

                    # Backoff exponencial + jitter de até 1s
                    delay = base_delay * (2 ** (attempt - 1)) + _random.uniform(0, 1)
                    logger.warning(
                        f"[sheets_retry] {fn.__name__} → status {status}, "
                        f"aguardando {delay:.1f}s (tentativa {attempt}/{max_attempts})"
                    )
                    time.sleep(delay)
            if last_exc:
                raise last_exc
            return None
        return wrapper
    return decorator


def _extract_status_code(exc):
    """Tenta extrair status HTTP de diferentes tipos de exception."""
    try:
        if hasattr(exc, "resp") and hasattr(exc.resp, "status"):
            return int(exc.resp.status)
        if hasattr(exc, "response") and hasattr(exc.response, "status_code"):
            return int(exc.response.status_code)
        if hasattr(exc, "code"):
            return int(exc.code)
        msg = str(exc)
        if "429" in msg or "Quota exceeded" in msg:
            return 429
        if "503" in msg:
            return 503
    except Exception:
        pass
    return None


# ─── Jitter para TTLs (anti-sincronização) ────────────────────────────────────

def jittered(value: int, pct: float = 0.15) -> int:
    """
    Retorna `value` com variação aleatória de ±pct para evitar
    invalidação sincronizada de múltiplos caches no mesmo segundo.

    Ex: jittered(60, 0.15)  → entre 51 e 69 segundos.
    """
    delta = value * pct
    return int(value + _random.uniform(-delta, delta))