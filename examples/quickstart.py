from mcp_seatbelt import data_guard

def policy(name, canonical, flattened):
    for k, v in flattened.items():
        if k.split('.')[-1].lower().startswith("amount") and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 10000:
            return {"status": "HELD", "reason": "over_limit"}
    return {"status": "ALLOW"}

@data_guard(policy, on_block="hold")
def transfer(amount, note="x"):
    return f"sent {amount}"

print(transfer(100))       # sent 100
print(transfer(25000))     # HELD over_limit
print(transfer("25000"))   # HELD validation_failed
print(transfer(-5))        # HELD validation_failed
