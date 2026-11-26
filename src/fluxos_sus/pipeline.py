"""Etapas do projeto, chamadas pela linha de comando (python -m fluxos_sus ...)."""

from __future__ import annotations

import dataclasses
import logging
import tempfile
from datetime import datetime
from pathlib import Path

import pandas as pd

from fluxos_sus import powerbi, storage
from fluxos_sus.config import Config
from fluxos_sus.estudo_caso import estudo_caso
from fluxos_sus.ingest import sintetico
from fluxos_sus.ingest.dbc import ler_dbc
from fluxos_sus.ingest.ftp_sih import ArquivoAusente, nome_arquivo
from fluxos_sus.ingest.municipios import resolver, tabela_municipios
from fluxos_sus.matriz import (
    UF_POR_CODIGO,
    atracao,
    autossuficiencia,
    juntar,
    matriz_od,
    nomear,
    resumo_cobertura,
)
from fluxos_sus.preparar import Leitor, baixar, carregar_internacoes, cliente_ftp, preparar
from fluxos_sus.regras import OBRIGATORIAS, aplicar_regras

log = logging.getLogger(__name__)

COLUNAS_MATRIZ = ["n_aih", "ano", "mun_res", "mun_int", "complexidade", "obito", "valor_total", "dias_permanencia"]


def verificar(cfg: Config) -> bool:
    """Testa o leitor de .dbc, o acesso ao FTP e a leitura de um arquivo pequeno (Acre, janeiro)."""
    ok = True
    try:
        from pyreaddbc import dbc2dbf  # noqa: F401

        print("[ok] descompressor de .dbc: pyreaddbc")
    except ImportError:
        try:
            import datasus_dbc  # noqa: F401

            print("[ok] descompressor de .dbc: datasus-dbc")
        except ImportError:
            print("[erro] nenhum descompressor de .dbc. Rode: pip install pyreaddbc")
            ok = False

    cliente = cliente_ftp(dataclasses.replace(cfg, ftp_tentativas=2))
    with tempfile.TemporaryDirectory() as tmp:
        for ano in (cfg.anos[-1], cfg.anos[-1] - 1):
            arquivo = nome_arquivo("AC", ano, 1)
            destino = Path(tmp) / arquivo
            try:
                cliente.baixar(arquivo, destino)
            except ArquivoAusente:
                continue
            except Exception as e:  # noqa: BLE001 - mostrar o motivo ao usuário
                print(f"[erro] FTP {cfg.ftp_host}: {e}")
                print("       O FTP do DATASUS só aceita conexões do Brasil; verifique rede, VPN e firewall.")
                return False
            finally:
                cliente.fechar()
            print(f"[ok] FTP: {arquivo} baixado ({destino.stat().st_size / 1e3:.0f} kB)")
            if ok:
                df = ler_dbc(destino)
                faltam = [c for c in OBRIGATORIAS if c not in df.columns]
                if faltam:
                    print(f"[erro] {arquivo} sem as colunas {faltam}")
                    return False
                print(f"[ok] leitura: {len(df)} linhas, {df.shape[1]} colunas")
                ok = _conferir_formato(df)
                _, rel = aplicar_regras(df, ano, "AC")
                print(f"[ok] regras (internações de {ano} neste arquivo): {rel.como_dict()}")
            return ok
    print(f"[erro] nenhum arquivo RDAC de janeiro de {cfg.anos[-1]} ou {cfg.anos[-1] - 1} no FTP")
    return False


FORMATOS = {"DT_INTER": r"\d{8}", "MUNIC_RES": r"\d{6}", "MUNIC_MOV": r"\d{6}", "IDENT": r"\d"}


def _conferir_formato(df: pd.DataFrame) -> bool:
    """Confere se as colunas-chave vieram no formato esperado (sinal de que a leitura está certa)."""
    ok = True
    for coluna, padrao in FORMATOS.items():
        bate = df[coluna].str.fullmatch(padrao).fillna(False).mean()
        exemplo = df[coluna].dropna().iloc[0] if df[coluna].notna().any() else "vazio"
        situacao = "ok" if bate >= 0.99 else "erro"
        ok = ok and situacao == "ok"
        print(f"[{situacao}] {coluna}: {bate:.1%} no formato {padrao} (ex.: {exemplo})")
    return ok


def _tabela_nomes(cfg: Config, codigos: pd.Series) -> pd.DataFrame | None:
    """Nomes dos municípios que aparecem na matriz (IBGE, com cache). Sem internet, segue sem nomes."""
    ufs = {UF_POR_CODIGO[c] for c in codigos.astype(str).str[:2].unique() if c in UF_POR_CODIGO}
    ufs = sorted(ufs | {m["uf"] for m in cfg.origens + cfg.destinos})
    try:
        return tabela_municipios(ufs, cfg.dir_ref / "municipios.csv")
    except Exception as e:  # noqa: BLE001
        log.warning("Não foi possível buscar os nomes dos municípios no IBGE (%s). Seguindo só com códigos.", e)
        return None


