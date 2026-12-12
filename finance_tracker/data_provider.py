"""Secure HTTPS Turkish market data provider (Altınkaynak Kapalıçarşı primary + fallbacks)."""

from __future__ import annotations

import json
import math
import queue
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from .constants import (
    ALLOWED_HOSTS,
    ALTINKAYNAK_CURRENCY_URL,
    ALTINKAYNAK_GOLD_URL,
    APP_NAME,
    APP_VERSION,
    DEFAULT_DATA_SOURCE,
    FALLBACK_API_URL,
    INSTRUMENT_MAP,
    MAX_RESPONSE_BYTES,
    PRIMARY_API_URL,
    REQUEST_TIMEOUT_SECONDS,
    TCMB_FALLBACK_URL,
    YAHOO_CHART_URL_TMPL,
)

# Altınkaynak official Gold/Metal code -> FinanceTracker instrument code
ALTINKAYNAK_GOLD_MAP: dict[str, str] = {
    "GA": "GRA",            # Gram Altın (24 Ayar)
    "HH_T": "HAS",          # Has Altın
    "C": "CEYREKALTIN",     # Çeyrek Altın
    "Y": "YARIMALTIN",      # Yarım Altın
    "T": "TAMALTIN",        # Tam (Teklik) Altın
    "PA": "CUMHURIYETALTINI",  # Cumhuriyet Altını
    "A_T": "ATAALTIN",      # Ata Altın
    "PB": "YIA",            # 22 Ayar Bilezik
    "18": "18AYARALTIN",    # 18 Ayar Altın
    "14": "14AYARALTIN",    # 14 Ayar Altın
    "AG_T": "GUMUS",        # Gram Gümüş
    "XAUUSD": "ONS",        # Ons Altın ($)
}

# Yahoo Finance symbols used strictly for daily % change enrichment
YAHOO_CHANGE_SYMBOLS: dict[str, str] = {
    "USD": "USDTRY=X",
    "EUR": "EURTRY=X",
    "GBP": "GBPTRY=X",
    "CHF": "CHFTRY=X",
    "CAD": "CADTRY=X",
    "AUD": "AUDTRY=X",
    "SAR": "SARTRY=X",
    "CNY": "CNYTRY=X",
    "RUB": "RUBTRY=X",
    "JPY": "JPYTRY=X",
    "AED": "AEDTRY=X",
    "ONS": "GC=F",
    "_SILVER_USD": "SI=F",
}

GOLD_TRY_CODES = frozenset({
    "GRA",
    "HAS",
    "CEYREKALTIN",
    "YARIMALTIN",
    "TAMALTIN",
    "CUMHURIYETALTINI",
    "ATAALTIN",
    "YIA",
    "18AYARALTIN",
    "14AYARALTIN",
})


@dataclass(frozen=True)
class RateQuote:
    """Validated market quote for a single instrument."""
    code: str
    buying: float
    selling: float
    change: float | None = None  # Daily percentage change (e.g., 0.95 for +0.95%)


@dataclass(frozen=True)
class MarketSnapshot:
    """Point-in-time market response."""
    quotes: dict[str, RateQuote]
    updated_at: str
    source: str
    fetched_monotonic: float


class _RestrictedHTTPSRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow redirects strictly to HTTPS endpoints inside ALLOWED_HOSTS."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
            raise urllib.error.URLError("Blocked redirect to disallowed host or scheme")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _create_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def _build_opener() -> urllib.request.OpenerDirector:
    https_handler = urllib.request.HTTPSHandler(context=_create_ssl_context())
    return urllib.request.build_opener(https_handler, _RestrictedHTTPSRedirectHandler())


