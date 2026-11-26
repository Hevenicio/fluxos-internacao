import pandas as pd
import pytest

from fluxos_sus.estudo_caso import estudo_caso
from fluxos_sus.matriz import agregar_regioes, atracao, autossuficiencia, juntar, matriz_od, nomear

BSB, LUZ, FOR, GYN = "530010", "521250", "520800", "520870"


def internacoes(pares):
    """pares: lista de (mun_res, mun_int, complexidade, quantidade)."""
    linhas = []
    for res, intern, cx, n in pares:
        linhas += [{"n_aih": f"{res}{intern}{cx}{i}", "ano": 2024, "mun_res": res, "mun_int": intern,
                    "complexidade": cx, "obito": 0, "valor_total": 100.0, "dias_permanencia": 2}
                   for i in range(n)]
    return pd.DataFrame(linhas)


@pytest.fixture
def m():
    return matriz_od(internacoes([
        (LUZ, LUZ, "media", 6), (LUZ, BSB, "media", 4), (LUZ, BSB, "alta", 9), (LUZ, GYN, "alta", 1),
        (FOR, FOR, "media", 8), (FOR, BSB, "media", 2), (FOR, BSB, "alta", 3), (FOR, GYN, "alta", 1),
        (BSB, BSB, "media", 70), (BSB, BSB, "alta", 20), (GYN, GYN, "alta", 30),
    ]))


def test_matriz_soma_por_par(m):
    linha = m[(m["mun_res"] == LUZ) & (m["mun_int"] == BSB) & (m["complexidade"] == "alta")].iloc[0]
    assert linha["internacoes"] == 9 and linha["valor_total"] == 900 and linha["dias_permanencia"] == 18
    assert linha["uf_res"] == "GO" and linha["uf_int"] == "DF" and not linha["mesmo_municipio"]
    assert m["internacoes"].sum() == 154


def test_autossuficiencia(m):
    a = autossuficiencia(m, ["DF", "GO"]).set_index(["mun_res", "complexidade"])
    assert a.loc[(LUZ, "media"), "autossuficiencia"] == 0.6
    assert a.loc[(LUZ, "alta"), "no_proprio_municipio"] == 0
    assert a["parcial"].all()
    assert autossuficiencia(m, ["DF"])["uf_res"].unique().tolist() == ["DF"]


def test_atracao(m):
    t = atracao(m).set_index(["mun_int", "complexidade"])
    assert t.loc[(BSB, "alta"), "internacoes_realizadas"] == 32
    assert t.loc[(BSB, "alta"), "de_outros_municipios"] == 12


def test_estudo_caso(m):
    origens = pd.DataFrame({"cod6": [LUZ, FOR], "nome": ["Luziânia", "Formosa"]})
    destinos = pd.DataFrame({"cod6": [BSB], "nome": ["Brasília"]})
    e = estudo_caso(m, origens, destinos, "Entorno").set_index(["municipio", "complexidade"])
    luz = e.loc[("Luziânia", "alta")]
    assert luz["internacoes_residentes"] == 10 and luz["no_destino"] == 9 and luz["parcela_no_destino"] == 0.9
    assert luz["peso_no_destino"] == round(9 / 32, 4)
    total = e.loc[("Entorno (total)", "todas")]
    assert total["internacoes_residentes"] == 34
    assert total["no_destino"] == 18 and total["no_proprio_municipio"] == 14 and total["outros_municipios"] == 2
    assert total["peso_no_destino"] == round(18 / 108, 4)


def test_agregar_regioes(m):
    mapa = pd.DataFrame({"cod6": [LUZ, FOR, BSB], "regiao": ["Entorno Sul", "Entorno Norte", "DF"]})
    r = agregar_regioes(m, mapa)
    assert set(r["reg_res"]) == {"Entorno Sul", "Entorno Norte", "DF", "sem_regiao"}
    assert r.loc[r["mesma_regiao"], "internacoes"].sum() == 6 + 8 + 90 + 30


def test_nomear(m):
    ref = pd.DataFrame({"cod6": [BSB, LUZ], "nome": ["Brasília", "Luziânia"]})
    out = nomear(m, ref)
    assert list(out.columns[:5]) == ["ano", "mun_res", "nome_res", "mun_int", "nome_int"]
    assert out.loc[out["mun_res"] == FOR, "nome_res"].isna().all()


def test_juntar_pedacos_igual_a_matriz_inteira():
    pares = [(LUZ, BSB, "alta", 3), (LUZ, LUZ, "media", 2), (FOR, BSB, "alta", 1)]
    inteira = matriz_od(internacoes(pares))
    df = internacoes(pares)
    pedacos = juntar([matriz_od(df.iloc[:2]), matriz_od(df.iloc[2:])])
    pd.testing.assert_frame_equal(inteira, pedacos, check_dtype=False)
