import shutil
import struct
import sys
from types import SimpleNamespace

import pytest

from fluxos_sus.ingest.dbc import ler_dbc, ler_dbf

CAMPOS = [("N_AIH", "C", 13), ("MUNIC_RES", "C", 6), ("DT_INTER", "D", 8), ("VAL_TOT", "N", 10),
          ("NOME", "C", 20)]


def escrever_dbf(caminho, campos, linhas, excluidas=()):
    """DBF mínimo (dBase III), como os que saem dos .dbc do DATASUS."""
    tam_registro = 1 + sum(t for _, _, t in campos)
    tam_cabecalho = 32 + 32 * len(campos) + 1
    cab = struct.pack("<BBBBIHH20x", 0x03, 124, 11, 26, len(linhas), tam_cabecalho, tam_registro)
    for nome, tipo, tam in campos:
        cab += struct.pack("<11sc4xBB14x", nome.encode(), tipo.encode(), tam, 0)
    cab += b"\x0d"
    corpo = b""
    for i, linha in enumerate(linhas):
        corpo += b"*" if i in excluidas else b" "
        for (_, tipo, tam), valor in zip(campos, linha):
            texto = str(valor).encode("iso-8859-1")
            corpo += texto.rjust(tam) if tipo == "N" else texto.ljust(tam)
    caminho.write_bytes(cab + corpo + b"\x1a")
    return caminho


LINHAS = [
    ("5324100000001", "521250", "20240105", "1523.40", "Luziânia"),
    ("5324100000002", "530010", "20240212", "88.00", "Brasília"),
    ("5324100000003", "520025", "20240301", "10.00", "excluída"),
]


def test_ler_dbf_texto_como_gravado(tmp_path):
    dbf = escrever_dbf(tmp_path / "RD.dbf", CAMPOS, LINHAS, excluidas={2})
    df = ler_dbf(dbf)
    assert list(df.columns) == [c[0] for c in CAMPOS]
    assert len(df) == 2  # o registro excluído fica de fora
    assert df["DT_INTER"].tolist() == ["20240105", "20240212"]
    assert df["VAL_TOT"].tolist() == ["1523.40", "88.00"]
    assert df["NOME"].tolist() == ["Luziânia", "Brasília"]
    assert str(df["MUNIC_RES"].dtype) == "string"


def test_ler_dbf_so_colunas_pedidas_na_ordem_pedida(tmp_path):
    dbf = escrever_dbf(tmp_path / "RD.dbf", CAMPOS, LINHAS)
    df = ler_dbf(dbf, ["munic_res", "N_AIH", "NAO_EXISTE"])
    assert list(df.columns) == ["MUNIC_RES", "N_AIH"]
    assert df["N_AIH"].iloc[0] == "5324100000001"


def test_ler_dbf_vazio(tmp_path):
    df = ler_dbf(escrever_dbf(tmp_path / "RD.dbf", CAMPOS, []), ["N_AIH"])
    assert df.empty and list(df.columns) == ["N_AIH"]


def test_ler_dbc_descomprime_e_le(tmp_path, monkeypatch):
    dbf = escrever_dbf(tmp_path / "origem.dbf", CAMPOS, LINHAS)
    dbc = tmp_path / "RDDF2401.dbc"
    dbc.write_bytes(b"comprimido")
    chamadas = []

    def dbc2dbf(entrada, saida):
        chamadas.append(entrada)
        shutil.copy(dbf, saida)

    monkeypatch.setitem(sys.modules, "pyreaddbc", SimpleNamespace(dbc2dbf=dbc2dbf))
    df = ler_dbc(dbc, ["N_AIH", "DT_INTER"])
    assert chamadas == [str(dbc)]
    assert df.shape == (3, 2)


def test_sem_descompressor_explica_como_instalar(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "pyreaddbc", None)
    monkeypatch.setitem(sys.modules, "datasus_dbc", None)
    arquivo = tmp_path / "RDDF2401.dbc"
    arquivo.write_bytes(b"x")
    with pytest.raises(ImportError, match="pip install pyreaddbc"):
        ler_dbc(arquivo)
    with pytest.raises(FileNotFoundError):
        ler_dbc(tmp_path / "nao_existe.dbc")
