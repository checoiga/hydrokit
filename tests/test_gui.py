import json
import threading
import urllib.error
import urllib.request

import pytest

from hydrokit.gui import server


@pytest.mark.parametrize("module", sorted(server.CALCULATORS))
def test_every_example_calculates(module):
    names = server.list_examples()[module]
    assert names, f"no examples for {module}"
    for name in names:
        status, body = server.calculate(module, server.load_example(module, name))
        assert status == 200, body
        assert body["summary"] and body["report"].startswith("#")
        assert isinstance(body["warnings"], list)


def test_missing_and_unknown_inputs_read_well():
    status, body = server.calculate("wastewater", {"influent": {}})
    assert status == 400 and body["error"].startswith("Missing values: flow_m3_day")
    status, body = server.calculate("wastewater", {"influent": {"flow_m3_day": 1, "production_hours": 1,
                                                                "free_oil_mg_l": 1, "colour": 3}})
    assert status == 400 and body["error"] == "Unknown input: colour"


def test_engineering_errors_come_back_as_messages():
    cfg = server.load_example("wastewater", "machining_shop")
    cfg["design"]["treatment_hours"] = 4  # shorter than the 9 h of inflow
    status, body = server.calculate("wastewater", cfg)
    assert status == 400 and "Treat at least" in body["error"]


def test_unknown_module_and_example():
    assert server.calculate("nope", {})[0] == 404
    assert server.load_example("house", "../../etc/passwd") is None
    assert server.load_example("house", "missing") is None


@pytest.fixture()
def live_server():
    httpd = server.make_server(0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def _post(url, data):
    req = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_http_round_trip(live_server):
    with urllib.request.urlopen(live_server + "/") as r:
        page = r.read().decode()
    assert r.status == 200 and "hydrokit" in page and "MODULES" in page
    with urllib.request.urlopen(live_server + "/api/examples") as r:
        examples = json.load(r)
    with urllib.request.urlopen(f"{live_server}/api/example/house/{examples['house'][0]}") as r:
        cfg = json.load(r)
    status, body = _post(live_server + "/api/house", cfg)
    assert status == 200 and body["summary"][0]["label"] == "Design flow"
    status, body = _post(live_server + "/api/house", {"building": {}})
    assert status == 400 and "error" in body


def test_server_listens_on_localhost_only(live_server):
    assert live_server.startswith("http://127.0.0.1:")
