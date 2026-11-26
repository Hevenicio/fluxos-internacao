import pytest

from fluxos_sus import storage
from fluxos_sus.config import carregar_config
from fluxos_sus.ingest import sintetico
from fluxos_sus.pipeline import config_demo, demo
from fluxos_sus.preparar import baixar, carregar_internacoes, preparar_uf_ano


def test_demo_de_ponta_a_ponta(cfg):
    r = demo(cfg)
    pasta = r["cfg"].dir_saidas
    for nome in ("matriz_od", "autossuficiencia", "atracao", "estudo_caso"):
        assert storage.existe(pasta / nome)
    assert (pasta / "estudo_caso.csv").exists()
    meta = storage.ler_json(pasta / "metadata.json")
    assert meta["fonte"] == "sintetico" and meta["cobertura"]["ufs_hospital"] == ["DF", "GO"]

    # Cada armadilha dos dados sintéticos foi tratada por uma regra
    prep = r["preparacao"].set_index("uf")
    for coluna in ("tipo_aih_removidas", "duplicadas_removidas", "fora_do_ano", "sem_municipio"):
        assert (prep[coluna] > 0).all(), coluna

    # A simulação manda ~70% da alta complexidade do Entorno para Brasília
    caso = r["saidas"]["estudo_caso"]
    total_alta = caso[(caso["municipio"] == "Entorno -> DF (total)") & (caso["complexidade"] == "alta")]
    assert 0.6 < total_alta["parcela_no_destino"].iloc[0] < 0.8


def test_cada_aih_aparece_uma_vez_e_codigos_mantem_zeros(cfg):
    r = demo(cfg)
    df = carregar_internacoes(r["cfg"])
    assert df["n_aih"].is_unique
    assert df["data_internacao"].astype(str).str.startswith("2024").all()
    assert df["procedimento"].str.len().eq(10).all()


def test_ano_preliminar_quando_faltam_competencias(cfg):
    cfg = config_demo(cfg)
    arquivos = sintetico.gerar(2024, cfg.meses_extras)
    del arquivos["RDGO2503.dbc"], arquivos["RDGO2406.dbc"]
    r = preparar_uf_ano(cfg, "GO", 2024, ler=sintetico.leitor(arquivos))
    assert r["preliminar"] and r["faltam_meses_do_ano"] == ["RDGO2406.dbc"]
    assert r["ausentes"] == ["RDGO2406.dbc", "RDGO2503.dbc"]


def test_baixar_pede_cada_arquivo_uma_vez(cfg, tmp_path):
    class Falso:
        pedidos = []

        def baixar(self, arquivo, destino):
            self.pedidos.append(arquivo)
            destino.write_bytes(b"x")

        def fechar(self):
            pass

    cfg.anos = [2023, 2024]
    status = baixar(cfg, cliente=Falso())
    # DF e GO, 2023-01 a 2025-06: 30 competências por UF, sem repetir as de 2024
    assert len(Falso.pedidos) == len(set(Falso.pedidos)) == 60
    assert (status["status"] == "baixado").all()


def test_config_valida_ufs_e_anos(cfg, tmp_path):
    texto = (tmp_path / "config" / "settings.yaml").read_text(encoding="utf-8")
    ruim = tmp_path / "config" / "ruim.yaml"
    ruim.write_text(texto.replace("ufs: [DF, GO]", "ufs: [DF, XX]"), encoding="utf-8")
    with pytest.raises(ValueError, match="XX"):
        carregar_config(ruim)
    ruim.write_text(texto.replace("anos: [2024]", "anos: [2005]"), encoding="utf-8")
    with pytest.raises(ValueError, match="2008"):
        carregar_config(ruim)
    assert cfg.dir_raw == tmp_path / "data" / "raw" / "sih"


def test_conferir_formato(capsys):
    from fluxos_sus.pipeline import _conferir_formato

    bom = sintetico.gerar(2024, 0, n=200)["RDDF2405.dbc"]
    assert _conferir_formato(bom)
    ruim = bom.assign(DT_INTER="2024-05-01")
    assert not _conferir_formato(ruim)
    assert "[erro] DT_INTER" in capsys.readouterr().out


def test_ufs_e_anos_pela_linha_de_comando(cfg, tmp_path):
    from fluxos_sus.config import UFS_BRASIL

    caminho = tmp_path / "config" / "settings.yaml"
    todas = carregar_config(caminho, ufs="todas", anos="2010-2012,2024")
    assert todas.ufs == UFS_BRASIL and todas.anos == [2010, 2011, 2012, 2024]
    assert carregar_config(caminho, ufs="go, df").ufs == ["DF", "GO"]
    with pytest.raises(ValueError, match="XX"):
        carregar_config(caminho, ufs="DF,XX")
