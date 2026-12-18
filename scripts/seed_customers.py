"""Create Customer A and Customer B and print their API keys once.

Run from the project root:  python -m scripts.seed_customers
Only a hash of each key is stored, so copy the keys when they are printed.
"""

from sqlmodel import Session

from app.crud.customers import create_customer, get_customer_by_name
from app.db import create_db_and_tables, engine

CUSTOMERS = ["Customer A", "Customer B"]


def main() -> None:
    create_db_and_tables()
    with Session(engine) as session:
        for name in CUSTOMERS:
            if get_customer_by_name(session, name):
                print(f"{name}: already exists (its key cannot be shown again)")
                continue
            customer, api_key = create_customer(session, name)
            print(f"{name}: id={customer.id}  X-API-Key={api_key}")
    print("Save these keys now. Keep them out of the repo and demo recordings.")


if __name__ == "__main__":
    main()
