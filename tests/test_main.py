from fastapi.testclient import TestClient

from backend.backend.main import app
from database.database import SessionLocal
from database import models


client = TestClient(app)


def application_payload():
    return {
        "applicant_name": "Test Applicant",
        "age": 34,
        "gender": "Female",
        "marital_status": "Married",
        "education": "Graduate",
        "employment_status": "Employed",
        "applicant_income": 72000,
        "loan_amount": 28000,
        "loan_term": 36,
        "credit_history": 0.9,
        "existing_liabilities": 400,
        "account_balance": 18000,
        "credit_score": 720,
        "employment_months": 36,
        "dependents": 1,
        "monthly_liabilities": 300,
        "missed_payments": 0,
        "prior_defaults": 0,
        "loan_purpose": "Education",
        "home_ownership": "Rent",
    }


def test_health_and_login_redirect():
    assert client.get("/health").status_code == 200
    assert client.get("/", follow_redirects=False).status_code == 303
    assert client.get("/login").status_code == 200


def test_application_crud():
    login = client.post("/login", data={"email": "admin@credit.local", "password": "Admin@123"}, follow_redirects=False)
    assert login.status_code == 303

    create_response = client.post("/applications", json=application_payload())
    assert create_response.status_code == 201

    created = create_response.json()
    application_id = created["id"]
    assert created["prediction"] in {"Approved", "Rejected"}
    assert 0.05 <= created["approval_probability"] <= 0.95

    assert client.get(f"/applications/{application_id}").status_code == 200
    assert any(item["id"] == application_id for item in client.get("/applications").json())

    delete_response = client.delete(f"/applications/{application_id}")
    assert delete_response.status_code == 204
    assert client.get(f"/applications/{application_id}").status_code == 404


def test_detailed_decision_and_hard_rejection():
    login = client.post("/login", data={"email": "admin@credit.local", "password": "Admin@123"}, follow_redirects=False)
    assert login.status_code == 303

    payload = application_payload()
    payload.update({"credit_score": 520, "prior_defaults": 2, "missed_payments": 5})
    response = client.post("/applications", json=payload)
    assert response.status_code == 201

    decision = response.json()
    assert decision["prediction"] == "Rejected"
    assert decision["risk_grade"] == "High"
    assert decision["debt_to_income"] > 0
    assert len(decision["decision_reasons"]) > 0


def test_applicant_and_admin_interfaces_are_separate():
    db = SessionLocal()
    stale = db.query(models.User).filter(models.User.email == "separate.applicant@example.com").first()
    if stale:
        db.query(models.UserSession).filter(models.UserSession.user_id == stale.id).delete()
        db.query(models.Application).filter(models.Application.owner_id == stale.id).delete()
        db.delete(stale)
        db.commit()
    db.close()

    applicant = TestClient(app)
    registration = applicant.post("/register", data={
        "full_name": "Separate Applicant",
        "email": "separate.applicant@example.com",
        "password": "Applicant@123",
    }, follow_redirects=False)
    assert registration.status_code == 303

    applicant.create_response = applicant.post("/applications", json=application_payload())
    assert applicant.create_response.status_code == 201

    admin = TestClient(app)
    assert admin.post("/login", data={"email": "admin@credit.local", "password": "Admin@123"}, follow_redirects=False).status_code == 303
    assert admin.get("/admin").status_code == 200
    assert applicant.get("/admin").status_code == 403


def test_validation_rejects_invalid_application():
    login = client.post("/login", data={"email": "admin@credit.local", "password": "Admin@123"}, follow_redirects=False)
    assert login.status_code == 303

    payload = application_payload()
    payload["age"] = 15
    response = client.post("/applications", json=payload)
    assert response.status_code == 422
