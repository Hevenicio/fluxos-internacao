"""Confere o projeto do Power BI (powerbi/) contra as tabelas que o pipeline exporta."""

import json
import re
from pathlib import Path

import pandas as pd
import pytest

from fluxos_sus import storage
from fluxos_sus.pipeline import demo

PBI = Path(__file__).resolve().parents[1] / "powerbi"
MODELO = PBI / "painel_fluxos.SemanticModel" / "definition"
RELATORIO = PBI / "painel_fluxos.Report" / "definition"


def _tmdl_tabelas() -> dict[str, dict]:
    """{tabela: {"fonte": nome no LerTabela, "colunas": {coluna: tipo}}} a partir dos .tmdl."""
    tabelas = {}
    for arq in (MODELO / "tables").glob("*.tmdl"):
        texto = arq.read_text(encoding="utf-8")
        nome = re.search(r"^table (\S+)", texto, re.MULTILINE).group(1)
        colunas = dict(re.findall(r"^\tcolumn (\S+)\n\t\tdataType: (\w+)", texto, re.MULTILINE))
        fonte = re.search(r'LerTabela\("(\w+)"\)', texto)
        tabelas[nome] = {"fonte": fonte.group(1) if fonte else None, "colunas": colunas, "texto": texto}
    return tabelas


def _medidas() -> dict[str, str]:
    texto = (MODELO / "tables" / "_Medidas.tmdl").read_text(encoding="utf-8")
    blocos = re.split(r"\n\t(?:/// [^\n]*\n\t)?measure ", texto)[1:]
    medidas = {}
    for b in blocos:
        # O Power BI grava o nome entre aspas só quando ele tem espaço ou símbolo
        m = re.match(r"'([^']+)'|([^\s=]+)", b)
        nome = m.group(1) or m.group(2)
        expr = b.split("=", 1)[1]
        expr = re.split(r"\n\t\t(?:formatString|displayFolder|lineageTag):", expr)[0]
        medidas[nome] = expr
    return medidas


def _visuais():
    for arq in RELATORIO.glob("pages/*/visuals/*/visual.json"):
        yield arq, json.loads(arq.read_text(encoding="utf-8"))


