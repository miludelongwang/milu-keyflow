import shutil
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest
from keyflow.storage import WorkspaceStore


@pytest.fixture
def tmp_path():
    """Workspace-local temp folder (works under the restricted test sandbox)."""
    base = ROOT / ".test_work"
    base.mkdir(exist_ok=True)
    folder = base / ("t_" + uuid.uuid4().hex[:10])
    folder.mkdir(parents=True, exist_ok=True)
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def store(tmp_path):
    s = WorkspaceStore(tmp_path / "data")
    s.ensure_dirs()
    return s


@pytest.fixture
def workspace(store):
    return store.load_workspace()
