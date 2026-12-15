"""ETL 資料清洗、ID 映射、對帳與 Parquet 分析底表建置。"""

import csv
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from src.etl.config import (
    ACTIVE_PAYROLL_TYPES,
    DATA_PROCESSED_DIR,
    ID_OVERRIDES_PATH,
    INFERENCE_FEATURE_SEASONS,
    INFERENCE_SEASON,
    MLB_TEAMS,
    PAYROLL_SEASONS,
    ROSTER_ROI_TYPES,
    STATS_SEASONS,
    TEAM_ABB_ALIASES,
    TEAM_BY_ABB,
    TEAM_BY_SLUG,
)
from src.etl.utils import (
    baseball_ip_to_decimal,
    classify_contract_split,
    compute_cbt_inflation_factor,
    derive_signing_dates,
    estimate_service_at_signing,
    normalize_player_name,
    parse_dollar_str,
    parse_iso_date,
    prorate_covid_2020,
)

WINDOW_WEIGHTS: tuple[float, float, float] = (0.50, 0.30, 0.20)


@dataclass
class TransformSummary:
    """ETL 轉換品質與稽核統計摘要。"""

    table_counts: dict[str, int]
    orphan_contracts: int
    total_contracts_raw: int
    orphan_high_value_contracts: int
    fallback_service_used: int
    future_snapshot_service_used: int
    recon_max_abs_diff: float
    recon_failed_count: int
    line_2026_max_abs_diff: float
    line_2026_min_coverage_pct: float
    spotrac_deferral_checks: list[dict[str, Any]]
    split_counts: dict[str, int]
    exclusion_counts: dict[str, int]


def _to_int_or_none(val: object) -> int | None:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    try:
        iv = int(float(val))
        return iv if iv > 0 else None
    except (TypeError, ValueError):
        return None


def _to_float_or_none(val: object) -> float | None:
    if val is None:
        return None
    try:
        fv = float(val)
        return None if np.isnan(fv) else fv
    except (TypeError, ValueError):
        return None


def build_dim_teams() -> pd.DataFrame:
    """建立 30 隊靜態維度表。"""
    rows = [
        {
            "team_id": t.team_id,
            "abb_name": t.abb_name,
            "fg_slug": t.fg_slug,
            "team_name_zh": t.team_name_zh,
            "league": t.league,
            "division": t.division,
            "spotrac_abb": t.spotrac_abb,
        }
        for t in MLB_TEAMS
    ]
    return pd.DataFrame(rows).sort_values("team_id").reset_index(drop=True)


def _dedup_leaders_season(df: pd.DataFrame) -> pd.DataFrame:
    """確保單季 FanGraphs Leaders 每位 xMLBAMID 僅留一列（優先保留 '- - -' 全季匯總）。"""
    if df.empty:
        return df
    work = df.copy()
    work["_mlbam"] = work["xMLBAMID"].apply(_to_int_or_none)
    work["_is_tot"] = (work.get("TeamName", pd.Series("", index=work.index)) == "- - -").astype(int)
    work = work.sort_values(["_is_tot"], ascending=False)
    valid = work[work["_mlbam"].notna()].drop_duplicates(subset=["_mlbam"], keep="first")
    return valid.drop(columns=["_is_tot"])


