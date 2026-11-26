"""Do FTP às internações prontas para análise, uma UF e um ano por vez.

Para cada ano de internação e UF de hospital:
1. baixa os arquivos RD de jan-dez do ano e dos primeiros meses do ano seguinte (cache em data/raw);
2. lê cada arquivo, aplica as regras de contagem e guarda só as colunas usadas;
3. remove AIHs repetidas entre competências;
4. grava data/processed/sih/{ano}/{UF} (Parquet, ou CSV comprimido sem pyarrow).

Processar arquivo por arquivo mantém a memória baixa mesmo para SP.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path

import pandas as pd

from fluxos_sus import storage
from fluxos_sus.config import Config
from fluxos_sus.ingest.dbc import ler_dbc
from fluxos_sus.ingest.ftp_sih import ClienteFTP, baixar_arquivos, competencias, nome_arquivo
from fluxos_sus.regras import COLUNAS_RD, RelatorioRegras, aplicar_regras, compactar, remover_duplicadas

log = logging.getLogger(__name__)

Leitor = Callable[[Path, list[str]], pd.DataFrame]

# Códigos com zeros à esquerda: no CSV (sem pyarrow) precisam ser lidos como texto
TIPOS_TEXTO = {c: "string" for c in ("n_aih", "cnes", "mun_res", "mun_int", "procedimento", "diag_principal")}


def arquivos_do_ano(uf: str, ano: int, meses_extras: int) -> list[str]:
    return [nome_arquivo(uf, a, m) for a, m in competencias(ano, meses_extras)]


def cliente_ftp(cfg: Config) -> ClienteFTP:
    return ClienteFTP(cfg.ftp_host, cfg.ftp_pasta, timeout=cfg.ftp_timeout,
                      tentativas=cfg.ftp_tentativas, espera=cfg.ftp_espera)


def baixar(cfg: Config, refazer: bool = False, cliente: ClienteFTP | None = None) -> pd.DataFrame:
    """Baixa todos os arquivos do período e das UFs configuradas. Devolve o status de cada um."""
    cfg.criar_diretorios()
    nomes: list[str] = []
    for uf in cfg.ufs:
        for ano in cfg.anos:
            nomes += [n for n in arquivos_do_ano(uf, ano, cfg.meses_extras) if n not in nomes]
    proprio = cliente is None
    cliente = cliente or cliente_ftp(cfg)
    try:
        resultados = baixar_arquivos(cliente, nomes, cfg.dir_raw, refazer=refazer)
    finally:
        if proprio:
            cliente.fechar()
    return pd.DataFrame([{"arquivo": r.arquivo, "status": r.status} for r in resultados])


def preparar_uf_ano(cfg: Config, uf: str, ano: int, ler: Leitor = ler_dbc) -> dict:
    """Aplica as regras aos arquivos já baixados de uma UF e um ano, e grava o resultado."""
    partes, rel, ausentes = [], RelatorioRegras(), []
    principais = set(arquivos_do_ano(uf, ano, 0))
    for nome in arquivos_do_ano(uf, ano, cfg.meses_extras):
        try:
            bruto = ler(cfg.dir_raw / nome, COLUNAS_RD)
        except FileNotFoundError:
            ausentes.append(nome)
            continue
        df, r = aplicar_regras(bruto, ano, uf, cfg.ident_validos, deduplicar=False)
        partes.append(df)
        rel = rel.somar(r)
        log.info("%s: %d linhas lidas, %d internações de %d", nome, r.lidas, r.finais, ano)

    if not partes:
        raise FileNotFoundError(
            f"Nenhum arquivo RD de {uf} para {ano} em {cfg.dir_raw}. Rode `python -m fluxos_sus baixar` antes."
        )
    df = pd.concat(partes, ignore_index=True)
    if cfg.deduplicar_aih:
        df, removidas = remover_duplicadas(df)
        rel.duplicadas_removidas += removidas
    rel.finais = len(df)
    df = compactar(df)
    destino = storage.gravar(df, cfg.dir_processed / str(ano) / uf)

    faltam_principais = sorted(principais & set(ausentes))
    return {
        "uf": uf,
        "ano": ano,
        "arquivo": str(destino),
        "preliminar": bool(ausentes),
        "ausentes": ausentes,
        "faltam_meses_do_ano": faltam_principais,
        **rel.como_dict(),
    }


def preparar(cfg: Config, ler: Leitor = ler_dbc) -> pd.DataFrame:
    linhas = []
    for ano in cfg.anos:
        for uf in cfg.ufs:
            linhas.append(preparar_uf_ano(cfg, uf, ano, ler))
    resumo = pd.DataFrame(linhas)
    storage.gravar_json({"preparacao": linhas}, cfg.dir_processed / "relatorio.json")
    return resumo


def carregar_internacoes(cfg: Config, anos: list[int] | None = None, ufs: list[str] | None = None,
                         colunas: list[str] | None = None) -> pd.DataFrame:
    """Junta as internações já preparadas (todas as UFs e anos configurados, por padrão)."""
    partes = []
    for ano in anos or cfg.anos:
        for uf in ufs or cfg.ufs:
            base = cfg.dir_processed / str(ano) / uf
            if not storage.existe(base):
                raise FileNotFoundError(f"Falta {base}. Rode `python -m fluxos_sus preparar`.")
            df = storage.ler(base, dtype=TIPOS_TEXTO)
            if colunas:
                df = df[colunas]
            partes.append(df)
    df = pd.concat(partes, ignore_index=True)
    for c in ("mun_res", "mun_int"):
        if c in df.columns:
            df[c] = df[c].astype("string")
    return df
