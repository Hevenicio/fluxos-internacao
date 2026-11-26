"""Leitura dos arquivos .dbc do DATASUS (DBF comprimido).

Usa o pyreaddbc (tem wheels para Windows, Linux e macOS ARM). Se ele não estiver instalado,
tenta o datasus-dbc para descomprimir e o dbfread para ler o DBF.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pandas as pd

ENCODING = "iso-8859-1"


def _ler_pyreaddbc(caminho: Path) -> pd.DataFrame:
    import pyreaddbc

    return pyreaddbc.read_dbc(str(caminho), encoding=ENCODING)


def _ler_datasus_dbc(caminho: Path) -> pd.DataFrame:
    import datasus_dbc
    from dbfread import DBF

    with tempfile.TemporaryDirectory() as tmp:
        dbf = Path(tmp) / (caminho.stem + ".dbf")
        datasus_dbc.decompress(str(caminho), str(dbf))
        tabela = DBF(str(dbf), encoding=ENCODING, char_decode_errors="replace")
        return pd.DataFrame(iter(tabela))


def _texto(serie: pd.Series) -> pd.Series:
    """Colunas vêm como bytes ou texto, às vezes com espaços; tudo vira texto limpo."""
    if serie.dtype == object:
        serie = serie.map(lambda v: v.decode(ENCODING, "replace") if isinstance(v, bytes) else v)
    return serie.astype("string").str.strip()


def ler_dbc(caminho: str | Path, colunas: list[str] | None = None) -> pd.DataFrame:
    """Lê um .dbc e devolve só as `colunas` pedidas que existirem, todas como texto."""
    caminho = Path(caminho)
    if not caminho.exists():
        raise FileNotFoundError(caminho)
    erros = []
    for leitor in (_ler_pyreaddbc, _ler_datasus_dbc):
        try:
            df = leitor(caminho)
            break
        except ImportError as e:
            erros.append(str(e))
    else:
        raise ImportError(
            "Nenhum leitor de .dbc instalado. Instale com `pip install pyreaddbc` "
            "(ou `pip install datasus-dbc dbfread`). Detalhes: " + "; ".join(erros)
        )
    df.columns = [str(c).upper().strip() for c in df.columns]
    if colunas is not None:
        df = df[[c for c in colunas if c in df.columns]]
    return df.apply(_texto)
