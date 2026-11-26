"""Captcha matemático de uso único (captcha.py)."""
import re

import captcha


def _resposta(pergunta):
    a, op, b = re.match(r"Quanto é (\d+) ([+-]) (\d+)\?", pergunta).groups()
    return int(a) + int(b) if op == "+" else int(a) - int(b)


def test_resposta_certa_e_aceita():
    c = captcha.generate_captcha()
    assert captcha.verify_captcha(c["id"], _resposta(c["question"]))


def test_resposta_certa_como_texto_tambem_vale():
    c = captcha.generate_captcha()
    assert captcha.verify_captcha(c["id"], " %d " % _resposta(c["question"]))


def test_resposta_errada_e_recusada():
    c = captcha.generate_captcha()
    assert not captcha.verify_captcha(c["id"], _resposta(c["question"]) + 1)


def test_captcha_so_vale_uma_vez():
    c = captcha.generate_captcha()
    certa = _resposta(c["question"])
    assert captcha.verify_captcha(c["id"], certa)
    assert not captcha.verify_captcha(c["id"], certa)


def test_captcha_expirado_e_recusado(monkeypatch):
    agora = [1_000_000.0]
    monkeypatch.setattr(captcha.time, "time", lambda: agora[0])
    c = captcha.generate_captcha()
    agora[0] += captcha._TTL_SECONDS + 1
    assert not captcha.verify_captcha(c["id"], _resposta(c["question"]))


def test_id_desconhecido_e_recusado():
    assert not captcha.verify_captcha("nao-existe", 3)
