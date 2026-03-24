"""One-off helper to create a dummy user in the application's database.

Usage (from the backend folder):
    python scripts/create_dummy_user.py --username admin --password secret123 --email admin@example.com --full-name "Admin User"

If the user already exists (by username or email) the script will skip creation.
This script calls the project's `init_db()` to ensure tables exist.
"""
import sys
from pathlib import Path
import argparse

# Ensure the project backend folder is on sys.path so imports work when run
# from the scripts folder. This inserts the parent directory of this script.
HERE = Path(__file__).resolve()
PROJECT_ROOT = HERE.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from database import init_db, SessionLocal
from crud import user as user_crud
from schemas import UserCreate
from models import UserRole


def main():
    parser = argparse.ArgumentParser(description="Create a dummy user for MECCO WMS")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--full-name", dest="full_name", default="Admin User")
    parser.add_argument("--role", choices=[r.value for r in UserRole], default=UserRole.ADMIN.value)
    args = parser.parse_args()

    # Ensure tables exist
    print("[create_dummy_user] Ensuring database tables exist...")
    init_db()

    db = SessionLocal()
    try:
        # Check existing by username or email
        existing_by_username = user_crud.get_by_username(db, args.username)
        existing_by_email = user_crud.get_by_email(db, args.email)
        if existing_by_username or existing_by_email:
            print(f"User already exists: username={args.username} or email={args.email}. Skipping creation.")
            if existing_by_username:
                print(f" → Found user id: {existing_by_username.id}, role: {existing_by_username.role}")
            if existing_by_email:
                print(f" → Found user id: {existing_by_email.id}, role: {existing_by_email.role}")
            return

        payload = UserCreate(
            full_name=args.full_name,
            username=args.username,
            email=args.email,
            password=args.password,
            role=args.role,
        )

        created = user_crud.create(db, payload)
        db.commit()
        print(f"Created user: id={created.id} username={created.username} role={created.role}")
    except Exception as e:
        db.rollback()
        print(f"Failed to create user: {e}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
