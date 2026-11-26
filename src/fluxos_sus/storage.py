"""Leitura e gravação de tabelas: Parquet quando pyarrow está instalado, CSV comprimido caso contrário."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd


def _tem_parquet() -> bool:
    try:
        import pyarrow  # noqa: F401

        return True
    except ImportError:
        return False


def gravar(df: pd.DataFrame, caminho_sem_extensao: str | Path) -> Path:
    base = Path(caminho_sem_extensao)
    base.parent.mkdir(parents=True, exist_ok=True)
    for antigo in (base.with_suffix(".parquet"), Path(f"{base}.csv.gz")):
        antigo.unlink(missing_ok=True)
    if _tem_parquet():
        destino = base.with_suffix(".parquet")
        df.to_parquet(destino, index=False)
    else:
        destino = Path(f"{base}.csv.gz")
        df.to_csv(destino, index=False, compression="gzip")
    return destino


def ler(caminho_sem_extensao: str | Path, dtype: dict[str, Any] | None = None) -> pd.DataFrame:
    base = Path(caminho_sem_extensao)
    pq, csv = base.with_suffix(".parquet"), Path(f"{base}.csv.gz")
    if pq.exists():
        return pd.read_parquet(pq)
    if csv.exists():
        return pd.read_csv(csv, dtype=dtype)
    raise FileNotFoundError(f"Tabela não encontrada: {pq} nem {csv}")


def existe(caminho_sem_extensao: str | Path) -> bool:
    base = Path(caminho_sem_extensao)
    return base.with_suffix(".parquet").exists() or Path(f"{base}.csv.gz").exists()


def gravar_json(dados: dict[str, Any], caminho: str | Path) -> Path:
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return caminho


def ler_json(caminho: str | Path) -> dict[str, Any]:
    caminho = Path(caminho)
    return json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else {}
