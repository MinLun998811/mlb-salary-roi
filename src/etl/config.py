"""ETL 設定常數、路徑與 MLB 30 隊標準對照表。"""

from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_RAW_DIR = PROJECT_ROOT / "data" / "raw"
DATA_PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
DATA_ARTIFACTS_DIR = PROJECT_ROOT / "data" / "artifacts"
DOCS_DIR = PROJECT_ROOT / "docs"
ID_OVERRIDES_PATH = Path(__file__).resolve().parent / "id_overrides.csv"

# 嚴格鎖定表現特徵賽季上限為 2025，禁止載入 2026 實績進入特徵表
STATS_SEASONS: tuple[int, ...] = tuple(range(2017, 2026))
PAYROLL_SEASONS: tuple[int, ...] = tuple(range(2020, 2027))
INFERENCE_SEASON: int = 2026
INFERENCE_FEATURE_SEASONS: tuple[int, ...] = (2023, 2024, 2025)

COVID_2020_SCALE: float = 162.0 / 60.0

# 官方 MLB CBA 豪華稅（CBT）門檻（單位：百萬美元）
CBT_THRESHOLDS_M: dict[int, float] = {
    2017: 195.0,
    2018: 197.0,
    2019: 206.0,
    2020: 208.0,
    2021: 210.0,
    2022: 230.0,
    2023: 233.0,
    2024: 237.0,
    2025: 241.0,
    2026: 244.0,
}

# 經實測驗證之有效 CBT 薪資列白名單（排除 CLUB OPTION 與 TBD 佔位列）
ACTIVE_PAYROLL_TYPES: frozenset[str] = frozenset(
    {
        "GUARANTEED",
        "ARBITRATION",
        "PRE-ARB",
        "NOT 40 MAN",
        "POST OPT OUT",
        "FREE AGENT (NOT DISPLAYE",
        "SPLIT",
        "MODIFICATION",
    }
)
ROSTER_ROI_TYPES: frozenset[str] = frozenset({"GUARANTEED", "ARBITRATION", "PRE-ARB"})

HTTP_HEADERS: dict[str, str] = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
}


@dataclass(frozen=True)
class TeamMeta:
    """MLB 球隊靜態中繼資料。"""

    team_id: int
    abb_name: str
    fg_slug: str
    team_name_zh: str
    league: str
    division: str
    spotrac_abb: str


MLB_TEAMS: tuple[TeamMeta, ...] = (
    TeamMeta(1, "LAA", "angels", "洛杉磯天使", "AL", "West", "LAA"),
    TeamMeta(2, "BAL", "orioles", "巴爾的摩金鶯", "AL", "East", "BAL"),
    TeamMeta(3, "BOS", "red-sox", "波士頓紅襪", "AL", "East", "BOS"),
    TeamMeta(4, "CHW", "white-sox", "芝加哥白襪", "AL", "Central", "CWS"),
    TeamMeta(5, "CLE", "guardians", "克里夫蘭守護者", "AL", "Central", "CLE"),
    TeamMeta(6, "DET", "tigers", "底特律老虎", "AL", "Central", "DET"),
    TeamMeta(7, "KCR", "royals", "堪薩斯市皇家", "AL", "Central", "KC"),
    TeamMeta(8, "MIN", "twins", "明尼蘇達雙城", "AL", "Central", "MIN"),
    TeamMeta(9, "NYY", "yankees", "紐約洋基", "AL", "East", "NYY"),
    TeamMeta(10, "ATH", "athletics", "運動家", "AL", "West", "ATH"),
    TeamMeta(11, "SEA", "mariners", "西雅圖水手", "AL", "West", "SEA"),
    TeamMeta(12, "TBR", "rays", "坦帕灣光芒", "AL", "East", "TB"),
    TeamMeta(13, "TEX", "rangers", "德州遊騎兵", "AL", "West", "TEX"),
    TeamMeta(14, "TOR", "blue-jays", "多倫多藍鳥", "AL", "East", "TOR"),
    TeamMeta(15, "ARI", "diamondbacks", "亞利桑那響尾蛇", "NL", "West", "ARI"),
    TeamMeta(16, "ATL", "braves", "亞特蘭大勇士", "NL", "East", "ATL"),
    TeamMeta(17, "CHC", "cubs", "芝加哥小熊", "NL", "Central", "CHC"),
    TeamMeta(18, "CIN", "reds", "辛辛那提紅人", "NL", "Central", "CIN"),
    TeamMeta(19, "COL", "rockies", "科羅拉多落磯", "NL", "West", "COL"),
    TeamMeta(20, "MIA", "marlins", "邁阿密馬林魚", "NL", "East", "MIA"),
    TeamMeta(21, "HOU", "astros", "休士頓太空人", "AL", "West", "HOU"),
    TeamMeta(22, "LAD", "dodgers", "洛杉磯道奇", "NL", "West", "LAD"),
    TeamMeta(23, "MIL", "brewers", "密爾瓦基釀酒人", "NL", "Central", "MIL"),
    TeamMeta(24, "WSN", "nationals", "華盛頓國民", "NL", "East", "WSH"),
    TeamMeta(25, "NYM", "mets", "紐約大都會", "NL", "East", "NYM"),
    TeamMeta(26, "PHI", "phillies", "費城費城人", "NL", "East", "PHI"),
    TeamMeta(27, "PIT", "pirates", "匹茲堡海盜", "NL", "Central", "PIT"),
    TeamMeta(28, "STL", "cardinals", "聖路易紅雀", "NL", "Central", "STL"),
    TeamMeta(29, "SDP", "padres", "聖地牙哥教士", "NL", "West", "SD"),
    TeamMeta(30, "SFG", "giants", "舊金山巨人", "NL", "West", "SF"),
)

TEAM_BY_ID: dict[int, TeamMeta] = {t.team_id: t for t in MLB_TEAMS}
TEAM_BY_SLUG: dict[str, TeamMeta] = {t.fg_slug: t for t in MLB_TEAMS}
TEAM_BY_ABB: dict[str, TeamMeta] = {t.abb_name: t for t in MLB_TEAMS}
# 歷史縮寫別名（例如 OAK -> ATH）
TEAM_ABB_ALIASES: dict[str, str] = {
    "OAK": "ATH",
    "TB": "TBR",
    "KC": "KCR",
    "SD": "SDP",
    "SF": "SFG",
    "WSH": "WSN",
    "CWS": "CHW",
}
