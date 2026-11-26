"""Download dos arquivos RD (AIH reduzida) do SIH no FTP do DATASUS, com cache local.

- Cada arquivo é um mês de competência de uma UF de internação: RD{UF}{AA}{MM}.dbc.
- Arquivos já baixados ficam em data/raw/sih/ e não são baixados de novo (use --refazer para isso).
- Falhas de rede ganham novas tentativas com espera crescente. Arquivo inexistente no FTP
  (competência ainda não publicada) não é erro: volta como "ausente".
- O FTP do DATASUS só responde a conexões vindas do Brasil.
"""

from __future__ import annotations

import ftplib
import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)


def nome_arquivo(uf: str, ano: int, mes: int) -> str:
    return f"RD{uf.upper()}{ano % 100:02d}{mes:02d}.dbc"


def competencias(ano: int, meses_extras: int) -> list[tuple[int, int]]:
    """Competências lidas para um ano de internação: jan-dez do ano + os primeiros meses do seguinte."""
    lista = [(ano, m) for m in range(1, 13)]
    lista += [(ano + 1, m) for m in range(1, meses_extras + 1)]
    return lista


@dataclass
class ResultadoDownload:
    arquivo: str
    caminho: Path | None
    status: str  # "baixado", "cache" ou "ausente"


class ArquivoAusente(Exception):
    """O arquivo não existe no FTP (competência ainda não publicada)."""


def _ftp_padrao(host: str, timeout: float) -> ftplib.FTP:
    ftp = ftplib.FTP(host, timeout=timeout, encoding="latin-1")
    ftp.login()  # anônimo
    return ftp


class ClienteFTP:
    """Conexão reaproveitada entre arquivos, reaberta quando cai."""

    def __init__(
        self,
        host: str,
        pasta: str,
        timeout: float = 120,
        tentativas: int = 4,
        espera: float = 5,
        fabrica: Callable[[str, float], ftplib.FTP] = _ftp_padrao,
        dormir: Callable[[float], None] = time.sleep,
    ):
        self.host, self.pasta, self.timeout = host, pasta, timeout
        self.tentativas, self.espera = tentativas, espera
        self._fabrica, self._dormir = fabrica, dormir
        self._ftp: ftplib.FTP | None = None

    def _conectar(self) -> ftplib.FTP:
        if self._ftp is None:
            self._ftp = self._fabrica(self.host, self.timeout)
            self._ftp.cwd(self.pasta)
        return self._ftp

    def _descartar(self) -> None:
        if self._ftp is not None:
            try:
                self._ftp.close()
            except Exception:  # noqa: BLE001 - conexão já está ruim
                pass
        self._ftp = None

    def fechar(self) -> None:
        if self._ftp is not None:
            try:
                self._ftp.quit()
            except Exception:  # noqa: BLE001
                pass
        self._ftp = None

    def baixar(self, arquivo: str, destino: Path) -> None:
        destino.parent.mkdir(parents=True, exist_ok=True)
        temporario = destino.with_suffix(destino.suffix + ".parcial")
        ultimo_erro: Exception | None = None
        for tentativa in range(1, self.tentativas + 1):
            try:
                ftp = self._conectar()
                with open(temporario, "wb") as f:
                    ftp.retrbinary(f"RETR {arquivo}", f.write)
                temporario.replace(destino)
                return
            except ftplib.error_perm as e:
                temporario.unlink(missing_ok=True)
                if str(e).startswith("550"):
                    raise ArquivoAusente(arquivo) from e
                raise
            except (OSError, EOFError, ftplib.error_temp, ftplib.error_reply) as e:
                temporario.unlink(missing_ok=True)
                ultimo_erro = e
                self._descartar()
                if tentativa < self.tentativas:
                    pausa = self.espera * 2 ** (tentativa - 1)
                    log.warning("%s: falha (%s); nova tentativa em %.0f s", arquivo, e, pausa)
                    self._dormir(pausa)
        raise RuntimeError(f"Não foi possível baixar {arquivo} após {self.tentativas} tentativas: {ultimo_erro}")


def baixar_arquivos(
    cliente: ClienteFTP,
    arquivos: Iterable[str],
    pasta_destino: Path,
    refazer: bool = False,
) -> list[ResultadoDownload]:
    resultados = []
    for arquivo in arquivos:
        destino = Path(pasta_destino) / arquivo
        if destino.exists() and destino.stat().st_size > 0 and not refazer:
            resultados.append(ResultadoDownload(arquivo, destino, "cache"))
            continue
        try:
            cliente.baixar(arquivo, destino)
            log.info("%s baixado (%.1f MB)", arquivo, destino.stat().st_size / 1e6)
            resultados.append(ResultadoDownload(arquivo, destino, "baixado"))
        except ArquivoAusente:
            log.info("%s ainda não está no FTP", arquivo)
            resultados.append(ResultadoDownload(arquivo, None, "ausente"))
    return resultados
