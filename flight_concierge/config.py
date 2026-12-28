"""Configuration loader and domain constants for Flight Concierge."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Dict, List, Tuple

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None


PROJECT_ROOT = Path(__file__).resolve().parent.parent


# Absolute price thresholds (TWD) for deal and BUG classification
# Format: (region, cabin) -> {"deal": int, "bug": int}
PRICE_THRESHOLDS_TWD: Dict[Tuple[str, str], Dict[str, int]] = {
    ("europe", "economy"): {"deal": 24000, "bug": 15000},
    ("europe", "premium_economy"): {"deal": 42000, "bug": 28000},
    ("europe", "business"): {"deal": 78000, "bug": 52000},
    ("europe", "first"): {"deal": 130000, "bug": 85000},
    ("asia", "economy"): {"deal": 7500, "bug": 3800},
    ("asia", "premium_economy"): {"deal": 15000, "bug": 9500},
    ("asia", "business"): {"deal": 26000, "bug": 15000},
    ("asia", "first"): {"deal": 45000, "bug": 28000},
    ("other", "economy"): {"deal": 20000, "bug": 12000},
    ("other", "premium_economy"): {"deal": 38000, "bug": 24000},
    ("other", "business"): {"deal": 70000, "bug": 45000},
    ("other", "first"): {"deal": 120000, "bug": 78000},
}

# User-configured adult round-trip economy BUG thresholds, TWD.
DESTINATION_BUG_TWD = {
    "OKA": 1500, "HKG": 1500, "MFM": 1500,
    "KIX": 2000, "FUK": 2000, "NGO": 2000, "ICN": 2000, "GMP": 2000, "PUS": 2000,
    "NRT": 3000, "HND": 3000, "CTS": 3000,
    "BKK": 3000, "DMK": 3000, "SGN": 3000, "HAN": 3000, "DAD": 3000, "MNL": 3000,
    "SIN": 3500, "KUL": 3500, "PEN": 3500,
    "SYD": 8000, "MEL": 8000, "BNE": 8000, "PER": 8000, "AKL": 8000,
    "LAX": 15000, "SFO": 15000, "JFK": 15000, "SEA": 15000, "YVR": 15000, "YYZ": 15000,
}


def bug_threshold(region: str, cabin: str, destination: str, round_trip: bool) -> int:
    default = PRICE_THRESHOLDS_TWD.get((region, cabin), PRICE_THRESHOLDS_TWD[("other", "economy")])["bug"]
    if cabin == "economy":
        if not round_trip:
            return 0  # Never compare a one-way price against a round-trip threshold.
        return DESTINATION_BUG_TWD.get(destination.upper(), 12000 if region == "europe" else default)
    return default if round_trip else 0


# Target destination lists
EUROPE_DESTINATIONS: List[str] = [
    "FCO", "MXP", "VCE", "CDG", "AMS", "FRA", "VIE", "PRG",
    "LHR", "BCN", "MAD", "ZRH", "IST", "ATH", "MUC", "CPH",
]

ASIA_DESTINATIONS: List[str] = [
    "NRT", "HND", "KIX", "FUK", "CTS", "OKA",
    "ICN", "PUS", "BKK", "CNX", "SIN", "KUL",
    "HAN", "SGN", "DAD", "MNL", "HKG",
]

# EUR -> TPE -> EUR low-fare origin whitelist (often dramatically cheaper for Biz/PE/nested trips)
EUR_REVERSE_ORIGINS: List[str] = [
    "ARN", "OSL", "BUD", "PRG", "WAW", "MXP", "FCO",
    "ATH", "IST", "MAD", "DUB", "CPH", "HEL",
]

# Ex-Hub positioning metadata (baseline cost in TWD when no live feeder fare is fetched)
EX_HUB_PROFILES: Dict[str, Dict[str, object]] = {
    "HKG": {
        "name": "香港",
        "rt_positioning_twd": 4200,
        "ow_positioning_twd": 2200,
        "hotel_twd": 2800,
        "visa_note": "需有效台胞證或預辦港簽（單純轉機免入境可免簽，分票領行李須入境）",
        "supports_4leg_tpe_stopover": True,
    },
    "MFM": {
        "name": "澳門",
        "rt_positioning_twd": 3800,
        "ow_positioning_twd": 2000,
        "hotel_twd": 2800,
        "visa_note": "台灣護照免簽入境澳門",
        "supports_4leg_tpe_stopover": True,
    },
    "ICN": {
        "name": "首爾仁川",
        "rt_positioning_twd": 5800,
        "ow_positioning_twd": 3200,
        "hotel_twd": 2500,
        "visa_note": "台灣護照免簽入境韓國（注意 K-ETA 政策變動）",
        "supports_4leg_tpe_stopover": True,
    },
    "BKK": {
        "name": "曼谷",
        "rt_positioning_twd": 6500,
        "ow_positioning_twd": 3500,
        "hotel_twd": 1800,
        "visa_note": "台灣護照免簽入境泰國",
        "supports_4leg_tpe_stopover": True,
    },
    "MNL": {
        "name": "馬尼拉",
        "rt_positioning_twd": 4500,
        "ow_positioning_twd": 2400,
        "hotel_twd": 2000,
        "visa_note": "入境需菲律賓電子簽證，不同航廈間交通耗時需預留充裕時間",
        "supports_4leg_tpe_stopover": True,
    },
    "SGN": {
        "name": "胡志明市",
        "rt_positioning_twd": 5500,
        "ow_positioning_twd": 2900,
        "hotel_twd": 1600,
        "visa_note": "入境需越南電子簽證",
        "supports_4leg_tpe_stopover": False,
    },
    "HAN": {
        "name": "河內",
        "rt_positioning_twd": 5500,
        "ow_positioning_twd": 2900,
        "hotel_twd": 1600,
        "visa_note": "入境需越南電子簽證",
        "supports_4leg_tpe_stopover": False,
    },
    "KUL": {
        "name": "吉隆坡",
        "rt_positioning_twd": 6200,
        "ow_positioning_twd": 3300,
        "hotel_twd": 1800,
        "visa_note": "台灣護照免簽入境馬來西亞（需填寫 MDAC）",
        "supports_4leg_tpe_stopover": False,
    },
    "NRT": {
        "name": "東京成田",
        "rt_positioning_twd": 7500,
        "ow_positioning_twd": 4000,
        "hotel_twd": 2800,
        "visa_note": "台灣護照免簽入境日本",
        "supports_4leg_tpe_stopover": False,
    },
    "KIX": {
        "name": "大阪關西",
        "rt_positioning_twd": 7500,
        "ow_positioning_twd": 4000,
        "hotel_twd": 2800,
        "visa_note": "台灣護照免簽入境日本",
        "supports_4leg_tpe_stopover": False,
    },
}

EUROPE_AIRPORT_SET = set(EUROPE_DESTINATIONS) | set(EUR_REVERSE_ORIGINS) | {
    "LGW", "STN", "ORY", "BER", "DUS", "HAM", "BRU", "GVA", "LIS", "OPO",
    "NAP", "BLQ", "PSA", "FLR", "NCE", "MRS", "LYS", "EDI", "MAN", "VLC", "AGP",
}

ASIA_AIRPORT_SET = set(ASIA_DESTINATIONS) | set(EX_HUB_PROFILES.keys()) | {
    "TPE", "TSA", "KHH", "RMQ", "NGO", "SDJ", "KOJ", "KMJ", "TAK",
    "GMP", "CJU", "DMK", "HKT", "DPS", "CGK", "PEN", "CEB", "PNH", "REP", "RGN",
}


def infer_region(airport_code: str) -> str:
    code = (airport_code or "").strip().upper()
    if code in EUROPE_AIRPORT_SET:
        return "europe"
    if code in ASIA_AIRPORT_SET:
        return "asia"
    return "other"


@dataclass
class Settings:
    serpapi_key: str = ""
    serpapi_monthly_limit: int = 250
    serpapi_daily_limit: int = 8

    discord_webhook_url: str = ""
    discord_bug_webhook_url: str = ""

    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    smtp_user: str = ""
    smtp_password: str = ""
    email_to: List[str] = field(default_factory=list)

    min_depart_date: date = field(default_factory=lambda: date(2027, 3, 1))
    max_horizon_days: int = 330

    db_path: Path = field(default_factory=lambda: PROJECT_ROOT / "data" / "flights.db")
    dashboard_out_dir: Path = field(default_factory=lambda: PROJECT_ROOT / "docs")
    dashboard_public_url: str = ""
    romewatch_history_path: Path = field(
        default_factory=lambda: PROJECT_ROOT / "RomeWatch" / "history.csv"
    )

    @property
    def effective_bug_webhook_url(self) -> str:
        return self.discord_bug_webhook_url or self.discord_webhook_url

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_user and self.smtp_password and self.email_to)


def _read_dotenv_fallback(env_path: Path) -> None:
    """Simple fallback .env loader when python-dotenv is unavailable."""
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def _env_int(name: str, default: int) -> int:
    """Parse an integer environment variable, falling back to default on blank/invalid values."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def load_settings(env_file: Path | None = None) -> Settings:
    """Load settings from environment variables and optional .env files."""
    candidates = [env_file] if env_file else [PROJECT_ROOT / ".env"]
    for path in candidates:
        if path and path.exists():
            if load_dotenv is not None:
                load_dotenv(dotenv_path=path, override=False)
            else:  # pragma: no cover
                _read_dotenv_fallback(path)

    min_depart_raw = os.getenv("MIN_DEPART_DATE", "2027-03-01").strip()
    try:
        min_depart = date.fromisoformat(min_depart_raw)
    except ValueError:
        min_depart = date(2027, 3, 1)

    smtp_user = os.getenv("SMTP_USER", "").strip()
    email_to_raw = os.getenv("EMAIL_TO", "").strip() or smtp_user
    email_to = [addr.strip() for addr in email_to_raw.split(",") if addr.strip()]

    db_path_raw = os.getenv("FLIGHT_DB_PATH", "").strip() or "data/flights.db"
    db_path = Path(db_path_raw)
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path

    dash_raw = os.getenv("DASHBOARD_OUT_DIR", "").strip() or "docs"
    dash_dir = Path(dash_raw)
    if not dash_dir.is_absolute():
        dash_dir = PROJECT_ROOT / dash_dir

    return Settings(
        serpapi_key=os.getenv("SERPAPI_KEY", "").strip(),
        serpapi_monthly_limit=_env_int("SERPAPI_MONTHLY_LIMIT", 250),
        serpapi_daily_limit=_env_int("SERPAPI_DAILY_LIMIT", 8),
        discord_webhook_url=os.getenv("DISCORD_WEBHOOK_URL", "").strip(),
        discord_bug_webhook_url=os.getenv("DISCORD_BUG_WEBHOOK_URL", "").strip(),
        smtp_host=os.getenv("SMTP_HOST", "").strip() or "smtp.gmail.com",
        smtp_port=_env_int("SMTP_PORT", 465),
        smtp_user=smtp_user,
        smtp_password="".join(os.getenv("SMTP_PASSWORD", "").split()),
        email_to=email_to,
        min_depart_date=min_depart,
        max_horizon_days=_env_int("MAX_HORIZON_DAYS", 330),
        db_path=db_path,
        dashboard_out_dir=dash_dir,
        dashboard_public_url=os.getenv("DASHBOARD_PUBLIC_URL", "").strip(),
    )
