import json, subprocess, sys
sys.path.insert(0, ".")
from mcp_seatbelt.server import handle_request

def call(name, args):
    r = handle_request({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":args}})
    return json.loads(r["result"]["content"][0]["text"])

def test_initialize_and_list():
    r = handle_request({"jsonrpc":"2.0","id":1,"method":"initialize","params":{}})
    assert r["result"]["serverInfo"]["name"] == "mcp-seatbelt-decoded-space"
    r = handle_request({"jsonrpc":"2.0","id":2,"method":"tools/list"})
    assert [t["name"] for t in r["result"]["tools"]] == ["transfer_demo", "seatbelt_status"]

def test_gated_demo():
    assert call("transfer_demo", {"amount": 100})["status"] == "SENT"
    held = call("transfer_demo", {"amount": 25000})
    assert held["status"] == "HELD" and held["reason"] == "over_limit"
    held = call("transfer_demo", {"amount": "25000"})
    assert held["status"] == "HELD" and "validation_failed" in held["reason"]
    assert call("transfer_demo", {})["status"] == "HELD"

def test_unknown():
    r = handle_request({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"nope","arguments":{}}})
    assert r["error"]["code"] == -32602
    assert handle_request({"jsonrpc":"2.0","method":"notifications/initialized"}) is None

def test_stdio_subprocess():
    inp = "\n".join(json.dumps(x) for x in [
        {"jsonrpc":"2.0","id":1,"method":"initialize","params":{}},
        {"jsonrpc":"2.0","method":"notifications/initialized"},
        {"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"seatbelt_status","arguments":{}}},
    ]) + "\n"
    out = subprocess.run([sys.executable, "-m", "mcp_seatbelt.server"],
                         input=inp, capture_output=True, text=True, timeout=30)
    lines = [json.loads(l) for l in out.stdout.strip().splitlines()]
    assert len(lines) == 2 and lines[0]["id"] == 1 and lines[1]["id"] == 2

if __name__ == "__main__":
    test_initialize_and_list(); test_gated_demo(); test_unknown(); test_stdio_subprocess()
    print("server 4/4")
