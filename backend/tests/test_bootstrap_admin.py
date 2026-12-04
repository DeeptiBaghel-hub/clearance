from dataclasses import replace

import pytest

from app.bootstrap_admin import provision_admin
from app.db import Database
from app.security import verify_password


def test_bootstrap_provisions_only_the_first_tenant_admin(settings, tmp_path):
    settings = replace(settings, db_path=tmp_path / "bootstrap.db")
    provision_admin(
        settings,
        tenant="New-Co",
        name="Company Admin",
        email="admin@new-co.example",
        password="a-long-initial-password",
    )
    row = Database(settings.db_path).get_user("ADMIN@NEW-CO.EXAMPLE")
    assert row["tenant"] == "new-co"
    assert row["role"] == "admin"
    assert row["must_change_password"] == 1
    assert verify_password("a-long-initial-password", row["password_hash"])

    with pytest.raises(ValueError, match="already has users"):
        provision_admin(
            settings,
            tenant="new-co",
            name="Second Admin",
            email="second@new-co.example",
            password="another-long-initial-password",
        )


def test_bootstrap_rejects_weak_password_and_invalid_tenant(settings, tmp_path):
    settings = replace(settings, db_path=tmp_path / "bootstrap.db")
    with pytest.raises(ValueError, match="12 and 200"):
        provision_admin(
            settings, tenant="company", name="Admin", email="admin@company.example", password="short"
        )
    with pytest.raises(ValueError, match="Tenant"):
        provision_admin(
            settings, tenant="../company", name="Admin", email="admin@company.example",
            password="long-enough-password",
        )
