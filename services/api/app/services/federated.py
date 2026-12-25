"""Vínculos con proveedores externos y estados de OAuth (TinyDB, data/auth.json).

Vincular y entrar comparten proveedor, pero no lógica: cada `state` se emite para una sola
de las dos cosas y no sirve para la otra.
"""
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Literal

from tinydb import Query

from app.database import federated_identities_table, oauth_states_table

Q = Query()
STATE_MINUTES = 10
_lock = Lock()

Purpose = Literal["link", "login"]


class IdentityTakenError(Exception):
    """Esa identidad ya es de otra cuenta, o la cuenta ya tiene otra de ese proveedor."""


def _hash(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def new_state(purpose: Purpose, user_id: str | None = None) -> str:
    """Valor aleatorio de un solo uso. Se guarda su hash, no el valor."""
    state = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    with _lock:
        oauth_states_table.remove(Q.expires_at < now.isoformat())
        oauth_states_table.insert({
            "state_hash": _hash(state), "purpose": purpose, "user_id": user_id,
            "expires_at": (now + timedelta(minutes=STATE_MINUTES)).isoformat(),
        })
    return state


def consume_state(state: str, purpose: Purpose, user_id: str | None = None) -> bool:
    """True una sola vez, y solo para el flujo y la persona que lo pidieron."""
    with _lock:
        doc = oauth_states_table.get(Q.state_hash == _hash(state))
        if doc is None:
            return False
        oauth_states_table.remove(doc_ids=[doc.doc_id])
    return (
        doc["purpose"] == purpose and doc["user_id"] == user_id
        and doc["expires_at"] > datetime.now(UTC).isoformat()
    )


def find(provider: str, provider_user_id: str) -> dict | None:
    doc = federated_identities_table.get(
        (Q.provider == provider) & (Q.provider_user_id == provider_user_id)
    )
    return dict(doc) if doc is not None else None


def links_of(user_id: str) -> list[dict]:
    return [dict(doc) for doc in federated_identities_table.search(Q.user_id == user_id)]


def link(user_id: str, provider: str, provider_user_id: str, email: str) -> dict:
    with _lock:
        if find(provider, provider_user_id) or any(l["provider"] == provider for l in links_of(user_id)):
            raise IdentityTakenError
        doc = {
            "user_id": user_id, "provider": provider, "provider_user_id": provider_user_id,
            "email_at_link_time": email, "linked_at": datetime.now(UTC).isoformat(),
        }
        federated_identities_table.insert(doc)
    return doc


def unlink(user_id: str, provider: str) -> dict | None:
    """El vínculo borrado, o None si no había."""
    with _lock:
        doc = next((l for l in links_of(user_id) if l["provider"] == provider), None)
        if doc:
            federated_identities_table.remove((Q.user_id == user_id) & (Q.provider == provider))
    return doc
