
import hashlib
import json
import secrets
from datetime import datetime

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from database.database import Base, engine, get_db
from database import models


Base.metadata.create_all(bind=engine)


def migrate_existing_database():
    with engine.begin() as connection:
        columns = {column[1] for column in connection.execute(text("PRAGMA table_info(applications)")).fetchall()}
        additions = {
            "owner_id": "INTEGER",
            "credit_score": "INTEGER DEFAULT 650",
            "employment_months": "INTEGER DEFAULT 12",
            "dependents": "INTEGER DEFAULT 0",
            "monthly_liabilities": "FLOAT DEFAULT 0",
            "missed_payments": "INTEGER DEFAULT 0",
            "prior_defaults": "INTEGER DEFAULT 0",
            "loan_purpose": "VARCHAR DEFAULT 'Personal'",
            "home_ownership": "VARCHAR DEFAULT 'Rent'",
            "debt_to_income": "FLOAT DEFAULT 0",
            "risk_grade": "VARCHAR DEFAULT 'Unknown'",
            "decision_reasons": "TEXT DEFAULT '[]'",
            "monthly_payment": "FLOAT DEFAULT 0",
        }
        for name, definition in additions.items():
            if name not in columns:
                connection.execute(text(f"ALTER TABLE applications ADD COLUMN {name} {definition}"))


migrate_existing_database()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 390000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, password_hash: str) -> bool:
    try:
        algorithm, salt, expected = password_hash.split("$", 2)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 390000).hex()
        return secrets.compare_digest(actual, expected)
    except ValueError:
        return False


def seed_admin():
    db = next(get_db())
    try:
        if not db.query(models.User).filter(models.User.email == "admin@credit.local").first():
            db.add(models.User(
                full_name="System Administrator",
                email="admin@credit.local",
                password_hash=hash_password("Admin@123"),
                role="admin",
            ))
            db.commit()
    finally:
        db.close()


seed_admin()

