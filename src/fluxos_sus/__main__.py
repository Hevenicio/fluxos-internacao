"""Linha de comando.

    python -m fluxos_sus verificar   # leitor de .dbc + FTP do DATASUS + leitura de um arquivo pequeno
    python -m fluxos_sus baixar      # baixa os arquivos RD do período e das UFs (cache em data/raw)
    python -m fluxos_sus preparar    # aplica as regras de contagem (data/processed)
    python -m fluxos_sus matriz      # matriz origem-destino e estudo de caso (outputs/)
    python -m fluxos_sus executar    # baixar + preparar + matriz
    python -m fluxos_sus demo        # tudo acima com DADOS SINTÉTICOS (sem FTP), em outputs/demo
    python -m fluxos_sus exportar-powerbi   # só refaz as tabelas do painel (outputs/powerbi)

    --ufs todas --anos 2024          # troca as UFs e os anos do settings.yaml nesta execução
"""

from __future__ import annotations

import argparse
import logging

import pandas as pd

from fluxos_sus.config import carregar_config


def _mostrar_estudo(r: dict, aviso: str | None = None) -> None:
    caso = r["saidas"]["estudo_caso"]
    cols = ["municipio", "internacoes_residentes", "no_destino", "parcela_no_destino", "peso_no_destino"]
    for cx in ("todas", "alta"):
        t = caso[caso["complexidade"] == cx][["ano", *cols]].copy()
        if t.empty:
            continue
        for c in ("parcela_no_destino", "peso_no_destino"):
            t[c] = (t[c] * 100).map("{:.1f}%".format)
        print(f"\nComplexidade: {cx}")
        print(t.to_string(index=False))
    if aviso:
        print(f"\n{aviso}")
    cob = r["cobertura"]
    if cob["ufs_faltando"]:
        print(f"\nUFs de hospital incluídas: {', '.join(cob['ufs_hospital'])}. "
              f"Internações de residentes em hospitais de outras UFs não entram no denominador.")
    if r["preliminar"]:
        print(f"Preliminar (faltam competências no FTP): {', '.join(r['preliminar'])}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="fluxos_sus", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("comando", choices=["verificar", "baixar", "preparar", "matriz", "executar", "demo",
                                        "exportar-powerbi"])
    ap.add_argument("--config", default=None, help="caminho do settings.yaml")
    ap.add_argument("--ufs", default=None,
                    help='UFs de hospital, substituindo as do settings.yaml: "DF,GO" ou "todas"')
    ap.add_argument("--anos", default=None, help='anos de internação: "2024" ou "2010-2024"')
    ap.add_argument("--refazer", action="store_true", help="baixar/executar: ignora o cache e baixa de novo")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    for ruidoso in ("urllib3", "requests"):
        logging.getLogger(ruidoso).setLevel(logging.WARNING)
    pd.set_option("display.width", 160)

    from fluxos_sus import pipeline
    from fluxos_sus.preparar import baixar, preparar

    cfg = carregar_config(args.config, ufs=args.ufs, anos=args.anos)
    if args.comando == "verificar":
        raise SystemExit(0 if pipeline.verificar(cfg) else 1)
    if args.comando == "baixar":
        status = baixar(cfg, refazer=args.refazer)
        print(f"Arquivos em {cfg.dir_raw}:")
        print(status["status"].value_counts().to_string())
        ausentes = status.loc[status["status"] == "ausente", "arquivo"].tolist()
        if ausentes:
            print(f"Ainda não publicados no FTP: {', '.join(ausentes)}")
    elif args.comando == "preparar":
        resumo = preparar(cfg)
        cols = ["uf", "ano", "lidas", "tipo_aih_removidas", "duplicadas_removidas", "fora_do_ano",
                "sem_municipio", "finais", "preliminar"]
        print(resumo[cols].to_string(index=False))
    elif args.comando == "matriz":
        r = pipeline.gerar_saidas(cfg)
        print(f"Tabelas gravadas em {cfg.dir_saidas}")
        _mostrar_estudo(r)
    elif args.comando == "executar":
        r = pipeline.executar(cfg, refazer=args.refazer)
        print(f"Tabelas gravadas em {cfg.dir_saidas}")
        _mostrar_estudo(r)
    elif args.comando == "exportar-powerbi":
        arquivos = pipeline.exportar_powerbi(cfg)
        print(f"Tabelas do painel gravadas em {cfg.dir_saidas / 'powerbi'}:")
        for nome in arquivos:
            print(f"  {nome}")
    elif args.comando == "demo":
        r = pipeline.demo(cfg)
        print(f"Tabelas sintéticas gravadas em {r['cfg'].dir_saidas}")
        _mostrar_estudo(r, aviso="DADOS SINTÉTICOS: os números acima não representam internações reais.")


if __name__ == "__main__":
    main()
