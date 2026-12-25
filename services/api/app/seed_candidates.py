"""Siembra los dos candidatos de prueba del BRIEFING de Autenticación Federada.

Uso (desde services/api):  uv run seed-candidates

`li-sub-alex-001` queda vinculado a Alex; `li-sub-unknown-999` no existe a propósito: es la
identidad del login rechazado.
"""
import os
import sys
from getpass import getpass

from pydantic import ValidationError

from app.auth_models import UserCreate
from app.services import federated
from app.services.users import CANDIDATE, create_user, get_user_by_email

USERS_SEED = [
    {
        "email": "candidate.linked@nexova.example",
        "name": "Alex Rivera",
        "linked_providers": [{"provider": "linkedin", "provider_user_id": "li-sub-alex-001"}],
    },
    {"email": "candidate.unlinked@nexova.example", "name": "Jordan Lee", "linked_providers": []},
]


def run(password: str) -> int:
    created = 0
    for row in USERS_SEED:
        if get_user_by_email(row["email"]) is not None:
            continue
        data = UserCreate(email=row["email"], password=password, name=row["name"])
        user = create_user(data, audience=CANDIDATE)
        for linked in row["linked_providers"]:
            federated.link(user["id"], linked["provider"], linked["provider_user_id"], row["email"])
        created += 1
    return created


def main() -> None:
    password = os.environ.get("SEED_USERS_PASSWORD") or getpass("Contraseña de los candidatos de prueba: ")
    try:
        print(f"Creados: {run(password)} candidatos.")
    except ValidationError as error:
        sys.exit(f"Contraseña no válida: {error.errors()[0]['msg']}")


if __name__ == "__main__":
    main()
