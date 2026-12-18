"""Create Customer A and Customer B, each with one user, and print the passwords once.

Run from the project root:  python -m scripts.seed_customers
Only a hash of each password is stored, so copy them when they are printed.
Then log in with POST /auth/login to get a bearer token.
"""

import secrets

from sqlmodel import Session

from app.crud.customers import get_customer_by_name
from app.crud.users import add_user, create_user, get_user_by_email
from app.db import create_db_and_tables, engine

USERS = [("Customer A", "customer-a@example.com"), ("Customer B", "customer-b@example.com")]


def main() -> None:
    create_db_and_tables()
    with Session(engine) as session:
        for name, email in USERS:
            if get_user_by_email(session, email):
                print(f"{name}: {email} already exists (its password cannot be shown again)")
                continue
            password = secrets.token_urlsafe(12)
            customer = get_customer_by_name(session, name)
            if customer:  # made before users existed: give it a user, keep its jobs
                add_user(session, customer, email, password)
            else:
                _, customer = create_user(session, email, password, name)
            print(f"{name}: customer_id={customer.id}  email={email}  password={password}")
    print("Save these passwords now. Keep them out of the repo and demo recordings.")


if __name__ == "__main__":
    main()
