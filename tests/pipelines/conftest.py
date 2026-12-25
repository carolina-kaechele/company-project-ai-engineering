"""Entorno de los tests del agente: sin .env, sin Supabase y con TinyDB en memoria."""
import os
import tempfile

import tinydb
from tinydb.storages import MemoryStorage

os.environ.setdefault("SECRET_KEY", "test-secret-key-solo-para-tests-0001")
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("NEXOVA_DATA_DIR", tempfile.mkdtemp(prefix="nexova-tests-"))

if tinydb.TinyDB.__name__ != "<lambda>":  # services/api/tests/conftest.py ya puede haberlo hecho
    _TinyDB = tinydb.TinyDB
    tinydb.TinyDB = lambda *args, **kwargs: _TinyDB(storage=MemoryStorage)
