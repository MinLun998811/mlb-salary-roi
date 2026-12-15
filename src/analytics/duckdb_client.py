"""DuckDB 2.x Parquet 分析底表唯讀查詢封裝。"""

from pathlib import Path

import duckdb
import pandas as pd

from src.etl.config import DATA_PROCESSED_DIR


def query_parquet_df(
    sql: str,
    processed_dir: Path = DATA_PROCESSED_DIR,
) -> pd.DataFrame:
    """於獨立 in-memory DuckDB 連線執行 SQL（可使用表名簡寫對應 Parquet 檔）並回傳 DataFrame。"""
    with duckdb.connect(":memory:") as conn:
        for pq_file in sorted(processed_dir.glob("*.parquet")):
            view_name = pq_file.stem
            posix_path = pq_file.as_posix()
            conn.execute(
                f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{posix_path}')"
            )
        return conn.execute(sql).df()


def query_parquet_rows(
    sql: str,
    processed_dir: Path = DATA_PROCESSED_DIR,
) -> list[tuple]:
    """於獨立 in-memory DuckDB 連線執行 SQL 並回傳 tuple list（符合 DuckDB 2.x 規範）。"""
    with duckdb.connect(":memory:") as conn:
        for pq_file in sorted(processed_dir.glob("*.parquet")):
            view_name = pq_file.stem
            posix_path = pq_file.as_posix()
            conn.execute(
                f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{posix_path}')"
            )
        return conn.execute(sql).fetchall()
