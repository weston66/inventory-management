"""
Tests for the restocking endpoints (recommendations and submitted orders).
"""
import json
from datetime import date, timedelta

import pytest

import mock_data

FULL_RESTOCK_COST = 80120.48  # every forecast item at its forecasted quantity


@pytest.fixture(autouse=True)
def isolated_restock_orders(tmp_path, monkeypatch):
    """Point order storage at a temp file so tests never touch real data."""
    orders_file = tmp_path / "restock_orders.json"
    orders_file.write_text("[]\n")
    monkeypatch.setattr(mock_data, "RESTOCK_ORDERS_FILE", str(orders_file))
    monkeypatch.setattr(mock_data, "restock_orders", [])
    return orders_file


class TestRestockRecommendations:
    """Test suite for GET /api/restocking/recommendations."""

    def test_zero_budget_recommends_nothing(self, client):
        response = client.get("/api/restocking/recommendations?budget=0")
        assert response.status_code == 200

        data = response.json()
        assert data["items"] == []
        assert data["total_cost"] == 0
        assert len(data["skipped"]) == 9

    def test_large_budget_recommends_everything(self, client):
        response = client.get("/api/restocking/recommendations?budget=100000")
        data = response.json()

        assert len(data["items"]) == 9
        assert data["skipped"] == []
        assert data["total_cost"] == pytest.approx(FULL_RESTOCK_COST)
        assert data["remaining_budget"] == pytest.approx(100000 - FULL_RESTOCK_COST)

    @pytest.mark.parametrize("budget", [1000, 5000, 25000, 50000, 79000])
    def test_total_never_exceeds_budget(self, client, budget):
        data = client.get(f"/api/restocking/recommendations?budget={budget}").json()

        assert data["total_cost"] <= budget
        assert data["total_cost"] == pytest.approx(sum(i["line_total"] for i in data["items"]))

    def test_increasing_trend_items_come_first(self, client):
        data = client.get("/api/restocking/recommendations?budget=100000").json()

        trends = [item["trend"] for item in data["items"]]
        order = {"increasing": 0, "stable": 1, "decreasing": 2}
        assert trends == sorted(trends, key=order.get)

    def test_line_totals_match_quantity_and_cost(self, client):
        data = client.get("/api/restocking/recommendations?budget=100000").json()

        for item in data["items"]:
            assert item["line_total"] == pytest.approx(item["quantity"] * item["unit_cost"])

    def test_negative_budget_rejected(self, client):
        response = client.get("/api/restocking/recommendations?budget=-1")
        assert response.status_code == 400

    def test_budget_required(self, client):
        response = client.get("/api/restocking/recommendations")
        assert response.status_code == 422


class TestRestockOrders:
    """Test suite for /api/restocking/orders."""

    def test_no_orders_initially(self, client):
        response = client.get("/api/restocking/orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_order(self, client):
        response = client.post("/api/restocking/orders", json={"budget": 25000})
        assert response.status_code == 201

        order = response.json()
        assert order["order_number"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert order["budget"] == 25000
        assert 0 < order["total_cost"] <= 25000
        assert len(order["items"]) > 0

    def test_order_matches_recommendation(self, client):
        recommendation = client.get("/api/restocking/recommendations?budget=25000").json()
        order = client.post("/api/restocking/orders", json={"budget": 25000}).json()

        assert order["items"] == recommendation["items"]
        assert order["total_cost"] == recommendation["total_cost"]

    def test_delivery_uses_longest_lead_time(self, client):
        order = client.post("/api/restocking/orders", json={"budget": 100000}).json()

        longest = max(item["lead_time_days"] for item in order["items"])
        assert order["lead_time_days"] == longest
        expected = date.fromisoformat(order["order_date"]) + timedelta(days=longest)
        assert order["expected_delivery"] == expected.isoformat()

    def test_budget_too_small_rejected(self, client):
        response = client.post("/api/restocking/orders", json={"budget": 100})
        assert response.status_code == 400

    def test_negative_budget_rejected(self, client):
        response = client.post("/api/restocking/orders", json={"budget": -5})
        assert response.status_code == 400

    def test_orders_listed_newest_first(self, client):
        client.post("/api/restocking/orders", json={"budget": 10000})
        client.post("/api/restocking/orders", json={"budget": 20000})

        data = client.get("/api/restocking/orders").json()
        assert [o["order_number"] for o in data] == ["RST-0002", "RST-0001"]

    def test_order_saved_to_file(self, client, isolated_restock_orders):
        client.post("/api/restocking/orders", json={"budget": 25000})

        saved = json.loads(isolated_restock_orders.read_text())
        assert len(saved) == 1
        assert saved[0]["order_number"] == "RST-0001"


class TestDemandForecastCostFields:
    """The forecast data now carries pricing used by restocking."""

    def test_demand_includes_cost_and_lead_time(self, client):
        data = client.get("/api/demand").json()

        for forecast in data:
            assert forecast["unit_cost"] > 0
            assert forecast["lead_time_days"] > 0
