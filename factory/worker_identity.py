"""The worker's identity on the lease API and in readiness reports.

Lives apart from worker_loop so pipeline setup can name the worker in a pre-flight error
without importing the polling loop.
"""
from __future__ import annotations

import os
import socket


def worker_id() -> str:
    return os.environ.get("FACTORY_WORKER_ID") or f"{socket.gethostname()}-{os.getpid()}"
