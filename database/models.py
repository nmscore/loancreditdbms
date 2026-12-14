from sqlalchemy import Column, Integer, String, Float, DateTime, Text
from datetime import datetime, timezone

from database.database import Base


class User(Base):

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    role = Column(String, nullable=False, default="applicant")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class UserSession(Base):

    __tablename__ = "user_sessions"

    token = Column(String, primary_key=True, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class Application(Base):

    __tablename__ = "applications"

    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    owner_id = Column(Integer, index=True, nullable=True)

    applicant_name = Column(
        String,
        nullable=False
    )

    age = Column(Integer)

    gender = Column(String)

    marital_status = Column(String)

    education = Column(String)

    employment_status = Column(String)

    applicant_income = Column(Float)

    loan_amount = Column(Float)

    loan_term = Column(Integer)

    credit_history = Column(Float)

    existing_liabilities = Column(Float)

    account_balance = Column(Float)

    credit_score = Column(Integer)
    employment_months = Column(Integer)
    dependents = Column(Integer)
    monthly_liabilities = Column(Float)
    missed_payments = Column(Integer)
    prior_defaults = Column(Integer)
    loan_purpose = Column(String)
    home_ownership = Column(String)

    debt_to_income = Column(Float)
    risk_grade = Column(String)
    decision_reasons = Column(Text)
    monthly_payment = Column(Float)

    prediction = Column(String)

    approval_probability = Column(Float)

    created_at = Column(
        DateTime,
        default=lambda: datetime.now(timezone.utc)
    )
