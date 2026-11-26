import pandas as pd
import pytest

from fluxos_sus.regras import COLUNAS_SAIDA, aplicar_regras, idade_em_anos, normalizar_municipio, remover_duplicadas


def linha(**kw):
    base = {
        "N_AIH": "5324100000001", "IDENT": "1", "ANO_CMPT": "2024", "MES_CMPT": "03",
        "CNES": "0010456", "MUNIC_RES": "521250", "MUNIC_MOV": "530010",
        "DT_INTER": "20240301", "DT_SAIDA": "20240305", "COMPLEX": "03", "CAR_INT": "02",
        "ESPEC": "01", "PROC_REA": "0406020566", "DIAG_PRINC": "I219", "IDADE": "063",
        "COD_IDADE": "4", "SEXO": "3", "MORTE": "0", "VAL_TOT": "15234.10", "DIAS_PERM": "4",
    }
    base.update(kw)
    return base


def tabela(*linhas):
    return pd.DataFrame(list(linhas)).astype("string")


def test_so_aih_principal():
    df, rel = aplicar_regras(tabela(linha(), linha(N_AIH="2", IDENT="5"), linha(N_AIH="3", IDENT="3")), 2024, "DF")
    assert len(df) == 1 and rel.tipo_aih_removidas == 2


def test_reapresentada_conta_uma_vez_e_fica_a_mais_recente():
    bruto = tabela(linha(MES_CMPT="04", VAL_TOT="200"), linha(MES_CMPT="03", VAL_TOT="100"))
    df, rel = aplicar_regras(bruto, 2024, "DF")
    assert len(df) == 1 and rel.duplicadas_removidas == 1
    assert df["valor_total"].iloc[0] == 200 and df["competencia"].iloc[0] == 202404


def test_ano_pela_data_de_internacao():
    bruto = tabela(linha(), linha(N_AIH="2", DT_INTER="20231228", ANO_CMPT="2024", MES_CMPT="01"),
                   linha(N_AIH="3", DT_INTER="20241230", ANO_CMPT="2025", MES_CMPT="02"))
    df, rel = aplicar_regras(bruto, 2024, "DF")
    assert sorted(df["n_aih"]) == ["3", "5324100000001"]
    assert rel.fora_do_ano == 1


def test_municipio_ignorado_sai_e_e_contado():
    bruto = tabela(linha(), linha(N_AIH="2", MUNIC_RES="520000"), linha(N_AIH="3", MUNIC_RES="000000"),
                   linha(N_AIH="4", MUNIC_MOV="999999"))
    df, rel = aplicar_regras(bruto, 2024, "DF")
    assert len(df) == 1 and rel.sem_municipio == 3


def test_normalizar_municipio():
    s = normalizar_municipio(pd.Series([" 530010", "5300108", "520000", "12345", None]))
    assert s.tolist()[:2] == ["530010", "530010"]
    assert s.isna().tolist() == [False, False, True, True, True]


def test_idade_em_anos():
    anos = idade_em_anos(pd.Series(["30", "6", "45", "5", "x"]), pd.Series(["2", "3", "4", "5", "4"]))
    assert anos.tolist()[:4] == [0.08, 0.5, 45.0, 105.0]
    assert pd.isna(anos.iloc[4])


def test_codigos_viram_rotulos():
    bruto = tabela(linha(), linha(N_AIH="2", COMPLEX="2", CAR_INT="05", ESPEC="09", SEXO="1"),
                   linha(N_AIH="3", CAR_INT=""))
    df, _ = aplicar_regras(bruto, 2024, "DF")
    df = df.set_index("n_aih")
    assert df.loc["5324100000001", ["complexidade", "carater", "especialidade", "sexo"]].tolist() == \
        ["alta", "urgencia", "cirurgico", "F"]
    assert df.loc["2", ["complexidade", "carater", "especialidade", "sexo"]].tolist() == \
        ["media", "acidente_ou_outro", "outras", "M"]
    assert df.loc["3", "carater"] == "sem_informacao"


def test_saida_tem_colunas_fixas_e_categorias():
    df, _ = aplicar_regras(tabela(linha()), 2024, "DF")
    assert list(df.columns) == COLUNAS_SAIDA
    assert df["mun_res"].dtype == "category"


def test_colunas_obrigatorias():
    with pytest.raises(ValueError, match="MUNIC_MOV"):
        aplicar_regras(tabela(linha()).drop(columns="MUNIC_MOV"), 2024, "DF")


def test_remover_duplicadas_entre_arquivos():
    df = pd.DataFrame({"n_aih": ["1", "1", "2"], "competencia": [202502, 202412, 202412], "v": [2, 1, 3]})
    out, n = remover_duplicadas(df)
    assert n == 1 and out.set_index("n_aih").loc["1", "v"] == 2
