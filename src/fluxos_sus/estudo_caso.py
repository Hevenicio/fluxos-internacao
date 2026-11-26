"""Estudo de caso: quanto da internação dos moradores de um conjunto de municípios vai para um destino.

O caso padrão é o Entorno do DF: para cada município goiano da lista, a parcela das internações
dos seus moradores que acontece em Brasília, separada por complexidade. Duas leituras:

- parcela_no_destino: dos moradores do município, quantos se internam no destino;
- peso_no_destino: das internações feitas no destino, quantas são de moradores daquele município.

O denominador da primeira são as internações dos moradores nas UFs de hospital carregadas
(DF e GO no padrão). Um morador internado em MG ou TO não entra.
"""

from __future__ import annotations

import pandas as pd

TOTAL = "todas"


def _com_total_complexidade(m: pd.DataFrame) -> pd.DataFrame:
    """Acrescenta as linhas complexidade = "todas"."""
    soma = m.groupby(["ano", "mun_res", "mun_int"], observed=True)["internacoes"].sum().reset_index()
    soma["complexidade"] = TOTAL
    base = m[["ano", "mun_res", "mun_int", "complexidade", "internacoes"]].copy()
    base["complexidade"] = base["complexidade"].astype("string")
    return pd.concat([base, soma], ignore_index=True)


def estudo_caso(matriz: pd.DataFrame, origens: pd.DataFrame, destinos: pd.DataFrame, nome_grupo: str) -> pd.DataFrame:
    """Uma linha por município de origem, ano e complexidade, mais o total do grupo.

    `origens` e `destinos` têm as colunas cod6 e nome (saída de municipios.resolver).
    """
    cod_origem = dict(zip(origens["cod6"].astype("string"), origens["nome"]))
    cod_destino = set(destinos["cod6"].astype("string"))

    m = _com_total_complexidade(matriz)
    m["mun_res"] = m["mun_res"].astype("string")
    m["mun_int"] = m["mun_int"].astype("string")
    m["no_destino"] = m["mun_int"].isin(cod_destino)
    m["no_proprio"] = m["mun_res"] == m["mun_int"]

    chaves = ["ano", "complexidade"]
    # Total de internações feitas no destino (de qualquer residente), para o peso
    feitas_destino = (
        m[m["no_destino"]].groupby(chaves, observed=True)["internacoes"].sum().rename("internacoes_no_destino_total")
    )

    do_grupo = m[m["mun_res"].isin(cod_origem)]

    def resumir(df: pd.DataFrame, por: list[str]) -> pd.DataFrame:
        g = df.groupby(por, observed=True)
        out = pd.DataFrame(
            {
                "internacoes_residentes": g["internacoes"].sum(),
                "no_destino": df[df["no_destino"]].groupby(por, observed=True)["internacoes"].sum(),
                "no_proprio_municipio": df[df["no_proprio"]].groupby(por, observed=True)["internacoes"].sum(),
            }
        ).fillna(0).astype(int)
        return out.reset_index()

    por_mun = resumir(do_grupo, ["mun_res", *chaves])
    por_mun.insert(1, "municipio", por_mun["mun_res"].map(cod_origem))
    grupo = resumir(do_grupo, chaves)
    grupo.insert(0, "mun_res", pd.NA)
    grupo.insert(1, "municipio", f"{nome_grupo} (total)")

    out = pd.concat([por_mun, grupo], ignore_index=True)
    out["outros_municipios"] = out["internacoes_residentes"] - out["no_destino"] - out["no_proprio_municipio"]
    out["parcela_no_destino"] = (out["no_destino"] / out["internacoes_residentes"]).round(4)
    out["parcela_no_proprio_municipio"] = (out["no_proprio_municipio"] / out["internacoes_residentes"]).round(4)
    out = out.merge(feitas_destino.reset_index(), on=chaves, how="left")
    out["internacoes_no_destino_total"] = out["internacoes_no_destino_total"].fillna(0).astype(int)
    out["peso_no_destino"] = (out["no_destino"] / out["internacoes_no_destino_total"]).round(4)

    ordem_cx = {TOTAL: 0, "alta": 1, "media": 2, "atencao_basica": 3, "sem_informacao": 4}
    out["_g"] = out["mun_res"].isna().astype(int)  # total do grupo por último
    out["_c"] = out["complexidade"].map(ordem_cx).fillna(9)
    out = out.sort_values(["ano", "_c", "_g", "parcela_no_destino"], ascending=[True, True, True, False])
    return out.drop(columns=["_g", "_c"]).reset_index(drop=True)
