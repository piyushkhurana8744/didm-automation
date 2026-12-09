"""Explicit pytest plugin for safe local runs; mock transports remain available."""
import socket
import pytest


@pytest.fixture(autouse=True)
def deny_real_network(monkeypatch):
    original = socket.socket.connect
    original_ex = socket.socket.connect_ex
    def connect(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise AssertionError("Real network disabled in local verification")
        return original(sock, address)
    def connect_ex(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            raise AssertionError("Real network disabled in local verification")
        return original_ex(sock, address)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
