"""Create Customer A and Customer B and print their passwords once.

Run from the project root:  python -m scripts.seed_customers
Only a hash of each password is stored, so copy them when they are printed.
Then log in with POST /auth/login (name + password) to get a bearer token.
"""

import secrets

from sqlmodel import Session

from app.crud.customers import create_customer, get_customer_by_name
from app.db import create_db_and_tables, engine

CUSTOMERS = ["Customer A", "Customer B"]


def main() -> None:
    create_db_and_tables()
    with Session(engine) as session:
        for name in CUSTOMERS:
            if get_customer_by_name(session, name):
                print(f"{name}: already exists (its password cannot be shown again)")
                continue
            password = secrets.token_urlsafe(12)
            customer = create_customer(session, name, password)
            print(f"{name}: id={customer.id}  password={password}")
    print("Save these passwords now. Keep them out of the repo and demo recordings.")


if __name__ == "__main__":
    main()
