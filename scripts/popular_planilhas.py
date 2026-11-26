"""
Copia os dados fictícios de demo_data/ para planilhas reais do Google Sheets.

Serve para rodar o app em modo real (DEMO_MODE=0) com as suas próprias planilhas:

  1. Crie uma service account no Google Cloud (APIs Sheets e Drive ativas) e baixe a chave JSON.
  2. Crie 5 planilhas vazias no seu Drive e compartilhe cada uma com o e-mail da
     service account, como Editor.
  3. Coloque os IDs no .env (SPREADSHEET_USERS_ID, LOGIN_SHEET_ID, SPREADSHEET_FORECAST_ID,
     ORCAMENTO_SHEET_ID, REPORTE_SHEET_ID) e rode:

        python scripts/popular_planilhas.py

As abas existentes em cada planilha são apagadas e recriadas.
"""
import gzip
import json
import os
import re
import sys
import time

import gspread
from dotenv import load_dotenv

RAIZ = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
load_dotenv(os.path.join(RAIZ, ".env"))

PLANILHAS = {   # arquivo em demo_data/ -> (variável do .env, título)
    "users": ("SPREADSHEET_USERS_ID", "Forecast SST demo - Usuarios"),
    "login": ("LOGIN_SHEET_ID", "Forecast SST demo - Login"),
    "forecast": ("SPREADSHEET_FORECAST_ID", "Forecast SST demo - Forecast"),
    "orcamento": ("ORCAMENTO_SHEET_ID", "Forecast SST demo - Orcamento"),
    "reporte": ("REPORTE_SHEET_ID", "Forecast SST demo - Reporte"),
}

# O app lê o reporte como número (UNFORMATTED_VALUE); nas outras planilhas lê o texto
# formatado. Por isso, no reporte, "R$ 1.234,56" vira o número 1234.56 com formato de
# moeda; nas outras, o texto é gravado como está.
CELULAS_POR_REQUISICAO = 150_000
NUMERO_BR = re.compile(r"^(?P<s1>-?)(?P<rs>R\$\s?)?(?P<s2>-?)(?P<int>\d{1,3}(?:\.\d{3})+|\d+)(?:,(?P<dec>\d+))?(?P<pct>%?)$")


def _formato(tipo, casas, milhar):
    """Formato do Sheets que reproduz o texto original (casas decimais e separador de milhar)."""
    dec = ("." + "0" * casas) if casas else ""
    base = ("#,##0" if milhar else "0") + dec
    if tipo == "moeda":
        return {"type": "CURRENCY", "pattern": f"[$R$ ]{base};-[$R$ ]{base}"}
    if tipo == "pct":
        return {"type": "PERCENT", "pattern": "0" + dec + "%"}
    return {"type": "NUMBER", "pattern": base}


def _chamar(fn, *args, **kwargs):
    """Repete a chamada quando a cota da API (429) estoura."""
    for tentativa in range(6):
        try:
            return fn(*args, **kwargs)
        except gspread.exceptions.APIError as e:
            if "429" not in str(e) and "RATE_LIMIT" not in str(e) or tentativa == 5:
                raise
            espera = 15 * (tentativa + 1)
            print(f"   cota da API atingida, aguardando {espera}s...")
            time.sleep(espera)


def _valor_reporte(v):
    """Devolve (valor, formato): número + formato quando é número no padrão brasileiro."""
    v = str(v).strip()
    if v.startswith("#"):          # erros de fórmula da planilha original (#N/A, #NAME?)
        return "", None
    m = NUMERO_BR.match(v)
    if not m:
        return v, None
    n = float(m.group("int").replace(".", "") + ("." + m.group("dec") if m.group("dec") else ""))
    if m.group("s1") or m.group("s2"):
        n = -n
    casas = len(m.group("dec") or "")
    milhar = "." in m.group("int") or bool(m.group("rs"))
    if m.group("pct"):
        return n / 100, ("pct", casas, False)
    return n, ("moeda" if m.group("rs") else "numero", casas, milhar)


