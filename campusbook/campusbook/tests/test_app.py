"""Application-wide behaviour: error format, health check, frontend."""

from tests.helpers import API, error_code


def test_unknown_routes_and_methods_use_the_error_format(client):
    missing = client.get(f"{API}/nothing-here")
    wrong_method = client.delete(f"{API}/auth/login")

    assert (missing.status_code, error_code(missing)) == (404, "not_found")
    assert (wrong_method.status_code, error_code(wrong_method)) == (405, "method_not_allowed")


def test_health_and_frontend_are_served(client):
    assert client.get(f"{API}/health").json() == {"status": "ok"}
    assert "CampusBook" in client.get("/").text
    assert client.get("/static/js/app.js").status_code == 200
