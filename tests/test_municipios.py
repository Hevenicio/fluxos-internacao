import pytest

from fluxos_sus.ingest.municipios import resolver, tabela_municipios


def buscar_falso(chamadas):
    dados = {
        "GO": [{"id": 5212501, "nome": "Luziânia"}, {"id": 5217609, "nome": "Planaltina"}],
        "DF": [{"id": 5300108, "nome": "Brasília"}],
    }

    def buscar(uf):
        chamadas.append(uf)
        return dados[uf]

    return buscar


def test_tabela_usa_cache(tmp_path):
    chamadas = []
    cache = tmp_path / "municipios.csv"
    t = tabela_municipios(["GO"], cache, buscar_falso(chamadas))
    assert t.set_index("nome").loc["Luziânia", "cod6"] == "521250"
    tabela_municipios(["GO", "DF"], cache, buscar_falso(chamadas))
    tabela_municipios(["DF"], cache, buscar_falso(chamadas))
    assert chamadas == ["GO", "DF"]


def test_resolver_por_nome_sem_acento_e_por_geocode(tmp_path):
    ref = tabela_municipios(["GO", "DF"], tmp_path / "m.csv", buscar_falso([]))
    r = resolver([{"nome": "luziania", "uf": "GO"}, {"nome": "Brasília", "uf": "DF", "geocode": 5300108}], ref)
    assert r["cod6"].tolist() == ["521250", "530010"]


def test_resolver_sugere_nome_parecido(tmp_path):
    ref = tabela_municipios(["GO"], tmp_path / "m.csv", buscar_falso([]))
    with pytest.raises(ValueError, match="planaltina"):
        resolver([{"nome": "Planaltinha", "uf": "GO"}], ref)