def _gravar_csv_excel(df: pd.DataFrame, caminho: Path) -> Path:
    """CSV que o Excel em português abre direto: ponto e vírgula e vírgula decimal."""
    df.to_csv(caminho, index=False, sep=";", decimal=",", encoding="utf-8-sig")
    return caminho


def _origens_destinos(cfg: Config, municipios: pd.DataFrame | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Municípios do estudo de caso. Os que vêm só pelo nome precisam da tabela do IBGE."""
    ref = municipios if municipios is not None else tabela_municipios(
        {m["uf"] for m in cfg.origens + cfg.destinos}, cfg.dir_ref / "municipios.csv")
    return resolver(cfg.origens, ref), resolver(cfg.destinos, ref)


def exportar_powerbi(cfg: Config, municipios: pd.DataFrame | None = None,
                     buscar_coordenadas=powerbi._buscar_malha) -> dict:
    """Tabelas do painel a partir das saídas já gravadas (outputs/matriz_od e metadata.json)."""
    if municipios is None:
        matriz = storage.ler(cfg.dir_saidas / "matriz_od", dtype={"mun_res": "string", "mun_int": "string"})
        municipios = _tabela_nomes(cfg, pd.concat([matriz["mun_res"], matriz["mun_int"]]))
    origens, destinos = _origens_destinos(cfg, municipios)
    return powerbi.exportar(cfg, municipios, origens, destinos, buscar_coordenadas)


def gerar_saidas(cfg: Config, municipios: pd.DataFrame | None = None, fonte: str = "ftp_datasus",
                 buscar_coordenadas=powerbi._buscar_malha) -> dict:
    """Matriz origem-destino, autossuficiência, atração, estudo de caso e tabelas do painel."""
    cfg.dir_saidas.mkdir(parents=True, exist_ok=True)
    # Uma UF de hospital e um ano por vez: o Brasil inteiro não precisa caber na memória
    partes = [
        matriz_od(carregar_internacoes(cfg, [ano], [uf], COLUNAS_MATRIZ))
        for ano in cfg.anos
        for uf in cfg.ufs
    ]
    matriz = juntar(partes)
    del partes
    cobertura = resumo_cobertura(matriz, cfg.ufs)

    if municipios is None:
        municipios = _tabela_nomes(cfg, pd.concat([matriz["mun_res"], matriz["mun_int"]]))
    origens, destinos = _origens_destinos(cfg, municipios)

    saidas = {
        "matriz_od": matriz,
        "autossuficiencia": autossuficiencia(matriz, cfg.ufs),
        "atracao": atracao(matriz),
        "estudo_caso": estudo_caso(matriz, origens, destinos, cfg.nome_caso),
    }
    if municipios is not None:
        saidas["matriz_od"] = nomear(saidas["matriz_od"], municipios)
        saidas["autossuficiencia"] = nomear(saidas["autossuficiencia"], municipios, ("mun_res",))
        saidas["atracao"] = nomear(saidas["atracao"], municipios, ("mun_int",))

    arquivos = {n: str(storage.gravar(df, cfg.dir_saidas / n)) for n, df in saidas.items()}
    arquivos["estudo_caso_excel"] = str(_gravar_csv_excel(saidas["estudo_caso"], cfg.dir_saidas / "estudo_caso.csv"))

    preparo = storage.ler_json(cfg.dir_processed / "relatorio.json").get("preparacao", [])
    preliminares = sorted({f"{p['uf']} {p['ano']}" for p in preparo if p.get("preliminar")})
    storage.gravar_json(
        {
            "fonte": fonte,
            "gerado_em": datetime.now().isoformat(timespec="seconds"),
            "estudo_caso": cfg.nome_caso,
            "cobertura": cobertura,
            "preliminar": preliminares,
            "preparacao": preparo,
            "arquivos": arquivos,
        },
        cfg.dir_saidas / "metadata.json",
    )
    painel = powerbi.exportar(cfg, municipios, origens, destinos, buscar_coordenadas)
    return {"saidas": saidas, "cobertura": cobertura, "preliminar": preliminares, "powerbi": painel}


def executar(cfg: Config, refazer: bool = False) -> dict:
    status = baixar(cfg, refazer=refazer)
    preparar(cfg)
    r = gerar_saidas(cfg)
    r["download"] = status
    return r


def config_demo(cfg: Config) -> Config:
    """Mesma configuração, com pastas separadas para os dados sintéticos não se misturarem aos reais."""
    return dataclasses.replace(
        cfg,
        anos=[2024],
        ufs=["DF", "GO"],
        dir_dados=cfg.dir_dados / "demo",
        dir_saidas=cfg.dir_saidas / "demo",
    )


def demo(cfg: Config, ler: Leitor | None = None) -> dict:
    """Pipeline completo com arquivos RD sintéticos: sem FTP e sem internet."""
    cfg = config_demo(cfg)
    cfg.criar_diretorios()
    ler = ler or sintetico.leitor(sintetico.gerar(2024, cfg.meses_extras))
    resumo = preparar(cfg, ler=ler)
    r = gerar_saidas(cfg, municipios=sintetico.MUNICIPIOS_DEMO, fonte="sintetico", buscar_coordenadas=None)
    r["preparacao"] = resumo
    r["cfg"] = cfg
    return r
