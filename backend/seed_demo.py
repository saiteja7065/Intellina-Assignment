"""Create the demo login (student@demo.com / demo123).

Run from the project root:  python backend/seed_demo.py
Also called automatically on API startup, so it is safe to run repeatedly.
"""
from database import SessionLocal, User, hash_password, init_db

DEMO_EMAIL = "student@demo.com"
DEMO_PASSWORD = "demo123"
DEMO_NAME = "Demo Student"


def seed_demo_user() -> None:
    init_db()
    db = SessionLocal()
    try:
        if db.query(User).filter_by(email=DEMO_EMAIL).first() is None:
            db.add(User(email=DEMO_EMAIL, password_hash=hash_password(DEMO_PASSWORD), name=DEMO_NAME))
            db.commit()
            print(f"Created demo user {DEMO_EMAIL}")
        else:
            print(f"Demo user {DEMO_EMAIL} already exists")
    finally:
        db.close()


if __name__ == "__main__":
    seed_demo_user()
