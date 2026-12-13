"""Google Sheets live database client with multi-year support and auto-summary sync."""

from __future__ import annotations

import ast
import base64
import io
import json
import operator
import os
import re
import time
import urllib.request
from collections import defaultdict
from datetime import datetime
from threading import Lock, Thread, local
from typing import Any

import qrcode
import qrcode.image.svg
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

from app.config import SPREADSHEETS, load_spreadsheets, save_custom_spreadsheet, settings
from app.demo_data import DEMO_PERIODS, DEMO_SUMMARY

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
PERIOD_SHEET_RE = re.compile(r"^\s*(\d{2})\.(\d{2})(?:\.(\d{2}))?\s*$")
SUMMARY_PREFIX = "Зведена аналітика"
QR_SHEET_NAME = "QR Реквізити"

DEMO_QR_RECORDS: list[dict[str, Any]] = [
    {
        "row": 2,
        "public_name": "",
        "legal_name": "ФОП Білий Роман Олександрович",
        "tax_id": "3612312838",
        "iban": "UA033052990000026007026108335",
        "fixed_amount": True,
        "amount": 15000.0,
        "purpose": "Оплата за розробку/налаштування програмного забезпечення згідно з рахунком № __ від ..2026 р. Без ПДВ",
        "url": "",
        "created_at": "2026-11-26",
    }
]


def build_nbu_qr_payload(
    legal_name: str,
    iban: str,
    tax_id: str,
    amount: float,
    fixed_amount: bool,
    purpose: str,
    public_name: str = "",
    version: str = "002",
) -> str:
    """Build raw NBU BCD payment payload."""
    if fixed_amount and float(amount) > 0:
        amt_str = f"UAH{float(amount):.2f}"
    else:
        amt_str = "UAH" if version == "001" else ""
    lines = [
        "BCD",
        version,
        "1",
        "UCT",
        public_name.strip(),
        legal_name.strip(),
        iban.strip().replace(" ", "").upper(),
        amt_str,
        tax_id.strip(),
        "",
        "",
        purpose.strip(),
    ]
    return "\n".join(lines) + "\n\n"


def build_nbu_qr_url(
    legal_name: str,
    iban: str,
    tax_id: str,
    amount: float,
    fixed_amount: bool,
    purpose: str,
    public_name: str = "",
) -> str:
    """Build an official NBU BCD 002 / UCT payment QR URL."""
    payload = build_nbu_qr_payload(
        legal_name=legal_name,
        iban=iban,
        tax_id=tax_id,
        amount=amount,
        fixed_amount=fixed_amount,
        purpose=purpose,
        public_name=public_name,
        version="002",
    ).encode("utf-8")
    b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    return f"https://bank.gov.ua/qr/{b64}"