def _safe_float(value: object) -> float | None:
    """Parse finite numeric value safely (general international/Turkish formats)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    if isinstance(value, str):
        cleaned = value.strip().replace("%", "").replace("$", "").replace("₺", "").strip()
        if not cleaned:
            return None
        if "," in cleaned and "." in cleaned:
            if cleaned.rfind(",") > cleaned.rfind("."):
                cleaned = cleaned.replace(".", "").replace(",", ".")
            else:
                cleaned = cleaned.replace(",", "")
        elif "," in cleaned:
            cleaned = cleaned.replace(",", ".")
        try:
            num = float(cleaned)
        except ValueError:
            return None
        return num if math.isfinite(num) else None
    return None


def parse_altinkaynak_number(value: object) -> float | None:
    """Parse strict Turkish locale numbers from Altınkaynak JSON.

    In Altınkaynak responses, '.' is ALWAYS the thousands separator (e.g. '6.150' -> 6150.0,
    '10.335' -> 10335.0, '17.232,08' -> 17232.08) and ',' is ALWAYS the decimal separator
    (e.g. '51,120' -> 51.12, '67,51' -> 67.51).
    """
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    if not isinstance(value, str):
        return None
    cleaned = value.strip().replace(" ", "")
    if not cleaned:
        return None
    normalized = cleaned.replace(".", "").replace(",", ".")
    try:
        num = float(normalized)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _http_get_bytes(
    url: str,
    opener: urllib.request.OpenerDirector,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> bytes:
    """Strictly validated HTTPS GET with timeout and bounded response size."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in ALLOWED_HOSTS:
        raise ValueError(f"Disallowed URL: {url}")

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"{APP_NAME}/{APP_VERSION}",
            "Accept": "application/json, application/xml;q=0.9",
            "Cache-Control": "no-cache",
        },
        method="GET",
    )
    with opener.open(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
        status = getattr(resp, "status", 200)
        if status != 200:
            raise urllib.error.URLError(f"HTTP {status}")
        data = resp.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("Response exceeded maximum safe size")
        return data


# --- Altınkaynak (Official Kapalıçarşı / Turkish Physical Market) Parser ---

def parse_altinkaynak(
    currency_bytes: bytes,
    gold_bytes: bytes,
    change_map: dict[str, float] | None = None,
) -> MarketSnapshot:
    """Parse Altınkaynak Currency + Gold JSON payloads into validated MarketSnapshot."""
    cur_list = json.loads(currency_bytes.decode("utf-8"))
    gold_list = json.loads(gold_bytes.decode("utf-8"))
    if not isinstance(cur_list, list) or not isinstance(gold_list, list):
        raise ValueError("Unexpected Altınkaynak JSON root")

    changes = dict(change_map or {})
    quotes: dict[str, RateQuote] = {}
    latest_time = ""

    # 1. Currencies (USD, EUR, GBP, CHF, CAD, AUD, SAR, CNY, RUB, JPY, AED)
    for row in cur_list:
        if not isinstance(row, dict):
            continue
        code = row.get("Kod")
        if not isinstance(code, str) or code not in INSTRUMENT_MAP:
            continue
        buying = parse_altinkaynak_number(row.get("Alis"))
        selling = parse_altinkaynak_number(row.get("Satis"))
        if buying is None or selling is None or buying <= 0.0 or selling <= 0.0:
            continue
        ts = row.get("GuncellenmeZamani")
        if isinstance(ts, str) and ts.strip():
            latest_time = ts.strip()[:32]
        quotes[code] = RateQuote(
            code=code,
            buying=buying,
            selling=selling,
            change=changes.get(code),
        )

    # 2. Gold & Silver (also extract IAB_KAPANIS for real Turkish daily gold change)
    iab_close: float | None = None
    has_selling: float | None = None
    raw_gold: dict[str, tuple[float, float]] = {}

    for row in gold_list:
        if not isinstance(row, dict):
            continue
        raw_code = row.get("Kod")
        if not isinstance(raw_code, str):
            continue
        buying = parse_altinkaynak_number(row.get("Alis"))
        selling = parse_altinkaynak_number(row.get("Satis"))
        if raw_code == "IAB_KAPANIS" and selling and selling > 0:
            iab_close = selling
            continue
        if buying is None or selling is None or buying <= 0.0 or selling <= 0.0:
            continue
        ts = row.get("GuncellenmeZamani")
        if isinstance(ts, str) and ts.strip():
            latest_time = ts.strip()[:32]

        mapped = ALTINKAYNAK_GOLD_MAP.get(raw_code)
        if mapped and mapped in INSTRUMENT_MAP:
            raw_gold[mapped] = (buying, selling)
            if mapped == "HAS":
                has_selling = selling

    # Derive authentic Turkish gold daily % change from official İAB previous close when available
    gold_daily_chg: float | None = None
    if iab_close and has_selling and iab_close > 0:
        gold_daily_chg = round(((has_selling - iab_close) / iab_close) * 100.0, 2)
    elif "ONS" in changes and "USD" in changes:
        gold_daily_chg = round(
            ((1.0 + changes["ONS"] / 100.0) * (1.0 + changes["USD"] / 100.0) - 1.0) * 100.0,
            2,
        )

    # Derive TRY-denominated silver daily % change if available
    silver_daily_chg = changes.get("GUMUS")
    if silver_daily_chg is None and "_SILVER_USD" in changes and "USD" in changes:
        silver_daily_chg = round(
            ((1.0 + changes["_SILVER_USD"] / 100.0) * (1.0 + changes["USD"] / 100.0) - 1.0) * 100.0,
            2,
        )

    for code, (buying, selling) in raw_gold.items():
        if code in GOLD_TRY_CODES:
            chg = changes.get(code, gold_daily_chg)
        elif code == "GUMUS":
            chg = silver_daily_chg
        else:
            chg = changes.get(code)
        quotes[code] = RateQuote(code=code, buying=buying, selling=selling, change=chg)

    if not quotes:
        raise ValueError("No valid Altınkaynak quotes parsed")

    return MarketSnapshot(
        quotes=quotes,
        updated_at=latest_time or time.strftime("%H:%M:%S"),
        source="Altınkaynak",
        fetched_monotonic=time.monotonic(),
    )


def _fetch_yahoo_daily_changes(
    opener: urllib.request.OpenerDirector,
    codes_needed: set[str],
) -> dict[str, float]:
    """Fetch accurate daily % changes for active currencies/metals (cached by caller)."""
    result: dict[str, float] = {}
    keys_to_query: set[str] = set()

    for code in codes_needed:
        if code in YAHOO_CHANGE_SYMBOLS:
            keys_to_query.add(code)
        elif code == "GUMUS":
            keys_to_query.add("_SILVER_USD")
            keys_to_query.add("USD")
        elif code in GOLD_TRY_CODES:
            keys_to_query.add("ONS")
            keys_to_query.add("USD")

    for key in keys_to_query:
        sym = YAHOO_CHANGE_SYMBOLS.get(key)
        if not sym:
            continue
        url = YAHOO_CHART_URL_TMPL.format(symbol=urllib.parse.quote(sym, safe="="))
        try:
            raw = _http_get_bytes(url, opener, max_bytes=65536)
            payload = json.loads(raw.decode("utf-8"))
            meta = payload["chart"]["result"][0]["meta"]
            price = _safe_float(meta.get("regularMarketPrice"))
            prev = _safe_float(meta.get("chartPreviousClose"))
            if price and prev and prev > 0:
                result[key] = round(((price - prev) / prev) * 100.0, 2)
        except Exception:
            continue
    return result


# --- Interbank / Fallback Parsers ---

def _extract_truncgil_quotes(rates_dict: dict[str, object]) -> dict[str, RateQuote]:
    quotes: dict[str, RateQuote] = {}
    for code, entry in rates_dict.items():
        if not isinstance(code, str) or code not in INSTRUMENT_MAP:
            continue
        if not isinstance(entry, dict):
            continue
        buying = _safe_float(entry.get("Buying") if "Buying" in entry else entry.get("Alış"))
        selling = _safe_float(entry.get("Selling") if "Selling" in entry else entry.get("Satış"))
        change = _safe_float(entry.get("Change") if "Change" in entry else entry.get("Değişim"))
        if buying is None or selling is None or buying <= 0.0 or selling <= 0.0:
            continue
        quotes[code] = RateQuote(code=code, buying=buying, selling=selling, change=change)
    return quotes


def parse_truncgil_api(raw_bytes: bytes) -> MarketSnapshot:
    """Parse https://finance.truncgil.com/api/today.json."""
    payload = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Unexpected JSON root")
    rates = payload.get("Rates")
    if not isinstance(rates, dict):
        raise ValueError("Missing Rates object")
    meta = payload.get("Meta_Data")
    updated_at = ""
    if isinstance(meta, dict) and isinstance(meta.get("Update_Date"), str):
        updated_at = meta["Update_Date"][:32]
    quotes = _extract_truncgil_quotes(rates)
    if not quotes:
        raise ValueError("No valid quotes parsed")
    return MarketSnapshot(
        quotes=quotes,
        updated_at=updated_at or time.strftime("%H:%M:%S"),
        source="Serbest Piyasa",
        fetched_monotonic=time.monotonic(),
    )


def parse_truncgil_v4(raw_bytes: bytes) -> MarketSnapshot:
    """Parse https://finans.truncgil.com/v4/today.json."""
    payload = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Unexpected JSON root")
    updated_at = payload.get("Update_Date")
    if not isinstance(updated_at, str):
        updated_at = time.strftime("%H:%M:%S")
    quotes = _extract_truncgil_quotes(payload)
    if not quotes:
        raise ValueError("No valid quotes parsed")
    return MarketSnapshot(
        quotes=quotes,
        updated_at=updated_at[:32],
        source="Serbest Piyasa",
        fetched_monotonic=time.monotonic(),
    )


def parse_tcmb_xml(raw_bytes: bytes) -> MarketSnapshot:
    """Safely parse TCMB XML fallback (currencies only; blocks DTD/XXE)."""
    text = raw_bytes.decode("utf-8", errors="strict")
    upper_head = text[:2048].upper()
    if "<!DOCTYPE" in upper_head or "<!ENTITY" in upper_head:
        raise ValueError("XML DTD/ENTITY declarations are forbidden")

    root = ET.fromstring(text)
    updated_at = str(root.attrib.get("Tarih", "") or time.strftime("%H:%M:%S"))[:32]
    tcmb_to_code = {
        inst.tcmb_code: inst.code
        for inst in INSTRUMENT_MAP.values()
        if inst.tcmb_code
    }
    quotes: dict[str, RateQuote] = {}
    for elem in root.findall("Currency"):
        code_attr = elem.attrib.get("Kod") or elem.attrib.get("CurrencyCode") or ""
        if code_attr not in tcmb_to_code:
            continue
        unit = _safe_float(elem.findtext("Unit")) or 1.0
        buying = _safe_float(elem.findtext("ForexBuying"))
        selling = _safe_float(elem.findtext("ForexSelling"))
        if buying is None or selling is None or buying <= 0.0 or selling <= 0.0 or unit <= 0.0:
            continue
        inst_code = tcmb_to_code[code_attr]
        quotes[inst_code] = RateQuote(
            code=inst_code,
            buying=buying / unit,
            selling=selling / unit,
            change=None,
        )
    if not quotes:
        raise ValueError("No valid TCMB quotes parsed")
    return MarketSnapshot(
        quotes=quotes,
        updated_at=updated_at,
        source="TCMB",
        fetched_monotonic=time.monotonic(),
    )


def fetch_market_snapshot(
    opener: urllib.request.OpenerDirector | None = None,
    source_pref: str = DEFAULT_DATA_SOURCE,
    change_map: dict[str, float] | None = None,
    selected_codes: list[str] | None = None,
) -> MarketSnapshot:
    """Fetch live Turkish market data with automatic HTTPS fallback chain."""
    client = opener or _build_opener()
    errors: list[str] = []

    def _try_altinkaynak() -> MarketSnapshot:
        cur_bytes = _http_get_bytes(ALTINKAYNAK_CURRENCY_URL, client)
        gold_bytes = _http_get_bytes(ALTINKAYNAK_GOLD_URL, client)
        snap = parse_altinkaynak(cur_bytes, gold_bytes, change_map=change_map)

        # Supplement Platinum / Palladium only if user explicitly selected them
        wanted = set(selected_codes or ())
        missing_metals = wanted.intersection({"GPL", "PAL"}) - set(snap.quotes.keys())
        if missing_metals:
            try:
                extra = parse_truncgil_api(_http_get_bytes(PRIMARY_API_URL, client))
                merged = dict(snap.quotes)
                for mcode in missing_metals:
                    if mcode in extra.quotes:
                        merged[mcode] = extra.quotes[mcode]
                return MarketSnapshot(
                    quotes=merged,
                    updated_at=snap.updated_at,
                    source=snap.source,
                    fetched_monotonic=snap.fetched_monotonic,
                )
            except Exception:
                pass
        return snap

    if source_pref == "interbank":
        providers = (
            ("interbank", lambda: parse_truncgil_api(_http_get_bytes(PRIMARY_API_URL, client))),
            ("altinkaynak", _try_altinkaynak),
            ("interbank_v4", lambda: parse_truncgil_v4(_http_get_bytes(FALLBACK_API_URL, client))),
            ("tcmb", lambda: parse_tcmb_xml(_http_get_bytes(TCMB_FALLBACK_URL, client))),
        )
    else:
        providers = (
            ("altinkaynak", _try_altinkaynak),
            ("interbank", lambda: parse_truncgil_api(_http_get_bytes(PRIMARY_API_URL, client))),
            ("interbank_v4", lambda: parse_truncgil_v4(_http_get_bytes(FALLBACK_API_URL, client))),
            ("tcmb", lambda: parse_tcmb_xml(_http_get_bytes(TCMB_FALLBACK_URL, client))),
        )

    for label, fn in providers:
        try:
            return fn()
        except Exception as exc:
            errors.append(f"{label}: {type(exc).__name__}")

    raise RuntimeError("Piyasa verisi alınamadı (" + ", ".join(errors) + ")")


def format_tr_number(value: float, decimals: int = 2) -> str:
    """Format a number in clean Turkish notation (e.g. 6.150,00 or 51,2800)."""
    if not math.isfinite(value):
        return "—"
    if decimals <= 0:
        formatted = f"{round(value):,}"
        return formatted.replace(",", ".")
    formatted = f"{value:,.{decimals}f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


def format_change(change: float | None) -> str:
    """Format percentage change cleanly (e.g. +0,95% or -0,17%)."""
    if change is None or not math.isfinite(change):
        return "—"
    sign = "+" if change > 0 else ""
    num = f"{change:.2f}".replace(".", ",")
    return f"{sign}{num}%"


class MarketPoller:
    """Single reusable daemon thread that fetches market quotes without thread leaks."""

    def __init__(
        self,
        out_queue: queue.Queue[tuple[str, object]],
        interval_seconds: int = 30,
        data_source: str = DEFAULT_DATA_SOURCE,
        selected_codes: list[str] | None = None,
    ) -> None:
        self._queue = out_queue
        self._interval = max(15, int(interval_seconds))
        self._data_source = data_source
        self._selected_codes: list[str] = list(selected_codes or ())
        self._cached_changes: dict[str, float] = {}
        self._changes_fetched_at: float = 0.0
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._lock = threading.Lock()
        self._opener = _build_opener()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="FinanceTracker-MarketPoller",
            daemon=True,
        )

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    def set_interval(self, seconds: int) -> None:
        with self._lock:
            self._interval = max(15, int(seconds))
        self._wake_event.set()

    def set_options(
        self,
        interval_seconds: int,
        data_source: str,
        selected_codes: list[str],
    ) -> None:
        with self._lock:
            source_changed = data_source != self._data_source
            codes_changed = set(selected_codes) != set(self._selected_codes)
            self._interval = max(15, int(interval_seconds))
            self._data_source = data_source
            self._selected_codes = list(selected_codes)
            if codes_changed:
                self._changes_fetched_at = 0.0
        if source_changed or codes_changed:
            self._wake_event.set()

    def request_refresh(self) -> None:
        """Trigger an immediate refresh without spawning extra threads."""
        with self._lock:
            self._changes_fetched_at = 0.0
        self._wake_event.set()

    def _run_loop(self) -> None:
        consecutive_failures = 0
        while not self._stop_event.is_set():
            self._wake_event.clear()
            self._emit("status", "refreshing")

            with self._lock:
                source_pref = self._data_source
                selected = list(self._selected_codes)
                need_changes = (
                    source_pref == "altinkaynak"
                    and (time.monotonic() - self._changes_fetched_at) >= 180.0
                )

            try:
                if need_changes:
                    fresh_changes = _fetch_yahoo_daily_changes(
                        self._opener, set(selected) | {"USD", "EUR", "GUMUS"}
                    )
                    if fresh_changes:
                        self._cached_changes.update(fresh_changes)
                        self._changes_fetched_at = time.monotonic()

                snapshot = fetch_market_snapshot(
                    self._opener,
                    source_pref=source_pref,
                    change_map=self._cached_changes,
                    selected_codes=selected,
                )
                consecutive_failures = 0
                self._emit("data", snapshot)
            except Exception as exc:
                consecutive_failures = min(consecutive_failures + 1, 6)
                self._emit("error", str(exc))

            with self._lock:
                base_wait = self._interval

            wait_time = (
                base_wait
                if consecutive_failures == 0
                else min(300, base_wait * (2 ** min(consecutive_failures - 1, 3)))
            )
            self._wake_event.wait(timeout=wait_time)

    def _emit(self, kind: str, payload: object) -> None:
        while self._queue.qsize() > 8:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self._queue.put((kind, payload))
