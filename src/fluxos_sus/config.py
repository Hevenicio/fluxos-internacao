"""Leitura da configuração (config/settings.yaml)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

RAIZ = Path(__file__).resolve().parents[2]
CONFIG_PADRAO = RAIZ / "config" / "settings.yaml"

UFS_BRASIL = [
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA",
    "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
]


@dataclass
class Config:
    anos: list[int]
    meses_extras: int
    ufs: list[str]
    ident_validos: list[int]
    deduplicar_aih: bool
    nome_caso: str
    origens: list[dict[str, Any]]
    destinos: list[dict[str, Any]]
    ftp_host: str
    ftp_pasta: str
    ftp_tentativas: int
    ftp_espera: float
    ftp_timeout: float
    dir_dados: Path
    dir_saidas: Path
    bruto: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def dir_raw(self) -> Path:
        """Arquivos .dbc baixados do FTP (cache)."""
        return self.dir_dados / "raw" / "sih"

    @property
    def dir_processed(self) -> Path:
        """Internações já com as regras de contagem aplicadas, por ano e UF."""
        return self.dir_dados / "processed" / "sih"

    @property
    def dir_ref(self) -> Path:
        return self.dir_dados / "ref"

    def criar_diretorios(self) -> None:
        for d in (self.dir_raw, self.dir_processed, self.dir_ref, self.dir_saidas):
            d.mkdir(parents=True, exist_ok=True)


def _resolver(caminho: str, base: Path) -> Path:
    p = Path(caminho)
    return p if p.is_absolute() else base / p


def validar_ufs(ufs: list[str] | str) -> list[str]:
    """Siglas em maiúsculas; "todas" (ou "BR") vira as 27 UFs."""
    if isinstance(ufs, str):
        ufs = [u for u in ufs.replace(";", ",").split(",") if u.strip()]
    ufs = [u.strip().upper() for u in ufs]
    if ufs in (["TODAS"], ["BR"]):
        return list(UFS_BRASIL)
    desconhecidas = sorted(set(ufs) - set(UFS_BRASIL))
    if desconhecidas:
        raise ValueError(f"UFs desconhecidas: {desconhecidas}")
    return [u for u in UFS_BRASIL if u in ufs]


def validar_anos(anos: list[int] | str) -> list[int]:
    """Lista de anos; aceita texto como "2024" ou "2010-2024"."""
    if isinstance(anos, str):
        lista = []
        for parte in anos.replace(";", ",").split(","):
            ini, _, fim = parte.strip().partition("-")
            lista += list(range(int(ini), int(fim or ini) + 1))
        anos = lista
    anos = sorted({int(a) for a in anos})
    if anos and anos[0] < 2008:
        raise ValueError("Os arquivos RD no formato atual começam em 2008.")
    return anos


def carregar_config(caminho: str | Path | None = None, ufs: list[str] | str | None = None,
                    anos: list[int] | str | None = None) -> Config:
    """Lê o settings.yaml. `ufs` e `anos`, se informados, substituem os do arquivo."""
    caminho = Path(caminho) if caminho else CONFIG_PADRAO
    with open(caminho, encoding="utf-8") as f:
        c = yaml.safe_load(f)

    base = caminho.resolve().parent.parent  # pasta do projeto (config/ fica dentro dela)
    ufs = validar_ufs(ufs if ufs is not None else c["ufs"])
    anos = validar_anos(anos if anos is not None else c["periodo"]["anos"])

    return Config(
        anos=anos,
        meses_extras=int(c["periodo"].get("meses_extras", 3)),
        ufs=ufs,
        ident_validos=[int(x) for x in c["contagem"]["ident_validos"]],
        deduplicar_aih=bool(c["contagem"].get("deduplicar_aih", True)),
        nome_caso=c["estudo_caso"]["nome"],
        origens=list(c["estudo_caso"]["origens"]),
        destinos=list(c["estudo_caso"]["destinos"]),
        ftp_host=c["ftp"]["host"],
        ftp_pasta=c["ftp"]["pasta"],
        ftp_tentativas=int(c["ftp"].get("tentativas", 4)),
        ftp_espera=float(c["ftp"].get("espera_segundos", 5)),
        ftp_timeout=float(c["ftp"].get("timeout_segundos", 120)),
        dir_dados=_resolver(c["caminhos"]["dados"], base),
        dir_saidas=_resolver(c["caminhos"]["saidas"], base),
        bruto=c,
    )
