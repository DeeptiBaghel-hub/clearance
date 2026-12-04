"""Provision a tenant's first admin from a trusted shell; no public signup endpoint exists."""
from __future__ import annotations

import argparse
import re
from getpass import getpass

from .config import Settings
from .db import open_database
from .security import hash_password


def provision_admin(settings: Settings, *, tenant: str, name: str, email: str, password: str) -> None:
    tenant = tenant.strip().lower()
    name = name.strip()
    email = email.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", tenant):
        raise ValueError("Tenant must be a lowercase company identifier using letters, numbers, and hyphens.")
    if not name or len(name) > 120 or any(ord(char) < 32 for char in name):
        raise ValueError("Enter a valid admin name.")
    if len(email) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("Enter a valid admin email address.")
    if len(password) < 12 or len(password) > 200:
        raise ValueError("Admin password must be between 12 and 200 characters.")

    db = open_database(settings)
    if db.list_users(tenant):
        raise ValueError(f"Tenant {tenant!r} already has users.")
    if not db.create_user(email, name, tenant, "admin", hash_password(password), must_change_password=True):
        raise ValueError("An account with that email already exists.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision the first admin for a company tenant.")
    parser.add_argument("--tenant", required=True, help="Tenant ID, e.g. acme")
    parser.add_argument("--name", required=True, help="Admin's display name")
    parser.add_argument("--email", required=True, help="Admin's work email")
    args = parser.parse_args()

    password = getpass("Initial admin password (12+ characters): ")
    confirmation = getpass("Confirm password: ")
    if password != confirmation:
        parser.error("Passwords do not match.")
    try:
        provision_admin(Settings.from_env(), tenant=args.tenant, name=args.name, email=args.email, password=password)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"Admin account created for tenant {args.tenant.strip().lower()}. Change the password at first sign-in.")


if __name__ == "__main__":
    main()
