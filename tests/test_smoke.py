"""Phase 0 環境與核心套件 smoke tests。"""

import importlib
import importlib.metadata
from pathlib import Path

import duckdb
import pandas as pd
import pybaseball
import pytest

CORE_MODULES = [
    ("pybaseball", "pybaseball"),
    ("duckdb", "duckdb"),
    ("pyarrow", "pyarrow"),
    ("pandas", "pandas"),
    ("numpy", "numpy"),
    ("sklearn", "scikit-learn"),
    ("lightgbm", "lightgbm"),
    ("shap", "shap"),
    ("streamlit", "streamlit"),
    ("plotly", "plotly"),
]


@pytest.mark.parametrize(("module_name", "dist_name"), CORE_MODULES)
def test_core_imports(module_name: str, dist_name: str) -> None:
    """驗證核心套件可正常匯入且具備版本資訊。"""
    mod = importlib.import_module(module_name)
    version = getattr(mod, "__version__", None) or importlib.metadata.version(dist_name)
    assert isinstance(version, str) and len(version) > 0


def test_src_packages_importable() -> None:
    """驗證專案 src 子套件皆可正常匯入。"""
    import src.analytics
    import src.etl
    import src.modeling

    assert src.etl.__doc__
    assert src.modeling.__doc__
    assert src.analytics.__doc__


def test_duckdb_parquet_roundtrip(tmp_path: Path) -> None:
    """驗證 Pandas -> Parquet -> DuckDB 讀寫往返一致性。"""
    parquet_path = tmp_path / "roundtrip.parquet"
    df = pd.DataFrame({"id": [1, 2, 3], "val": [0.1, 0.2, 0.3]})
    df.to_parquet(parquet_path, index=False)

    rows = duckdb.sql(
        f"SELECT COUNT(*), SUM(val) FROM read_parquet('{parquet_path.as_posix()}')"
    ).limit(1).fetchall()
    assert len(rows) == 1
    assert rows[0][0] == 3
    assert rows[0][1] == pytest.approx(0.6)


@pytest.mark.network
def test_pybaseball_statcast_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """驗證 pybaseball 可實際連線 Statcast 並寫入快取。"""
    cache_dir = tmp_path / "pb_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("PYBASEBALL_CACHE", str(cache_dir))
    monkeypatch.setattr(pybaseball.cache.config, "cache_directory", str(cache_dir))
    monkeypatch.setattr(pybaseball.cache.config, "enabled", False)
    pybaseball.cache.enable()

    df1 = pybaseball.statcast(start_dt="2024-04-15", end_dt="2024-04-15", verbose=False)
    assert len(df1) > 0
    assert {"game_date", "pitch_type", "player_name"}.issubset(df1.columns)

    cache_files = [p for p in cache_dir.iterdir() if p.name != "cache_config.json"]
    assert len(cache_files) > 0

    df2 = pybaseball.statcast(start_dt="2024-04-15", end_dt="2024-04-15", verbose=False)
    assert df2.shape == df1.shape
    print(f"statcast_rows={len(df1)}, cache_files={len(cache_files)}")