def _formatos_por_linha(sheet_id, linhas_fmt):
    """Um repeatCell por trecho contínuo de células com o mesmo formato."""
    reqs = []
    for i, fmts in enumerate(linhas_fmt):
        j = 0
        while j < len(fmts):
            f = fmts[j]
            if f is None:
                j += 1
                continue
            k = j
            while k + 1 < len(fmts) and fmts[k + 1] == f:
                k += 1
            reqs.append({"repeatCell": {
                "range": {"sheetId": sheet_id, "startRowIndex": i, "endRowIndex": i + 1,
                          "startColumnIndex": j, "endColumnIndex": k + 1},
                "cell": {"userEnteredFormat": {"numberFormat": _formato(*f)}},
                "fields": "userEnteredFormat.numberFormat"}})
            j = k + 1
    return reqs


def popular(gc, nome, ssid, titulo):
    with gzip.open(os.path.join(RAIZ, "demo_data", nome + ".json.gz"), "rt", encoding="utf-8") as fh:
        abas = json.load(fh)["tabs"]
    ss = _chamar(gc.open_by_key, ssid)
    print(f"{titulo}: {len(abas)} abas")

    antigas = ss.worksheets()
    temp = None
    if not any(w.title == "_tmp" for w in antigas):
        temp = _chamar(ss.add_worksheet, "_tmp", rows=1, cols=1)
    _chamar(ss.batch_update, {"requests": [{"deleteSheet": {"sheetId": w.id}} for w in antigas if w.title != "_tmp"]})

    requests = [{"updateSpreadsheetProperties": {"properties": {"title": titulo, "locale": "pt_BR"},
                                                 "fields": "title,locale"}}]
    for i, (aba, linhas) in enumerate(abas.items()):
        largura = max([len(l) for l in linhas] + [1])
        requests.append({"addSheet": {"properties": {
            "title": aba, "index": i,
            "gridProperties": {"rowCount": max(len(linhas), 1) + 50, "columnCount": largura}}}})
    _chamar(ss.batch_update, {"requests": requests})
    temp = temp or ss.worksheet("_tmp")
    _chamar(ss.del_worksheet, temp)

    ids_abas = {w.title: w.id for w in ss.worksheets()}
    lote, celulas, formatos = [], 0, []

    def enviar():
        nonlocal lote, celulas
        if lote:
            _chamar(ss.values_batch_update, {"valueInputOption": "RAW", "data": lote})
            lote, celulas = [], 0

    for aba, linhas in abas.items():
        if nome == "reporte":
            convertidas = [[_valor_reporte(v) for v in l] for l in linhas]
            linhas = [[v for v, _ in l] for l in convertidas]
            formatos += _formatos_por_linha(ids_abas[aba], [[f for _, f in l] for l in convertidas])
        largura = max([len(l) for l in linhas] + [1])
        linhas = [l + [""] * (largura - len(l)) for l in linhas]
        passo = max(1, CELULAS_POR_REQUISICAO // largura)
        for ini in range(0, len(linhas), passo):
            bloco = linhas[ini:ini + passo]
            nome_aba = aba.replace("'", "''")
            lote.append({"range": f"'{nome_aba}'!A{ini + 1}", "values": bloco})
            celulas += len(bloco) * largura
            if celulas >= CELULAS_POR_REQUISICAO:
                enviar()
    enviar()
    for ini in range(0, len(formatos), 2000):
        _chamar(ss.batch_update, {"requests": formatos[ini:ini + 2000]})
    print(f"   ok: https://docs.google.com/spreadsheets/d/{ssid}")


def main():
    credenciais = os.environ.get("GOOGLE_CREDENTIALS_PATH", os.path.join(RAIZ, "credentials.json"))
    gc = gspread.service_account(filename=credenciais)
    faltando = [var for var, _ in PLANILHAS.values() if not os.environ.get(var)]
    if faltando:
        sys.exit(f"Defina no .env: {', '.join(faltando)}")
    escolhidas = sys.argv[1:] or list(PLANILHAS)   # ex.: python scripts/popular_planilhas.py reporte
    for nome in escolhidas:
        var, titulo = PLANILHAS[nome]
        popular(gc, nome, os.environ[var], titulo)


if __name__ == "__main__":
    main()
