"""Demo accounts, so the app can be tried straight away. Disable with SEED_DEMO_USERS=0 for a real deployment."""
from .config import Settings
from .db import Database
from .security import hash_password

DEMO_USERS = [
    ("alice@acme.test", "Alice Rao", "acme", "employee"),
    ("hannah@acme.test", "Hannah Verma", "acme", "hr"),
    ("felix@acme.test", "Felix Okafor", "acme", "finance"),
    ("ada@acme.test", "Ada Kapoor", "acme", "admin"),
    ("gary@globex.test", "Gary Lim", "globex", "employee"),
    ("grace@globex.test", "Grace Holt", "globex", "admin"),
]


def seed_demo_users(db: Database, settings: Settings) -> None:
    password_hash = hash_password(settings.demo_password)
    for email, name, tenant, role in DEMO_USERS:
        db.upsert_user(email, name, tenant, role, password_hash)
