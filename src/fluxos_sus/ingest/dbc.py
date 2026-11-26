"""Leitura dos arquivos .dbc do DATASUS (DBF comprimido).

Dois passos:
1. descomprimir o .dbc em .dbf com o pyreaddbc (tem wheels para Windows, Linux e macOS);
   sem ele, tenta o datasus-dbc;
2. ler o .dbf com o leitor deste módulo, que pega só as colunas pedidas e devolve tudo como
   texto, do jeito que está gravado no arquivo (datas como AAAAMMDD, códigos com zeros à esquerda).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

ENCODING = "iso-8859-1"


def _descomprimir(dbc: Path, dbf: Path) -> None:
    erros = []
    try:
        from pyreaddbc import dbc2dbf

        dbc2dbf(str(dbc), str(dbf))
        return
    except ImportError as e:
        erros.append(f"pyreaddbc: {e}")
    try:
        import datasus_dbc

        datasus_dbc.decompress(str(dbc), str(dbf))
        return
    except ImportError as e:
        erros.append(f"datasus-dbc: {e}")
    raise ImportError(
        "Nenhum descompressor de .dbc instalado. Instale com `pip install pyreaddbc` "
        "(ou `pip install datasus-dbc`). Detalhes: " + "; ".join(erros)
    )


def campos_dbf(cabecalho: bytes) -> list[tuple[str, str, int, int]]:
    """(nome, tipo, posição no registro, tamanho) de cada campo, a partir do cabeçalho do DBF."""
    tam_cabecalho = int.from_bytes(cabecalho[8:10], "little")
    campos, pos, inicio = [], 32, 1  # o byte 0 de cada registro marca exclusão
    while pos + 32 <= tam_cabecalho and cabecalho[pos] != 0x0D:
        d = cabecalho[pos:pos + 32]
        nome = d[:11].split(b"\x00")[0].decode("ascii", "replace").strip().upper()
        tamanho = d[16]
        campos.append((nome, chr(d[11]), inicio, tamanho))
        inicio += tamanho
        pos += 32
    return campos


def ler_dbf(caminho: str | Path, colunas: list[str] | None = None) -> pd.DataFrame:
    """Lê um .dbf e devolve as `colunas` pedidas que existirem, como texto sem espaços nas pontas.

    Registros marcados como excluídos ficam de fora. Os registros têm tamanho fixo, então cada
    coluna é recortada de uma vez com numpy, sem percorrer linha por linha.
    """
    dados = Path(caminho).read_bytes()
    n_declarado = int.from_bytes(dados[4:8], "little")
    tam_cabecalho = int.from_bytes(dados[8:10], "little")
    tam_registro = int.from_bytes(dados[10:12], "little")
    campos = campos_dbf(dados[:tam_cabecalho])
    soma = 1 + sum(c[3] for c in campos)
    if soma != tam_registro:
        raise ValueError(f"{caminho}: campos somam {soma} bytes, mas o registro tem {tam_registro}")

    n = min(n_declarado, (len(dados) - tam_cabecalho) // tam_registro)
    registros = np.frombuffer(dados, dtype=np.uint8, count=n * tam_registro, offset=tam_cabecalho)
    registros = registros.reshape(n, tam_registro)
    registros = registros[registros[:, 0] != ord("*")]

    pedidas = None if colunas is None else {c.upper() for c in colunas}
    saida = {}
    for nome, _tipo, inicio, tamanho in campos:
        if pedidas is not None and nome not in pedidas:
            continue
        bloco = np.ascontiguousarray(registros[:, inicio:inicio + tamanho]).view(f"S{tamanho}").ravel()
        saida[nome] = pd.Series(bloco, dtype=object).str.decode(ENCODING, "replace").str.strip().astype("string")
    ordem = list(saida) if colunas is None else [c.upper() for c in colunas if c.upper() in saida]
    return pd.DataFrame(saida, columns=ordem)


def ler_dbc(caminho: str | Path, colunas: list[str] | None = None) -> pd.DataFrame:
    """Lê um .dbc e devolve só as `colunas` pedidas que existirem, todas como texto."""
    caminho = Path(caminho)
    if not caminho.exists():
        raise FileNotFoundError(caminho)
    with tempfile.TemporaryDirectory() as tmp:
        dbf = Path(tmp) / (caminho.stem + ".dbf")
        _descomprimir(caminho, dbf)
        return ler_dbf(dbf, colunas)
