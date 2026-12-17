import argparse
import getpass
import sqlite3

from rental.accounts import create_account
from rental.store import connect, database_path, initialize


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a local photo-rental account")
    parser.add_argument("username")
    parser.add_argument("role", choices=("customer", "staff"))
    args = parser.parse_args()
    password = getpass.getpass("Password (12–256 characters): ")
    if password != getpass.getpass("Repeat password: "):
        parser.error("Passwords do not match")
    path = database_path()
    initialize(path)
    try:
        with connect(path) as db:
            create_account(db, args.username, password, args.role)
    except (ValueError, sqlite3.IntegrityError) as error:
        parser.error(str(error))
    print(f"Created {args.role} account {args.username}")


if __name__ == "__main__":
    main()
