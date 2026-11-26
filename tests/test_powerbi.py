import pandas as pd
import pytest

from fluxos_sus import storage
from fluxos_sus.pipeline import demo
from fluxos_sus.powerbi import centroide, coordenadas, dim_municipio, fato_fluxo, info_execucao


def quadrado(x0, y0, lado):
    return [[x0, y0], [x0 + lado, y0], [x0 + lado, y0 + lado], [x0, y0 + lado], [x0, y0]]


def test_centroide_do_maior_poligono():
    assert centroide({"type": "Polygon", "coordinates": [quadrado(-48, -16, 2)]}) == pytest.approx((-47, -15))
    multi = {"type": "MultiPolygon", "coordinates": [[quadrado(0, 0, 1)], [quadrado(10, 10, 4)]]}
    assert centroide(multi) == pytest.approx((12, 12))


def malha_falsa(chamadas):
    def buscar(uf):
        chamadas.append(uf)
        if uf == "MG":
            raise ConnectionError("sem rede")
        return {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"codarea": "5212501"},
             "geometry": {"type": "Polygon", "coordinates": [quadrado(-48, -16.5, 0.5)]}},
            {"type": "Feature", "properties": {"codarea": "5300108"},
             "geometry": {"type": "MultiPolygon", "coordinates": [[quadrado(-48.2, -16, 0.6)]]}},
        ]}
    return buscar


def test_coordenadas_com_cache_e_falha(tmp_path):
    chamadas = []
    c = coordenadas(["GO", "MG"], tmp_path / "coord.csv", malha_falsa(chamadas))
    assert set(c["cod6"]) == {"521250", "530010"}
    assert c.set_index("cod6").loc["521250", "lat"] == pytest.approx(-16.25)
    coordenadas(["GO"], tmp_path / "coord.csv", malha_falsa(chamadas))
    assert chamadas == ["GO", "MG"]  # GO veio do cache; MG falhou e não foi gravada


def test_dim_municipio():
    ref = pd.DataFrame({"geocode": [5212501, 5300108], "cod6": ["521250", "530010"],
                        "nome": ["Luziânia", "Brasília"], "uf": ["GO", "DF"]})
    d = dim_municipio(["530010", "521250", "317040"], ref, None, origens=["521250"], destinos=["530010"],
                      ufs_cobertas=["DF", "GO"])
    d = d.set_index("cod6")
    assert d["uf_coberta"].tolist() == [False, True, True]
    assert d.loc["521250", "municipio"] == "Luziânia (GO)" and d.loc["521250", "papel_caso"] == "Origem"
    assert d.loc["530010", "papel_caso"] == "Destino" and d.loc["530010", "regiao"] == "Centro-Oeste"
    assert d.loc["317040", "nome"] == "Código 317040" and d.loc["317040", "uf"] == "MG"


def test_fato_fluxo_marca_mesmo_municipio_e_uf():
    m = pd.DataFrame({"ano": [2024] * 3, "mun_res": ["521250", "521250", "520870"],
                      "mun_int": ["521250", "530010", "520110"], "complexidade": ["media"] * 3,
                      "internacoes": [5, 3, 1], "obitos": [0, 1, 0], "valor_total": [10.0, 20.0, 5.0],
                      "dias_permanencia": [10, 6, 2]})
    f = fato_fluxo(m)
    assert f["mesmo_municipio"].tolist() == [True, False, False]
    assert f["mesma_uf"].tolist() == [True, False, True]


def test_aviso_de_cobertura(cfg):
    info = info_execucao({"fonte": "ftp_datasus", "cobertura": {"ufs_hospital": ["DF", "GO"],
                                                                "ufs_faltando": ["AC"], "anos": [2024]}}, cfg)
    assert bool(info["parcial"].iloc[0]) and "DF, GO" in info["aviso_cobertura"].iloc[0]


def test_demo_grava_tabelas_do_painel(cfg):
    r = demo(cfg)
    pasta = r["cfg"].dir_saidas / "powerbi"
    for nome in ("fato_fluxo", "dim_municipio", "dim_complexidade", "fato_qualidade", "info_execucao"):
        assert storage.existe(pasta / nome), nome
    fato = storage.ler(pasta / "fato_fluxo", dtype={"mun_res": "string", "mun_int": "string"})
    dim = storage.ler(pasta / "dim_municipio", dtype={"cod6": "string"})
    # Integridade: todo código do fato existe na dimensão, que tem chave única
    assert dim["cod6"].is_unique
    assert set(fato["mun_res"]) | set(fato["mun_int"]) <= set(dim["cod6"])
    assert set(dim.loc[dim["papel_caso"] == "Origem", "cod6"]) == set(
        r["saidas"]["estudo_caso"]["mun_res"].dropna().astype(str))
    assert fato["internacoes"].sum() == r["cobertura"]["internacoes"]
    info = storage.ler(pasta / "info_execucao")
    assert info["aviso_cobertura"].iloc[0].startswith("DADOS SINTÉTICOS")
