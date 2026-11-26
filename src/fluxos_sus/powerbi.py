"""Tabelas do painel do Power BI, gravadas em outputs/powerbi/ (o painel lê esta pasta).

- fato_fluxo: a matriz origem-destino (ano, residência, internação, complexidade e medidas);
- dim_municipio: nome, UF, região, coordenadas e o papel no estudo de caso. O modelo usa esta
  mesma tabela duas vezes, como município de residência e como município de internação;
- dim_complexidade: rótulos e ordem;
- fato_qualidade: o que cada regra de contagem removeu, por UF e ano;
- info_execucao: fonte, data, UFs e anos da rodada.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from fluxos_sus import storage
from fluxos_sus.config import UFS_BRASIL, Config
from fluxos_sus.matriz import UF_POR_CODIGO

log = logging.getLogger(__name__)

URL_MALHA = (
    "https://servicodados.ibge.gov.br/api/v3/malhas/estados/{codigo}"
    "?formato=application/vnd.geo+json&qualidade=minima&intrarregiao=municipio"
)
CODIGO_UF = {uf: cod for cod, uf in UF_POR_CODIGO.items()}
REGIOES = {"1": "Norte", "2": "Nordeste", "3": "Sudeste", "4": "Sul", "5": "Centro-Oeste"}
COMPLEXIDADES = pd.DataFrame(
    [("alta", "Alta", 1), ("media", "Média", 2), ("atencao_basica", "Atenção básica", 3),
     ("sem_informacao", "Sem informação", 4)],
    columns=["complexidade", "rotulo", "ordem"],
)


# --- Coordenadas (centro de cada município, a partir da malha do IBGE) ---------------------------

def _area_e_centroide(anel: list) -> tuple[float, float, float]:
    """Área (com sinal) e centroide de um polígono pela fórmula do laço (shoelace)."""
    p = np.asarray(anel, dtype=float)[:, :2]
    x, y = p[:, 0], p[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    cruz = x * y1 - x1 * y
    area = cruz.sum() / 2
    if abs(area) < 1e-12:
        return 0.0, float(x.mean()), float(y.mean())
    cx = ((x + x1) * cruz).sum() / (6 * area)
    cy = ((y + y1) * cruz).sum() / (6 * area)
    return abs(area), float(cx), float(cy)


def centroide(geometria: dict[str, Any]) -> tuple[float, float]:
    """(longitude, latitude) do centro do maior polígono da geometria GeoJSON."""
    if geometria["type"] == "Polygon":
        poligonos = [geometria["coordinates"]]
    elif geometria["type"] == "MultiPolygon":
        poligonos = geometria["coordinates"]
    else:
        raise ValueError(f"Geometria não suportada: {geometria['type']}")
    _, lon, lat = max((_area_e_centroide(p[0]) for p in poligonos), key=lambda t: t[0])
    return lon, lat


def _buscar_malha(uf: str) -> dict[str, Any]:
    import requests

    resp = requests.get(URL_MALHA.format(codigo=CODIGO_UF[uf]), timeout=60)
    resp.raise_for_status()
    return resp.json()


def coordenadas(
    ufs: Iterable[str],
    cache: str | Path,
    buscar: Callable[[str], dict[str, Any]] = _buscar_malha,
) -> pd.DataFrame:
    """cod6, lat e lon dos municípios das `ufs`. Cache em data/ref/coordenadas.csv.

    Sem acesso ao IBGE, a UF fica sem coordenadas (o painel funciona, só o mapa fica vazio).
    """
    cache = Path(cache)
    ref = (
        pd.read_csv(cache, dtype={"cod6": "string", "uf": "string"})
        if cache.exists()
        else pd.DataFrame({"cod6": pd.Series(dtype="string"), "uf": pd.Series(dtype="string"),
                           "lat": pd.Series(dtype=float), "lon": pd.Series(dtype=float)})
    )
    novos = []
    for uf in sorted({u.upper() for u in ufs} - set(ref["uf"].dropna())):
        try:
            malha = buscar(uf)
        except Exception as e:  # noqa: BLE001 - segue sem as coordenadas desta UF
            log.warning("Coordenadas de %s indisponíveis (%s)", uf, e)
            continue
        linhas = []
        for f in malha.get("features", []):
            codigo = str((f.get("properties") or {}).get("codarea") or f.get("id") or "")
            if len(codigo) < 6 or not f.get("geometry"):
                continue
            lon, lat = centroide(f["geometry"])
            linhas.append({"cod6": codigo[:6], "uf": uf, "lat": round(lat, 5), "lon": round(lon, 5)})
        log.info("Coordenadas de %s: %d municípios", uf, len(linhas))
        novos.append(pd.DataFrame(linhas))
    if novos:
        ref = pd.concat([ref, *novos], ignore_index=True)
        cache.parent.mkdir(parents=True, exist_ok=True)
        ref.to_csv(cache, index=False)
    ref["cod6"] = ref["cod6"].astype("string")
    return ref[ref["uf"].isin([u.upper() for u in ufs])][["cod6", "lat", "lon"]].reset_index(drop=True)


# --- Tabelas ---------------------------------------------------------------------------------------

def dim_municipio(codigos: Iterable[str], municipios: pd.DataFrame | None, coords: pd.DataFrame | None,
                  origens: Iterable[str] = (), destinos: Iterable[str] = (),
                  ufs_cobertas: Iterable[str] = UFS_BRASIL) -> pd.DataFrame:
    """Uma linha por município que aparece nos fluxos (como residência ou internação).

    `uf_coberta` marca os municípios das UFs cujos hospitais entraram na rodada: só para os
    moradores deles a autossuficiência tem denominador completo.
    """
    d = pd.DataFrame({"cod6": sorted({str(c) for c in codigos})}).astype({"cod6": "string"})
    if municipios is not None and not municipios.empty:
        ref = municipios.assign(cod6=municipios["cod6"].astype("string"))[["cod6", "geocode", "nome"]]
        d = d.merge(ref.drop_duplicates("cod6"), on="cod6", how="left")
    else:
        d["geocode"], d["nome"] = pd.NA, pd.NA
    d["uf"] = d["cod6"].str[:2].map(UF_POR_CODIGO)
    d["nome"] = d["nome"].fillna("Código " + d["cod6"])
    d["geocode"] = pd.to_numeric(d["geocode"], errors="coerce").astype("Int64")
    d["regiao"] = d["cod6"].str[:1].map(REGIOES)
    d["municipio"] = d["nome"] + " (" + d["uf"].fillna("?") + ")"
    if coords is not None and not coords.empty:
        d = d.merge(coords.assign(cod6=coords["cod6"].astype("string")).drop_duplicates("cod6"),
                    on="cod6", how="left")
    else:
        d["lat"], d["lon"] = np.nan, np.nan
    origens, destinos = {str(c) for c in origens}, {str(c) for c in destinos}
    d["papel_caso"] = np.where(d["cod6"].isin(destinos), "Destino",
                               np.where(d["cod6"].isin(origens), "Origem", "Outros"))
    d["uf_coberta"] = d["uf"].isin({u.upper() for u in ufs_cobertas})
    return d[["cod6", "geocode", "nome", "municipio", "uf", "regiao", "lat", "lon", "papel_caso", "uf_coberta"]]


def fato_fluxo(matriz: pd.DataFrame) -> pd.DataFrame:
    m = matriz.copy()
    for c in ("mun_res", "mun_int", "complexidade"):
        m[c] = m[c].astype(str)
    out = pd.DataFrame(
        {
            "ano": m["ano"].astype("int64"),
            "mun_res": m["mun_res"],
            "mun_int": m["mun_int"],
            "complexidade": m["complexidade"],
            "internacoes": m["internacoes"].astype("int64"),
            "obitos": m["obitos"].astype("int64"),
            "valor_total": m["valor_total"].astype(float).round(2),
            "dias_permanencia": m["dias_permanencia"].astype(float),
            "mesmo_municipio": m["mun_res"] == m["mun_int"],
            "mesma_uf": m["mun_res"].str[:2] == m["mun_int"].str[:2],
        }
    )
    return out


def fato_qualidade(preparo: list[dict]) -> pd.DataFrame:
    colunas = ["uf", "ano", "lidas", "tipo_aih_removidas", "duplicadas_removidas", "fora_do_ano",
               "sem_municipio", "finais", "preliminar"]
    if not preparo:
        return pd.DataFrame(columns=[*colunas, "arquivos_ausentes"])
    q = pd.DataFrame(preparo)
    q["arquivos_ausentes"] = q.get("ausentes", pd.Series([[]] * len(q))).map(lambda a: ", ".join(a) if a else "")
    q["preliminar"] = np.where(q["preliminar"].astype(bool), "Sim", "Não")
    return q[[*colunas, "arquivos_ausentes"]]


def info_execucao(meta: dict, cfg: Config) -> pd.DataFrame:
    cob = meta.get("cobertura", {})
    ufs = cob.get("ufs_hospital", cfg.ufs)
    faltam = cob.get("ufs_faltando", sorted(set(UFS_BRASIL) - set(ufs)))
    if faltam:
        aviso = (f"Hospitais de {len(ufs)} UF(s): {', '.join(ufs)}. Internações de moradores em hospitais "
                 f"de outras UFs não entram nos totais.")
    else:
        aviso = "Hospitais das 27 UFs."
    if meta.get("fonte") == "sintetico":
        aviso = "DADOS SINTÉTICOS (demonstração). " + aviso
    return pd.DataFrame(
        [{
            "fonte": meta.get("fonte", ""),
            "gerado_em": meta.get("gerado_em", ""),
            "ufs_hospital": ", ".join(ufs),
            "n_ufs_hospital": len(ufs),
            "anos": ", ".join(str(a) for a in cob.get("anos", cfg.anos)),
            "parcial": bool(faltam),
            "aviso_cobertura": aviso,
            "anos_preliminares": ", ".join(meta.get("preliminar", [])),
            "estudo_caso": cfg.nome_caso,
        }]
    )


def exportar(cfg: Config, municipios: pd.DataFrame | None = None, origens: pd.DataFrame | None = None,
             destinos: pd.DataFrame | None = None, buscar_coordenadas: Callable | None = _buscar_malha) -> dict:
    """Grava as tabelas do painel em <saidas>/powerbi/ e devolve {nome: caminho}."""
    pasta = cfg.dir_saidas / "powerbi"
    pasta.mkdir(parents=True, exist_ok=True)
    matriz = storage.ler(cfg.dir_saidas / "matriz_od", dtype={"mun_res": "string", "mun_int": "string"})
    fato = fato_fluxo(matriz)
    codigos = set(fato["mun_res"]) | set(fato["mun_int"])
    ufs = sorted({UF_POR_CODIGO[c[:2]] for c in codigos if c[:2] in UF_POR_CODIGO})
    coords = (coordenadas(ufs, cfg.dir_ref / "coordenadas.csv", buscar_coordenadas)
              if buscar_coordenadas is not None else None)
    meta = storage.ler_json(cfg.dir_saidas / "metadata.json") if (cfg.dir_saidas / "metadata.json").exists() else {}
    dim = dim_municipio(
        codigos, municipios, coords,
        origens=[] if origens is None else origens["cod6"].astype(str),
        destinos=[] if destinos is None else destinos["cod6"].astype(str),
        ufs_cobertas=meta.get("cobertura", {}).get("ufs_hospital", cfg.ufs),
    )
    tabelas = {
        "fato_fluxo": fato,
        "dim_municipio": dim,
        "dim_complexidade": COMPLEXIDADES,
        "fato_qualidade": fato_qualidade(meta.get("preparacao", [])),
        "info_execucao": info_execucao(meta, cfg),
    }
    sem_coord = int(dim["lat"].isna().sum())
    if sem_coord:
        log.info("%d de %d municípios sem coordenadas", sem_coord, len(dim))
    return {nome: storage.gravar(df, pasta / nome) for nome, df in tabelas.items()}
