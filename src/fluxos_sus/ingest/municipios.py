"""Municípios do IBGE: nomes, códigos de 7 dígitos e o código de 6 dígitos usado pelo DATASUS.

A tabela fica em cache em data/ref/municipios.csv. As UFs que faltam são buscadas na API de
localidades do IBGE, uma chamada por UF.
"""

from __future__ import annotations

import difflib
import unicodedata
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import pandas as pd

URL_IBGE = "https://servicodados.ibge.gov.br/api/v1/localidades/estados/{uf}/municipios"


def normalizar(nome: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().replace("-", " ").split())


def _buscar_uf_ibge(uf: str) -> list[dict[str, Any]]:
    import requests

    resp = requests.get(URL_IBGE.format(uf=uf), timeout=30)
    resp.raise_for_status()
    return resp.json()


def tabela_municipios(
    ufs: Iterable[str],
    cache: str | Path,
    buscar_uf: Callable[[str], list[dict[str, Any]]] = _buscar_uf_ibge,
) -> pd.DataFrame:
    """Municípios das `ufs` com colunas geocode (7 dígitos), cod6 (texto, 6 dígitos), nome e uf."""
    cache = Path(cache)
    ref = (
        pd.read_csv(cache, dtype={"cod6": "string"})
        if cache.exists()
        else pd.DataFrame(columns=["geocode", "cod6", "nome", "uf"])
    )
    faltando = sorted({u.upper() for u in ufs} - set(ref["uf"]))
    for uf in faltando:
        lista = buscar_uf(uf)
        novos = pd.DataFrame(
            {
                "geocode": [int(x["id"]) for x in lista],
                "nome": [x["nome"] for x in lista],
                "uf": uf,
            }
        )
        novos["cod6"] = (novos["geocode"] // 10).astype(str)
        ref = pd.concat([ref, novos[["geocode", "cod6", "nome", "uf"]]], ignore_index=True)
    if faltando:
        cache.parent.mkdir(parents=True, exist_ok=True)
        ref.to_csv(cache, index=False)
    ref["geocode"] = ref["geocode"].astype(int)
    ref["cod6"] = ref["cod6"].astype("string")
    return ref[ref["uf"].isin([u.upper() for u in ufs])].reset_index(drop=True)


def resolver(municipios: list[dict[str, Any]], ref: pd.DataFrame) -> pd.DataFrame:
    """Converte a lista da configuração ({nome, uf, geocode?}) em geocode, cod6, nome e uf."""
    ref = ref.assign(_chave=ref["nome"].map(normalizar))
    linhas = []
    for m in municipios:
        if m.get("geocode"):
            g = int(m["geocode"])
            linhas.append({"geocode": g, "cod6": str(g // 10), "nome": m["nome"], "uf": m["uf"]})
            continue
        candidatos = ref[ref["uf"] == m["uf"]]
        achado = candidatos[candidatos["_chave"] == normalizar(m["nome"])]
        if achado.empty:
            sugestoes = difflib.get_close_matches(normalizar(m["nome"]), candidatos["_chave"].tolist(), n=3)
            raise ValueError(
                f"Município '{m['nome']}' ({m['uf']}) não encontrado no IBGE. "
                f"Sugestões: {sugestoes or 'nenhuma'}. Corrija o nome ou informe o geocode."
            )
        r = achado.iloc[0]
        linhas.append({"geocode": int(r["geocode"]), "cod6": str(r["cod6"]), "nome": r["nome"], "uf": m["uf"]})
    out = pd.DataFrame(linhas).drop_duplicates("geocode").reset_index(drop=True)
    out["cod6"] = out["cod6"].astype("string")
    return out
