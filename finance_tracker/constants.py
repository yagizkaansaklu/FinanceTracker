"""Application constants, instrument catalog, asset paths, and security bounds."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys

from config.version import APP_NAME, APP_VERSION

APP_TITLE = APP_NAME
MUTEX_NAME = "Local\\FinanceTracker_SingleInstance_Mutex_v1"
REGISTRY_RUN_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
REGISTRY_VALUE_NAME = "FinanceTracker"

_MEIPASS = getattr(sys, "_MEIPASS", None)
ASSETS_DIR = (
    Path(_MEIPASS) / "finance_tracker" / "assets"
    if _MEIPASS
    else Path(__file__).resolve().parent / "assets"
)
APP_ICON_PATH = ASSETS_DIR / "financetracker.ico"
LOGO_20_PATH = ASSETS_DIR / "logo_20.png"
LOGO_32_PATH = ASSETS_DIR / "logo_32.png"

# Network & security limits
ALTINKAYNAK_CURRENCY_URL = "https://static.altinkaynak.com/public/Currency"
ALTINKAYNAK_GOLD_URL = "https://static.altinkaynak.com/public/Gold"
YAHOO_CHART_URL_TMPL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=2d"

PRIMARY_API_URL = "https://finance.truncgil.com/api/today.json"
FALLBACK_API_URL = "https://finans.truncgil.com/v4/today.json"
TCMB_FALLBACK_URL = "https://www.tcmb.gov.tr/kurlar/today.xml"

ALLOWED_HOSTS = frozenset({
    "static.altinkaynak.com",
    "query1.finance.yahoo.com",
    "finance.truncgil.com",
    "finans.truncgil.com",
    "www.tcmb.gov.tr",
})

DATA_SOURCE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("altinkaynak", "Altınkaynak (Kapalıçarşı — Önerilen)"),
    ("interbank", "Serbest Piyasa (Banka / Interbank)"),
)
DEFAULT_DATA_SOURCE = "altinkaynak"

REQUEST_TIMEOUT_SECONDS = 8
MAX_RESPONSE_BYTES = 512 * 1024  # 512 KB hard ceiling to prevent memory exhaustion
MIN_REFRESH_SECONDS = 15
MAX_REFRESH_SECONDS = 3600
DEFAULT_REFRESH_SECONDS = 30

# Window geometry bounds (supports compact mini-widget down to 220x120)
MIN_WIDTH = 220
MAX_WIDTH = 920
MIN_HEIGHT = 120
MAX_HEIGHT = 920
DEFAULT_WIDTH = 436
DEFAULT_HEIGHT = 306

MIN_ALPHA = 0.60
MAX_ALPHA = 1.00
DEFAULT_ALPHA = 0.98

MIN_FONT_SIZE = 7
MAX_FONT_SIZE = 16
DEFAULT_FONT_SIZE = 10


@dataclass(frozen=True)
class InstrumentDef:
    """Metadata for a trackable currency or precious metal."""
    code: str
    name: str
    short: str
    category: str  # "Döviz" | "Altın" | "Emtia"
    decimals: int = 2
    tcmb_code: str = ""
    symbol: str = ""


INSTRUMENTS: tuple[InstrumentDef, ...] = (
    # Currencies
    InstrumentDef("USD", "ABD Doları", "USD", "Döviz", decimals=4, tcmb_code="USD", symbol="USD"),
    InstrumentDef("EUR", "Euro", "EUR", "Döviz", decimals=4, tcmb_code="EUR", symbol="EUR"),
    InstrumentDef("GBP", "İngiliz Sterlini", "GBP", "Döviz", decimals=4, tcmb_code="GBP", symbol="GBP"),
    InstrumentDef("CHF", "İsviçre Frangı", "CHF", "Döviz", decimals=4, tcmb_code="CHF", symbol="CHF"),
    InstrumentDef("CAD", "Kanada Doları", "CAD", "Döviz", decimals=4, tcmb_code="CAD", symbol="CAD"),
    InstrumentDef("AUD", "Avustralya Doları", "AUD", "Döviz", decimals=4, tcmb_code="AUD", symbol="AUD"),
    InstrumentDef("SAR", "Suudi Riyali", "SAR", "Döviz", decimals=4, tcmb_code="SAR", symbol="SAR"),
    InstrumentDef("CNY", "Çin Yuanı", "CNY", "Döviz", decimals=4, tcmb_code="CNY", symbol="CNY"),
    InstrumentDef("RUB", "Rus Rublesi", "RUB", "Döviz", decimals=4, tcmb_code="RUB", symbol="RUB"),
    InstrumentDef("JPY", "Japon Yeni", "JPY", "Döviz", decimals=4, tcmb_code="JPY", symbol="JPY"),
    InstrumentDef("AED", "BAE Dirhemi", "AED", "Döviz", decimals=4, tcmb_code="AED", symbol="AED"),
    # Gold
    InstrumentDef("GRA", "Gram Altın", "GR ALTIN", "Altın", decimals=2, symbol="GA"),
    InstrumentDef("HAS", "Has Altın", "HAS ALTIN", "Altın", decimals=2, symbol="HAS"),
    InstrumentDef("CEYREKALTIN", "Çeyrek Altın", "ÇEYREK", "Altın", decimals=0, symbol="ÇA"),
    InstrumentDef("YARIMALTIN", "Yarım Altın", "YARIM", "Altın", decimals=0, symbol="YA"),
    InstrumentDef("TAMALTIN", "Tam Altın", "TAM", "Altın", decimals=0, symbol="TA"),
    InstrumentDef("CUMHURIYETALTINI", "Cumhuriyet Altını", "CUMHURİYET", "Altın", decimals=0, symbol="CA"),
    InstrumentDef("ATAALTIN", "Ata Altın", "ATA", "Altın", decimals=0, symbol="ATA"),
    InstrumentDef("YIA", "22 Ayar Bilezik", "22 AYAR", "Altın", decimals=2, symbol="22A"),
    InstrumentDef("18AYARALTIN", "18 Ayar Altın", "18 AYAR", "Altın", decimals=2, symbol="18A"),
    InstrumentDef("14AYARALTIN", "14 Ayar Altın", "14 AYAR", "Altın", decimals=2, symbol="14A"),
    InstrumentDef("ONS", "Ons Altın ($)", "ONS", "Altın", decimals=2, symbol="ONS"),
    # Silver & Other Precious Metals
    InstrumentDef("GUMUS", "Gram Gümüş", "GÜMÜŞ", "Emtia", decimals=2, symbol="XAG"),
    InstrumentDef("GPL", "Gram Platin", "PLATİN", "Emtia", decimals=2, symbol="XPT"),
    InstrumentDef("PAL", "Gram Paladyum", "PALADYUM", "Emtia", decimals=2, symbol="XPD"),
)

INSTRUMENT_MAP: dict[str, InstrumentDef] = {item.code: item for item in INSTRUMENTS}

DEFAULT_SELECTED_CODES: list[str] = [
    "USD",
    "EUR",
    "GRA",
    "CEYREKALTIN",
    "GUMUS",
]

# Supported global hotkeys (safe combinations unlikely to clash with system shortcuts)
HOTKEY_OPTIONS: tuple[tuple[str, int, int], ...] = (
    ("Ctrl+Alt+K", 0x0002 | 0x0001, ord("K")),
    ("Ctrl+Alt+D", 0x0002 | 0x0001, ord("D")),
    ("Ctrl+Shift+K", 0x0002 | 0x0004, ord("K")),
    ("Alt+Shift+K", 0x0001 | 0x0004, ord("K")),
    ("Kapalı", 0, 0),
)
DEFAULT_HOTKEY = "Ctrl+Alt+K"