def _dedup_savant(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty or "player_id" not in df.columns:
        return pd.DataFrame(columns=["player_id"])
    work = df.copy()
    work["player_id"] = work["player_id"].apply(_to_int_or_none)
    return work[work["player_id"].notna()].drop_duplicates(subset=["player_id"], keep="first")


def build_player_stats_tables(
    leaders: dict[tuple[int, str], pd.DataFrame],
    savant: dict[tuple[int, str], pd.DataFrame],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """建置 `fact_player_stats_bat` 與 `fact_player_stats_pit`（嚴格限 2017..2025）。"""
    bat_frames: list[pd.DataFrame] = []
    pit_frames: list[pd.DataFrame] = []

    for yr in STATS_SEASONS:
        if yr >= INFERENCE_SEASON:
            raise ValueError(f"特徵賽季禁止包含 {yr}")

        # --- 野手 ---
        fg_bat = _dedup_leaders_season(leaders[(yr, "bat")])
        sv_bx = _dedup_savant(savant[(yr, "bat_xstats")])
        sv_ev = _dedup_savant(savant[(yr, "bat_ev")])
        sv_oaa = _dedup_savant(savant[(yr, "oaa")])
        sv_sp = _dedup_savant(savant[(yr, "sprint")])

        bx_map = sv_bx.set_index("player_id") if not sv_bx.empty else pd.DataFrame()
        ev_map = sv_ev.set_index("player_id") if not sv_ev.empty else pd.DataFrame()
        oaa_map = sv_oaa.set_index("player_id") if not sv_oaa.empty else pd.DataFrame()
        sp_map = sv_sp.set_index("player_id") if not sv_sp.empty else pd.DataFrame()

        for _, r in fg_bat.iterrows():
            mid = int(r["_mlbam"])
            g = int(r.get("G") or 0)
            pa = int(r.get("PA") or 0)
            ab = int(r.get("AB") or 0)
            war = _to_float_or_none(r.get("WAR"))
            off = _to_float_or_none(r.get("Offense"))
            dfn = _to_float_or_none(r.get("Defense"))
            bsr = _to_float_or_none(r.get("BaseRunning"))

            bx_row = bx_map.loc[mid] if mid in bx_map.index else None
            ev_row = ev_map.loc[mid] if mid in ev_map.index else None
            oaa_row = oaa_map.loc[mid] if mid in oaa_map.index else None
            sp_row = sp_map.loc[mid] if mid in sp_map.index else None

            bat_frames.append(
                {
                    "season": yr,
                    "mlbam_id": mid,
                    "primary_pos": str(r.get("position") or r.get("Pos") or "") or None,
                    "age_season": _to_float_or_none(r.get("Age")),
                    "g": g,
                    "pa": pa,
                    "ab": ab,
                    "pa_norm162": prorate_covid_2020(float(pa), yr),
                    "g_norm162": prorate_covid_2020(float(g), yr),
                    "war_bat": war,
                    "war_bat_norm162": prorate_covid_2020(war, yr),
                    "offense_runs": off,
                    "offense_runs_norm162": prorate_covid_2020(off, yr),
                    "defense_runs": dfn,
                    "defense_runs_norm162": prorate_covid_2020(dfn, yr),
                    "bsr_runs": bsr,
                    "bsr_runs_norm162": prorate_covid_2020(bsr, yr),
                    "obp": _to_float_or_none(r.get("OBP")),
                    "slg": _to_float_or_none(r.get("SLG")),
                    "iso": _to_float_or_none(r.get("ISO")),
                    "woba": _to_float_or_none(r.get("wOBA")),
                    "wrc_plus": _to_float_or_none(r.get("wRC+")),
                    "bb_pct": _to_float_or_none(r.get("BB%")),
                    "k_pct": _to_float_or_none(r.get("K%")),
                    "sc_xwoba": _to_float_or_none(bx_row.get("est_woba"))
                    if bx_row is not None
                    else None,
                    "sc_xba": _to_float_or_none(bx_row.get("est_ba"))
                    if bx_row is not None
                    else None,
                    "sc_xslg": _to_float_or_none(bx_row.get("est_slg"))
                    if bx_row is not None
                    else None,
                    "sc_avg_ev": _to_float_or_none(ev_row.get("avg_hit_speed"))
                    if ev_row is not None
                    else None,
                    "sc_max_ev": _to_float_or_none(ev_row.get("max_hit_speed"))
                    if ev_row is not None
                    else None,
                    "sc_barrel_pct": _to_float_or_none(ev_row.get("brl_percent"))
                    if ev_row is not None
                    else None,
                    "sc_oaa": _to_float_or_none(oaa_row.get("outs_above_average"))
                    if oaa_row is not None
                    else None,
                    "sc_sprint_speed": _to_float_or_none(sp_row.get("sprint_speed"))
                    if sp_row is not None
                    else None,
                    "has_savant_bat_xstats": bx_row is not None,
                    "has_savant_ev": ev_row is not None,
                    "has_savant_oaa": oaa_row is not None,
                    "has_savant_sprint": sp_row is not None,
                    "is_covid_2020_season": yr == 2020,
                }
            )

        # --- 投手 ---
        fg_pit = _dedup_leaders_season(leaders[(yr, "pit")])
        sv_px = _dedup_savant(savant[(yr, "pit_xstats")])
        px_map = sv_px.set_index("player_id") if not sv_px.empty else pd.DataFrame()

        for _, r in fg_pit.iterrows():
            mid = int(r["_mlbam"])
            g = float(r.get("G") or 0)
            gs = float(r.get("GS") or 0)
            ip_dec = baseball_ip_to_decimal(r.get("IP"))
            war_p = _to_float_or_none(r.get("WAR"))
            sp_stuff = _to_float_or_none(r.get("sp_stuff"))
            pb_stuff = _to_float_or_none(r.get("pb_stuff"))
            px_row = px_map.loc[mid] if mid in px_map.index else None

            pit_frames.append(
                {
                    "season": yr,
                    "mlbam_id": mid,
                    "age_season": _to_float_or_none(r.get("Age")),
                    "g": g,
                    "gs": gs,
                    "ip": ip_dec,
                    "gs_ratio": (gs / g) if g > 0 else 0.0,
                    "ip_norm162": prorate_covid_2020(ip_dec, yr),
                    "gs_norm162": prorate_covid_2020(gs, yr),
                    "war_pit": war_p,
                    "war_pit_norm162": prorate_covid_2020(war_p, yr),
                    "era": _to_float_or_none(r.get("ERA")),
                    "fip": _to_float_or_none(r.get("FIP")),
                    "xfip": _to_float_or_none(r.get("xFIP")),
                    "siera": _to_float_or_none(r.get("SIERA")),
                    "whip": _to_float_or_none(r.get("WHIP")),
                    "hr_per_9": _to_float_or_none(r.get("HR/9")),
                    "k_pct": _to_float_or_none(r.get("K%")),
                    "bb_pct": _to_float_or_none(r.get("BB%")),
                    "k_minus_bb_pct": _to_float_or_none(r.get("K-BB%")),
                    "fg_fbv": _to_float_or_none(r.get("FBv")),
                    "fg_sp_stuff": sp_stuff,
                    "fg_pb_stuff": pb_stuff,
                    "sc_xwoba_allowed": _to_float_or_none(px_row.get("est_woba"))
                    if px_row is not None
                    else None,
                    "sc_xera": _to_float_or_none(px_row.get("xera"))
                    if px_row is not None
                    else None,
                    "sc_xba_allowed": _to_float_or_none(px_row.get("est_ba"))
                    if px_row is not None
                    else None,
                    "has_savant_pit_xstats": px_row is not None,
                    "has_stuff_plus": (sp_stuff is not None or pb_stuff is not None),
                    "is_covid_2020_season": yr == 2020,
                }
            )

    df_bat = pd.DataFrame(bat_frames).sort_values(["season", "mlbam_id"]).reset_index(drop=True)
    df_pit = pd.DataFrame(pit_frames).sort_values(["season", "mlbam_id"]).reset_index(drop=True)
    return df_bat, df_pit


def _load_id_overrides() -> dict[str, int]:
    overrides: dict[str, int] = {}
    if not ID_OVERRIDES_PATH.exists():
        return overrides
    with ID_OVERRIDES_PATH.open("r", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            fg_id = (row.get("fg_playerid") or "").strip()
            mid = _to_int_or_none(row.get("mlbam_id"))
            if fg_id and mid:
                overrides[fg_id] = mid
    return overrides


class PlayerIdResolver:
    """四層確定性跨來源球員 ID 映射器。"""

    def __init__(self, chadwick_df: pd.DataFrame) -> None:
        self.overrides = _load_id_overrides()
        work = chadwick_df.copy()
        work["key_mlbam_int"] = work["key_mlbam"].apply(_to_int_or_none)
        work = work[work["key_mlbam_int"].notna()].copy()
        work["key_fg_int"] = work["key_fangraphs"].apply(_to_int_or_none)
        work["full_name_norm"] = (
            work["name_first"].fillna("") + " " + work["name_last"].fillna("")
        ).apply(normalize_player_name)

        self.by_mlbam: dict[int, dict[str, Any]] = {}
        self.by_fg_unique: dict[int, int] = {}
        self.by_name_unique: dict[str, list[dict[str, Any]]] = {}

        fg_counts = (
            work[work["key_fg_int"].notna()]
            .groupby("key_fg_int")["key_mlbam_int"]
            .nunique()
        )
        unique_fgs = set(fg_counts[fg_counts == 1].index.tolist())

        for _, r in work.iterrows():
            mid = int(r["key_mlbam_int"])
            rec = {
                "mlbam_id": mid,
                "bbref_id": str(r.get("key_bbref") or "") or None,
                "mlb_played_first": _to_int_or_none(r.get("mlb_played_first")),
                "mlb_played_last": _to_int_or_none(r.get("mlb_played_last")),
            }
            self.by_mlbam[mid] = rec
            fg_int = _to_int_or_none(r.get("key_fg_int"))
            if fg_int and fg_int in unique_fgs:
                self.by_fg_unique[fg_int] = mid
            nm = str(r["full_name_norm"])
            if nm:
                self.by_name_unique.setdefault(nm, []).append(rec)

    def resolve(
        self,
        mlbam_raw: object,
        fg_playerid: object,
        player_name: str,
        season: int,
    ) -> tuple[int | None, str]:
        """回傳 `(mlbam_id, mapping_method)`；無法唯一確定時回傳 `(None, 'unmapped')`。"""
        mid = _to_int_or_none(mlbam_raw)
        if mid is not None:
            return mid, "direct_mlbam"

        fg_str = str(fg_playerid or "").strip()
        if fg_str.isdigit():
            fg_int = int(fg_str)
            if fg_int in self.by_fg_unique:
                return self.by_fg_unique[fg_int], "chadwick_fg"

        if fg_str in self.overrides:
            return self.overrides[fg_str], "manual_override"

        nm = normalize_player_name(player_name)
        cands = [
            c
            for c in self.by_name_unique.get(nm, [])
            if c["mlb_played_last"] is None or c["mlb_played_last"] >= season - 2
        ]
        unique_mids = {c["mlbam_id"] for c in cands}
        if len(unique_mids) == 1:
            return next(iter(unique_mids)), "chadwick_name_dob"

        return None, "unmapped"


def build_dim_players_and_orphans(
    resolver: PlayerIdResolver,
    leaders: dict[tuple[int, str], pd.DataFrame],
    payroll_pages: dict[tuple[int, str], dict[str, Any]],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """整合 Leaders 與 RosterResource 建立 `dim_players` 與未映射紀錄 `qa_orphan_ids`。"""
    players: dict[int, dict[str, Any]] = {}
    orphans: list[dict[str, Any]] = []

    def _upsert(
        mid: int,
        method: str,
        fg_pid: str | None,
        name: str,
        bdate: date | None,
    ) -> None:
        cw = resolver.by_mlbam.get(mid, {})
        existing = players.get(mid)
        if existing is None:
            players[mid] = {
                "mlbam_id": mid,
                "fg_playerid": fg_pid,
                "bbref_id": cw.get("bbref_id"),
                "player_name": name,
                "player_name_norm": normalize_player_name(name),
                "birth_date": bdate,
                "bats": None,
                "throws": None,
                "mlb_played_first": cw.get("mlb_played_first"),
                "mlb_played_last": cw.get("mlb_played_last"),
                "id_mapping_method": method,
            }
            return
        # 優先保留純數字正式 fg_playerid，而非小聯盟 sa... ID
        if fg_pid and fg_pid.isdigit() and (
            not existing["fg_playerid"] or not str(existing["fg_playerid"]).isdigit()
        ):
            existing["fg_playerid"] = fg_pid
        if bdate is not None and existing["birth_date"] is None:
            existing["birth_date"] = bdate
        if method == "direct_mlbam":
            existing["id_mapping_method"] = "direct_mlbam"

    for (yr, _), df in leaders.items():
        dedup = _dedup_leaders_season(df)
        for _, r in dedup.iterrows():
            mid = int(r["_mlbam"])
            fg_pid = str(r.get("playerid") or "").strip() or None
            name = str(r.get("PlayerName") or "").strip()
            _upsert(mid, "direct_mlbam", fg_pid, name, None)
            if yr == STATS_SEASONS[-1] and mid in players:
                players[mid]["player_name"] = name
                players[mid]["player_name_norm"] = normalize_player_name(name)

    for (yr, slug), data in payroll_pages.items():
        for c in data.get("dataContract", []):
            cs = c.get("contractSummary", {})
            name = str(cs.get("playerName") or "").strip()
            fg_pid = str(cs.get("playerId") or "").strip() or None
            bdate = parse_iso_date(cs.get("BirthDate"))
            mid, method = resolver.resolve(cs.get("MLBAMID"), fg_pid, name, yr)
            if mid is None:
                orphans.append(
                    {
                        "source": "fg_payroll",
                        "season": yr,
                        "team_slug": slug,
                        "contract_id": _to_int_or_none(cs.get("ContractId")),
                        "fg_playerid": fg_pid,
                        "player_name": name,
                        "contract_type": cs.get("ContractType"),
                        "cbt_aav": _to_float_or_none(cs.get("AAV")),
                    }
                )
            else:
                _upsert(mid, method, fg_pid, name, bdate)

    df_players = pd.DataFrame(players.values()).sort_values("mlbam_id").reset_index(drop=True)
    df_orphans = (
        pd.DataFrame(orphans)
        .drop_duplicates(subset=["season", "team_slug", "fg_playerid", "player_name"])
        .reset_index(drop=True)
        if orphans
        else pd.DataFrame(
            columns=[
                "source",
                "season",
                "team_slug",
                "contract_id",
                "fg_playerid",
                "player_name",
                "contract_type",
                "cbt_aav",
            ]
        )
    )
    return df_players, df_orphans


def _build_two_way_season_lookup(
    df_bat: pd.DataFrame,
    df_pit: pd.DataFrame,
) -> dict[int, set[int]]:
    """單一賽季內同時達 PA >= 100 且 IP >= 20 之賽季清單，杜絕 2017–2021 國聯投手誤判。"""
    bat_q = df_bat[df_bat["pa"] >= 100][["mlbam_id", "season"]]
    pit_q = df_pit[df_pit["ip"] >= 20.0][["mlbam_id", "season"]]
    merged = bat_q.merge(pit_q, on=["mlbam_id", "season"], how="inner")
    lookup: dict[int, set[int]] = {}
    for _, r in merged.iterrows():
        lookup.setdefault(int(r["mlbam_id"]), set()).add(int(r["season"]))
    return lookup


def _is_two_way_in_window(
    mlbam_id: int,
    pos_hint: str,
    window_seasons: tuple[int, ...] | range,
    two_way_lookup: dict[int, set[int]],
) -> bool:
    if mlbam_id == 660271:
        return True
    if pos_hint.upper() in {"SP/DH", "DH/SP", "P/DH", "DH/P"}:
        return True
    seasons = two_way_lookup.get(mlbam_id, set())
    return any(s in seasons for s in window_seasons)


def build_contracts_market(
    resolver: PlayerIdResolver,
    payroll_pages: dict[tuple[int, str], dict[str, Any]],
    two_way_lookup: dict[int, set[int]],
) -> tuple[pd.DataFrame, dict[str, int]]:
    """建置去重合約訓練與 2026 OOT 驗證表 `fact_contracts_market`。"""
    candidates_by_cid: dict[int, list[dict[str, Any]]] = {}
    orphan_high_value = 0
    orphan_total = 0

    for (yr, slug), data in payroll_pages.items():
        page_team_id = TEAM_BY_SLUG[slug].team_id
        for c in data.get("dataContract", []):
            cs = c.get("contractSummary", {})
            cid = _to_int_or_none(cs.get("ContractId"))
            if cid is None:
                continue
            candidates_by_cid.setdefault(cid, []).append(
                {"yr": yr, "page_team_id": page_team_id, "cs": cs}
            )

    rows: list[dict[str, Any]] = []
    fallback_count = 0
    future_snap_count = 0

    for cid, cands in sorted(candidates_by_cid.items()):
        # 先解析簽約日決定快照挑選優先順序
        cd_sample = next(
            (
                parse_iso_date(x["cs"].get("ContractDate"))
                for x in cands
                if x["cs"].get("ContractDate")
            ),
            None,
        )
        start_s_sample = int(cands[0]["cs"].get("startSeason") or cands[0]["yr"])
        sy_tmp, _, _, _ = derive_signing_dates(cd_sample, start_s_sample)

        def _snap_key(item: dict[str, Any], _sy: int | None = sy_tmp) -> tuple[int, int, int, int]:
            yr = int(item["yr"])
            cs_item = item["cs"]
            is_before_sign = 0 if (_sy is None or yr >= _sy) else 1
            is_not_sign_team = 0 if item["page_team_id"] == cs_item.get("SigningTeamID") else 1
            return (is_before_sign, yr, is_not_sign_team, int(item["page_team_id"]))

        chosen = sorted(cands, key=_snap_key)[0]
        snap_yr = int(chosen["yr"])
        cs = chosen["cs"]
        name = str(cs.get("playerName") or "").strip()
        fg_pid = str(cs.get("playerId") or "").strip() or None
        mid, _ = resolver.resolve(cs.get("MLBAMID"), fg_pid, name, snap_yr)

        cbt_aav = _to_float_or_none(cs.get("AAV")) or 0.0
        if mid is None:
            orphan_total += 1
            if cbt_aav >= 5_000_000:
                orphan_high_value += 1
            continue

        cdate = parse_iso_date(cs.get("ContractDate"))
        start_season = int(cs.get("startSeason") or snap_yr)
        end_season = int(cs.get("endSeason") or start_season)
        years_total = int(cs.get("YearsTotal") or max(1, end_season - start_season + 1))
        nominal_total = _to_float_or_none(cs.get("ContractTotal")) or 0.0
        total_cbt_hit = _to_float_or_none(cs.get("TotalCBTHit")) or (cbt_aav * years_total)

        note = str(cs.get("ContractSummaryPayrollNote") or "")
        has_deferrals = ("defer" in note.lower()) or (
            nominal_total > 0 and total_cbt_hit < nominal_total * 0.98
        )

        sy, last_comp, cutoff, is_mid = derive_signing_dates(cdate, start_season)
        est_srv, srv_src = estimate_service_at_signing(
            sy, snap_yr, cs.get("servicetime"), cs.get("servicetimeFallback")
        )
        if srv_src == "servicetime_fallback":
            fallback_count += 1
        if sy is not None and snap_yr > sy and cs.get("ContractType") == "Extension":
            future_snap_count += 1

        bdate = parse_iso_date(cs.get("BirthDate"))
        age_signing: float | None = None
        if bdate is not None and sy is not None:
            ref_d = cdate if cdate is not None else date(sy, 7, 1)
            age_signing = round((ref_d - bdate).days / 365.25, 2)

        cbt_thresh, infl_factor = compute_cbt_inflation_factor(sy)
        aav_2026 = (cbt_aav * infl_factor) if infl_factor is not None else None

        win_range = range(cutoff - 2, cutoff + 1) if cutoff is not None else ()
        is_two_way = _is_two_way_in_window(mid, "", win_range, two_way_lookup)

        ctype = str(cs.get("ContractType") or "Unknown")
        is_mkt, split, excl = classify_contract_split(
            contract_type=ctype,
            contract_date=cdate,
            signing_year=sy,
            start_season=start_season,
            est_service_at_signing=est_srv,
            is_two_way_contract=is_two_way,
            is_mapped_mlbam=True,
        )

        rows.append(
            {
                "contract_id": cid,
                "mlbam_id": mid,
                "player_name": name,
                "signing_team_id": _to_int_or_none(cs.get("SigningTeamID")),
                "snapshot_season": snap_yr,
                "contract_type": ctype,
                "contract_date": cdate,
                "start_season": start_season,
                "end_season": end_season,
                "years_total": years_total,
                "contract_total_nominal": nominal_total,
                "total_cbt_hit": total_cbt_hit,
                "cbt_aav": cbt_aav,
                "has_deferrals": has_deferrals,
                "signing_year": sy,
                "last_completed_season": last_comp,
                "feature_cutoff_season": cutoff,
                "is_midseason_signing": is_mid,
                "est_service_at_signing": est_srv,
                "servicetime_source": srv_src,
                "age_at_signing": age_signing,
                "cbt_threshold_signing_yr": cbt_thresh,
                "cbt_inflation_factor": infl_factor,
                "aav_2026_usd": aav_2026,
                "is_two_way_contract": is_two_way,
                "is_market_priced": is_mkt,
                "dataset_split": split,
                "exclusion_reason": excl,
            }
        )

    df = pd.DataFrame(rows).sort_values("contract_id").reset_index(drop=True)
    stats = {
        "total_contracts_raw": len(candidates_by_cid),
        "orphan_contracts": orphan_total,
        "orphan_high_value": orphan_high_value,
        "fallback_service_used": fallback_count,
        "future_snapshot_service_used": future_snap_count,
    }
    return df, stats


def _extract_spotrac_tax_2026_map(
    spotrac_tables: dict[str, list[pd.DataFrame]],
) -> dict[str, float]:
    tax_map: dict[str, float] = {}
    dfs = spotrac_tables.get("tax_2026", [])
    if not dfs:
        return tax_map
    df = dfs[0]
    for _, r in df.iterrows():
        raw_team = str(r.get("Team") or "").strip().split()[0].upper()
        abb = TEAM_ABB_ALIASES.get(raw_team, raw_team)
        val = parse_dollar_str(r.get("Tax Payroll"))
        if abb in TEAM_BY_ABB and val is not None:
            tax_map[abb] = val
    return tax_map


def build_payroll_reconciliation(
    resolver: PlayerIdResolver,
    payroll_pages: dict[tuple[int, str], dict[str, Any]],
    fg_breakdowns: dict[int, list[dict[str, Any]]],
    spotrac_tables: dict[str, list[pd.DataFrame]],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """建置 `fact_team_payroll_lines` 與 210 隊季 `fact_team_payroll_reconciliation`。"""
    lines: list[dict[str, Any]] = []
    recons: list[dict[str, Any]] = []
    spotrac_tax_2026 = _extract_spotrac_tax_2026_map(spotrac_tables)

    bd_lookup: dict[tuple[int, int], float] = {}
    for yr, teams_list in fg_breakdowns.items():
        for t in teams_list:
            bd_lookup[(yr, int(t["TeamId"]))] = float(t["EstLuxuryTaxPayroll"])

    for yr in PAYROLL_SEASONS:
        for team in MLB_TEAMS:
            data = payroll_pages[(yr, team.fg_slug)]
            ov_list = [x for x in data.get("dataOverall", []) if x.get("Season") == yr]
            ov = ov_list[0] if ov_list else {}

            players_cbt_sum = 0.0
            pre_arb_player_sum = 0.0
            for c in data.get("dataContract", []):
                cs = c.get("contractSummary", {})
                cid = _to_int_or_none(cs.get("ContractId")) or 0
                name = str(cs.get("playerName") or "").strip()
                fg_pid = str(cs.get("playerId") or "").strip() or None
                mid, _ = resolver.resolve(cs.get("MLBAMID"), fg_pid, name, yr)
                ctype = str(cs.get("ContractType") or "Unknown")

                for idx, cy in enumerate(c.get("contractYears", [])):
                    if cy.get("Season") != yr:
                        continue
                    ptype = str(cy.get("Type") or "")
                    if ptype not in ACTIVE_PAYROLL_TYPES:
                        continue
                    cbt_hit = _to_float_or_none(cy.get("TotalCBTHit")) or 0.0
                    players_cbt_sum += cbt_hit
                    if ptype == "PRE-ARB":
                        pre_arb_player_sum += cbt_hit
                    lines.append(
                        {
                            "line_id": f"{yr}_{team.team_id}_c{cid}_{idx}",
                            "season": yr,
                            "team_id": team.team_id,
                            "contract_id": cid,
                            "mlbam_id": mid,
                            "player_name": name,
                            "contract_type": ctype,
                            "line_category": "player_contract",
                            "payroll_type": ptype,
                            "base_salary": _to_float_or_none(cy.get("BaseSalary")) or 0.0,
                            "aav": _to_float_or_none(cy.get("AAV")) or 0.0,
                            "total_cbt_hit": cbt_hit,
                        }
                    )

            uncontracted_pre_arb = float(ov.get("TotalPreArb") or 0.0) - pre_arb_player_sum
            adj_items = [
                ("uncontracted_pre_arb_pool", uncontracted_pre_arb),
                ("est40ManMinor", float(ov.get("est40ManMinor") or 0.0)),
                ("estPlayerBenefits", float(ov.get("estPlayerBenefits") or 0.0)),
                ("estPreArbBonusPool", float(ov.get("estPreArbBonusPool") or 0.0)),
                ("TotalOtherPayments", float(ov.get("TotalOtherPayments") or 0.0)),
                (
                    "TotalOtherPaymentsLuxuryTax",
                    float(ov.get("TotalOtherPaymentsLuxuryTax") or 0.0),
                ),
            ]
            adj_sum = 0.0
            for adj_name, adj_val in adj_items:
                adj_sum += adj_val
                lines.append(
                    {
                        "line_id": f"{yr}_{team.team_id}_adj_{adj_name}",
                        "season": yr,
                        "team_id": team.team_id,
                        "contract_id": None,
                        "mlbam_id": None,
                        "player_name": adj_name,
                        "contract_type": "TEAM_ADJ",
                        "line_category": "team_adjustment",
                        "payroll_type": adj_name,
                        "base_salary": 0.0,
                        "aav": 0.0,
                        "total_cbt_hit": adj_val,
                    }
                )

            # Layer 1: FanGraphs dataOverall 官方分類總帳對帳
            cat_computed = (
                float(ov.get("TotalGuaranteedAAV") or 0.0)
                + float(ov.get("TotalArbitration") or 0.0)
                + float(ov.get("TotalNoLongerOnRoster") or 0.0)
                + float(ov.get("TotalPreArb") or 0.0)
                + float(ov.get("est40ManMinor") or 0.0)
                + float(ov.get("estPlayerBenefits") or 0.0)
                + float(ov.get("estPreArbBonusPool") or 0.0)
                + float(ov.get("TotalOtherPayments") or 0.0)
                + float(ov.get("TotalOtherPaymentsLuxuryTax") or 0.0)
                + float(ov.get("TotalReachedIncentives") or 0.0)
            )
            fg_ov = float(ov.get("estLuxuryTaxPayroll") or 0.0)
            fg_bd = bd_lookup.get((yr, team.team_id), fg_ov)
            cat_diff = cat_computed - fg_ov
            bd_diff = fg_ov - fg_bd

            # Layer 2: 球員明細加總透明稽核
            line_computed = players_cbt_sum + adj_sum
            line_diff = line_computed - fg_ov
            line_cov_pct = 100.0 * (1.0 - abs(line_diff) / max(fg_ov, 1.0))

            sp_val = spotrac_tax_2026.get(team.abb_name) if yr == INFERENCE_SEASON else None
            sp_diff = (cat_computed - sp_val) if sp_val is not None else None
            sp_note = (
                "FanGraphs 含 40人名單外/Pre-Arb/Benefits/保留金預估差異"
                if sp_val is not None
                else None
            )

            recons.append(
                {
                    "season": yr,
                    "team_id": team.team_id,
                    "abb_name": team.abb_name,
                    "players_cbt_sum": round(players_cbt_sum, 2),
                    "team_adjustments_sum": round(adj_sum, 2),
                    "category_computed_luxury_tax_payroll": round(cat_computed, 2),
                    "fg_overall_luxury_tax_payroll": round(fg_ov, 2),
                    "fg_breakdowns_luxury_tax_payroll": round(fg_bd, 2),
                    "category_recon_diff_usd": round(cat_diff, 2),
                    "breakdowns_diff_usd": round(bd_diff, 2),
                    "recon_passed_lt_1000": (abs(cat_diff) < 1000.0) and (abs(bd_diff) < 1000.0),
                    "line_computed_luxury_tax_payroll": round(line_computed, 2),
                    "line_level_diff_usd": round(line_diff, 2),
                    "line_coverage_pct": round(line_cov_pct, 4),
                    "spotrac_tax_payroll_2026": sp_val,
                    "spotrac_diff_usd": round(sp_diff, 2) if sp_diff is not None else None,
                    "spotrac_diff_note": sp_note,
                }
            )

    df_lines = pd.DataFrame(lines).sort_values(["season", "team_id", "line_id"]).reset_index(
        drop=True
    )
    df_recons = pd.DataFrame(recons).sort_values(["season", "team_id"]).reset_index(drop=True)
    return df_lines, df_recons


def build_window_features(
    mlbam_ids: list[int],
    cutoff_seasons: list[int],
    df_bat: pd.DataFrame,
    df_pit: pd.DataFrame,
) -> pd.DataFrame:
    """共用簽約前三年窗口特徵組裝函式（供訓練與 2026 推論共用，杜絕口徑漂移）。"""
    bat_idx = df_bat.set_index(["mlbam_id", "season"])
    pit_idx = df_pit.set_index(["mlbam_id", "season"])

    records: list[dict[str, Any]] = []
    for mid, cutoff in zip(mlbam_ids, cutoff_seasons, strict=True):
        seasons = [cutoff, cutoff - 1, cutoff - 2]
        bat_rows = []
        pit_rows = []
        for w, s in zip(WINDOW_WEIGHTS, seasons, strict=True):
            if (mid, s) in bat_idx.index:
                row = bat_idx.loc[(mid, s)]
                if int(row["pa"]) > 0:
                    bat_rows.append((w, s, row))
            if (mid, s) in pit_idx.index:
                row = pit_idx.loc[(mid, s)]
                if float(row["ip"]) > 0:
                    pit_rows.append((w, s, row))

        def _wavg(items: list[tuple[float, int, Any]], col: str) -> float | None:
            vals = [(w, float(r[col])) for w, _, r in items if pd.notna(r.get(col))]
            if not vals:
                return None
            tot_w = sum(w for w, _ in vals)
            return sum(w * v for w, v in vals) / tot_w if tot_w > 0 else None

        bat_pa_3yr = sum(int(r["pa"]) for _, _, r in bat_rows)
        pit_ip_3yr = sum(float(r["ip"]) for _, _, r in pit_rows)

        records.append(
            {
                "mlbam_id": mid,
                "cutoff_season": cutoff,
                "bat_seasons_3yr": len(bat_rows),
                "bat_pa_3yr": bat_pa_3yr,
                "bat_pa_norm_wavg": _wavg(bat_rows, "pa_norm162"),
                "bat_war_norm_wavg": _wavg(bat_rows, "war_bat_norm162"),
                "bat_wrc_plus_wavg": _wavg(bat_rows, "wrc_plus"),
                "bat_xwoba_wavg": _wavg(bat_rows, "sc_xwoba"),
                "bat_ev_wavg": _wavg(bat_rows, "sc_avg_ev"),
                "bat_oaa_norm_wavg": _wavg(bat_rows, "sc_oaa"),
                "bat_sprint_wavg": _wavg(bat_rows, "sc_sprint_speed"),
                "pit_seasons_3yr": len(pit_rows),
                "pit_ip_3yr": pit_ip_3yr,
                "pit_ip_norm_wavg": _wavg(pit_rows, "ip_norm162"),
                "pit_war_norm_wavg": _wavg(pit_rows, "war_pit_norm162"),
                "pit_fip_wavg": _wavg(pit_rows, "fip"),
                "pit_k_minus_bb_wavg": _wavg(pit_rows, "k_minus_bb_pct"),
                "pit_xera_wavg": _wavg(pit_rows, "sc_xera"),
                "pit_gs_ratio_wavg": _wavg(pit_rows, "gs_ratio"),
            }
        )
    return pd.DataFrame(records)


def build_mart_2026_roster_roi(
    df_lines: pd.DataFrame,
    df_bat: pd.DataFrame,
    df_pit: pd.DataFrame,
    two_way_lookup: dict[int, set[int]],
) -> pd.DataFrame:
    """建置 2026 全聯盟球員推論與 ROI 基礎表（每人唯一 1 筆，嚴禁重複計薪）。"""
    active_2026 = df_lines[
        (df_lines["season"] == INFERENCE_SEASON)
        & (df_lines["line_category"] == "player_contract")
        & (df_lines["payroll_type"].isin(ROSTER_ROI_TYPES))
        & (df_lines["mlbam_id"].notna())
    ].copy()

    active_2026["mlbam_id"] = active_2026["mlbam_id"].astype("int64")
    active_2026 = active_2026.sort_values(
        ["total_cbt_hit", "team_id"], ascending=[False, True]
    )

    grouped = active_2026.groupby("mlbam_id", as_index=False).agg(
        primary_team_id=("team_id", "first"),
        player_name=("player_name", "first"),
        contract_tier=("contract_type", "first"),
        actual_2026_cbt_usd=("total_cbt_hit", "sum"),
        cbt_source_type=("payroll_type", "first"),
    )

    mids = grouped["mlbam_id"].astype(int).tolist()
    cutoffs = [INFERENCE_SEASON - 1] * len(mids)
    feat_df = build_window_features(mids, cutoffs, df_bat, df_pit)
    mart = grouped.merge(feat_df.drop(columns=["cutoff_season"]), on="mlbam_id", how="left")

    tracks: list[str] = []
    has_hist: list[bool] = []
    seasons_3yr: list[int] = []
    pa_or_ip: list[float] = []
    for _, r in mart.iterrows():
        mid = int(r["mlbam_id"])
        b_pa = int(r["bat_pa_3yr"] or 0)
        p_ip = float(r["pit_ip_3yr"] or 0.0)
        if _is_two_way_in_window(mid, "", INFERENCE_FEATURE_SEASONS, two_way_lookup):
            tracks.append("two_way")
            has_hist.append((b_pa > 0) or (p_ip > 0))
            seasons_3yr.append(max(int(r["bat_seasons_3yr"] or 0), int(r["pit_seasons_3yr"] or 0)))
            pa_or_ip.append(float(b_pa) + p_ip)
        elif b_pa >= p_ip * 3.0:
            tracks.append("batter")
            has_hist.append(b_pa > 0)
            seasons_3yr.append(int(r["bat_seasons_3yr"] or 0))
            pa_or_ip.append(float(b_pa))
        else:
            tracks.append("pitcher")
            has_hist.append(p_ip > 0)
            seasons_3yr.append(int(r["pit_seasons_3yr"] or 0))
            pa_or_ip.append(p_ip)

    mart["roster_track"] = tracks
    mart["feature_window"] = "2023-2025"
    mart["has_mlb_history_3yr"] = has_hist
    mart["seasons_played_3yr"] = seasons_3yr
    mart["total_pa_or_ip_3yr"] = pa_or_ip
    mart["roi_eligible"] = (mart["actual_2026_cbt_usd"] > 0) & mart["has_mlb_history_3yr"]
    return mart.sort_values("mlbam_id").reset_index(drop=True)


def run_transform(
    leaders: dict[tuple[int, str], pd.DataFrame],
    savant: dict[tuple[int, str], pd.DataFrame],
    payroll_pages: dict[tuple[int, str], dict[str, Any]],
    fg_breakdowns: dict[int, list[dict[str, Any]]],
    chadwick: pd.DataFrame,
    spotrac_tables: dict[str, list[pd.DataFrame]],
) -> TransformSummary:
    """執行完整清洗與對帳，輸出 Parquet 分析底表至 `data/processed/`。"""
    DATA_PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    resolver = PlayerIdResolver(chadwick)

    df_teams = build_dim_teams()
    df_bat, df_pit = build_player_stats_tables(leaders, savant)
    df_players, df_orphans = build_dim_players_and_orphans(resolver, leaders, payroll_pages)
    two_way_lookup = _build_two_way_season_lookup(df_bat, df_pit)
    df_contracts, contract_stats = build_contracts_market(resolver, payroll_pages, two_way_lookup)
    df_lines, df_recons = build_payroll_reconciliation(
        resolver, payroll_pages, fg_breakdowns, spotrac_tables
    )
    df_mart = build_mart_2026_roster_roi(df_lines, df_bat, df_pit, two_way_lookup)

    outputs: dict[str, pd.DataFrame] = {
        "dim_teams": df_teams,
        "dim_players": df_players,
        "fact_player_stats_bat": df_bat,
        "fact_player_stats_pit": df_pit,
        "fact_contracts_market": df_contracts,
        "fact_team_payroll_lines": df_lines,
        "fact_team_payroll_reconciliation": df_recons,
        "mart_2026_player_roster_roi_input": df_mart,
        "qa_orphan_ids": df_orphans,
    }
    for name, frame in outputs.items():
        frame.to_parquet(DATA_PROCESSED_DIR / f"{name}.parquet", index=False)

    # 抽檢代表性延遲付款合約（如 Ohtani / Soto / Betts / Devers / Snell）
    deferral_samples = df_contracts[df_contracts["has_deferrals"]].sort_values(
        "contract_total_nominal", ascending=False
    )
    deferral_checks = deferral_samples[
        ["player_name", "mlbam_id", "start_season", "contract_total_nominal", "cbt_aav"]
    ].head(8).to_dict(orient="records")

    split_counts = df_contracts["dataset_split"].value_counts().to_dict()
    excl_counts = df_contracts["exclusion_reason"].dropna().value_counts().to_dict()

    recons_2026 = df_recons[df_recons["season"] == INFERENCE_SEASON]
    return TransformSummary(
        table_counts={k: len(v) for k, v in outputs.items()},
        orphan_contracts=contract_stats["orphan_contracts"],
        total_contracts_raw=contract_stats["total_contracts_raw"],
        orphan_high_value_contracts=contract_stats["orphan_high_value"],
        fallback_service_used=contract_stats["fallback_service_used"],
        future_snapshot_service_used=contract_stats["future_snapshot_service_used"],
        recon_max_abs_diff=float(df_recons["category_recon_diff_usd"].abs().max()),
        recon_failed_count=int((~df_recons["recon_passed_lt_1000"]).sum()),
        line_2026_max_abs_diff=float(recons_2026["line_level_diff_usd"].abs().max()),
        line_2026_min_coverage_pct=float(recons_2026["line_coverage_pct"].min()),
        spotrac_deferral_checks=deferral_checks,
        split_counts={str(k): int(v) for k, v in split_counts.items()},
        exclusion_counts={str(k): int(v) for k, v in excl_counts.items()},
    )