app = FastAPI(
    title="Loan & Credit Card Approval Prediction API",
    description="A complete loan eligibility and credit application management API",
    version="2.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ApplicationCreate(BaseModel):
    applicant_name: str = Field(min_length=2, max_length=100)
    age: int = Field(ge=18, le=100)
    gender: str = Field(min_length=1, max_length=20)
    marital_status: str = Field(min_length=1, max_length=30)
    education: str = Field(min_length=1, max_length=50)
    employment_status: str = Field(min_length=1, max_length=50)
    applicant_income: float = Field(gt=0)
    loan_amount: float = Field(gt=0)
    loan_term: int = Field(ge=1, le=360)
    credit_history: float = Field(ge=0, le=1)
    existing_liabilities: float = Field(ge=0)
    account_balance: float = Field(ge=0)
    credit_score: int = Field(default=650, ge=300, le=850)
    employment_months: int = Field(default=12, ge=0, le=600)
    dependents: int = Field(default=0, ge=0, le=20)
    monthly_liabilities: float = Field(default=0, ge=0)
    missed_payments: int = Field(default=0, ge=0, le=24)
    prior_defaults: int = Field(default=0, ge=0, le=10)
    loan_purpose: str = Field(default="Personal", min_length=1, max_length=50)
    home_ownership: str = Field(default="Rent", min_length=1, max_length=30)


class ApplicationRead(ApplicationCreate):
    id: int
    prediction: str
    approval_probability: float
    debt_to_income: float
    risk_grade: str
    decision_reasons: list[str]
    monthly_payment: float
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @field_validator("decision_reasons", mode="before")
    @classmethod
    def parse_decision_reasons(cls, value):
        if isinstance(value, list):
            return value
        if not value:
            return []
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else [str(parsed)]
        except (json.JSONDecodeError, TypeError):
            return [str(value)]


def calculate_decision(application: ApplicationCreate) -> tuple[str, float, float, str, list[str], float]:
    monthly_income = application.applicant_income / 12
    monthly_payment = application.loan_amount / application.loan_term
    monthly_liabilities = application.monthly_liabilities + application.existing_liabilities
    debt_to_income = (monthly_liabilities + monthly_payment) / max(monthly_income, 1)

    score = 0.15
    reasons = []

    if application.credit_score >= 740:
        score += 0.22
        reasons.append("Strong credit score")
    elif application.credit_score >= 670:
        score += 0.16
        reasons.append("Good credit score")
    elif application.credit_score >= 580:
        score += 0.07
        reasons.append("Credit score requires review")
    else:
        reasons.append("Credit score is below the preferred threshold")

    if debt_to_income <= 0.36:
        score += 0.22
        reasons.append("Debt-to-income ratio is healthy")
    elif debt_to_income <= 0.50:
        score += 0.11
        reasons.append("Debt-to-income ratio is elevated")
    else:
        reasons.append("Debt-to-income ratio exceeds 50%")

    if application.credit_history >= 0.8:
        score += 0.12
        reasons.append("Positive credit history")
    elif application.credit_history >= 0.5:
        score += 0.05
        reasons.append("Limited or mixed credit history")
    else:
        reasons.append("Poor or insufficient credit history")

    balance_months = application.account_balance / max(monthly_payment + monthly_liabilities, 1)
    if balance_months >= 6:
        score += 0.12
        reasons.append("Strong liquid reserve")
    elif balance_months >= 3:
        score += 0.07
        reasons.append("Adequate liquid reserve")
    else:
        reasons.append("Low liquid reserve")

    income_to_loan = application.applicant_income / max(application.loan_amount, 1)
    if income_to_loan >= 1.5:
        score += 0.10
        reasons.append("Income provides strong loan coverage")
    elif income_to_loan >= 1:
        score += 0.05
        reasons.append("Income provides moderate loan coverage")
    else:
        reasons.append("Requested loan is large relative to income")

    if application.employment_status.lower() in {"employed", "salaried", "self-employed", "business"}:
        if application.employment_months >= 24:
            score += 0.07
            reasons.append("Stable employment history")
        elif application.employment_months >= 6:
            score += 0.04
            reasons.append("Some employment history")
        else:
            reasons.append("Employment history is recent")
    else:
        reasons.append("Employment status is not active")

    if application.missed_payments == 0:
        score += 0.04
    elif application.missed_payments <= 2:
        reasons.append("Recent missed payments were recorded")
    else:
        reasons.append("Multiple recent missed payments")

    if application.prior_defaults == 0:
        score += 0.04
    else:
        reasons.append("Prior default history requires review")

    if application.dependents >= 4:
        reasons.append("High dependent count may reduce disposable income")

    probability = round(max(0.05, min(score, 0.95)), 4)

    hard_rejection = (
        application.credit_score < 580
        or application.prior_defaults >= 2
        or application.missed_payments >= 4
        or debt_to_income > 0.60
        or income_to_loan < 0.5
    )

    if hard_rejection:
        prediction = "Rejected"
        probability = min(probability, 0.35)
        risk_grade = "High"
    elif probability >= 0.68:
        prediction = "Approved"
        risk_grade = "Low" if probability >= 0.78 else "Medium"
    elif probability >= 0.50:
        prediction = "Manual Review"
        risk_grade = "Medium"
    else:
        prediction = "Rejected"
        risk_grade = "High"

    return prediction, probability, round(debt_to_income, 4), risk_grade, reasons, round(monthly_payment, 2)


def get_current_user(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get("session_token")
    if not token:
        raise HTTPException(status_code=401, detail="Login required")
    session = db.query(models.UserSession).filter(models.UserSession.token == token).first()
    if not session:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    user = db.query(models.User).filter(models.User.id == session.user_id).first()
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


def require_admin(user: models.User = Depends(get_current_user)):
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


@app.get("/", include_in_schema=False)
def root(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get("session_token")
    if token:
        session = db.query(models.UserSession).filter(models.UserSession.token == token).first()
        if session:
            user = db.query(models.User).filter(models.User.id == session.user_id).first()
            if user:
                return RedirectResponse(url="/admin" if user.role == "admin" else "/applicant", status_code=303)
    return RedirectResponse(url="/login", status_code=303)


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(error: str = ""):
    message = f'<p class="error">{error}</p>' if error else ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Sign in</title>
<style>body{{margin:0;font-family:Segoe UI,Arial,sans-serif;background:#edf1ed;color:#18251d}}.page{{min-height:100vh;display:grid;place-items:center;padding:20px}}.card{{width:min(420px,100%);background:white;border:1px solid #d5ddd6;border-radius:8px;padding:30px}}h1{{margin:0 0 8px;font-size:24px}}p{{color:#667268}}label{{display:block;font-weight:700;font-size:13px;margin-top:14px}}input{{width:100%;height:44px;margin-top:6px;border:1px solid #bfcac1;border-radius:6px;padding:0 12px;box-sizing:border-box}}button{{width:100%;height:44px;margin-top:18px;border:0;border-radius:6px;background:#1f6a49;color:white;font-weight:700}}.error{{color:#9e3f37}}.hint{{font-size:12px;background:#f2f5f2;padding:10px;border-radius:6px;margin-top:16px}}</style></head><body><div class="page"><div class="card"><h1>Credit Approval Portal</h1><p>Sign in to continue</p>{message}
<form method="post" action="/login"><label>Email</label><input name="email" type="email" placeholder="you@example.com" required><label>Password</label><input name="password" type="password" required><button type="submit">Sign in</button></form>
<p>New applicant? <a href="/register">Create an account</a></p><div class="hint">Demo admin: admin@credit.local / Admin@123</div></div></div></body></html>"""


@app.post("/login", include_in_schema=False)
def login(email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == email.lower().strip()).first()
    if not user or not verify_password(password, user.password_hash):
        return login_page("Email or password is incorrect")
    token = secrets.token_urlsafe(32)
    db.add(models.UserSession(token=token, user_id=user.id))
    db.commit()
    response = RedirectResponse(url="/admin" if user.role == "admin" else "/applicant", status_code=303)
    response.set_cookie("session_token", token, httponly=True, samesite="lax", max_age=28800)
    return response


@app.get("/register", response_class=HTMLResponse, include_in_schema=False)
def register_page(error: str = ""):
    message = f'<p class="error">{error}</p>' if error else ""
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Applicant registration</title>
<style>body{{margin:0;font-family:Segoe UI,Arial,sans-serif;background:#edf1ed}}.page{{min-height:100vh;display:grid;place-items:center;padding:20px}}.card{{width:min(420px,100%);background:white;border:1px solid #d5ddd6;border-radius:8px;padding:30px}}h1{{font-size:24px}}label{{display:block;font-weight:700;font-size:13px;margin-top:14px}}input{{width:100%;height:44px;margin-top:6px;border:1px solid #bfcac1;border-radius:6px;padding:0 12px;box-sizing:border-box}}button{{width:100%;height:44px;margin-top:18px;border:0;border-radius:6px;background:#1f6a49;color:white;font-weight:700}}.error{{color:#9e3f37}}</style></head><body><div class="page"><div class="card"><h1>Create applicant account</h1>{message}<form method="post" action="/register"><label>Full name</label><input name="full_name" minlength="2" required><label>Email</label><input name="email" type="email" required><label>Password</label><input name="password" type="password" minlength="8" required><button type="submit">Create account</button></form><p><a href="/login">Back to sign in</a></p></div></div></body></html>"""


@app.post("/register", include_in_schema=False)
def register(full_name: str = Form(...), email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    normalized_email = email.lower().strip()
    if db.query(models.User).filter(models.User.email == normalized_email).first():
        return register_page("An account with this email already exists")
    user = models.User(full_name=full_name.strip(), email=normalized_email, password_hash=hash_password(password), role="applicant")
    db.add(user)
    db.commit()
    db.refresh(user)
    token = secrets.token_urlsafe(32)
    db.add(models.UserSession(token=token, user_id=user.id))
    db.commit()
    response = RedirectResponse(url="/applicant", status_code=303)
    response.set_cookie("session_token", token, httponly=True, samesite="lax", max_age=28800)
    return response


@app.post("/logout", include_in_schema=False)
def logout(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get("session_token")
    if token:
        db.query(models.UserSession).filter(models.UserSession.token == token).delete()
        db.commit()
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie("session_token")
    return response


@app.get("/applicant", response_class=HTMLResponse, include_in_schema=False)
def applicant_page(user: models.User = Depends(get_current_user)):
    if user.role != "applicant":
        raise HTTPException(status_code=403, detail="Applicant access required")
    return """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>My applications</title>
<style>body{margin:0;font-family:Segoe UI,Arial,sans-serif;background:#eef2ed;color:#18251d}header{height:68px;background:#173d2d;color:white;display:flex;align-items:center;justify-content:space-between;padding:0 28px}header h1{font-size:18px;margin:0}header form{margin:0}header button{border:1px solid #a5b9ad;background:transparent;color:white;border-radius:6px;padding:8px 12px}.shell{max-width:1120px;margin:24px auto;padding:0 20px;display:grid;grid-template-columns:380px 1fr;gap:20px}.panel{background:white;border:1px solid #d5ddd6;border-radius:8px;padding:20px}.panel h2{font-size:16px;margin-top:0}.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.field{display:flex;flex-direction:column;margin-bottom:10px}.field label{font-size:12px;font-weight:700;margin-bottom:5px}.field input,.field select{height:40px;border:1px solid #bfcac1;border-radius:6px;padding:8px}.submit{height:42px;width:100%;border:0;border-radius:6px;background:#1f6a49;color:white;font-weight:700}table{width:100%;border-collapse:collapse;font-size:13px}th{text-align:left;padding:8px;border-bottom:1px solid #d5ddd6;color:#667268}td{padding:10px 8px;border-bottom:1px solid #edf0ed}.approved{color:#1f6a49;font-weight:700}.rejected{color:#9e3f37;font-weight:700}.result{display:none;margin-top:12px;padding:12px;background:#edf5f0;border-left:4px solid #1f6a49}@media(max-width:850px){.shell{grid-template-columns:1fr}.grid{grid-template-columns:1fr}}</style></head><body><header><h1>Applicant portal</h1><form method="post" action="/logout"><button>Sign out</button></form></header><div class="shell"><section class="panel"><h2>New application</h2><form id="form">
<div class="field"><label>Applicant name</label><input name="applicant_name" required minlength="2"></div><div class="grid"><div class="field"><label>Age</label><input name="age" type="number" min="18" max="100" value="30" required></div><div class="field"><label>Gender</label><select name="gender"><option>Female</option><option>Male</option><option>Other</option></select></div></div>
<div class="grid"><div class="field"><label>Marital status</label><select name="marital_status"><option>Single</option><option>Married</option><option>Divorced</option></select></div><div class="field"><label>Education</label><select name="education"><option>High School</option><option>Graduate</option><option>Postgraduate</option></select></div></div><div class="field"><label>Employment</label><select name="employment_status"><option>Employed</option><option>Salaried</option><option>Self-employed</option><option>Unemployed</option></select></div>
<div class="grid"><div class="field"><label>Annual income</label><input name="applicant_income" type="number" min="1" step="0.01" value="60000"></div><div class="field"><label>Loan amount</label><input name="loan_amount" type="number" min="1" step="0.01" value="25000"></div></div><div class="grid"><div class="field"><label>Term (months)</label><input name="loan_term" type="number" min="1" max="360" value="36"></div><div class="field"><label>Credit history</label><input name="credit_history" type="number" min="0" max="1" step="0.01" value="0.8"></div></div><div class="grid"><div class="field"><label>Liabilities</label><input name="existing_liabilities" type="number" min="0" step="0.01" value="500"></div><div class="field"><label>Balance</label><input name="account_balance" type="number" min="0" step="0.01" value="12000"></div></div>
<div class="grid"><div class="field"><label>Credit score</label><input name="credit_score" type="number" min="300" max="850" value="650"></div><div class="field"><label>Employment tenure (months)</label><input name="employment_months" type="number" min="0" max="600" value="12"></div></div>
<div class="grid"><div class="field"><label>Dependents</label><input name="dependents" type="number" min="0" max="20" value="0"></div><div class="field"><label>Monthly liabilities</label><input name="monthly_liabilities" type="number" min="0" step="0.01" value="0"></div></div>
<div class="grid"><div class="field"><label>Missed payments</label><input name="missed_payments" type="number" min="0" max="24" value="0"></div><div class="field"><label>Prior defaults</label><input name="prior_defaults" type="number" min="0" max="10" value="0"></div></div>
<div class="grid"><div class="field"><label>Loan purpose</label><select name="loan_purpose"><option>Personal</option><option>Home</option><option>Education</option><option>Vehicle</option><option>Business</option></select></div><div class="field"><label>Home ownership</label><select name="home_ownership"><option>Rent</option><option>Own</option><option>Mortgage</option><option>Living with family</option></select></div></div><button class="submit">Submit application</button></form><div id="result" class="result"></div></section>
<section class="panel"><h2>My applications</h2><div id="rows"></div></section></div><script>
const form=document.querySelector('#form'),rows=document.querySelector('#rows'),result=document.querySelector('#result');async function load(){const r=await fetch('/applications');if(r.status===401){location='/login';return}const data=await r.json();rows.innerHTML=data.length?`<table><tr><th>ID</th><th>Loan</th><th>Decision</th><th>Probability</th><th>DTI</th><th>Risk</th><th>Reasons</th></tr>${data.map(a=>`<tr><td>${a.id}</td><td>$${a.loan_amount.toLocaleString()}</td><td class="${a.prediction.toLowerCase()}">${a.prediction}</td><td>${(a.approval_probability*100).toFixed(1)}%</td><td>${(a.debt_to_income*100).toFixed(1)}%</td><td>${a.risk_grade}</td><td>${(a.decision_reasons||[]).join('<br>')}</td></tr>`).join('')}</table>`:'<p>No applications submitted yet.</p>'}form.onsubmit=async e=>{e.preventDefault();const fd=new FormData(form),body={};for(const[k,v]of fd.entries())body[k]=['age','loan_term','credit_score','employment_months','dependents','missed_payments','prior_defaults'].includes(k)?Number(v):['applicant_income','loan_amount','credit_history','existing_liabilities','account_balance','monthly_liabilities'].includes(k)?Number(v):v;const r=await fetch('/applications',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),data=await r.json();if(!r.ok){alert(data.detail||'Unable to submit');return}result.style.display='block';result.innerHTML=`<strong>${data.prediction}</strong> - ${(data.approval_probability*100).toFixed(1)}% approval probability`;load()};load();</script></body></html>"""


@app.get("/admin", response_class=HTMLResponse, include_in_schema=False)
def admin_page(user: models.User = Depends(require_admin)):
    return """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Admin applications</title>
<style>body{margin:0;font-family:Segoe UI,Arial,sans-serif;background:#eef1ed;color:#18251d}header{height:68px;background:#173d2d;color:white;display:flex;align-items:center;justify-content:space-between;padding:0 28px}header h1{font-size:18px;margin:0}header form{margin:0}header button{border:1px solid #a5b9ad;background:transparent;color:white;border-radius:6px;padding:8px 12px}.shell{max-width:1280px;margin:24px auto;padding:0 20px}.panel{background:white;border:1px solid #d5ddd6;border-radius:8px;padding:20px}.toolbar{display:flex;gap:10px;margin-bottom:16px}.toolbar input,.toolbar select{height:40px;border:1px solid #bfcac1;border-radius:6px;padding:8px}.toolbar input{flex:1}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px}th{text-align:left;padding:10px 8px;border-bottom:1px solid #d5ddd6;color:#667268}td{padding:10px 8px;border-bottom:1px solid #edf0ed}.approved{color:#1f6a49;font-weight:700}.rejected{color:#9e3f37;font-weight:700}.manual-review{color:#9a6810;font-weight:700}.delete{border:0;border-radius:5px;background:#faefed;color:#9e3f37;padding:6px 9px}</style></head><body><header><h1>Administrator portal</h1><form method="post" action="/logout"><button>Sign out</button></form></header><div class="shell"><section class="panel"><h2>All applications</h2><div class="toolbar"><input id="search" placeholder="Search applicant"><select id="filter"><option value="">All decisions</option><option>Approved</option><option>Rejected</option><option>Manual Review</option></select></div><div class="table-wrap"><table><thead><tr><th>ID</th><th>Applicant</th><th>Credit score</th><th>DTI</th><th>Risk grade</th><th>Decision</th><th>Probability</th><th>Reasons</th><th>Action</th></tr></thead><tbody id="rows"></tbody></table></div></section></div><script>
let all=[];const rows=document.querySelector('#rows'),search=document.querySelector('#search'),filter=document.querySelector('#filter');async function load(){const r=await fetch('/applications');if(r.status===401){location='/login';return}all=await r.json();render()}function render(){const term=search.value.toLowerCase();rows.innerHTML=all.filter(a=>(!term||a.applicant_name.toLowerCase().includes(term))&&(!filter.value||a.prediction===filter.value)).map(a=>`<tr><td>${a.id}</td><td>${a.applicant_name}</td><td>${a.credit_score}</td><td>${(a.debt_to_income*100).toFixed(1)}%</td><td>${a.risk_grade}</td><td class="${a.prediction.toLowerCase()}">${a.prediction}</td><td>${(a.approval_probability*100).toFixed(1)}%</td><td>${(a.decision_reasons||[]).join('; ')}</td><td><button class="delete" onclick="removeApp(${a.id})">Delete</button></td></tr>`).join('')||'<tr><td colspan="9">No matching applications</td></tr>'}async function removeApp(id){if(confirm('Delete this application?')){await fetch('/applications/'+id,{method:'DELETE'});load()}}search.oninput=render;filter.onchange=render;load();</script></body></html>"""


@app.get("/dashboard-legacy", response_class=HTMLResponse, include_in_schema=False)
def dashboard_legacy():
    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Loan Approval Console</title><style>
body{margin:0;font-family:Segoe UI,Arial,sans-serif;background:#eef2ec;color:#17211a}*{box-sizing:border-box}
header{height:72px;background:#173d2d;color:white;display:flex;align-items:center;padding:0 32px;justify-content:space-between}
header h1{font-size:20px;margin:0}header a{color:#d9e8df;text-decoration:none}.shell{max-width:1180px;margin:24px auto;padding:0 20px;display:grid;grid-template-columns:380px 1fr;gap:20px}
.panel{background:white;border:1px solid #d7ded8;border-radius:8px;padding:20px}.panel h2{font-size:16px;margin:0 0 16px}.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}.field{display:flex;flex-direction:column;gap:5px;margin-bottom:10px}.field label{font-size:12px;font-weight:700;color:#4c5951}.field input,.field select{width:100%;height:40px;border:1px solid #bfc9c1;border-radius:6px;padding:8px;background:white}button{height:42px;border:0;border-radius:6px;background:#1f6a49;color:white;font-weight:700;cursor:pointer;width:100%}button:hover{background:#19583d}.result{display:none;margin-top:14px;padding:12px;border-left:4px solid #1f6a49;background:#edf5f0}.result.rejected{border-color:#b04a42;background:#faefed}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px}th{text-align:left;color:#647167;border-bottom:1px solid #d7ded8;padding:10px 8px}td{border-bottom:1px solid #edf0ed;padding:10px 8px}.status{font-weight:700}.approved{color:#1f6a49}.rejected{color:#b04a42}.empty{color:#718076;padding:20px;text-align:center}.delete{width:auto;height:30px;padding:0 9px;background:#edf1ee;color:#9e3f37}@media(max-width:850px){.shell{grid-template-columns:1fr}.grid{grid-template-columns:1fr}}
</style></head><body><header><h1>Credit Approval Console</h1><a href="/docs">API documentation</a></header>
<div class="shell"><section class="panel"><h2>New application</h2><form id="form">
<div class="field"><label>Applicant name</label><input name="applicant_name" required minlength="2"></div>
<div class="grid"><div class="field"><label>Age</label><input name="age" type="number" min="18" max="100" value="30" required></div><div class="field"><label>Gender</label><select name="gender"><option>Female</option><option>Male</option><option>Other</option></select></div></div>
<div class="grid"><div class="field"><label>Marital status</label><select name="marital_status"><option>Single</option><option>Married</option><option>Divorced</option></select></div><div class="field"><label>Education</label><select name="education"><option>High School</option><option>Graduate</option><option>Postgraduate</option></select></div></div>
<div class="field"><label>Employment status</label><select name="employment_status"><option>Employed</option><option>Salaried</option><option>Self-employed</option><option>Unemployed</option></select></div>
<div class="grid"><div class="field"><label>Annual income</label><input name="applicant_income" type="number" min="1" step="0.01" value="60000" required></div><div class="field"><label>Loan amount</label><input name="loan_amount" type="number" min="1" step="0.01" value="25000" required></div></div>
<div class="grid"><div class="field"><label>Term (months)</label><input name="loan_term" type="number" min="1" max="360" value="36" required></div><div class="field"><label>Credit history (0-1)</label><input name="credit_history" type="number" min="0" max="1" step="0.01" value="0.8" required></div></div>
<div class="grid"><div class="field"><label>Existing liabilities</label><input name="existing_liabilities" type="number" min="0" step="0.01" value="500" required></div><div class="field"><label>Account balance</label><input name="account_balance" type="number" min="0" step="0.01" value="12000" required></div></div>
<button type="submit">Assess application</button></form><div id="result" class="result"></div></section>
<section class="panel"><h2>Applications</h2><div class="table-wrap"><table><thead><tr><th>ID</th><th>Applicant</th><th>Income</th><th>Loan</th><th>Decision</th><th>Probability</th><th></th></tr></thead><tbody id="rows"></tbody></table></div></section></div>
<script>
const form=document.querySelector('#form'),rows=document.querySelector('#rows'),result=document.querySelector('#result');
async function load(){const data=await (await fetch('/applications')).json(); rows.innerHTML=data.length?data.map(a=>`<tr><td>${a.id}</td><td>${a.applicant_name}</td><td>$${a.applicant_income.toLocaleString()}</td><td>$${a.loan_amount.toLocaleString()}</td><td class="status ${a.prediction.toLowerCase()}">${a.prediction}</td><td>${(a.approval_probability*100).toFixed(1)}%</td><td><button class="delete" onclick="removeApp(${a.id})">Delete</button></td></tr>`).join(''):'<tr><td colspan="7" class="empty">No applications yet</td></tr>'}
form.addEventListener('submit',async e=>{e.preventDefault();const fd=new FormData(form);const body={};for(const [k,v] of fd.entries())body[k]=['age','loan_term'].includes(k)?Number(v):['applicant_income','loan_amount','credit_history','existing_liabilities','account_balance'].includes(k)?Number(v):v;const r=await fetch('/applications',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const data=await r.json();if(!r.ok){alert(data.detail?.[0]?.msg||'Unable to assess application');return}result.className='result '+data.prediction.toLowerCase();result.style.display='block';result.innerHTML=`<strong>${data.prediction}</strong> — ${(data.approval_probability*100).toFixed(1)}% approval probability`;load()});
async function removeApp(id){if(confirm('Delete this application?')){await fetch('/applications/'+id,{method:'DELETE'});load()}}load();
</script></body></html>"""


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {
        "status": "healthy",
        "database": "connected",
        "api": "available",
        "docs": "/docs",
    }


@app.get("/api/health")
def api_health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "healthy", "database": "connected", "api": "available"}


@app.get("/api-docs", include_in_schema=False)
def api_docs():
    return RedirectResponse(url="/docs", status_code=307)


@app.post("/applications", response_model=ApplicationRead, status_code=status.HTTP_201_CREATED)
def create_application(application: ApplicationCreate, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    prediction, probability, dti, risk_grade, reasons, monthly_payment = calculate_decision(application)
    record = models.Application(
        **application.model_dump(),
        owner_id=user.id,
        prediction=prediction,
        approval_probability=probability,
        debt_to_income=dti,
        risk_grade=risk_grade,
        decision_reasons=json.dumps(reasons),
        monthly_payment=monthly_payment,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


@app.get("/applications", response_model=list[ApplicationRead])
def list_applications(
    prediction: str | None = Query(default=None, pattern="^(Approved|Rejected|Manual Review)$"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: models.User = Depends(get_current_user),
):
    query = db.query(models.Application)
    if user.role != "admin":
        query = query.filter(models.Application.owner_id == user.id)
    if prediction:
        query = query.filter(models.Application.prediction == prediction)
    return query.order_by(models.Application.created_at.desc(), models.Application.id.desc()).limit(limit).all()


@app.get("/applications/{application_id}", response_model=ApplicationRead)
def get_application(application_id: int, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)):
    record = db.query(models.Application).filter(models.Application.id == application_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Application not found")
    if user.role != "admin" and record.owner_id != user.id:
        raise HTTPException(status_code=403, detail="You cannot view this application")
    return record


@app.delete("/applications/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application(application_id: int, db: Session = Depends(get_db), admin: models.User = Depends(require_admin)):
    record = db.query(models.Application).filter(models.Application.id == application_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Application not found")
    db.delete(record)
    db.commit()
