# Loan & Credit Approval System

## Live links

- **GitHub Pages demo:** https://nmscore.github.io/loancreditdbms/
- **Real FastAPI backend:** Deploy using the included `render.yaml` blueprint, then add the Render URL here.

The Pages demo runs entirely in the browser with local demo data. It demonstrates applicant/admin workflows but does not replace the FastAPI, authentication, and SQLite backend.

A working FastAPI application for assessing loan or credit-card applications and storing decisions in SQLite.

## Render deployment

The repository includes `Dockerfile` and `render.yaml`. Connect the GitHub repository in Render as a Blueprint service. Render will use the Dockerfile, run `/health`, and mount persistent SQLite storage at `/var/data`.

## Run

```powershell
.venv\Scripts\python.exe -m uvicorn backend.backend.main:app --reload --host 127.0.0.1 --port 8000
```

Open:

- Login: http://127.0.0.1:8000/login
- Applicant portal: http://127.0.0.1:8000/applicant
- Admin portal: http://127.0.0.1:8000/admin
- API documentation: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health

## Accounts

A demo administrator is created automatically:

- Email: `admin@credit.local`
- Password: `Admin@123`

New users can register at http://127.0.0.1:8000/register. Applicant accounts can submit applications and view only their own records. Administrator accounts can view, search, and delete all applications.

## API

- `POST /applications` validates and creates an application for the logged-in user
- `GET /applications` lists applications for the logged-in applicant or all applications for an admin; supports `?prediction=Approved`, `?prediction=Rejected`, or `?prediction=Manual Review`
- `GET /applications/{id}` returns one application
- `DELETE /applications/{id}` removes an application

## Additional application fields

The applicant form and `POST /applications` now collect or accept:

- `credit_score`
- `employment_months`
- `dependents`
- `monthly_liabilities`
- `missed_payments`
- `prior_defaults`
- `loan_purpose`
- `home_ownership`

New application responses include `approval_probability`, `prediction`, `debt_to_income`, `monthly_payment`, `risk_grade`, and `decision_reasons`.

## Eligibility policy

The system now asks for more decision evidence and applies a deterministic, explainable policy:

- Credit score and credit-history quality
- Monthly debt-to-income ratio
- Existing and monthly liabilities
- Loan term and monthly repayment
- Liquid account reserve
- Annual income relative to requested loan
- Employment status and employment tenure
- Missed payments and prior defaults
- Dependents, loan purpose, and housing status

The result can be `Approved`, `Rejected`, or `Manual Review`. A manual-review outcome is never presented as a confirmed approval. Automatic rejection checks include credit score below 580, two or more prior defaults, four or more missed payments, debt-to-income above 60%, or loan amount more than twice annual income.

The API stores each outcome's probability, risk grade, debt-to-income ratio, monthly payment, and human-readable reasons. This is a rules-based lending prototype, not a bank decision engine. Production use requires legal-policy validation, data provenance controls, fair-lending review, and documented manual underwriting.
