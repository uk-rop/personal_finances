"""FastAPI backend for the Personal Finances Google Sheets Dashboard."""

import base64
import hashlib
import hmac
import secrets
import time
from collections import defaultdict
from pathlib import Path
from threading import Lock

import pyotp
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import settings
from app.sheets_client import build_nbu_qr_payload, build_nbu_qr_url, db, fetch_nbu_usd_rate, render_qr_svg

STATIC_DIR = Path(__file__).parent / "static"
SESSION_COOKIE = "pf_session"
SESSION_TTL_SECONDS = 30 * 24 * 3600
_LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)
_LOGIN_LOCK = Lock()
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 60

app = FastAPI(title="Personal Finances · Google Sheets DB", version="1.3.0")


def _sign_session(exp: int) -> str:
    secret = (settings.session_secret or settings.totp_secret).encode("utf-8")
    msg = str(exp).encode("utf-8")
    sig = hmac.new(secret, msg, hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def _verify_session(token: str) -> bool:
    if not token or "." not in token:
        return False
    exp_str, _, sig = token.partition(".")
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    expected = _sign_session(exp)
    return secrets.compare_digest(token, expected)


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if path in ("/api/health", "/login", "/api/auth/login", "/api/auth/logout", "/manifest.json", "/sw.js") or path.startswith("/static/"):
        return await call_next(request)

    if settings.totp_secret:
        token = request.cookies.get(SESSION_COOKIE, "")
        if not _verify_session(token):
            if path.startswith("/api/"):
                return JSONResponse(status_code=401, content={"detail": "Authentication required"})
            return RedirectResponse(url="/login", status_code=302)

    if settings.app_username and settings.app_password:
        auth = request.headers.get("Authorization", "")
        ok = False
        if auth.startswith("Basic "):
            try:
                decoded = base64.b64decode(auth[6:]).decode("utf-8")
                user, _, pwd = decoded.partition(":")
                ok = secrets.compare_digest(user, settings.app_username) and secrets.compare_digest(
                    pwd, settings.app_password
                )
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            return Response(
                status_code=401,
                headers={"WWW-Authenticate": 'Basic realm="Personal Finances"'},
                content="Unauthorized",
            )
    return await call_next(request)


class TotpLoginIn(BaseModel):
    code: str = Field(..., min_length=6, max_length=8)


@app.get("/login")
def login_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/manifest.json")
def manifest() -> FileResponse:
    return FileResponse(STATIC_DIR / "manifest.json", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker() -> FileResponse:
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript")


@app.post("/api/auth/login")
def auth_login(payload: TotpLoginIn, request: Request) -> JSONResponse:
    if not settings.totp_secret:
        return JSONResponse({"ok": True})

    client_ip = (
        request.headers.get("cf-connecting-ip")
        or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    now = time.time()
    with _LOGIN_LOCK:
        recent = [ts for ts in _LOGIN_ATTEMPTS[client_ip] if now - ts < LOGIN_WINDOW_SECONDS]
        _LOGIN_ATTEMPTS[client_ip] = recent
        if len(recent) >= LOGIN_MAX_ATTEMPTS:
            raise HTTPException(status_code=429, detail="Забагато спроб. Зачекайте 1 хвилину.")

    totp = pyotp.TOTP(settings.totp_secret)
    if not totp.verify(payload.code.strip(), valid_window=1):
        with _LOGIN_LOCK:
            _LOGIN_ATTEMPTS[client_ip].append(now)
        raise HTTPException(status_code=401, detail="Невірний 6-значний код")

    with _LOGIN_LOCK:
        _LOGIN_ATTEMPTS.pop(client_ip, None)

    exp = int(now) + SESSION_TTL_SECONDS
    resp = JSONResponse({"ok": True})
    is_https = request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https"
    resp.set_cookie(
        key=SESSION_COOKIE,
        value=_sign_session(exp),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
    )
    return resp


@app.post("/api/auth/logout")
def auth_logout() -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SESSION_COOKIE)
    return resp


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class TransactionIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    code: int = Field(..., ge=0, le=20)
    amount: float | str
    date: str = Field(..., min_length=4, max_length=32)
    subcategory: str = Field(default="", max_length=300)


class BudgetUpdateIn(BaseModel):
    budget: float | str
    carryover: float | str | None = None
    comment: str | None = None


class TaxesUpdateIn(BaseModel):
    income_usd: float = Field(..., ge=0)
    usd_rate: float = Field(..., ge=0)
    esv: float = Field(..., ge=0)
    church_tax: float = Field(..., ge=0)


class NewPeriodIn(BaseModel):
    new_title: str = Field(..., min_length=4, max_length=20)
    period_label: str = Field(default="", max_length=40)
    template_sheet: str | None = Field(default=None)
    copy_carryover: bool = Field(default=False)


class NewSpreadsheetIn(BaseModel):
    year: str = Field(..., min_length=2, max_length=20)
    label: str = Field(default="", max_length=80)
    url_or_id: str = Field(..., min_length=10, max_length=300)


class QrPaymentIn(BaseModel):
    public_name: str = Field(default="", max_length=150)
    legal_name: str = Field(..., min_length=1, max_length=200)
    tax_id: str = Field(..., min_length=5, max_length=20)
    iban: str = Field(..., min_length=15, max_length=40)
    fixed_amount: bool = Field(default=True)
    amount: float = Field(default=0.0, ge=0)
    purpose: str = Field(default="", max_length=420)
    qr_format: str = Field(default="url")
    save: bool = Field(default=False)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, **db.status}


@app.get("/api/spreadsheets")
def get_spreadsheets() -> dict:
    return {"spreadsheets": db.list_spreadsheets()}


@app.post("/api/spreadsheets", status_code=201)
def add_spreadsheet(payload: NewSpreadsheetIn) -> dict:
    try:
        items = db.add_spreadsheet(
            year=payload.year,
            label=payload.label,
            url_or_id=payload.url_or_id,
        )
        return {"ok": True, "spreadsheets": items}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/sheets")
def get_sheets(spreadsheet_id: str | None = Query(default=None)) -> dict:
    try:
        return db.list_sheets(spreadsheet_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/subcategories")
def get_subcategories(spreadsheet_id: str | None = Query(default=None)) -> dict:
    try:
        return db.get_subcategories(spreadsheet_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/nbu-rate")
def get_nbu_rate(date: str | None = Query(default=None)) -> dict:
    try:
        return fetch_nbu_usd_rate(date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/search")
def search_all_years(q: str = Query(..., min_length=2, max_length=100)) -> dict:
    try:
        return db.search_transactions(q)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/analytics/category-trend")
def get_category_trend(
    code: int = Query(..., ge=1, le=20),
    spreadsheet_id: str | None = Query(default=None),
) -> dict:
    try:
        return db.get_category_trend(code, spreadsheet_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/qr")
def list_qr_records(spreadsheet_id: str | None = Query(default=None)) -> dict:
    try:
        return {"records": db.get_qr_records(spreadsheet_id)}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/qr/generate")
def generate_qr(payload: QrPaymentIn, spreadsheet_id: str | None = Query(default=None)) -> dict:
    try:
        url = build_nbu_qr_url(
            legal_name=payload.legal_name,
            iban=payload.iban,
            tax_id=payload.tax_id,
            amount=payload.amount,
            fixed_amount=payload.fixed_amount,
            purpose=payload.purpose,
            public_name=payload.public_name,
        )
        qr_data = (
            build_nbu_qr_payload(
                legal_name=payload.legal_name,
                iban=payload.iban,
                tax_id=payload.tax_id,
                amount=payload.amount,
                fixed_amount=payload.fixed_amount,
                purpose=payload.purpose,
                public_name=payload.public_name,
                version="001",
            )
            if payload.qr_format == "bcd"
            else url
        )
        svg = render_qr_svg(qr_data)
        record = None
        if payload.save:
            record = db.save_qr_record(
                legal_name=payload.legal_name,
                iban=payload.iban,
                tax_id=payload.tax_id,
                amount=payload.amount,
                fixed_amount=payload.fixed_amount,
                purpose=payload.purpose,
                public_name=payload.public_name,
                spreadsheet_id=spreadsheet_id,
            )
        return {"ok": True, "url": url, "svg": svg, "record": record}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.delete("/api/qr/{row}")
def delete_qr_record(row: int, spreadsheet_id: str | None = Query(default=None)) -> dict:
    try:
        db.delete_qr_record(row, spreadsheet_id)
        return {"ok": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/summary")
def get_summary(spreadsheet_id: str | None = Query(default=None)) -> dict:
    try:
        return db.get_summary(spreadsheet_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/analytics/all-years")
def get_all_years_analytics() -> dict:
    try:
        return db.get_all_years_analytics()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/summary/sync")
def sync_summary(spreadsheet_id: str | None = Query(default=None)) -> dict:
    try:
        sheet = db.sync_summary(spreadsheet_id)
        return {"ok": True, "summary_sheet": sheet}
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/periods/{sheet_name}")
def get_period(sheet_name: str, spreadsheet_id: str | None = Query(default=None)) -> dict:
    try:
        return db.get_period(sheet_name, spreadsheet_id)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/periods/{sheet_name}/transactions", status_code=201)
def add_transaction(
    sheet_name: str,
    payload: TransactionIn,
    spreadsheet_id: str | None = Query(default=None),
) -> dict:
    try:
        tx = db.add_transaction(
            sheet_name=sheet_name,
            name=payload.name.strip(),
            code=payload.code,
            amount=payload.amount,
            date=payload.date.strip(),
            subcategory=payload.subcategory.strip(),
            spreadsheet_id=spreadsheet_id,
        )
        return {"ok": True, "transaction": tx}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.put("/api/periods/{sheet_name}/transactions/{row}")
def update_transaction(
    sheet_name: str,
    row: int,
    payload: TransactionIn,
    spreadsheet_id: str | None = Query(default=None),
) -> dict:
    try:
        tx = db.update_transaction(
            sheet_name=sheet_name,
            row=row,
            name=payload.name.strip(),
            code=payload.code,
            amount=payload.amount,
            date=payload.date.strip(),
            subcategory=payload.subcategory.strip(),
            spreadsheet_id=spreadsheet_id,
        )
        return {"ok": True, "transaction": tx}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.delete("/api/periods/{sheet_name}/transactions/{row}")
def delete_transaction(
    sheet_name: str,
    row: int,
    spreadsheet_id: str | None = Query(default=None),
) -> dict:
    try:
        db.delete_transaction(sheet_name=sheet_name, row=row, spreadsheet_id=spreadsheet_id)
        return {"ok": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.patch("/api/periods/{sheet_name}/categories/{row}")
def update_category_budget(
    sheet_name: str,
    row: int,
    payload: BudgetUpdateIn,
    spreadsheet_id: str | None = Query(default=None),
) -> dict:
    try:
        db.update_category_budget(
            sheet_name=sheet_name,
            row=row,
            budget=payload.budget,
            carryover=payload.carryover,
            comment=payload.comment,
            spreadsheet_id=spreadsheet_id,
        )
        return {"ok": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.patch("/api/periods/{sheet_name}/taxes")
def update_taxes(
    sheet_name: str,
    payload: TaxesUpdateIn,
    spreadsheet_id: str | None = Query(default=None),
) -> dict:
    try:
        db.update_taxes(
            sheet_name=sheet_name,
            income_usd=payload.income_usd,
            usd_rate=payload.usd_rate,
            esv=payload.esv,
            church_tax=payload.church_tax,
            spreadsheet_id=spreadsheet_id,
        )
        return {"ok": True}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/periods", status_code=201)
def create_period_sheet(
    payload: NewPeriodIn,
    spreadsheet_id: str | None = Query(default=None),
) -> dict:
    try:
        created = db.create_period_sheet(
            new_title=payload.new_title,
            period_label=payload.period_label,
            template_sheet=payload.template_sheet,
            copy_carryover=payload.copy_carryover,
            spreadsheet_id=spreadsheet_id,
        )
        return {"ok": True, "sheet": created}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/cache/refresh")
def refresh_cache() -> dict:
    db.invalidate_cache()
    return {"ok": True}
