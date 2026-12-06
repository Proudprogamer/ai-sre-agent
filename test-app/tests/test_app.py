import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import app as appmod  # noqa: E402


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv("TAX_RATE", raising=False)
    monkeypatch.delenv("LOG_CHECKOUT_DISABLED", raising=False)
    appmod.CART.clear()
    yield


@pytest.fixture
def client():
    return appmod.app.test_client()


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.get_json() == {"status": "ok"}


def test_login(client):
    ok = client.post("/login", json={"username": "demo", "password": "demo-pass"})
    assert ok.status_code == 200 and "token" in ok.get_json()
    bad = client.post("/login", json={"username": "demo", "password": "x"})
    assert bad.status_code == 401


def test_cart_add_and_get(client):
    client.post("/cart", json={"sku": "A1", "price": 10.0, "qty": 2})
    client.post("/cart", json={"sku": "B2", "price": 5.0, "qty": 1})
    d = client.get("/cart").get_json()
    assert len(d["items"]) == 2 and d["total"] == 25.0


def test_checkout_default_tax(client):
    client.post("/cart", json={"sku": "A1", "price": 10.0, "qty": 2})
    d = client.post("/checkout").get_json()
    assert d["subtotal"] == 20.0 and d["tax"] == 1.6 and d["total"] == 21.6
    assert client.get("/cart").get_json()["items"] == []


def test_checkout_tax_from_env(client, monkeypatch):
    monkeypatch.setenv("TAX_RATE", "0.10")
    client.post("/cart", json={"sku": "A1", "price": 10.0, "qty": 1})
    assert client.post("/checkout").get_json()["total"] == 11.0


def test_checkout_empty_cart_is_400(client):
    assert client.post("/checkout").status_code == 400


def test_failure_is_logged_with_stack_trace(client, monkeypatch, caplog):
    monkeypatch.setenv("TAX_RATE", "not-a-number")
    client.post("/cart", json={"sku": "A1", "price": 10.0, "qty": 1})
    with caplog.at_level(logging.ERROR):
        r = client.post("/checkout")
    assert r.status_code == 500
    rec = [x for x in caplog.records if x.exc_info]
    assert rec and "TAX_RATE" in caplog.text


def test_checkout_logging_can_be_disabled(client, monkeypatch, caplog):
    monkeypatch.setenv("TAX_RATE", "not-a-number")
    monkeypatch.setenv("LOG_CHECKOUT_DISABLED", "true")
    client.post("/cart", json={"sku": "A1", "price": 10.0, "qty": 1})
    with caplog.at_level(logging.DEBUG):
        r = client.post("/checkout")
    assert r.status_code == 500 and caplog.text == ""


def test_feedback_logs_body(client, caplog):
    with caplog.at_level(logging.INFO):
        assert client.post("/feedback", json={"message": "hello"}).status_code == 200
    assert "hello" in caplog.text
