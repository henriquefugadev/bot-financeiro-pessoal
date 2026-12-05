"""Entrypoint da Python Function no Vercel.

O código fica em backend/app; aqui só ajustamos o sys.path e expomos `app`.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

from app.main import app  # noqa: E402,F401
