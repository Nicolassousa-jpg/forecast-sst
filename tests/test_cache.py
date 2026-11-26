"""Cache com TTL e retry com backoff para a cota do Google (cache.py)."""
import pytest

import cache


def test_valor_reaproveitado_dentro_do_ttl():
    chamadas = []

    @cache.cached(ttl_seconds=60, key_prefix="teste_ttl")
    def ler():
        chamadas.append(1)
        return len(chamadas)

    assert ler() == 1
    assert ler() == 1
    assert len(chamadas) == 1


def test_recalcula_depois_do_ttl(monkeypatch):
    agora = [1_000_000.0]
    monkeypatch.setattr(cache.time, "time", lambda: agora[0])
    chamadas = []

    @cache.cached(ttl_seconds=60, key_prefix="teste_expira")
    def ler():
        chamadas.append(1)
        return len(chamadas)

    assert ler() == 1
    agora[0] += 61
    assert ler() == 2


def test_invalidate_forca_nova_leitura():
    chamadas = []

    @cache.cached(ttl_seconds=60, key_prefix="teste_invalidate")
    def ler():
        chamadas.append(1)
        return len(chamadas)

    ler()
    cache.invalidate("teste_invalidate")
    assert ler() == 2


class ErroDeCota(Exception):
    def __init__(self):
        super().__init__("APIError: [429]: Quota exceeded for quota metric 'Read requests'")


def test_retry_tenta_de_novo_apos_429(monkeypatch):
    esperas = []
    monkeypatch.setattr(cache.time, "sleep", esperas.append)
    tentativas = []

    @cache.sheets_retry(max_attempts=5, base_delay=1.0)
    def ler():
        tentativas.append(1)
        if len(tentativas) < 3:
            raise ErroDeCota()
        return "ok"

    assert ler() == "ok"
    assert len(tentativas) == 3
    assert len(esperas) == 2
    assert 1.0 <= esperas[0] < 2.0   # 1ª espera: base_delay + jitter
    assert 2.0 <= esperas[1] < 3.0   # 2ª espera: dobra (backoff exponencial)


def test_retry_desiste_depois_do_maximo(monkeypatch):
    monkeypatch.setattr(cache.time, "sleep", lambda s: None)
    tentativas = []

    @cache.sheets_retry(max_attempts=3)
    def ler():
        tentativas.append(1)
        raise ErroDeCota()

    with pytest.raises(ErroDeCota):
        ler()
    assert len(tentativas) == 3


def test_erro_que_nao_e_de_cota_nao_tem_retry(monkeypatch):
    monkeypatch.setattr(cache.time, "sleep", lambda s: pytest.fail("não devia esperar"))
    tentativas = []

    @cache.sheets_retry(max_attempts=5)
    def ler():
        tentativas.append(1)
        raise KeyError("coluna")

    with pytest.raises(KeyError):
        ler()
    assert len(tentativas) == 1
