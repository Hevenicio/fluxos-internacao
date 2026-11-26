"""Arquivos RD sintéticos para testar o pipeline sem FTP (comando `demo` e testes).

Os códigos de município são reais (IBGE, 6 dígitos), mas as internações são inventadas.
O padrão de deslocamento segue a ideia do estudo de caso: quanto maior a complexidade, mais
os moradores do Entorno se internam em Brasília. As armadilhas que as regras de contagem
precisam tratar também estão lá:

- AIHs de continuação (IDENT 3) e de longa permanência (IDENT 5);
- a mesma AIH reapresentada numa competência posterior;
- internações de dezembro do ano anterior apresentadas em janeiro;
- internações de dezembro apresentadas nos primeiros meses do ano seguinte;
- município de residência ignorado.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from fluxos_sus.ingest.ftp_sih import nome_arquivo

MUNICIPIOS_DEMO = pd.DataFrame(
    [
        (5300108, "Brasília", "DF"),
        (5208707, "Goiânia", "GO"),
        (5201108, "Anápolis", "GO"),
        (5201405, "Aparecida de Goiânia", "GO"),
        (5200258, "Águas Lindas de Goiás", "GO"),
        (5200308, "Alexânia", "GO"),
        (5205497, "Cidade Ocidental", "GO"),
        (5205513, "Cocalzinho de Goiás", "GO"),
        (5206206, "Cristalina", "GO"),
        (5208004, "Formosa", "GO"),
        (5212501, "Luziânia", "GO"),
        (5215231, "Novo Gama", "GO"),
        (5215603, "Padre Bernardo", "GO"),
        (5217609, "Planaltina", "GO"),
        (5219753, "Santo Antônio do Descoberto", "GO"),
        (5221858, "Valparaíso de Goiás", "GO"),
        (3170404, "Unaí", "MG"),
    ],
    columns=["geocode", "nome", "uf"],
)
MUNICIPIOS_DEMO["cod6"] = (MUNICIPIOS_DEMO["geocode"] // 10).astype(str).astype("string")
MUNICIPIOS_DEMO = MUNICIPIOS_DEMO[["geocode", "cod6", "nome", "uf"]]

BRASILIA, GOIANIA, ANAPOLIS = "530010", "520870", "520110"
ENTORNO = ["520025", "520030", "520549", "520551", "520620", "520800",
           "521250", "521523", "521560", "521760", "521975", "522185"]
# Peso de cada município de residência no total de internações sintéticas
PESO_RESIDENCIA = {BRASILIA: 40, GOIANIA: 22, ANAPOLIS: 5, "520140": 7, "317040": 1,
                   **{m: 2 for m in ENTORNO}}
# Municípios do Entorno com hospital de média complexidade "próprio" na simulação
COM_HOSPITAL = {"520800", "521250", "520620", "520025", "522185"}

COMPLEXIDADES = ["01", "02", "03"]
PROB_COMPLEXIDADE = [0.05, 0.80, 0.15]

# Para quem mora no Entorno: probabilidade de internar em (Brasília, Goiânia, Anápolis, no próprio)
DESTINO_ENTORNO = {"01": (0.25, 0.02, 0.03, 0.70), "02": (0.45, 0.05, 0.05, 0.45), "03": (0.70, 0.20, 0.05, 0.05)}


def _destinos(res: np.ndarray, cx: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    out = res.copy()
    u = rng.random(len(res))
    entorno = np.isin(res, ENTORNO)
    for c, (p_bsb, p_gyn, p_ana, _) in DESTINO_ENTORNO.items():
        sel = entorno & (cx == c)
        sem_hosp = sel & ~np.isin(res, list(COM_HOSPITAL))
        # Sem hospital próprio, metade de quem ficaria no município vai para Luziânia ou Formosa
        out[sel & (u < p_bsb)] = BRASILIA
        out[sel & (u >= p_bsb) & (u < p_bsb + p_gyn)] = GOIANIA
        out[sel & (u >= p_bsb + p_gyn) & (u < p_bsb + p_gyn + p_ana)] = ANAPOLIS
        fica = sel & (u >= p_bsb + p_gyn + p_ana)
        polo = np.where(rng.random(len(res)) < 0.5, "521250", "520800")
        troca = fica & sem_hosp & (rng.random(len(res)) < 0.5)
        out[troca] = polo[troca]
    # Goiânia recebe a alta complexidade de Anápolis e Aparecida; Unaí vai para Brasília
    vizinhos = np.isin(res, [ANAPOLIS, "520140"])
    out[vizinhos & (cx == "03") & (u < 0.6)] = GOIANIA
    out[vizinhos & (cx == "02") & (u < 0.3)] = GOIANIA
    out[(res == "317040") & (u < 0.8)] = BRASILIA
    # Um pouco de Brasília para Goiânia e vice-versa
    out[(res == BRASILIA) & (u > 0.99)] = GOIANIA
    out[(res == GOIANIA) & (u > 0.995)] = BRASILIA
    return out


def gerar(ano: int = 2024, meses_extras: int = 3, n: int = 30_000, semente: int = 7) -> dict[str, pd.DataFrame]:
    """Devolve {nome do arquivo RD: tabela com as colunas do RD, tudo como texto}."""
    rng = np.random.default_rng(semente)
    codigos = list(PESO_RESIDENCIA)
    pesos = np.array([PESO_RESIDENCIA[c] for c in codigos], dtype=float)
    res = rng.choice(codigos, size=n, p=pesos / pesos.sum()).astype(object)
    cx = rng.choice(COMPLEXIDADES, size=n, p=PROB_COMPLEXIDADE).astype(object)
    destino = _destinos(res, cx, rng)

    # Datas: a maior parte no ano; 3% em dezembro do ano anterior (devem sair pela regra do ano)
    inicio = pd.Timestamp(ano, 1, 1)
    dias_ano = (pd.Timestamp(ano + 1, 1, 1) - inicio).days
    desloc = rng.integers(0, dias_ano, size=n)
    anterior = rng.random(n) < 0.03
    desloc[anterior] = -rng.integers(1, 31, size=anterior.sum())
    dt_inter = inicio + pd.to_timedelta(desloc, unit="D")
    perm = np.minimum(rng.geometric(0.22, size=n), 60)
    dt_saida = dt_inter + pd.to_timedelta(perm, unit="D")
    # Competência = mês da alta, às vezes apresentada 1 ou 2 meses depois
    atraso = rng.choice([0, 1, 2], size=n, p=[0.85, 0.12, 0.03])
    cmpt = dt_saida.to_period("M") + atraso

    obito = (rng.random(n) < np.where(cx == "03", 0.07, 0.03)).astype(int)
    idade = np.clip(rng.gamma(2.2, 18, size=n), 0, 99).astype(int)
    df = pd.DataFrame(
        {
            "N_AIH": [f"{ano % 100:02d}{i:011d}" for i in range(n)],
            "IDENT": "1",
            "ANO_CMPT": cmpt.year.astype(str),
            "MES_CMPT": [f"{m:02d}" for m in cmpt.month],
            "CNES": np.where(destino == BRASILIA, "9000001", "9000002"),  # CNES fictícios
            "MUNIC_RES": res,
            "MUNIC_MOV": destino,
            "DT_INTER": dt_inter.strftime("%Y%m%d"),
            "DT_SAIDA": dt_saida.strftime("%Y%m%d"),
            "COMPLEX": cx,
            "CAR_INT": rng.choice(["01", "02", "03"], size=n, p=[0.3, 0.68, 0.02]),
            "ESPEC": rng.choice(["01", "02", "03", "05", "07"], size=n, p=[0.3, 0.2, 0.38, 0.02, 0.1]),
            "PROC_REA": "0303010037",
            "DIAG_PRINC": rng.choice(["J189", "O800", "I219", "K359", "N390"], size=n),
            "IDADE": [f"{x:03d}" for x in idade],
            "COD_IDADE": "4",
            "SEXO": rng.choice(["1", "3"], size=n),
            "MORTE": obito.astype(str),
            "VAL_TOT": np.round(np.where(cx == "03", 9000, 1200) * rng.lognormal(0, 0.4, size=n), 2).astype(str),
            "DIAS_PERM": perm.astype(str),
        }
    )

    # Armadilhas
    ignorado = rng.random(n) < 0.004
    df.loc[ignorado, "MUNIC_RES"] = np.where(rng.random(ignorado.sum()) < 0.5, "520000", "000000")
    extras = []
    reap = df.sample(frac=0.02, random_state=semente).copy()  # reapresentadas um mês depois
    p = pd.PeriodIndex([f"{a}-{m}" for a, m in zip(reap["ANO_CMPT"], reap["MES_CMPT"])], freq="M") + 1
    reap["ANO_CMPT"], reap["MES_CMPT"] = p.year.astype(str), [f"{m:02d}" for m in p.month]
    extras.append(reap)
    for ident, frac in (("5", 0.01), ("3", 0.005)):
        e = df.sample(frac=frac, random_state=semente + int(ident)).copy()
        e["IDENT"] = ident
        extras.append(e)
    df = pd.concat([df, *extras], ignore_index=True)

    # Separa por arquivo: UF do hospital e competência. Internações em hospitais de MG iriam
    # para os arquivos RDMG, que não fazem parte do demo (como numa execução só com DF e GO).
    df["_uf"] = df["MUNIC_MOV"].str[:2].map({"53": "DF", "52": "GO", "31": "MG"})
    df = df[df["_uf"].isin(["DF", "GO"])]
    validas = {(a, m) for a in (ano, ano + 1) for m in range(1, 13)
               if a == ano or m <= meses_extras}
    # Todo mês do período tem arquivo, mesmo sem nenhuma AIH (como no FTP)
    vazio = df.drop(columns="_uf").iloc[0:0]
    arquivos = {nome_arquivo(uf, a, m): vazio for uf in ("DF", "GO") for a, m in sorted(validas)}
    for (uf, a, m), parte in df.groupby(["_uf", "ANO_CMPT", "MES_CMPT"]):
        if (int(a), int(m)) in validas:
            arquivos[nome_arquivo(uf, int(a), int(m))] = parte.drop(columns="_uf").reset_index(drop=True)
    return arquivos


def leitor(arquivos: dict[str, pd.DataFrame]):
    """Função com a mesma assinatura de ler_dbc que lê da memória."""

    def ler(caminho: str | Path, colunas: list[str] | None = None) -> pd.DataFrame:
        nome = Path(caminho).name
        if nome not in arquivos:
            raise FileNotFoundError(caminho)
        df = arquivos[nome]
        return df[[c for c in colunas if c in df.columns]] if colunas else df

    return ler
