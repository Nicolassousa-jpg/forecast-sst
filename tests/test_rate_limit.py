"""Limite de tentativas por chave (rate_limit.py), com o relógio controlado."""
import rate_limit


class Relogio:
    def __init__(self, agora=1_000_000.0):
        self.agora = agora

    def __call__(self):
        return self.agora


def test_bloqueia_ao_atingir_o_limite(monkeypatch):
    monkeypatch.setattr(rate_limit.time, "time", Relogio())
    for _ in range(3):
        ok, _ = rate_limit.check_rate_limit("ip:1", max_attempts=3, window_seconds=60)
        assert ok
        rate_limit.register_attempt("ip:1")

    ok, info = rate_limit.check_rate_limit("ip:1", max_attempts=3, window_seconds=60)
    assert not ok
    assert info["attempts_used"] == 3
    assert 0 < info["retry_in"] <= 60


def test_libera_depois_da_janela(monkeypatch):
    relogio = Relogio()
    monkeypatch.setattr(rate_limit.time, "time", relogio)
    for _ in range(3):
        rate_limit.register_attempt("ip:2")
    assert not rate_limit.check_rate_limit("ip:2", 3, 60)[0]

    relogio.agora += 61
    assert rate_limit.check_rate_limit("ip:2", 3, 60)[0]


def test_reset_counter_zera_as_tentativas():
    for _ in range(5):
        rate_limit.register_attempt("email:a@acme.example")
    rate_limit.reset_counter("email:a@acme.example")
    ok, info = rate_limit.check_rate_limit("email:a@acme.example", 5, 60)
    assert ok and info["attempts_used"] == 0


def test_chaves_sao_independentes():
    for _ in range(2):
        rate_limit.register_attempt("ip:3")
    assert not rate_limit.check_rate_limit("ip:3", 2, 60)[0]
    assert rate_limit.check_rate_limit("ip:4", 2, 60)[0]
