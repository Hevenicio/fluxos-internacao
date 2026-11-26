import shutil
from pathlib import Path

import pytest

from fluxos_sus.config import carregar_config

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture
def cfg(tmp_path):
    """Configuração padrão do projeto, com data/ e outputs/ dentro de uma pasta temporária."""
    (tmp_path / "config").mkdir()
    destino = tmp_path / "config" / "settings.yaml"
    shutil.copy(RAIZ / "config" / "settings.yaml", destino)
    return carregar_config(destino)
