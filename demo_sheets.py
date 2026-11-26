"""
demo_sheets.py — Google Sheets em memória para o modo demonstração.

Quando DEMO_MODE=1, cada módulo que abriria um cliente gspread recebe um
DemoClient. Ele expõe o mesmo subconjunto da API do gspread que o app usa
(open_by_key, worksheet, get_all_values, update, append_row, ...) e lê as
abas de demo_data/<planilha>.json.gz.

Todos os dados desses arquivos são fictícios (gerados/embaralhados); nada é
gravado de volta em disco: as alterações vivem só enquanto o processo roda.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import threading

import gspread
from gspread.utils import a1_to_rowcol, rowcol_to_a1

DEMO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_data")

# chave da planilha (o valor das variáveis *_SHEET_ID no modo demo) -> arquivo
DEMO_KEYS = {
    "demo-users": "users",
    "demo-login": "login",
    "demo-forecast": "forecast",
    "demo-orcamento": "orcamento",
    "demo-reporte": "reporte",
}


def is_demo() -> bool:
    return os.environ.get("DEMO_MODE", "0").strip().lower() in ("1", "true", "yes")


def apply_demo_env() -> None:
    """Preenche as variáveis de ambiente que o app exige com valores de demo."""
    defaults = {
        "SPREADSHEET_USERS_ID": "demo-users",
        "USERS_SHEET_ID": "demo-users",
        "LOGIN_SHEET_ID": "demo-login",
        "SPREADSHEET_FORECAST_ID": "demo-forecast",
        "HEATMAP_BUDGET_ID": "demo-forecast",
        "ORCAMENTO_SHEET_ID": "demo-orcamento",
        "REPORTE_SHEET_ID": "demo-reporte",
        "REPORTE_DETALHADO_ID": "demo-orcamento",
        "SAP_SHEET_ID": "demo-sap",
    }
    for k, v in defaults.items():
        os.environ[k] = v


_A1_RANGE = re.compile(r"^([A-Za-z]+[0-9]+)(?::([A-Za-z]+[0-9]+))?$")


def _cell_str(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


class _Cell:
    def __init__(self, row, col, value=""):
        self.row, self.col, self.value = row, col, value

    @property
    def address(self):
        return rowcol_to_a1(self.row, self.col)


class DemoWorksheet:
    def __init__(self, spreadsheet, title, rows, ws_id):
        self.spreadsheet = spreadsheet
        self.title = title
        self.id = ws_id
        self._rows = [list(map(_cell_str, r)) for r in rows]
        self._lock = threading.RLock()

    # ── metadados ───────────────────────────────────────────────
    @property
    def row_count(self):
        return max(len(self._rows), 1000)

    @property
    def col_count(self):
        return max([len(r) for r in self._rows] + [26])

    # ── leitura ─────────────────────────────────────────────────
    def get_all_values(self, *a, **k):
        with self._lock:
            width = max([len(r) for r in self._rows] + [0])
            rows = [r + [""] * (width - len(r)) for r in self._rows]
            while rows and not any(c.strip() for c in rows[-1]):
                rows.pop()
            return [list(r) for r in rows]

    def get_values(self, range_name=None, *a, **k):
        if range_name:
            return self.get(range_name)
        return self.get_all_values()

    def get_all_records(self, head=1, *a, **k):
        values = self.get_all_values()
        if len(values) < head:
            return []
        header = values[head - 1]
        out = []
        for row in values[head:]:
            out.append({header[i]: _num(row[i]) if i < len(row) else "" for i in range(len(header))})
        return out

    def row_values(self, row, *a, **k):
        with self._lock:
            if row - 1 < len(self._rows):
                r = list(self._rows[row - 1])
                while r and r[-1] == "":
                    r.pop()
                return r
            return []

    def col_values(self, col, *a, **k):
        with self._lock:
            vals = [r[col - 1] if col - 1 < len(r) else "" for r in self._rows]
            while vals and vals[-1] == "":
                vals.pop()
            return vals

    def cell(self, row, col, *a, **k):
        with self._lock:
            v = self._rows[row - 1][col - 1] if row - 1 < len(self._rows) and col - 1 < len(self._rows[row - 1]) else ""
            return _Cell(row, col, v)

    def range(self, *args, **k):
        """range("A1:C3") ou range(linha1, col1, linha2, col2) -> lista de células."""
        if len(args) == 4:
            r1, c1, r2, c2 = args
        else:
            r1, c1, r2, c2 = self._bounds(args[0])
        with self._lock:
            return [self.cell(r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]

    def acell(self, label, *a, **k):
        r, c = a1_to_rowcol(label)
        return self.cell(r, c)

    def get(self, range_name, *a, **k):
        r1, c1, r2, c2 = self._bounds(range_name)
        with self._lock:
            out = []
            for r in range(r1, r2 + 1):
                row = self._rows[r - 1] if r - 1 < len(self._rows) else []
                out.append([row[c - 1] if c - 1 < len(row) else "" for c in range(c1, c2 + 1)])
            return out

    def find(self, query, *a, **k):
        with self._lock:
            for ri, row in enumerate(self._rows, 1):
                for ci, v in enumerate(row, 1):
                    if (query.search(v) if hasattr(query, "search") else v == str(query)):
                        return _Cell(ri, ci, v)
        return None

    def findall(self, query, *a, **k):
        out = []
        with self._lock:
            for ri, row in enumerate(self._rows, 1):
                for ci, v in enumerate(row, 1):
                    if (query.search(v) if hasattr(query, "search") else v == str(query)):
                        out.append(_Cell(ri, ci, v))
        return out

    # ── escrita ─────────────────────────────────────────────────
    def _ensure(self, row, col):
        while len(self._rows) < row:
            self._rows.append([])
        r = self._rows[row - 1]
        if len(r) < col:
            r.extend([""] * (col - len(r)))

    def _set(self, row, col, value):
        self._ensure(row, col)
        self._rows[row - 1][col - 1] = _cell_str(value)

    def _bounds(self, range_name):
        rng = str(range_name).split("!")[-1].replace("$", "")
        m = _A1_RANGE.match(rng)
        if m:
            r1, c1 = a1_to_rowcol(m.group(1))
            r2, c2 = a1_to_rowcol(m.group(2)) if m.group(2) else (r1, c1)
            return r1, c1, r2, c2
        # colunas inteiras ("A:C") ou linhas inteiras ("2:5")
        if re.match(r"^[A-Za-z]+:[A-Za-z]+$", rng):
            a, b = rng.split(":")
            return 1, a1_to_rowcol(a + "1")[1], max(len(self._rows), 1), a1_to_rowcol(b + "1")[1]
        if re.match(r"^\d+:\d+$", rng):
            a, b = map(int, rng.split(":"))
            return a, 1, b, self.col_count
        r, c = a1_to_rowcol(rng)
        return r, c, r, c

    def _write_block(self, top, left, values):
        if values and not isinstance(values[0], (list, tuple)):
            values = [values]
        for i, row in enumerate(values):
            for j, v in enumerate(row):
                self._set(top + i, left + j, v)

    def update(self, *args, **kwargs):
        """Aceita as duas assinaturas do gspread: update(range, values) e update(values, range)."""
        range_name = kwargs.pop("range_name", None)
        values = kwargs.pop("values", None)
        for a in args:
            if isinstance(a, str) and range_name is None:
                range_name = a
            elif values is None:
                values = a
        if values is None:
            values = [[]]
        with self._lock:
            if not isinstance(values, (list, tuple)):
                values = [[values]]
            r1, c1 = self._bounds(range_name or "A1")[:2]
            self._write_block(r1, c1, values)
        return {"updatedRange": range_name}

    def update_acell(self, label, value):
        r, c = a1_to_rowcol(label)
        self.update_cell(r, c, value)

    def update_cell(self, row, col, value):
        with self._lock:
            self._set(row, col, value)

    def update_cells(self, cells, *a, **k):
        with self._lock:
            for c in cells:
                self._set(c.row, c.col, c.value)

    def batch_update(self, data, *a, **k):
        with self._lock:
            for item in data:
                r1, c1 = self._bounds(item.get("range", "A1"))[:2]
                self._write_block(r1, c1, item.get("values", [[]]))

    def append_row(self, values, *a, **k):
        with self._lock:
            last = len(self.get_all_values())
            self._rows = self._rows[:last]
            self._rows.append([_cell_str(v) for v in values])

    def append_rows(self, values, *a, **k):
        for v in values:
            self.append_row(v)

    def insert_row(self, values, index=1, *a, **k):
        with self._lock:
            self._rows.insert(index - 1, [_cell_str(v) for v in values])

    def insert_rows(self, values, row=1, *a, **k):
        with self._lock:
            for i, v in enumerate(values):
                self._rows.insert(row - 1 + i, [_cell_str(x) for x in v])

    def delete_rows(self, start_index, end_index=None):
        end_index = end_index or start_index
        with self._lock:
            del self._rows[start_index - 1:end_index]

    def clear(self):
        with self._lock:
            self._rows = []

    def batch_clear(self, ranges):
        with self._lock:
            for rng in ranges:
                r1, c1, r2, c2 = self._bounds(rng)
                for r in range(r1, min(r2, len(self._rows)) + 1):
                    for c in range(c1, c2 + 1):
                        if c - 1 < len(self._rows[r - 1]):
                            self._rows[r - 1][c - 1] = ""

    def resize(self, *a, **k):
        pass

    def add_rows(self, *a, **k):
        pass

    def format(self, *a, **k):
        pass

    def freeze(self, *a, **k):
        pass

    def __repr__(self):
        return f"<DemoWorksheet {self.title!r}>"


def _num(v):
    """get_all_records do gspread converte números; imitamos o essencial."""
    if isinstance(v, str) and re.fullmatch(r"-?\d+", v.strip() or "x"):
        try:
            return int(v)
        except ValueError:
            return v
    return v


class DemoSpreadsheet:
    def __init__(self, key, title, tabs):
        self.id = key
        self.title = title
        self._lock = threading.RLock()
        self._sheets = [DemoWorksheet(self, t, rows, 1000 + i) for i, (t, rows) in enumerate(tabs.items())]

    def worksheets(self, *a, **k):
        return list(self._sheets)

    def worksheet(self, title):
        for ws in self._sheets:
            if ws.title == title:
                return ws
        raise gspread.exceptions.WorksheetNotFound(title)

    def get_worksheet(self, index):
        return self._sheets[index] if index < len(self._sheets) else None

    @property
    def sheet1(self):
        return self._sheets[0]

    def add_worksheet(self, title, rows=100, cols=26, *a, **k):
        with self._lock:
            ws = DemoWorksheet(self, title, [], 1000 + len(self._sheets))
            self._sheets.append(ws)
            return ws

    def del_worksheet(self, ws):
        with self._lock:
            self._sheets = [s for s in self._sheets if s is not ws]

    def batch_update(self, *a, **k):
        return {}

    def values_batch_get(self, ranges, params=None):
        """Lê vários intervalos "'Aba'!A1:B2" de uma vez, como a API do Sheets."""
        unformatted = (params or {}).get("valueRenderOption") == "UNFORMATTED_VALUE"
        value_ranges = []
        for rng in ranges:
            tab, _, cells = rng.rpartition("!")
            tab = tab.strip("'")
            try:
                values = self.worksheet(tab).get(cells)
            except gspread.exceptions.WorksheetNotFound:
                values = []
            if unformatted:
                values = [[_unformat(v) for v in row] for row in values]
            value_ranges.append({"range": rng, "values": values})
        return {"spreadsheetId": self.id, "valueRanges": value_ranges}

    def __repr__(self):
        return f"<DemoSpreadsheet {self.title!r}>"


def _unformat(v):
    """'R$ 1.234,56' -> 1234.56 (o que a API devolve com UNFORMATTED_VALUE)."""
    s = str(v).strip().replace("R$", "").replace(" ", "")
    if not s:
        return ""
    neg = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("-()")
    if re.fullmatch(r"\d{1,3}(\.\d{3})*(,\d+)?|\d+(,\d+)?", s):
        n = float(s.replace(".", "").replace(",", "."))
        return -n if neg else n
    return v


class _DemoAuth:
    valid = True
    token = "demo"

    def refresh(self, *a, **k):
        pass


class _DemoHttp:
    auth = _DemoAuth()


class DemoClient:
    _cache: dict = {}
    _lock = threading.RLock()
    http_client = _DemoHttp()

    def open_by_key(self, key):
        name = DEMO_KEYS.get(key)
        if not name:
            raise gspread.exceptions.SpreadsheetNotFound(f"Planilha de demo desconhecida: {key}")
        with self._lock:
            if name not in self._cache:
                path = os.path.join(DEMO_DIR, name + ".json.gz")
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    data = json.load(fh)
                self._cache[name] = DemoSpreadsheet(key, data.get("title", name), data["tabs"])
            return self._cache[name]

    def open(self, title):
        for key in DEMO_KEYS:
            ss = self.open_by_key(key)
            if ss.title == title:
                return ss
        raise gspread.exceptions.SpreadsheetNotFound(title)


_client = DemoClient()


def get_demo_client() -> DemoClient:
    return _client
