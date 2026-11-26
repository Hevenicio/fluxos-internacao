import ftplib

import pytest

from fluxos_sus.ingest.ftp_sih import ClienteFTP, baixar_arquivos, competencias, nome_arquivo


class FTPFalso:
    """Imita ftplib.FTP: cada arquivo tem uma lista de respostas (bytes ou exceção) consumida em ordem."""

    def __init__(self, respostas):
        self.respostas = respostas
        self.pastas = []

    def cwd(self, pasta):
        self.pastas.append(pasta)

    def retrbinary(self, comando, callback):
        nome = comando.split()[1]
        r = self.respostas[nome].pop(0)
        if isinstance(r, Exception):
            callback(b"parte")
            raise r
        callback(r)

    def close(self):
        pass

    def quit(self):
        pass


def cliente(respostas, pausas, conexoes=None):
    def fabrica(host, timeout):
        if conexoes is not None:
            conexoes.append(host)
        return FTPFalso(respostas)

    return ClienteFTP("ftp.exemplo", "/Dados", tentativas=3, espera=5, fabrica=fabrica, dormir=pausas.append)


def test_nome_e_competencias():
    assert nome_arquivo("df", 2024, 3) == "RDDF2403.dbc"
    c = competencias(2024, 3)
    assert len(c) == 15 and c[0] == (2024, 1) and c[-1] == (2025, 3)


def test_nova_tentativa_depois_de_falha_de_rede(tmp_path):
    pausas, conexoes = [], []
    respostas = {"RDDF2401.dbc": [ConnectionResetError("caiu"), b"conteudo"]}
    r = baixar_arquivos(cliente(respostas, pausas, conexoes), ["RDDF2401.dbc"], tmp_path)
    assert r[0].status == "baixado"
    assert (tmp_path / "RDDF2401.dbc").read_bytes() == b"conteudo"
    assert pausas == [5] and len(conexoes) == 2  # reconectou
    assert not list(tmp_path.glob("*.parcial"))


def test_arquivo_ainda_nao_publicado(tmp_path):
    respostas = {"RDDF2503.dbc": [ftplib.error_perm("550 Arquivo não encontrado")]}
    r = baixar_arquivos(cliente(respostas, []), ["RDDF2503.dbc"], tmp_path)
    assert r[0].status == "ausente" and not (tmp_path / "RDDF2503.dbc").exists()


def test_desiste_depois_das_tentativas(tmp_path):
    pausas = []
    respostas = {"RDDF2401.dbc": [TimeoutError()] * 3}
    with pytest.raises(RuntimeError, match="3 tentativas"):
        baixar_arquivos(cliente(respostas, pausas), ["RDDF2401.dbc"], tmp_path)
    assert pausas == [5, 10]
    assert not list(tmp_path.iterdir())


def test_cache(tmp_path):
    (tmp_path / "RDDF2401.dbc").write_bytes(b"ja estava")
    respostas = {"RDDF2401.dbc": [b"novo"]}
    r = baixar_arquivos(cliente(respostas, []), ["RDDF2401.dbc"], tmp_path)
    assert r[0].status == "cache" and (tmp_path / "RDDF2401.dbc").read_bytes() == b"ja estava"
    r = baixar_arquivos(cliente(respostas, []), ["RDDF2401.dbc"], tmp_path, refazer=True)
    assert r[0].status == "baixado" and (tmp_path / "RDDF2401.dbc").read_bytes() == b"novo"