def render_qr_svg(url: str) -> str:
    """Render a crisp inline SVG QR code for the given URL."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        return float(val)
    cleaned = str(val).replace("\xa0", "").replace(" ", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return default


def _to_int(val: Any, default: int = 0) -> int:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        return int(val)
    try:
        return int(float(str(val).strip().replace(",", ".")))
    except ValueError:
        return default


_ALLOWED_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def _eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        val = _eval_ast(node.operand)
        return val if isinstance(node.op, ast.UAdd) else -val
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_OPS:
        left = _eval_ast(node.left)
        right = _eval_ast(node.right)
        return float(_ALLOWED_OPS[type(node.op)](left, right))
    raise ValueError("Invalid arithmetic expression")


def _normalize_budget_input(
    val: float | str, use_comma_decimal: bool = True, allow_negative: bool = False
) -> tuple[float | str, float]:
    """Validate a number or arithmetic formula and return (sheet_value, evaluated_float)."""
    if isinstance(val, (int, float)):
        num = round(float(val), 2)
        if not allow_negative and num < 0:
            raise ValueError("Budget cannot be negative")
        return num, num

    raw = str(val).strip()
    if not raw:
        raise ValueError("Budget cannot be empty")
    is_formula = raw.startswith("=")
    expr = raw[1:].strip() if is_formula else raw
    expr_dot = expr.replace("\xa0", "").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"[0-9+\-*/().]+", expr_dot):
        raise ValueError("Only numbers and + - * / ( ) are allowed")

    try:
        tree = ast.parse(expr_dot, mode="eval")
        evaluated = round(_eval_ast(tree), 2)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Invalid formula: {exc}") from exc

    if not allow_negative and evaluated < 0:
        raise ValueError("Budget total cannot be negative")

    has_operator = any(op in expr_dot for op in ("+", "-", "*", "/"))
    if is_formula or has_operator:
        sheet_expr = expr_dot.replace(".", ",") if use_comma_decimal else expr_dot
        return f"={sheet_expr}", evaluated
    return evaluated, evaluated


def fetch_nbu_usd_rate(date_str: str | None = None) -> dict[str, Any]:
    """Fetch official USD/UAH rate from National Bank of Ukraine for a given YYYY-MM-DD date."""
    if date_str:
        clean = date_str.strip().replace("-", "")
        if not re.fullmatch(r"\d{8}", clean):
            raise ValueError("Дата має бути у форматі YYYY-MM-DD")
        url = f"https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?valcode=USD&date={clean}&json"
    else:
        url = "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?valcode=USD&json"
    req = urllib.request.Request(url, headers={"User-Agent": "PersonalFinances/1.0"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not data or not isinstance(data, list) or "rate" not in data[0]:
        raise ValueError("Не вдалося отримати курс НБУ")
    return {
        "rate": round(float(data[0]["rate"]), 4),
        "exchangedate": data[0].get("exchangedate", ""),
    }


def _quote_sheet(name: str) -> str:
    escaped = name.replace("'", "''")
    return f"'{escaped}'"


def _period_sort_key(name: str) -> tuple[int, int, int]:
    m = PERIOD_SHEET_RE.match(name)
    if not m:
        return (0, 0, 0)
    dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return (yy, mm, dd)


class SheetsDB:
    """Reads and writes directly to Google Spreadsheets as a live DB."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._local = local()
        self._cache: dict[str, tuple[float, Any]] = {}
        self._syncing: set[str] = set()
        self._creds: Any = None
        self._live_mode: bool = False
        self._init_error: str | None = None
        self._init_client()

    def _sync_summary_async(self, sid: str) -> None:
        if not self._live_mode:
            return
        with self._lock:
            if sid in self._syncing:
                return
            self._syncing.add(sid)

        def _worker() -> None:
            try:
                self.sync_summary(sid)
            except Exception:  # noqa: BLE001
                pass
            finally:
                with self._lock:
                    self._syncing.discard(sid)

        Thread(target=_worker, daemon=True).start()

    def _init_client(self) -> None:
        cred_path = settings.google_credentials_path
        if not os.path.exists(cred_path):
            self._live_mode = False
            self._init_error = f"Credentials file not found at {cred_path}"
            return
        try:
            self._creds = Credentials.from_service_account_file(cred_path, scopes=SCOPES)
            self._live_mode = True
            self._init_error = None
        except Exception as exc:  # noqa: BLE001
            self._live_mode = False
            self._init_error = str(exc)

    def _sid(self, spreadsheet_id: str | None) -> str:
        return spreadsheet_id or settings.spreadsheet_id

    @property
    def status(self) -> dict[str, Any]:
        return {
            "mode": "live" if self._live_mode else "demo",
            "spreadsheet_id": settings.spreadsheet_id,
            "credentials_path": settings.google_credentials_path,
            "error": self._init_error,
        }

    def list_spreadsheets(self) -> list[dict[str, str]]:
        return load_spreadsheets()

    def get_subcategories(self, spreadsheet_id: str | None = None) -> dict[str, Any]:
        """Collect unique (code, subcategory) pairs and name->category hints across all period sheets."""
        sid = self._sid(spreadsheet_id)
        if not self._live_mode:
            seen: dict[str, int] = {}
            hints: dict[str, dict[str, Any]] = {}
            counts: dict[str, int] = {}
            display_names: dict[str, str] = {}
            for p in DEMO_PERIODS.values():
                for t in p.get("transactions", []):
                    sub = (t.get("subcategory") or "").strip()
                    code = int(t.get("code", 0))
                    raw_name = (t.get("name") or "").strip()
                    name = raw_name.lower()
                    if sub and sub not in seen:
                        seen[sub] = code
                    if name and code > 0:
                        counts[name] = counts.get(name, 0) + 1
                        display_names.setdefault(name, raw_name)
                        if name not in hints:
                            hints[name] = {"code": code, "subcategory": sub}
            top_names = [
                {"name": display_names[k], "count": counts[k], **hints[k]}
                for k in sorted(counts, key=lambda x: -counts[x])[:30]
            ]
            return {
                "subcategories": [{"code": c, "subcategory": s} for s, c in seen.items()],
                "name_hints": hints,
                "top_names": top_names,
            }

        cache_key = f"{sid}:subcategories_v3"
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        periods = self.list_sheets(sid).get("periods", [])
        if not periods:
            return {"subcategories": [], "name_hints": {}, "top_names": []}

        ranges = [f"{_quote_sheet(p)}!D3:H500" for p in periods]
        resp = self._sheets().values().batchGet(
            spreadsheetId=sid,
            ranges=ranges,
            valueRenderOption="UNFORMATTED_VALUE",
        ).execute()

        seen: dict[str, int] = {}
        hints: dict[str, dict[str, Any]] = {}
        counts: dict[str, int] = {}
        display_names: dict[str, str] = {}
        for vr in resp.get("valueRanges", []):
            for row in vr.get("values", []):
                raw_name = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
                name = raw_name.lower()
                code = _to_int(row[1] if len(row) > 1 else 0, 0)
                sub = str(row[4]).strip() if len(row) > 4 and row[4] is not None else ""
                if sub and sub not in seen:
                    seen[sub] = code
                if name and code > 0:
                    counts[name] = counts.get(name, 0) + 1
                    display_names.setdefault(name, raw_name)
                    if name not in hints:
                        hints[name] = {"code": code, "subcategory": sub}

        top_names = [
            {"name": display_names[k], "count": counts[k], **hints[k]}
            for k in sorted(counts, key=lambda x: -counts[x])[:200]
        ]
        result = {
            "subcategories": [{"code": c, "subcategory": s} for s, c in seen.items()],
            "name_hints": hints,
            "top_names": top_names,
        }
        self._set_cached(cache_key, result)
        return result

    def _get_cached(self, key: str) -> Any | None:
        if settings.cache_ttl_seconds <= 0:
            return None
        with self._lock:
            entry = self._cache.get(key)
            if not entry:
                return None
            ts, data = entry
            if time.monotonic() - ts > settings.cache_ttl_seconds:
                self._cache.pop(key, None)
                return None
            return data

    def _set_cached(self, key: str, data: Any) -> None:
        if settings.cache_ttl_seconds <= 0:
            return
        with self._lock:
            self._cache[key] = (time.monotonic(), data)

    def invalidate_cache(self, prefix: str | None = None) -> None:
        with self._lock:
            if prefix is None:
                self._cache.clear()
            else:
                for k in [k for k in self._cache if k.startswith(prefix)]:
                    self._cache.pop(k, None)

    def _sheets(self):
        svc = getattr(self._local, "service", None)
        if svc is None:
            svc = build("sheets", "v4", credentials=self._creds, cache_discovery=False)
            self._local.service = svc
        return svc.spreadsheets()

    def list_sheets(self, spreadsheet_id: str | None = None) -> dict[str, Any]:
        sid = self._sid(spreadsheet_id)
        if not self._live_mode:
            return {
                "spreadsheet_id": sid,
                "title": "Витрати_2026_Оновлений_Аналіз (Demo)",
                "periods": list(DEMO_PERIODS.keys()),
                "has_summary": True,
                "summary_sheet": "Зведена аналітика 2026",
            }

        cache_key = f"{sid}:meta"
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        meta = self._sheets().get(
            spreadsheetId=sid,
            fields="properties(title,locale),sheets.properties(sheetId,title)",
        ).execute()
        props = meta.get("properties", {})
        title = props.get("title", "Personal Finances")
        locale = props.get("locale", "uk_UA")
        sheet_ids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}
        titles = list(sheet_ids.keys())
        periods = [t for t in titles if PERIOD_SHEET_RE.match(t)]
        summary_sheet = next((t for t in titles if t.strip().startswith(SUMMARY_PREFIX)), None)
        result = {
            "spreadsheet_id": sid,
            "title": title,
            "locale": locale,
            "periods": periods,
            "sheet_ids": sheet_ids,
            "has_summary": summary_sheet is not None,
            "summary_sheet": summary_sheet,
            "summary_sheet_id": sheet_ids.get(summary_sheet) if summary_sheet else None,
            "all_sheets": titles,
        }
        self._set_cached(cache_key, result)
        return result

    def get_summary(self, spreadsheet_id: str | None = None) -> dict[str, Any]:
        sid = self._sid(spreadsheet_id)
        if not self._live_mode:
            return DEMO_SUMMARY

        cache_key = f"{sid}:summary"
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        meta = self.list_sheets(sid)
        summary_sheet = meta.get("summary_sheet")
        if not summary_sheet:
            summary_sheet = self.sync_summary(sid)

        rng = f"{_quote_sheet(summary_sheet)}!B2:L30"
        resp = self._sheets().values().get(
            spreadsheetId=sid,
            range=rng,
            valueRenderOption="UNFORMATTED_VALUE",
        ).execute()
        rows = resp.get("values", [])
        title = rows[0][0] if rows and rows[0] else summary_sheet

        # Detect layout: 7-col app layout vs 11-col 2026 layout
        header = rows[2] if len(rows) > 2 else []
        is_compact = len(header) <= 7 or (len(header) > 3 and "бюджет" in str(header[3]).lower())

        months = []
        for row in rows[3:]:
            if not row or not row[0]:
                continue
            label = str(row[0]).strip()
            upper = label.upper()
            if upper.startswith("ВСЬОГО") or "ПЕРІОД" in upper or "ПОМІСЯЧНИЙ" in upper:
                break
            if is_compact:
                months.append({
                    "period": label,
                    "tx_count": _to_int(row[1] if len(row) > 1 else 0),
                    "budget": _to_float(row[2] if len(row) > 2 else 0),
                    "spent": _to_float(row[3] if len(row) > 3 else 0),
                    "balance": _to_float(row[4] if len(row) > 4 else 0),
                    "taxes": _to_float(row[5] if len(row) > 5 else 0),
                    "usd_rate": _to_float(row[6] if len(row) > 6 else 0),
                })
            else:
                months.append({
                    "period": label,
                    "tx_count": _to_int(row[1] if len(row) > 1 else 0),
                    "main_income": _to_float(row[2] if len(row) > 2 else 0),
                    "wife_income": _to_float(row[3] if len(row) > 3 else 0),
                    "taxi_income": _to_float(row[4] if len(row) > 4 else 0),
                    "gifts_income": _to_float(row[5] if len(row) > 5 else 0),
                    "budget": _to_float(row[6] if len(row) > 6 else 0),
                    "spent": _to_float(row[7] if len(row) > 7 else 0),
                    "balance": _to_float(row[8] if len(row) > 8 else 0),
                    "taxes": _to_float(row[9] if len(row) > 9 else 0),
                    "usd_rate": _to_float(row[10] if len(row) > 10 else 0),
                })

        result = {"title": title, "summary_sheet": summary_sheet, "months": months}
        self._set_cached(cache_key, result)
        return result

    def get_all_years_analytics(self) -> dict[str, Any]:
        """Aggregate monthly data across all configured spreadsheets chronologically."""
        if not self._live_mode:
            months = DEMO_SUMMARY["months"]
            return self._build_all_years_payload([("2026", "Витрати 2026", months)])

        cached = self._get_cached("all_years_analytics")
        if cached is not None:
            return cached

        yearly_inputs: list[tuple[str, str, list[dict[str, Any]]]] = []
        # Process oldest -> newest
        for sp in reversed(SPREADSHEETS):
            summary = self.get_summary(sp["id"])
            yearly_inputs.append((sp["year"], sp["label"], summary.get("months", [])))

        payload = self._build_all_years_payload(yearly_inputs)
        self._set_cached("all_years_analytics", payload)
        return payload

    def _build_all_years_payload(
        self, yearly_inputs: list[tuple[str, str, list[dict[str, Any]]]]
    ) -> dict[str, Any]:
        timeline: list[dict[str, Any]] = []
        years_summary: list[dict[str, Any]] = []
        prev_spent: float | None = None
        prev_year_avg: float | None = None

        for year_label, file_label, months in yearly_inputs:
            y_budget = 0.0
            y_spent = 0.0
            y_tx = 0
            y_count = 0

            for m in months:
                spent = round(_to_float(m.get("spent")), 2)
                budget = round(_to_float(m.get("budget")), 2)
                balance = round(budget - spent, 2)
                tx_count = _to_int(m.get("tx_count"))
                usd_rate = _to_float(m.get("usd_rate"))

                mom_diff = round(spent - prev_spent, 2) if prev_spent is not None else None
                mom_pct = (
                    round(((spent - prev_spent) / prev_spent) * 100, 1)
                    if prev_spent is not None and prev_spent > 0
                    else None
                )
                prev_spent = spent

                y_budget += budget
                y_spent += spent
                y_tx += tx_count
                y_count += 1

                # Rolling 3-month average
                recent = [x["spent"] for x in timeline[-2:]] + [spent]
                rolling_3m = round(sum(recent) / len(recent), 2)

                timeline.append({
                    "year": year_label,
                    "file_label": file_label,
                    "period": m.get("period", ""),
                    "tx_count": tx_count,
                    "budget": budget,
                    "spent": spent,
                    "balance": balance,
                    "usd_rate": usd_rate,
                    "spent_usd": round(spent / usd_rate, 2) if usd_rate > 0 else None,
                    "mom_diff": mom_diff,
                    "mom_pct": mom_pct,
                    "rolling_3m": rolling_3m,
                })

            avg_spent = round(y_spent / y_count, 2) if y_count else 0.0
            yoy_pct = (
                round(((avg_spent - prev_year_avg) / prev_year_avg) * 100, 1)
                if prev_year_avg is not None and prev_year_avg > 0
                else None
            )
            prev_year_avg = avg_spent
            years_summary.append({
                "year": year_label,
                "label": file_label,
                "months_count": y_count,
                "tx_count": y_tx,
                "total_budget": round(y_budget, 2),
                "total_spent": round(y_spent, 2),
                "avg_monthly_spent": avg_spent,
                "yoy_avg_pct": yoy_pct,
            })

        total_spent_all = round(sum(x["spent"] for x in timeline), 2)
        total_budget_all = round(sum(x["budget"] for x in timeline), 2)
        total_tx_all = sum(x["tx_count"] for x in timeline)
        avg_monthly_all = round(total_spent_all / len(timeline), 2) if timeline else 0.0
        max_month = max(timeline, key=lambda x: x["spent"], default=None)
        min_month = min(timeline, key=lambda x: x["spent"], default=None)

        return {
            "kpis": {
                "months_count": len(timeline),
                "tx_count": total_tx_all,
                "total_budget": total_budget_all,
                "total_spent": total_spent_all,
                "avg_monthly_spent": avg_monthly_all,
                "max_month": max_month,
                "min_month": min_month,
            },
            "years": years_summary,
            "timeline": timeline,
        }

    def sync_summary(self, spreadsheet_id: str | None = None) -> str:
        """Create Зведена аналітика if missing, and update it from all period sheets."""
        sid = self._sid(spreadsheet_id)
        if not self._live_mode:
            return "Зведена аналітика 2026"

        meta = self.list_sheets(sid)
        title = meta.get("title", "Витрати")
        periods_desc = meta.get("periods", [])
        if all(PERIOD_SHEET_RE.match(p) and PERIOD_SHEET_RE.match(p).group(3) for p in periods_desc):
            periods = sorted(periods_desc, key=_period_sort_key)
        else:
            periods = list(reversed(periods_desc))
        summary_sheet = meta.get("summary_sheet")

        # Determine year label for new sheet title
        year_match = re.search(r"(20\d{2})", title)
        year_str = year_match.group(1) if year_match else ""
        created = False

        if not summary_sheet:
            summary_sheet = f"{SUMMARY_PREFIX} {year_str}".strip()
            self._sheets().batchUpdate(
                spreadsheetId=sid,
                body={
                    "requests": [
                        {
                            "addSheet": {
                                "properties": {"title": summary_sheet, "index": 0}
                            }
                        }
                    ]
                },
            ).execute()
            created = True
            self.invalidate_cache(f"{sid}:meta")

        # Read all period sheets (bypass cache for fresh totals)
        period_rows = []
        cat_names: dict[int, str] = {}
        cat_spent_by_period: dict[str, dict[int, float]] = {}

        for p_name in periods:
            self.invalidate_cache(f"{sid}:period:{p_name}")
            p_data = self.get_period(p_name, sid)
            period_rows.append((p_name, p_data))
            cat_spent_by_period[p_name] = {}
            for c in p_data["categories"]:
                cat_names.setdefault(c["code"], c["name"])
                cat_spent_by_period[p_name][c["code"]] = c["spent"]

        if not created:
            # Check existing layout in B4:D4
            check = self._sheets().values().get(
                spreadsheetId=sid,
                range=f"{_quote_sheet(summary_sheet)}!B4:D4",
                valueRenderOption="UNFORMATTED_VALUE",
            ).execute()
            hdr = (check.get("values") or [[]])[0]
            is_custom_11col = len(hdr) > 2 and "основний дохід" in str(hdr[2]).lower()
            if is_custom_11col:
                self._sync_custom_11col_summary(
                    sid=sid,
                    summary_sheet=summary_sheet,
                    summary_sheet_id=meta.get("summary_sheet_id"),
                    period_rows=period_rows,
                )
                self.invalidate_cache(f"{sid}:summary")
                return summary_sheet

        # Write full 7-column summary + category breakdown matrix
        q_sum = _quote_sheet(summary_sheet)
        values: list[list[Any]] = [
            [f"ЗВЕДЕНА ФІНАНСОВА АНАЛІТИКА ({title.upper()})"],
            [],
            [
                "Період (Аркуш)",
                "Транзакцій",
                "Всього бюджет (грн)",
                "Фактичні витрати (грн)",
                "Баланс періоду (грн)",
                "Податки ФОП + Церква (грн)",
                "Курс НБУ (грн/$)",
            ],
        ]

        total_tx = 0
        total_budget = 0.0
        total_spent = 0.0
        total_tax = 0.0
        usd_rates = []

        for p_name, p_data in period_rows:
            t = p_data["totals"]
            tx = p_data["taxes"]
            total_tx += t["tx_count"]
            total_budget += t["budget"]
            total_spent += t["spent"]
            total_tax += tx["total_tax"]
            if tx["usd_rate"] > 0:
                usd_rates.append(tx["usd_rate"])
            values.append([
                f"{p_data['period_label']} ({p_name.strip()})",
                t["tx_count"],
                round(t["budget"], 2),
                round(t["spent"], 2),
                round(t["budget"] - t["spent"], 2),
                round(tx["total_tax"], 2),
                round(tx["usd_rate"], 4) if tx["usd_rate"] else 0,
            ])

        avg_usd = round(sum(usd_rates) / len(usd_rates), 4) if usd_rates else 0
        values.append([
            f"ВСЬОГО ({len(period_rows)} періодів):",
            total_tx,
            round(total_budget, 2),
            round(total_spent, 2),
            round(total_budget - total_spent, 2),
            round(total_tax, 2),
            avg_usd,
        ])

        values.append([])
        values.append(["ПОМІСЯЧНИЙ РОЗПОДІЛ ВИТРАТ ЗА КАТЕГОРІЯМИ"])
        cat_header = ["Код", "Категорія витрат"] + [p.strip() for p, _ in period_rows] + ["Всього", "Середнє/міс."]
        values.append(cat_header)

        for code in sorted(cat_names):
            row_vals: list[Any] = [code, cat_names[code]]
            cat_total = 0.0
            for p_name, _ in period_rows:
                val = round(cat_spent_by_period[p_name].get(code, 0.0), 2)
                row_vals.append(val)
                cat_total += val
            avg_cat = round(cat_total / len(period_rows), 2) if period_rows else 0.0
            row_vals.extend([round(cat_total, 2), avg_cat])
            values.append(row_vals)

        self._sheets().values().clear(
            spreadsheetId=sid,
            range=f"{q_sum}!B2:Z60",
            body={},
        ).execute()
        self._sheets().values().update(
            spreadsheetId=sid,
            range=f"{q_sum}!B2",
            valueInputOption="USER_ENTERED",
            body={"values": values},
        ).execute()
        self.invalidate_cache(f"{sid}:summary")
        return summary_sheet

    def _sync_custom_11col_summary(
        self,
        sid: str,
        summary_sheet: str,
        summary_sheet_id: int | None,
        period_rows: list[tuple[str, dict[str, Any]]],
    ) -> None:
        """Update 2026-style 11-column summary: preserve formulas/income cols, insert missing periods."""
        q_sum = _quote_sheet(summary_sheet)
        existing = self._sheets().values().get(
            spreadsheetId=sid,
            range=f"{q_sum}!B5:L25",
            valueRenderOption="FORMULA",
        ).execute()
        rows = existing.get("values", [])

        total_row_idx = None
        existing_labels: list[str] = []
        for idx, r in enumerate(rows):
            lbl = str(r[0]).strip() if r and r[0] is not None else ""
            existing_labels.append(lbl)
            if lbl.upper().startswith("ВСЬОГО"):
                total_row_idx = idx
                break

        # Find which periods are already present vs missing
        matched_rows: dict[str, int] = {}
        missing_periods: list[tuple[str, dict[str, Any]]] = []
        for p_name, p_data in period_rows:
            prefix = p_name.strip()[:5]  # e.g. "15.11"
            found_row = None
            for idx, lbl in enumerate(existing_labels):
                if total_row_idx is not None and idx >= total_row_idx:
                    break
                if lbl.startswith(prefix) or f"({p_name.strip()})" in lbl:
                    found_row = 5 + idx
                    break
            if found_row is not None:
                matched_rows[p_name] = found_row
            else:
                missing_periods.append((p_name, p_data))

        # Insert rows before ВСЬОГО for missing periods
        if missing_periods and summary_sheet_id is not None and total_row_idx is not None:
            insert_at_0based = 4 + total_row_idx  # row 5 is index 4
            self._sheets().batchUpdate(
                spreadsheetId=sid,
                body={
                    "requests": [
                        {
                            "insertDimension": {
                                "range": {
                                    "sheetId": summary_sheet_id,
                                    "dimension": "ROWS",
                                    "startIndex": insert_at_0based,
                                    "endIndex": insert_at_0based + len(missing_periods),
                                },
                                "inheritFromBefore": True,
                            }
                        }
                    ]
                },
            ).execute()
            total_row_idx += len(missing_periods)

        updates: list[dict[str, Any]] = []

        # Update existing rows (tx_count + non-formula budget/spent/tax/usd)
        for p_name, p_data in period_rows:
            if p_name not in matched_rows:
                continue
            row_num = matched_rows[p_name]
            idx = row_num - 5
            row_vals = rows[idx] if idx < len(rows) else []
            t = p_data["totals"]
            tx = p_data["taxes"]
            updates.append({"range": f"{q_sum}!C{row_num}", "values": [[t["tx_count"]]]})
            # Always keep Всього бюджет (H) synced with the period sheet's actual budget
            if t["budget"] > 0:
                updates.append({"range": f"{q_sum}!H{row_num}", "values": [[round(t["budget"], 2)]]})
            for col_offset, col_letter, val in [
                (7, "I", round(t["spent"], 2)),
                (9, "K", round(tx["total_tax"], 2)),
                (10, "L", round(tx["usd_rate"], 4) if tx["usd_rate"] else 0),
            ]:
                cur = str(row_vals[col_offset]) if len(row_vals) > col_offset else ""
                if not cur.startswith("="):
                    updates.append({"range": f"{q_sum}!{col_letter}{row_num}", "values": [[val]]})

        # Write newly inserted period rows
        if missing_periods and total_row_idx is not None:
            start_new_row = 5 + total_row_idx - len(missing_periods)
            for offset, (p_name, p_data) in enumerate(missing_periods):
                r = start_new_row + offset
                t = p_data["totals"]
                tx = p_data["taxes"]
                updates.append({
                    "range": f"{q_sum}!B{r}:L{r}",
                    "values": [[
                        f"{p_data['period_label']} ({p_name.strip()})",
                        t["tx_count"],
                        0,
                        0,
                        0,
                        0,
                        round(t["budget"], 2),
                        round(t["spent"], 2),
                        f"=H{r}-I{r}",
                        round(tx["total_tax"], 2),
                        round(tx["usd_rate"], 4) if tx["usd_rate"] else 0,
                    ]],
                })

        # Update ВСЬОГО row sums
        if total_row_idx is not None:
            tot_r = 5 + total_row_idx
            last_r = tot_r - 1
            updates.append({
                "range": f"{q_sum}!B{tot_r}:L{tot_r}",
                "values": [[
                    f"ВСЬОГО ЗА {len(period_rows)} МІС.:",
                    f"=SUM(C5:C{last_r})",
                    f"=SUM(D5:D{last_r})",
                    f"=SUM(E5:E{last_r})",
                    f"=SUM(F5:F{last_r})",
                    f"=SUM(G5:G{last_r})",
                    f"=SUM(H5:H{last_r})",
                    f"=SUM(I5:I{last_r})",
                    f"=SUM(J5:J{last_r})",
                    f"=SUM(K5:K{last_r})",
                    f"=AVERAGE(L5:L{last_r})",
                ]],
            })

        if updates:
            self._sheets().values().batchUpdate(
                spreadsheetId=sid,
                body={"valueInputOption": "USER_ENTERED", "data": updates},
            ).execute()

    def get_period(self, sheet_name: str, spreadsheet_id: str | None = None) -> dict[str, Any]:
        sid = self._sid(spreadsheet_id)
        if not self._live_mode:
            return self._get_demo_period(sheet_name)

        cache_key = f"{sid}:period:{sheet_name}"
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        q = _quote_sheet(sheet_name)
        resp = self._sheets().values().batchGet(
            spreadsheetId=sid,
            ranges=[
                f"{q}!C1:H1",
                f"{q}!C3:H500",
                f"{q}!I3:O14",
                f"{q}!J16:O17",
                f"{q}!J19:M28",
            ],
            valueRenderOption="UNFORMATTED_VALUE",
            dateTimeRenderOption="FORMATTED_STRING",
        ).execute()

        value_ranges = resp.get("valueRanges", [])
        header_rows = value_ranges[0].get("values", []) if len(value_ranges) > 0 else []
        tx_rows = value_ranges[1].get("values", []) if len(value_ranges) > 1 else []
        cat_rows = value_ranges[2].get("values", []) if len(value_ranges) > 2 else []
        total_rows = value_ranges[3].get("values", []) if len(value_ranges) > 3 else []
        tax_rows = value_ranges[4].get("values", []) if len(value_ranges) > 4 else []

        formula_resp = self._sheets().values().batchGet(
            spreadsheetId=sid,
            ranges=[f"{q}!K3:K14", f"{q}!F3:F500"],
            valueRenderOption="FORMULA",
        ).execute()
        f_ranges = formula_resp.get("valueRanges", [])
        formula_rows = f_ranges[0].get("values", []) if len(f_ranges) > 0 else []
        tx_formula_rows = f_ranges[1].get("values", []) if len(f_ranges) > 1 else []

        period_label = ""
        if header_rows and len(header_rows[0]) > 3:
            period_label = str(header_rows[0][3]).strip()

        transactions = []
        spent_by_code: dict[int, float] = defaultdict(float)
        for idx, row in enumerate(tx_rows, start=3):
            name = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
            amount = _to_float(row[3] if len(row) > 3 else None, default=0.0)
            code = _to_int(row[2] if len(row) > 2 else None, default=0)
            if not name and amount == 0.0 and code == 0:
                continue
            tx_f_idx = idx - 3
            raw_tx_f = (
                str(tx_formula_rows[tx_f_idx][0]).strip()
                if tx_f_idx < len(tx_formula_rows) and tx_formula_rows[tx_f_idx]
                else ""
            )
            spent_by_code[code] += amount
            transactions.append({
                "row": idx,
                "num": _to_int(row[0] if len(row) > 0 else idx - 2, idx - 2),
                "name": name,
                "code": code,
                "amount": amount,
                "amount_formula": raw_tx_f if raw_tx_f.startswith("=") else "",
                "date": str(row[4]).strip() if len(row) > 4 and row[4] is not None else "",
                "subcategory": str(row[5]).strip() if len(row) > 5 and row[5] is not None else "",
            })

        categories = []
        for idx, row in enumerate(cat_rows, start=3):
            if not row or row[0] in (None, ""):
                continue
            code = _to_int(row[0])
            name = str(row[1]).strip() if len(row) > 1 and row[1] is not None else f"Код {code}"
            budget = _to_float(row[2] if len(row) > 2 else 0.0)
            f_idx = idx - 3
            raw_formula = (
                str(formula_rows[f_idx][0]).strip()
                if f_idx < len(formula_rows) and formula_rows[f_idx]
                else ""
            )
            budget_formula = raw_formula if raw_formula.startswith("=") else ""
            carryover = _to_float(row[3] if len(row) > 3 else 0.0)
            spent = _to_float(row[6]) if len(row) > 6 else round(spent_by_code.get(code, 0.0), 2)
            remaining = _to_float(row[4]) if len(row) > 4 else round(budget + carryover - spent, 2)
            comment = str(row[5]).strip() if len(row) > 5 and row[5] is not None else ""
            categories.append({
                "row": idx,
                "code": code,
                "name": name,
                "budget": budget,
                "budget_formula": budget_formula,
                "carryover": carryover,
                "remaining": remaining,
                "comment": comment,
                "spent": spent,
            })

        # Monthly budget = sum(K3:K14 + L3:L14 carryover); Expenses = sum of all transactions
        total_budget = round(sum(c["budget"] + c["carryover"] for c in categories), 2)
        total_spent = round(sum(t["amount"] for t in transactions), 2)
        total_remaining = round(total_budget - total_spent, 2)

        income_usd = 0.0
        usd_rate = 0.0
        ep = 0.0
        vz = 0.0
        esv = 0.0
        church_tax = 0.0
        total_tax = 0.0
        for row in tax_rows:
            if not row:
                continue
            label = str(row[0]).strip().lower()
            val = _to_float(row[1]) if len(row) > 1 else 0.0
            if "сума" in label:
                income_usd = val
            elif "долар" in label:
                usd_rate = val
            elif label.startswith("єп"):
                ep = val
            elif label.startswith("вз"):
                vz = val
            elif "єсв" in label:
                esv = val
            elif "церква" in label:
                church_tax = val
            elif "загальний" in label:
                total_tax = val

        result = {
            "spreadsheet_id": sid,
            "sheet": sheet_name,
            "period_label": period_label or sheet_name.strip(),
            "totals": {
                "budget": round(total_budget, 2),
                "spent": round(total_spent, 2),
                "remaining": round(total_remaining, 2),
                "tx_count": len(transactions),
            },
            "taxes": {
                "income_usd": income_usd,
                "usd_rate": usd_rate,
                "ep": round(ep, 2),
                "vz": round(vz, 2),
                "esv": round(esv, 2),
                "church_tax": round(church_tax, 2),
                "total_tax": round(total_tax, 2),
            },
            "categories": categories,
            "transactions": transactions,
        }
        self._set_cached(cache_key, result)
        return result

    def _get_demo_period(self, sheet_name: str) -> dict[str, Any]:
        data = DEMO_PERIODS.get(sheet_name) or next(iter(DEMO_PERIODS.values()))
        txs = data["transactions"]
        cats = []
        for idx, c in enumerate(data["categories"], start=3):
            spent = round(sum(t["amount"] for t in txs if t["code"] == c["code"]), 2)
            remaining = round(c["budget"] + c["carryover"] - spent, 2)
            cats.append({**c, "row": idx, "spent": spent, "remaining": remaining})
        total_budget = round(sum(c["budget"] + c["carryover"] for c in cats), 2)
        total_spent = round(sum(c["spent"] for c in cats), 2)
        return {
            "spreadsheet_id": settings.spreadsheet_id,
            "sheet": sheet_name,
            "period_label": data["period_label"],
            "totals": {
                "budget": total_budget,
                "spent": total_spent,
                "remaining": round(total_budget - total_spent, 2),
                "tx_count": len(txs),
            },
            "taxes": data["taxes"],
            "categories": cats,
            "transactions": list(txs),
        }

    def add_transaction(
        self,
        sheet_name: str,
        name: str,
        code: int,
        amount: float | str,
        date: str,
        subcategory: str = "",
        spreadsheet_id: str | None = None,
    ) -> dict[str, Any]:
        sid = self._sid(spreadsheet_id)
        use_comma = True
        if self._live_mode:
            locale = self.list_sheets(sid).get("locale", "uk_UA")
            use_comma = not locale.startswith("en")
        sheet_amt, evaluated_amt = _normalize_budget_input(amount, use_comma_decimal=use_comma)
        if evaluated_amt <= 0:
            raise ValueError("Сума має бути більшою за 0")

        if not self._live_mode:
            data = DEMO_PERIODS.get(sheet_name) or next(iter(DEMO_PERIODS.values()))
            used_rows = {t["row"] for t in data["transactions"]}
            target_row = next(r for r in range(3, 152) if r not in used_rows)
            tx = {
                "row": target_row,
                "num": target_row - 2,
                "name": name,
                "code": code,
                "amount": evaluated_amt,
                "amount_formula": str(sheet_amt) if isinstance(sheet_amt, str) else "",
                "date": date,
                "subcategory": subcategory,
            }
            data["transactions"].append(tx)
            return tx

        q = _quote_sheet(sheet_name)
        resp = self._sheets().values().get(
            spreadsheetId=sid,
            range=f"{q}!C3:F500",
            valueRenderOption="UNFORMATTED_VALUE",
        ).execute()
        rows = resp.get("values", [])
        target_row = None
        for offset in range(498):
            row = rows[offset] if offset < len(rows) else []
            cell_name = row[1] if len(row) > 1 else ""
            cell_amt = row[3] if len(row) > 3 else ""
            if (cell_name is None or str(cell_name).strip() == "") and (cell_amt is None or str(cell_amt).strip() == ""):
                target_row = offset + 3
                break
        if target_row is None:
            raise ValueError(f"No empty transaction rows left in {sheet_name} (rows 3..500 are full).")

        num = target_row - 2
        self._sheets().values().update(
            spreadsheetId=sid,
            range=f"{q}!C{target_row}:H{target_row}",
            valueInputOption="USER_ENTERED",
            body={"values": [[num, name, code, sheet_amt, date, subcategory]]},
        ).execute()
        self.invalidate_cache(f"{sid}:period:{sheet_name}")
        self._sync_summary_async(sid)
        return {
            "row": target_row,
            "num": num,
            "name": name,
            "code": code,
            "amount": evaluated_amt,
            "amount_formula": str(sheet_amt) if isinstance(sheet_amt, str) else "",
            "date": date,
            "subcategory": subcategory,
        }

    def update_transaction(
        self,
        sheet_name: str,
        row: int,
        name: str,
        code: int,
        amount: float | str,
        date: str,
        subcategory: str = "",
        spreadsheet_id: str | None = None,
    ) -> dict[str, Any]:
        sid = self._sid(spreadsheet_id)
        if row < 3 or row > 500:
            raise ValueError("Row must be between 3 and 500.")

        use_comma = True
        if self._live_mode:
            locale = self.list_sheets(sid).get("locale", "uk_UA")
            use_comma = not locale.startswith("en")
        sheet_amt, evaluated_amt = _normalize_budget_input(amount, use_comma_decimal=use_comma)
        if evaluated_amt <= 0:
            raise ValueError("Сума має бути більшою за 0")

        if not self._live_mode:
            data = DEMO_PERIODS.get(sheet_name) or next(iter(DEMO_PERIODS.values()))
            for tx in data["transactions"]:
                if tx["row"] == row:
                    tx.update({
                        "name": name,
                        "code": code,
                        "amount": evaluated_amt,
                        "amount_formula": str(sheet_amt) if isinstance(sheet_amt, str) else "",
                        "date": date,
                        "subcategory": subcategory,
                    })
                    return tx
            raise ValueError(f"Row {row} not found.")

        q = _quote_sheet(sheet_name)
        self._sheets().values().update(
            spreadsheetId=sid,
            range=f"{q}!D{row}:H{row}",
            valueInputOption="USER_ENTERED",
            body={"values": [[name, code, sheet_amt, date, subcategory]]},
        ).execute()
        self.invalidate_cache(f"{sid}:period:{sheet_name}")
        self._sync_summary_async(sid)
        return {
            "row": row,
            "num": row - 2,
            "name": name,
            "code": code,
            "amount": evaluated_amt,
            "amount_formula": str(sheet_amt) if isinstance(sheet_amt, str) else "",
            "date": date,
            "subcategory": subcategory,
        }

    def delete_transaction(self, sheet_name: str, row: int, spreadsheet_id: str | None = None) -> None:
        sid = self._sid(spreadsheet_id)
        if row < 3 or row > 500:
            raise ValueError("Row must be between 3 and 500.")

        if not self._live_mode:
            data = DEMO_PERIODS.get(sheet_name) or next(iter(DEMO_PERIODS.values()))
            data["transactions"] = [t for t in data["transactions"] if t["row"] != row]
            return

        q = _quote_sheet(sheet_name)
        self._sheets().values().clear(
            spreadsheetId=sid,
            range=f"{q}!D{row}:H{row}",
            body={},
        ).execute()
        self.invalidate_cache(f"{sid}:period:{sheet_name}")
        self._sync_summary_async(sid)

    def update_category_budget(
        self,
        sheet_name: str,
        row: int,
        budget: float | str,
        carryover: float | str | None = None,
        comment: str | None = None,
        spreadsheet_id: str | None = None,
    ) -> None:
        sid = self._sid(spreadsheet_id)
        if row < 3 or row > 14:
            raise ValueError("Category row must be between 3 and 14.")

        use_comma = True
        if self._live_mode:
            locale = self.list_sheets(sid).get("locale", "uk_UA")
            use_comma = not locale.startswith("en")

        sheet_val, evaluated = _normalize_budget_input(budget, use_comma_decimal=use_comma)
        carry_sheet_val, carry_eval = (
            _normalize_budget_input(carryover, use_comma_decimal=use_comma, allow_negative=True)
            if carryover is not None and str(carryover).strip() != ""
            else (None, None)
        )

        if not self._live_mode:
            data = DEMO_PERIODS.get(sheet_name) or next(iter(DEMO_PERIODS.values()))
            idx = row - 3
            if 0 <= idx < len(data["categories"]):
                data["categories"][idx]["budget"] = evaluated
                data["categories"][idx]["budget_formula"] = str(sheet_val) if isinstance(sheet_val, str) else ""
                if carry_eval is not None:
                    data["categories"][idx]["carryover"] = carry_eval
                if comment is not None:
                    data["categories"][idx]["comment"] = comment.strip()
            return

        q = _quote_sheet(sheet_name)
        updates = [{"range": f"{q}!K{row}", "values": [[sheet_val]]}]
        if carry_sheet_val is not None:
            updates.append({"range": f"{q}!L{row}", "values": [[carry_sheet_val]]})
        if comment is not None:
            updates.append({"range": f"{q}!N{row}", "values": [[comment.strip()]]})

        self._sheets().values().batchUpdate(
            spreadsheetId=sid,
            body={"valueInputOption": "USER_ENTERED", "data": updates},
        ).execute()
        self.invalidate_cache(f"{sid}:period:{sheet_name}")
        self._sync_summary_async(sid)

    def update_taxes(
        self,
        sheet_name: str,
        income_usd: float,
        usd_rate: float,
        esv: float,
        church_tax: float,
        spreadsheet_id: str | None = None,
    ) -> None:
        sid = self._sid(spreadsheet_id)
        if not self._live_mode:
            data = DEMO_PERIODS.get(sheet_name) or next(iter(DEMO_PERIODS.values()))
            ep = round(income_usd * usd_rate * 0.05, 2)
            vz = round(income_usd * usd_rate * 0.01, 2)
            data["taxes"] = {
                "income_usd": income_usd,
                "usd_rate": usd_rate,
                "ep": ep,
                "vz": vz,
                "esv": esv,
                "church_tax": church_tax,
                "total_tax": round(ep + vz + esv + church_tax, 2),
            }
            return

        q = _quote_sheet(sheet_name)
        resp = self._sheets().values().get(
            spreadsheetId=sid,
            range=f"{q}!J19:J28",
            valueRenderOption="UNFORMATTED_VALUE",
        ).execute()
        updates = []
        for offset, row in enumerate(resp.get("values", [])):
            if not row:
                continue
            r_num = 19 + offset
            lbl = str(row[0]).strip().lower()
            if "сума" in lbl:
                updates.append({"range": f"{q}!K{r_num}", "values": [[income_usd]]})
            elif "долар" in lbl:
                updates.append({"range": f"{q}!K{r_num}", "values": [[usd_rate]]})
            elif "єсв" in lbl:
                updates.append({"range": f"{q}!K{r_num}", "values": [[esv]]})
            elif "церква" in lbl:
                updates.append({"range": f"{q}!K{r_num}", "values": [[church_tax]]})

        if not updates:
            raise ValueError(f"Tax block (Сума / Долар НБУ) not found in {sheet_name}!J19:J28")

        self._sheets().values().batchUpdate(
            spreadsheetId=sid,
            body={"valueInputOption": "USER_ENTERED", "data": updates},
        ).execute()
        self.invalidate_cache(f"{sid}:period:{sheet_name}")
        self._sync_summary_async(sid)

    def create_period_sheet(
        self,
        new_title: str,
        period_label: str,
        template_sheet: str | None = None,
        copy_carryover: bool = False,
        spreadsheet_id: str | None = None,
    ) -> str:
        sid = self._sid(spreadsheet_id)
        new_title = new_title.strip()
        if not PERIOD_SHEET_RE.match(new_title):
            raise ValueError("Назва аркуша має бути у форматі DD.MM.YY (напр. 15.12.26)")

        if not self._live_mode:
            DEMO_PERIODS[new_title] = {
                "period_label": period_label.strip() or new_title,
                "categories": [dict(c) for c in next(iter(DEMO_PERIODS.values()))["categories"]],
                "transactions": [],
                "taxes": {"income_usd": 0.0, "usd_rate": 0.0, "ep": 0.0, "vz": 0.0, "esv": 0.0, "church_tax": 0.0, "total_tax": 0.0},
            }
            return new_title

        meta = self._sheets().get(
            spreadsheetId=sid,
            fields="sheets.properties(sheetId,title)",
        ).execute()
        sheet_map = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}
        if new_title in sheet_map:
            raise ValueError(f"Аркуш '{new_title}' вже існує")

        if not template_sheet:
            periods = [t for t in sheet_map if PERIOD_SHEET_RE.match(t)]
            if not periods:
                raise ValueError("Не знайдено жодного шаблонного аркуша періоду")
            template_sheet = periods[0]

        if template_sheet not in sheet_map:
            raise ValueError(f"Шаблонний аркуш '{template_sheet}' не знайдено")

        prev_data = self.get_period(template_sheet, sid) if copy_carryover else None
        insert_idx = 1 if any(t.strip().startswith(SUMMARY_PREFIX) for t in sheet_map) else 0

        self._sheets().batchUpdate(
            spreadsheetId=sid,
            body={
                "requests": [
                    {
                        "duplicateSheet": {
                            "sourceSheetId": sheet_map[template_sheet],
                            "insertSheetIndex": insert_idx,
                            "newSheetName": new_title,
                        }
                    }
                ]
            },
        ).execute()

        q_new = _quote_sheet(new_title)
        self._sheets().values().batchClear(
            spreadsheetId=sid,
            body={"ranges": [f"{q_new}!D3:H500", f"{q_new}!L3:L14"]},
        ).execute()

        updates = [
            {"range": f"{q_new}!F1", "values": [[period_label.strip() or new_title]]},
        ]
        if copy_carryover and prev_data:
            carry_vals = [[round(c["remaining"], 2)] for c in prev_data["categories"]]
            if carry_vals:
                updates.append({"range": f"{q_new}!L3:L{2 + len(carry_vals)}", "values": carry_vals})

        # Fetch fresh NBU USD rate for the new period sheet
        try:
            nbu = fetch_nbu_usd_rate()
            tax_lbls = self._sheets().values().get(
                spreadsheetId=sid,
                range=f"{q_new}!J19:J28",
                valueRenderOption="UNFORMATTED_VALUE",
            ).execute()
            for offset, row in enumerate(tax_lbls.get("values", [])):
                if row and "долар" in str(row[0]).lower():
                    updates.append({"range": f"{q_new}!K{19 + offset}", "values": [[nbu["rate"]]]})
                    break
        except Exception:  # noqa: BLE001
            pass

        self._sheets().values().batchUpdate(
            spreadsheetId=sid,
            body={"valueInputOption": "USER_ENTERED", "data": updates},
        ).execute()

        self.invalidate_cache(f"{sid}:")
        self.sync_summary(sid)
        return new_title

    def add_spreadsheet(self, year: str, label: str, url_or_id: str) -> list[dict[str, str]]:
        raw = url_or_id.strip()
        m = re.search(r"/spreadsheets/d/([a-zA-Z0-9_-]+)", raw)
        sid = m.group(1) if m else raw
        if not re.fullmatch(r"[a-zA-Z0-9_-]{20,80}", sid):
            raise ValueError("Некоректне посилання або Spreadsheet ID")

        if self._live_mode:
            # Verify service account can read the spreadsheet
            meta = self.list_sheets(sid)
            if not label.strip():
                label = meta.get("title", year)

        return save_custom_spreadsheet({
            "year": year.strip(),
            "label": label.strip() or year.strip(),
            "id": sid,
        })

    def search_transactions(self, query: str) -> dict[str, Any]:
        """Search transactions by keyword across all configured spreadsheets."""
        q_lower = query.strip().lower()
        if len(q_lower) < 2:
            raise ValueError("Введіть щонайменше 2 символи для пошуку")

        if not self._live_mode:
            matches = []
            for p_name, p_data in DEMO_PERIODS.items():
                for t in p_data.get("transactions", []):
                    if q_lower in (t.get("name") or "").lower() or q_lower in (t.get("subcategory") or "").lower():
                        matches.append({"year": "2026", "sheet": p_name, **t})
            total = round(sum(m["amount"] for m in matches), 2)
            return {"query": query, "count": len(matches), "total": total, "results": matches}

        matches = []
        for sp in load_spreadsheets():
            sid = sp["id"]
            cache_key = f"{sid}:all_tx_search"
            all_tx = self._get_cached(cache_key)
            if all_tx is None:
                periods = self.list_sheets(sid).get("periods", [])
                if not periods:
                    all_tx = []
                else:
                    ranges = [f"{_quote_sheet(p)}!D3:H500" for p in periods]
                    resp = self._sheets().values().batchGet(
                        spreadsheetId=sid,
                        ranges=ranges,
                        valueRenderOption="UNFORMATTED_VALUE",
                        dateTimeRenderOption="FORMATTED_STRING",
                    ).execute()
                    all_tx = []
                    for p_name, vr in zip(periods, resp.get("valueRanges", [])):
                        for row in vr.get("values", []):
                            name = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
                            amt = _to_float(row[2] if len(row) > 2 else None, 0.0)
                            if not name and amt == 0.0:
                                continue
                            all_tx.append({
                                "year": sp["year"],
                                "sheet": p_name.strip(),
                                "name": name,
                                "code": _to_int(row[1] if len(row) > 1 else 0, 0),
                                "amount": amt,
                                "date": str(row[3]).strip() if len(row) > 3 and row[3] is not None else "",
                                "subcategory": str(row[4]).strip() if len(row) > 4 and row[4] is not None else "",
                            })
                    self._set_cached(cache_key, all_tx)

            for t in all_tx:
                if q_lower in t["name"].lower() or q_lower in t["subcategory"].lower():
                    matches.append(t)

        total = round(sum(m["amount"] for m in matches), 2)
        return {"query": query, "count": len(matches), "total": total, "results": matches[:200]}

    def get_category_trend(self, code: int, spreadsheet_id: str | None = None) -> dict[str, Any]:
        """Return monthly spending for a single category code across all periods in a spreadsheet."""
        sid = self._sid(spreadsheet_id)
        if not self._live_mode:
            p = self._get_demo_period("15.11.26")
            cat = next((c for c in p["categories"] if c["code"] == code), None)
            return {
                "code": code,
                "name": cat["name"] if cat else f"Код {code}",
                "points": [{"period": "15.11.26", "budget": cat["budget"] if cat else 0, "spent": cat["spent"] if cat else 0}],
            }

        cache_key = f"{sid}:cat_trend:{code}"
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        meta = self.list_sheets(sid)
        periods_desc = meta.get("periods", [])
        if all(PERIOD_SHEET_RE.match(p) and PERIOD_SHEET_RE.match(p).group(3) for p in periods_desc):
            periods = sorted(periods_desc, key=_period_sort_key)
        else:
            periods = list(reversed(periods_desc))

        cat_name = f"Код {code}"
        points = []
        for p_name in periods:
            p_data = self.get_period(p_name, sid)
            cat = next((c for c in p_data["categories"] if c["code"] == code), None)
            if cat:
                cat_name = cat["name"]
                points.append({
                    "period": p_name.strip(),
                    "budget": round(cat["budget"], 2),
                    "spent": round(cat["spent"], 2),
                })
        result = {"code": code, "name": cat_name, "points": points}
        self._set_cached(cache_key, result)
        return result

    def _ensure_qr_sheet(self, sid: str) -> None:
        meta = self.list_sheets(sid)
        if QR_SHEET_NAME in meta.get("all_sheets", []):
            return
        self._sheets().batchUpdate(
            spreadsheetId=sid,
            body={"requests": [{"addSheet": {"properties": {"title": QR_SHEET_NAME}}}]},
        ).execute()
        q_qr = _quote_sheet(QR_SHEET_NAME)
        seed = DEMO_QR_RECORDS[0]
        seed_url = build_nbu_qr_url(
            legal_name=seed["legal_name"],
            iban=seed["iban"],
            tax_id=seed["tax_id"],
            amount=seed["amount"],
            fixed_amount=seed["fixed_amount"],
            purpose=seed["purpose"],
            public_name=seed["public_name"],
        )
        rows = [
            [
                "Публічна назва",
                "Юридична назва / ФОП",
                "ЄДРПОУ/РНОКПП",
                "IBAN",
                "Тип суми",
                "Сума",
                "Призначення платежу",
                "Посилання NBU QR",
                "Створено",
            ],
            [
                seed["public_name"],
                seed["legal_name"],
                seed["tax_id"],
                seed["iban"],
                "Фіксована сума",
                seed["amount"],
                seed["purpose"],
                seed_url,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ],
        ]
        self._sheets().values().update(
            spreadsheetId=sid,
            range=f"{q_qr}!A1:I2",
            valueInputOption="USER_ENTERED",
            body={"values": rows},
        ).execute()
        self.invalidate_cache(f"{sid}:meta")

    def get_qr_records(self, spreadsheet_id: str | None = None) -> list[dict[str, Any]]:
        sid = self._sid(spreadsheet_id)
        if not self._live_mode:
            out = []
            for r in DEMO_QR_RECORDS:
                url = r["url"] or build_nbu_qr_url(
                    r["legal_name"], r["iban"], r["tax_id"], r["amount"], r["fixed_amount"], r["purpose"], r["public_name"]
                )
                out.append({**r, "url": url})
            return out

        cache_key = f"{sid}:qr_records"
        cached = self._get_cached(cache_key)
        if cached is not None:
            return cached

        self._ensure_qr_sheet(sid)
        q_qr = _quote_sheet(QR_SHEET_NAME)
        resp = self._sheets().values().get(
            spreadsheetId=sid,
            range=f"{q_qr}!A2:I200",
            valueRenderOption="UNFORMATTED_VALUE",
        ).execute()
        records = []
        for idx, row in enumerate(resp.get("values", []), start=2):
            legal_name = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
            iban = str(row[3]).strip() if len(row) > 3 and row[3] is not None else ""
            if not legal_name and not iban:
                continue
            public_name = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
            tax_id = str(row[2]).strip() if len(row) > 2 and row[2] is not None else ""
            amt_type = str(row[4]).strip() if len(row) > 4 and row[4] is not None else "Фіксована сума"
            fixed_amount = "платник" not in amt_type.lower()
            amount = _to_float(row[5] if len(row) > 5 else 0.0, 0.0)
            purpose = str(row[6]).strip() if len(row) > 6 and row[6] is not None else ""
            url = str(row[7]).strip() if len(row) > 7 and row[7] is not None else ""
            if not url:
                url = build_nbu_qr_url(legal_name, iban, tax_id, amount, fixed_amount, purpose, public_name)
            created_at = str(row[8]).strip() if len(row) > 8 and row[8] is not None else ""
            records.append({
                "row": idx,
                "public_name": public_name,
                "legal_name": legal_name,
                "tax_id": tax_id,
                "iban": iban,
                "fixed_amount": fixed_amount,
                "amount": amount,
                "purpose": purpose,
                "url": url,
                "created_at": created_at,
            })
        self._set_cached(cache_key, records)
        return records

    def save_qr_record(
        self,
        legal_name: str,
        iban: str,
        tax_id: str,
        amount: float,
        fixed_amount: bool,
        purpose: str,
        public_name: str = "",
        spreadsheet_id: str | None = None,
    ) -> dict[str, Any]:
        sid = self._sid(spreadsheet_id)
        url = build_nbu_qr_url(legal_name, iban, tax_id, amount, fixed_amount, purpose, public_name)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

        if not self._live_mode:
            new_row = max((r["row"] for r in DEMO_QR_RECORDS), default=1) + 1
            rec = {
                "row": new_row,
                "public_name": public_name,
                "legal_name": legal_name,
                "tax_id": tax_id,
                "iban": iban.strip().upper(),
                "fixed_amount": fixed_amount,
                "amount": round(amount, 2) if fixed_amount else 0.0,
                "purpose": purpose,
                "url": url,
                "created_at": now_str,
            }
            DEMO_QR_RECORDS.append(rec)
            return rec

        self._ensure_qr_sheet(sid)
        q_qr = _quote_sheet(QR_SHEET_NAME)
        amt_label = "Фіксована сума" if fixed_amount else "Суму вводить платник"
        amt_val = round(amount, 2) if fixed_amount else 0
        self._sheets().values().append(
            spreadsheetId=sid,
            range=f"{q_qr}!A1:I1",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={
                "values": [[
                    public_name.strip(),
                    legal_name.strip(),
                    tax_id.strip(),
                    iban.strip().replace(" ", "").upper(),
                    amt_label,
                    amt_val,
                    purpose.strip(),
                    url,
                    now_str,
                ]]
            },
        ).execute()
        self.invalidate_cache(f"{sid}:qr_records")
        return {
            "public_name": public_name.strip(),
            "legal_name": legal_name.strip(),
            "tax_id": tax_id.strip(),
            "iban": iban.strip().replace(" ", "").upper(),
            "fixed_amount": fixed_amount,
            "amount": amt_val,
            "purpose": purpose.strip(),
            "url": url,
            "created_at": now_str,
        }

    def delete_qr_record(self, row: int, spreadsheet_id: str | None = None) -> None:
        sid = self._sid(spreadsheet_id)
        if row < 2 or row > 200:
            raise ValueError("Row must be between 2 and 200.")
        if not self._live_mode:
            DEMO_QR_RECORDS[:] = [r for r in DEMO_QR_RECORDS if r["row"] != row]
            return
        q_qr = _quote_sheet(QR_SHEET_NAME)
        self._sheets().values().clear(
            spreadsheetId=sid,
            range=f"{q_qr}!A{row}:I{row}",
            body={},
        ).execute()
        self.invalidate_cache(f"{sid}:qr_records")


db = SheetsDB()
