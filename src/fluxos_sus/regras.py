"""Regras de contagem de internações do SIH (arquivos RD).

As regras ficam num lugar só para que todos os projetos contem do mesmo jeito:

1. Só AIHs do tipo principal (IDENT = 1). Continuação (3) e longa permanência (5) repetiriam
   a mesma internação.
2. Uma AIH reapresentada em outra competência conta uma vez (fica a da competência mais recente).
3. O ano é o da DATA DE INTERNAÇÃO, não o da competência do arquivo.
4. Municípios com 6 dígitos (padrão do DATASUS). Código ignorado (xx0000, 000000, 999999) fica
   de fora dos fluxos, e a quantidade é informada no relatório.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

# Colunas lidas dos arquivos RD (as que não existirem num ano são ignoradas)
COLUNAS_RD = [
    "N_AIH", "IDENT", "ANO_CMPT", "MES_CMPT", "CNES", "MUNIC_RES", "MUNIC_MOV",
    "DT_INTER", "DT_SAIDA", "COMPLEX", "CAR_INT", "ESPEC", "PROC_REA", "DIAG_PRINC",
    "IDADE", "COD_IDADE", "SEXO", "MORTE", "VAL_TOT", "DIAS_PERM",
]
OBRIGATORIAS = ["N_AIH", "IDENT", "MUNIC_RES", "MUNIC_MOV", "DT_INTER"]

COMPLEXIDADE = {"01": "atencao_basica", "02": "media", "03": "alta"}
CARATER = {"01": "eletivo", "02": "urgencia"}  # 03 a 06: acidentes e lesões
ESPECIALIDADE = {"01": "cirurgico", "02": "obstetrico", "03": "clinico", "05": "psiquiatria", "07": "pediatrico"}
SEXO = {"1": "M", "2": "F", "3": "F"}  # no SIH, 3 = feminino

COLUNAS_SAIDA = [
    "n_aih", "competencia", "uf_arquivo", "cnes", "mun_res", "mun_int", "data_internacao", "ano",
    "complexidade", "carater", "especialidade", "procedimento", "diag_principal",
    "idade_anos", "sexo", "obito", "valor_total", "dias_permanencia",
]


@dataclass
class RelatorioRegras:
    lidas: int = 0
    tipo_aih_removidas: int = 0
    duplicadas_removidas: int = 0
    fora_do_ano: int = 0
    sem_municipio: int = 0
    finais: int = 0

    def somar(self, outro: RelatorioRegras) -> RelatorioRegras:
        return RelatorioRegras(**{k: v + getattr(outro, k) for k, v in asdict(self).items()})

    def como_dict(self) -> dict[str, int]:
        return asdict(self)


def normalizar_municipio(serie: pd.Series) -> pd.Series:
    """Texto de 6 dígitos; códigos de 7 dígitos perdem o verificador; ignorados viram NA."""
    s = serie.astype("string").str.strip().str.replace(r"\D", "", regex=True)
    s = s.where(s.str.len() != 7, s.str[:6])
    s = s.where(s.str.len() == 6)
    ignorado = s.isin(["000000", "999999"]) | s.str.endswith("0000")
    return s.mask(ignorado)


def idade_em_anos(idade: pd.Series, cod_idade: pd.Series) -> pd.Series:
    """COD_IDADE: 2 = dias, 3 = meses, 4 = anos, 5 = 100 anos ou mais (IDADE soma-se a 100)."""
    valor = pd.to_numeric(idade, errors="coerce")
    unidade = cod_idade.astype("string").str.strip()
    anos = pd.Series(np.nan, index=valor.index, dtype="float64")
    anos = anos.mask(unidade == "2", valor / 365.25)
    anos = anos.mask(unidade == "3", valor / 12)
    anos = anos.mask(unidade == "4", valor)
    anos = anos.mask(unidade == "5", valor + 100)
    return anos.round(2)


def _texto(df: pd.DataFrame, coluna: str) -> pd.Series:
    if coluna in df.columns:
        return df[coluna].astype("string").str.strip()
    return pd.Series(pd.NA, index=df.index, dtype="string")


def _codigo2(serie: pd.Series) -> pd.Series:
    """Códigos categóricos com 2 dígitos ("1" -> "01")."""
    return serie.str.zfill(2).where(serie.notna() & (serie != ""))


def aplicar_regras(
    bruto: pd.DataFrame,
    ano: int,
    uf_arquivo: str,
    ident_validos: list[int] = (1,),
    deduplicar: bool = True,
) -> tuple[pd.DataFrame, RelatorioRegras]:
    """Recebe as linhas RD de todas as competências lidas e devolve as internações do `ano`."""
    faltando = [c for c in OBRIGATORIAS if c not in bruto.columns]
    if faltando:
        raise ValueError(f"Colunas obrigatórias ausentes no arquivo RD: {faltando}. Recebidas: {list(bruto.columns)}")

    rel = RelatorioRegras(lidas=len(bruto))
    df = bruto.copy()

    ident = pd.to_numeric(df["IDENT"], errors="coerce")
    mantem = ident.isin([int(i) for i in ident_validos])
    rel.tipo_aih_removidas = int((~mantem).sum())
    df = df[mantem]

    competencia = (
        pd.to_numeric(_texto(df, "ANO_CMPT"), errors="coerce") * 100
        + pd.to_numeric(_texto(df, "MES_CMPT"), errors="coerce")
    ).fillna(0).astype(int)
    df = df.assign(_competencia=competencia)
    if deduplicar:
        antes = len(df)
        df = df.sort_values("_competencia", kind="stable").drop_duplicates("N_AIH", keep="last")
        rel.duplicadas_removidas = antes - len(df)

    data = pd.to_datetime(_texto(df, "DT_INTER"), format="%Y%m%d", errors="coerce")
    no_ano = data.dt.year == ano
    rel.fora_do_ano = int((~no_ano).sum())
    df, data = df[no_ano], data[no_ano]

    mun_res = normalizar_municipio(df["MUNIC_RES"])
    mun_int = normalizar_municipio(df["MUNIC_MOV"])
    valido = mun_res.notna() & mun_int.notna()
    rel.sem_municipio = int((~valido).sum())
    df, data, mun_res, mun_int = df[valido], data[valido], mun_res[valido], mun_int[valido]

    complexidade = _codigo2(_texto(df, "COMPLEX"))
    carater = _codigo2(_texto(df, "CAR_INT"))
    especialidade = _codigo2(_texto(df, "ESPEC"))
    out = pd.DataFrame(
        {
            "n_aih": _texto(df, "N_AIH"),
            "competencia": df["_competencia"],
            "uf_arquivo": uf_arquivo,
            "cnes": _texto(df, "CNES"),
            "mun_res": mun_res,
            "mun_int": mun_int,
            "data_internacao": data.dt.date,
            "ano": ano,
            "complexidade": complexidade.map(COMPLEXIDADE).fillna("sem_informacao"),
            "carater": carater.map(CARATER).fillna("acidente_ou_outro").where(carater.notna(), "sem_informacao"),
            "especialidade": especialidade.map(ESPECIALIDADE).fillna("outras"),
            "procedimento": _texto(df, "PROC_REA"),
            "diag_principal": _texto(df, "DIAG_PRINC"),
            "idade_anos": idade_em_anos(_texto(df, "IDADE"), _texto(df, "COD_IDADE")),
            "sexo": _texto(df, "SEXO").map(SEXO),
            "obito": pd.to_numeric(_texto(df, "MORTE"), errors="coerce").fillna(0).astype(int),
            "valor_total": pd.to_numeric(_texto(df, "VAL_TOT"), errors="coerce"),
            "dias_permanencia": pd.to_numeric(_texto(df, "DIAS_PERM"), errors="coerce"),
        }
    ).reset_index(drop=True)
    rel.finais = len(out)
    return compactar(out[COLUNAS_SAIDA]), rel


def remover_duplicadas(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Mesma AIH em mais de uma competência: fica a mais recente. Devolve também quantas saíram."""
    antes = len(df)
    df = df.sort_values("competencia", kind="stable").drop_duplicates("n_aih", keep="last")
    return df.reset_index(drop=True), antes - len(df)


_CATEGORICAS = ["uf_arquivo", "mun_res", "mun_int", "complexidade", "carater", "especialidade", "sexo"]


def compactar(df: pd.DataFrame) -> pd.DataFrame:
    """Colunas repetitivas viram categoria: o ano de um estado grande cabe na memória de um notebook."""
    df = df.copy()
    for c in _CATEGORICAS:
        if c in df.columns:
            df[c] = df[c].astype("category")
    return df