def _campos(obj):
    """Todas as referências a coluna e medida dentro de um visual."""
    if isinstance(obj, dict):
        for tipo in ("Column", "Measure"):
            if tipo in obj and isinstance(obj[tipo], dict) and "Property" in obj[tipo]:
                fonte = obj[tipo]["Expression"].get("SourceRef", {})
                if "Entity" in fonte:
                    yield tipo, fonte["Entity"], obj[tipo]["Property"]
        for v in obj.values():
            yield from _campos(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _campos(v)


@pytest.fixture(scope="module")
def exportado(tmp_path_factory):
    import shutil

    from fluxos_sus.config import carregar_config

    raiz = tmp_path_factory.mktemp("painel")
    (raiz / "config").mkdir()
    shutil.copy(Path(__file__).resolve().parents[1] / "config" / "settings.yaml", raiz / "config" / "settings.yaml")
    r = demo(carregar_config(raiz / "config" / "settings.yaml"))
    pasta = r["cfg"].dir_saidas / "powerbi"
    # Sem pyarrow as tabelas saem em CSV; as colunas de texto do modelo são lidas como texto
    texto = {}
    for t in _tmdl_tabelas().values():
        if t["fonte"]:
            texto.setdefault(t["fonte"], {}).update({c: "string" for c, tipo in t["colunas"].items() if tipo == "string"})
    return {n: storage.ler(pasta / n, dtype=texto[n]) for n in texto}


TIPOS = {
    "int64": lambda s: pd.api.types.is_integer_dtype(s),
    "double": lambda s: pd.api.types.is_float_dtype(s) or pd.api.types.is_integer_dtype(s),
    "string": lambda s: pd.api.types.is_string_dtype(s) or s.dtype == object,
    "boolean": lambda s: pd.api.types.is_bool_dtype(s),
}


def test_colunas_do_modelo_existem_nas_tabelas_exportadas(exportado):
    for nome, t in _tmdl_tabelas().items():
        if t["fonte"] is None:
            continue
        df = exportado[t["fonte"]]
        for coluna, tipo in t["colunas"].items():
            assert coluna in df.columns, f"{nome}.{coluna} não está em {t['fonte']}"
            if df[coluna].notna().any():
                assert TIPOS[tipo](df[coluna].dropna()), f"{nome}.{coluna}: {df[coluna].dtype} não é {tipo}"


def test_relacoes_com_chaves_validas(exportado):
    tabelas = _tmdl_tabelas()
    texto = (MODELO / "relationships.tmdl").read_text(encoding="utf-8")
    relacoes = re.findall(r"fromColumn: (\w+)\.(\w+)\n\ttoColumn: (\w+)\.(\w+)", texto)
    assert len(relacoes) == 3
    for ft, fc, tt, tc in relacoes:
        assert fc in tabelas[ft]["colunas"] and tc in tabelas[tt]["colunas"]
        lado_um = exportado[tabelas[tt]["fonte"]][tc]
        assert lado_um.is_unique, f"{tt}.{tc} repetida"
        assert set(exportado[tabelas[ft]["fonte"]][fc]) <= set(lado_um), f"{ft}.{fc} fora de {tt}.{tc}"


def test_dax_referencia_colunas_e_medidas_que_existem():
    tabelas, medidas = _tmdl_tabelas(), _medidas()
    for nome, expr in medidas.items():
        for tabela, coluna in re.findall(r"(\w+)\[([^\]]+)\]", expr):
            assert tabela in tabelas, f"[{nome}] usa a tabela {tabela}"
            assert coluna in tabelas[tabela]["colunas"], f"[{nome}] usa {tabela}[{coluna}]"
        sem_tabela = re.sub(r"\w+\[[^\]]+\]", "", expr)
        for ref in re.findall(r"\[([^\]]+)\]", sem_tabela):
            assert ref in medidas, f"[{nome}] usa a medida inexistente [{ref}]"
        for tabela in re.findall(r"REMOVEFILTERS \( (\w+) \)", expr):
            assert tabela in tabelas


def test_visuais_usam_campos_que_existem():
    tabelas, medidas = _tmdl_tabelas(), _medidas()
    for arq, v in _visuais():
        for tipo, entidade, prop in _campos(v):
            if tipo == "Measure":
                assert entidade == "_Medidas" and prop in medidas, f"{arq.parent.name}: medida {prop}"
            else:
                assert prop in tabelas[entidade]["colunas"], f"{arq.parent.name}: {entidade}[{prop}]"


def test_paginas_navegacao_e_posicoes():
    meta = json.loads((RELATORIO / "pages" / "pages.json").read_text(encoding="utf-8"))
    pastas = {p.name for p in (RELATORIO / "pages").iterdir() if p.is_dir()}
    assert set(meta["pageOrder"]) == pastas and meta["activePageName"] in pastas
    for arq, v in _visuais():
        assert v["name"] == arq.parent.name
        pos = v["position"]
        assert pos["x"] >= 0 and pos["y"] >= 0 and pos["x"] + pos["width"] <= 1280 and pos["y"] + pos["height"] <= 720, \
            f"{arq.parent.name} fora da página"
        link = v["visual"].get("visualContainerObjects", {}).get("visualLink")
        if link and link[0]["properties"]["type"]["expr"]["Literal"]["Value"] == "'PageNavigation'":
            destino = link[0]["properties"]["navigationSection"]["expr"]["Literal"]["Value"].strip("'")
            assert destino in pastas, f"{arq.parent.name} aponta para {destino}"


def test_parametro_da_pasta_e_tema():
    expr = (MODELO / "expressions.tmdl").read_text(encoding="utf-8")
    assert re.search(r'expression PastaDados = ".+\\\\?"', expr) or 'PastaDados = "' in expr
    assert "Parquet.Document" in expr
    tema = json.loads((PBI / "tema_fluxos.json").read_text(encoding="utf-8"))
    assert tema["name"] and len(tema["dataColors"]) >= 4
    modelo = (MODELO / "model.tmdl").read_text(encoding="utf-8")
    for t in _tmdl_tabelas():
        assert f"ref table {t}" in modelo


def test_tabelas_sem_nivel_de_drill():
    """Em tabela, "active" marca nível de drill e o Power BI mostra só aquela coluna."""
    for arq, v in _visuais():
        if v["visual"]["visualType"] == "tableEx":
            for p in v["visual"]["query"]["queryState"]["Values"]["projections"]:
                assert "active" not in p, arq.parent.name


def test_nomes_unicos_por_visual():
    """Dois campos com o mesmo nativeQueryRef no mesmo visual fazem o Power BI recusar a consulta."""
    for arq, v in _visuais():
        for papel in v["visual"].get("query", {}).get("queryState", {}).values():
            nomes = [p["nativeQueryRef"] for p in papel["projections"]]
            assert len(nomes) == len(set(nomes)), arq.parent.name
