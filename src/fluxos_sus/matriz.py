"""Matriz origem-destino das internações: município de residência -> município de internação.

Cuidado com a cobertura: os arquivos RD são separados pela UF do HOSPITAL. Se só GO e DF foram
processados, um morador de Goiás internado em Minas Gerais não aparece. Por isso:
- a matriz informa quais UFs de hospital entraram (coluna `ufs_hospital` no resumo);
- a autossuficiência só é calculada para municípios de residência das UFs carregadas, e vem marcada
  como parcial enquanto o Brasil inteiro não for processado.
"""

from __future__ import annotations

import logging

import pandas as pd

from fluxos_sus.config import UFS_BRASIL

log = logging.getLogger(__name__)

# Dois primeiros dígitos do código IBGE -> sigla da UF
UF_POR_CODIGO = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
    "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
    "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
    "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF",
}

CHAVES = ["ano", "mun_res", "mun_int", "complexidade"]


def uf_do_municipio(cod6: pd.Series) -> pd.Series:
    return cod6.astype("string").str[:2].map(UF_POR_CODIGO).astype("string")


def matriz_od(internacoes: pd.DataFrame, por: list[str] | None = None) -> pd.DataFrame:
    """Soma internações, óbitos, valor e dias por par origem-destino (e pelas colunas de `por`)."""
    chaves = por or CHAVES
    df = internacoes.copy()
    for c in ("mun_res", "mun_int"):
        df[c] = df[c].astype("string")
    m = (
        df.groupby(chaves, observed=True, dropna=False)
        .agg(
            internacoes=("n_aih", "size"),
            obitos=("obito", "sum"),
            valor_total=("valor_total", "sum"),
            dias_permanencia=("dias_permanencia", "sum"),
        )
        .reset_index()
    )
    return _completar(m, chaves)


MEDIDAS = ["internacoes", "obitos", "valor_total", "dias_permanencia"]


def juntar(partes: list[pd.DataFrame], por: list[str] | None = None) -> pd.DataFrame:
    """Soma matrizes calculadas em pedaços (uma por UF de hospital e ano), sem juntar as internações."""
    chaves = por or CHAVES
    m = pd.concat(partes, ignore_index=True)
    for c in ("mun_res", "mun_int"):
        m[c] = m[c].astype("string")
    m = m.groupby(chaves, observed=True, dropna=False)[MEDIDAS].sum().reset_index()
    return _completar(m, chaves)


def _completar(m: pd.DataFrame, chaves: list[str]) -> pd.DataFrame:
    m["uf_res"] = uf_do_municipio(m["mun_res"])
    m["uf_int"] = uf_do_municipio(m["mun_int"])
    m["mesmo_municipio"] = m["mun_res"] == m["mun_int"]
    m["valor_total"] = m["valor_total"].round(2)
    return m.sort_values(chaves).reset_index(drop=True)


def autossuficiencia(matriz: pd.DataFrame, ufs_hospital: list[str]) -> pd.DataFrame:
    """Para cada município de residência: quantas internações ficaram no próprio município.

    Só entram residentes das UFs carregadas. `parcial` = True enquanto faltar alguma UF de hospital
    (internações em outras UFs ficam de fora do denominador).
    """
    ufs = {u.upper() for u in ufs_hospital}
    m = matriz[matriz["uf_res"].isin(ufs)]
    chaves = [c for c in ("ano", "mun_res", "complexidade") if c in m.columns]
    total = m.groupby(chaves, observed=True)["internacoes"].sum().rename("internacoes_residentes")
    local = (
        m[m["mesmo_municipio"]].groupby(chaves, observed=True)["internacoes"].sum().rename("no_proprio_municipio")
    )
    out = pd.concat([total, local], axis=1).fillna({"no_proprio_municipio": 0}).reset_index()
    out["no_proprio_municipio"] = out["no_proprio_municipio"].astype(int)
    out["fora_do_municipio"] = out["internacoes_residentes"] - out["no_proprio_municipio"]
    out["autossuficiencia"] = (out["no_proprio_municipio"] / out["internacoes_residentes"]).round(4)
    out["uf_res"] = uf_do_municipio(out["mun_res"])
    out["parcial"] = not set(UFS_BRASIL) <= ufs
    return out


def atracao(matriz: pd.DataFrame) -> pd.DataFrame:
    """Para cada município de internação: quantas internações foram de não residentes."""
    chaves = [c for c in ("ano", "mun_int", "complexidade") if c in matriz.columns]
    total = matriz.groupby(chaves, observed=True)["internacoes"].sum().rename("internacoes_realizadas")
    de_fora = (
        matriz[~matriz["mesmo_municipio"]].groupby(chaves, observed=True)["internacoes"].sum().rename("de_outros_municipios")
    )
    out = pd.concat([total, de_fora], axis=1).fillna({"de_outros_municipios": 0}).reset_index()
    out["de_outros_municipios"] = out["de_outros_municipios"].astype(int)
    out["parcela_de_fora"] = (out["de_outros_municipios"] / out["internacoes_realizadas"]).round(4)
    out["uf_int"] = uf_do_municipio(out["mun_int"])
    return out


def agregar_regioes(matriz: pd.DataFrame, mapa: pd.DataFrame) -> pd.DataFrame:
    """Leva a matriz para outra divisão (região de saúde, macrorregião etc.).

    `mapa` tem as colunas cod6 e regiao. Municípios sem região no mapa ficam como "sem_regiao".
    """
    mapa = mapa.assign(cod6=mapa["cod6"].astype("string"), regiao=mapa["regiao"].astype("string"))
    de_para = dict(zip(mapa["cod6"], mapa["regiao"]))
    m = matriz.assign(
        reg_res=matriz["mun_res"].map(de_para).fillna("sem_regiao"),
        reg_int=matriz["mun_int"].map(de_para).fillna("sem_regiao"),
    )
    chaves = [c for c in ("ano", "reg_res", "reg_int", "complexidade") if c in m.columns]
    out = m.groupby(chaves, observed=True)[["internacoes", "obitos", "valor_total", "dias_permanencia"]].sum()
    out = out.reset_index()
    out["mesma_regiao"] = out["reg_res"] == out["reg_int"]
    return out


def nomear(df: pd.DataFrame, municipios: pd.DataFrame, colunas: tuple[str, ...] = ("mun_res", "mun_int")) -> pd.DataFrame:
    """Acrescenta nome_<coluna> ao lado de cada código, quando o município está na tabela."""
    nomes = dict(zip(municipios["cod6"].astype("string"), municipios["nome"]))
    out = df.copy()
    for c in colunas:
        if c in out.columns:
            pos = out.columns.get_loc(c) + 1
            out.insert(pos, f"nome_{c.removeprefix('mun_')}", out[c].map(nomes))
    return out


def resumo_cobertura(matriz: pd.DataFrame, ufs_hospital: list[str]) -> dict:
    faltam = sorted(set(UFS_BRASIL) - {u.upper() for u in ufs_hospital})
    if faltam:
        log.info(
            "Matriz parcial: faltam %d UFs de hospital (%s). Internações nessas UFs não aparecem.",
            len(faltam), ", ".join(faltam),
        )
    return {
        "ufs_hospital": sorted(ufs_hospital),
        "ufs_faltando": faltam,
        "internacoes": int(matriz["internacoes"].sum()),
        "anos": sorted(int(a) for a in matriz["ano"].unique()),
    }
