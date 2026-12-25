"""Importa data/pipelines/rag.py desde la raíz del monorepo."""
import sys
from pathlib import Path

# services/api/app/agent/rag_import.py → raíz del monorepo
_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from data.pipelines import rag  # noqa: E402

__all__ = ["rag"]
