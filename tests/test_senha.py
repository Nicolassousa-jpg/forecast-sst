"""Regras de senha forte (auth_sheet.validar_senha_forte)."""
import pytest

from auth_sheet import validar_senha_forte


@pytest.mark.parametrize("senha, trecho_do_erro", [
    ("ab1", "pelo menos 8 caracteres"),
    ("somenteletras", "pelo menos 1 número"),
    ("1234567890", "pelo menos 1 letra"),
    ("senha1234", "muito comum"),
    ("", "pelo menos 8 caracteres"),
])
def test_senha_fraca_e_recusada(senha, trecho_do_erro):
    erros = validar_senha_forte(senha)
    assert any(trecho_do_erro in e for e in erros), erros


def test_senha_valida_nao_tem_erros():
    assert validar_senha_forte("Planejamento2026") == []
