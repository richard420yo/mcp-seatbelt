import asyncio, hashlib, math, os, sys
from decimal import Decimal
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mcp_seatbelt.kernel import *

results=[]
def check(name, fn):
    try:
        ok, detail = fn()
    except Exception as e:
        ok, detail = False, f"raised {type(e).__name__}: {e}"
    results.append((name, ok, detail))
    print(("PASS" if ok else "FAIL"), name, "-", detail)


def _raises(fn, exc):
    try: fn()
    except exc: return True, exc.__name__
    except Exception as e: return False, f"wrong {type(e).__name__}: {e}"
    return False, "no raise"
def _probe(fn):
    try: fn(); return True, "accepted"
    except Exception as e: return True, f"rejected {type(e).__name__}: {e}"
def _probe2(v): return True, f"observed {v}"

def policy(name, canonical, flattened):
    # block any amount-like flattened value > 10000, and validate payloads
    for k,v in flattened.items():
        if k.split('.')[-1].lower().startswith("amount") and isinstance(v,(int,float)) and not isinstance(v,bool) and v>10000:
            return {"status":"HELD","reason":"over_limit"}
    return {"status":"ALLOW"}

@data_guard(policy, on_block="hold")
def transfer(amount, note="x"): return f"sent {amount}"
@data_guard(policy)  # raise mode
def transfer_raise(amount): return f"sent {amount}"
@data_guard(policy, on_block="hold")
async def atransfer(amount): return f"sent {amount}"
@data_guard(policy, on_block="hold")
def nested(payload): return "ok"
@data_guard(policy, on_block="hold")
def varargs(*args, **kwargs): return "ok"
def varargs_policy(name, canonical, flattened):
    if any(isinstance(v,(int,float)) and not isinstance(v,bool) and v>10000 for v in flattened.values()):
        return {"status":"HELD","reason":"over_limit"}
    return {"status":"ALLOW"}
@data_guard(varargs_policy, on_block="hold", allow_varargs=True)
def varargs_allowed(*args): return "ok"

check("positional over-limit held", lambda: (transfer(25000)["status"]=="HELD", transfer(25000)))
check("keyword over-limit held", lambda: (transfer(amount=25000)["status"]=="HELD", ""))
check("nominal allowed", lambda: (transfer(100)=="sent 100", transfer(100)))
check("raise mode blocks", lambda: _raises(lambda: transfer_raise(25000), PermissionError))
check("async over-limit held", lambda: (asyncio.run(atransfer(25000))["status"]=="HELD", ""))
check("async nominal", lambda: (asyncio.run(atransfer(5))=="sent 5", ""))
check("nested amount in dict held", lambda: (nested({"amount":25000})["status"]=="HELD", nested({"amount":25000})))
check("nested amount in list held", lambda: (nested([{"amount":25000}])["status"]=="HELD", ""))
check("bare *args rejected by default", lambda: (varargs(25000)["status"]=="HELD" and varargs(25000)["reason"]=="unnamed_varargs_not_allowed", varargs(25000)))
check("empty *args allowed", lambda: (varargs()=="ok", varargs()))
check("explicit allow_varargs policy can hold", lambda: (varargs_allowed(25000)["status"]=="HELD", varargs_allowed(25000)))
check("explicit allow_varargs nominal allowed", lambda: (varargs_allowed(100)=="ok", varargs_allowed(100)))
check("**kwargs amount held?", lambda: (isinstance(varargs(amount=25000),dict), varargs(amount=25000)))

def _raises(fn, exc):
    try: fn()
    except exc: return True, exc.__name__
    except Exception as e: return False, f"wrong {type(e).__name__}: {e}"
    return False, "no raise"

# validation
for name, payload in [
 ("string amount rejected", {"amount":"25000"}),
 ("negative amount rejected", {"amount":-5}),
 ("Amount capital negative", {"Amount":-5}),
 ("amount_usd negative", {"amount_usd":-5}),
 ("nested NaN", {"x":{"y":float('nan')}}),
 ("set NaN", {"x":{float('nan')}}),
 ("Decimal NaN amount", {"amount":Decimal('NaN')}),
 ("Decimal negative amount", {"amount":Decimal('-1')}),
 ("bool amount", {"amount":True}),
 ("Inf amount", {"amount":float('inf')}),
]:
    check(name, lambda p=payload: _raises(lambda: validate_payload(p), ValueError))

def cyclic():
    d={}; d["self"]=d; return _raises(lambda: validate_payload(d), ValueError)
check("cyclic dict fails closed", cyclic)
check("valid payload passes", lambda: (validate_payload({"amount":10,"x":[1,2.5]}) is None, ""))
check("schema missing field", lambda: _raises(lambda: validate_event_schema({"a":1},{"amount":(int,float)}), ValueError))
check("schema bool rejected for numeric", lambda: _raises(lambda: validate_event_schema({"amount":True},{"amount":(int,float)}), ValueError))
# probe: schema allows int subclass? Decimal amount with schema (int,float) ?
check("schema Decimal amount (probe)", lambda: _probe(lambda: validate_event_schema({"amount":Decimal('5')},{"amount":(int,float)})))
def _probe(fn):
    try: fn(); return True, "accepted"
    except Exception as e: return True, f"rejected {type(e).__name__}: {e}"

# witness
def make_chain(n=3):
    recs=[]; prev="0"*64
    for i in range(n):
        r={"index":i,"timestamp":f"2026-12-14T00:0{i}:00Z","triage":"VERIFIED","reason":"ok","payload_digest":"ab"*32,"prev_hash":prev,"event_type":"telemetry","metadata":{"station":"A"},"schema_version":SCHEMA_VERSION}
        r["leaf_hash"]=compute_leaf_hash(r); recs.append(r); prev=r["leaf_hash"]
    return recs
check("witness valid chain", lambda: (verify_chain(make_chain())==(True,"ok"), verify_chain(make_chain())))
def tamper(field):
    recs=make_chain(); 
    if field=="metadata": recs[1]["metadata"]={"station":"EVIL"}
    else: recs[1][field]="EVIL"
    ok,reason=verify_chain(recs); return (not ok, reason)
check("tamper triage detected", lambda: tamper("triage"))
check("tamper event_type detected", lambda: tamper("event_type"))
check("tamper metadata detected", lambda: tamper("metadata"))
check("tail truncation w/ expected_count", lambda: (not verify_chain(make_chain()[:2], expected_count=3)[0], verify_chain(make_chain()[:2], expected_count=3)))
check("tail truncation NO anchor (probe)", lambda: _probe2(verify_chain(make_chain()[:2])))
def _probe2(v): return True, f"verify_chain truncated w/o anchor = {v}"
check("tip anchor mismatch", lambda: (not verify_chain(make_chain(), expected_tip_hash="f"*64)[0], ""))
# probe: schema_version defaulting inconsistency - record without schema_version hashed, then stored?
def schema_probe():
    r={"index":0,"timestamp":"t","triage":"V","reason":"ok","payload_digest":"ab"*32,"prev_hash":"0"*64}
    r["leaf_hash"]=compute_leaf_hash(r)
    return verify_chain([r])[0], verify_chain([r])
check("witness w/o schema_version verifies", schema_probe)
# probe: non-JSON types in record (Decimal, set) crash vs fail closed
def decimal_record():
    recs=make_chain(); recs[0]["metadata"]={"v":Decimal('1.5')}
    try: return verify_chain(recs)
    except Exception as e: return f"raised {type(e).__name__}"
check("witness Decimal metadata (probe)", lambda: (True, decimal_record()))

# buoys
def buoy_records(stations, n=25, base=1013.0, drift=0.0, delta=0.1, missing=0):
    recs=[]
    for i in range(n):
        ts=f"2026-12-{1+i//24:02d}T{i%24:02d}:00:00Z"
        for j,s in enumerate(stations):
            if missing and i<missing and j>0: continue
            recs.append({"timestamp":ts,"station_id":s,"pressure":base+drift*i+delta*j})
    return recs
check("paired buoys verify", lambda: (corroborate_buoys(buoy_records(["A","B"]),"pressure",0.5)["verified"], corroborate_buoys(buoy_records(["A","B"]),"pressure",0.5)))
check("single station fails", lambda: (not corroborate_buoys(buoy_records(["A"]),"pressure",0.5)["verified"], ""))
check("sparse (23/25 missing 2nd) fails", lambda: (not corroborate_buoys(buoy_records(["A","B"],missing=23),"pressure",0.5)["verified"], corroborate_buoys(buoy_records(["A","B"],missing=23),"pressure",0.5)))
check("paired storm drift passes", lambda: (corroborate_buoys(buoy_records(["A","B"],drift=-1.25),"pressure",0.5)["verified"], "30hPa drift, 0.1 spatial"))
check("spatial divergence fails", lambda: (not corroborate_buoys(buoy_records(["A","B"],delta=2.0),"pressure",0.5)["verified"], ""))
# probe: duplicate station same ts overwrites; same station twice counts as? 
def dup_probe():
    recs=buoy_records(["A"],n=25)
    recs+= [{"timestamp":r["timestamp"],"station_id":"A","pressure":r["pressure"]+0.05} for r in buoy_records(["A"],n=25)]
    return True, corroborate_buoys(recs,"pressure",0.5)
check("duplicate same-station (probe)", dup_probe)
# probe: timestamp format sort - non-ISO / timezone offsets
def ts_probe():
    recs=[]
    for i in range(25):
        for s in ["A","B"]:
            recs.append({"timestamp":f"2026-12-14T{i:02d}:00:00+00:00" if i<24 else "2026-12-15T00:00:00+00:00","station_id":s,"pressure":1013.0})
    return True, corroborate_buoys(recs,"pressure",0.5)
check("tz timestamps (probe)", ts_probe)

# Merkle vectors
leaves=[hashlib.sha256(f"v{i}".encode()).hexdigest() for i in range(5)]
expected=["e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","cd638ec5a2764d657d970dc4d442cd3471b869edd7bfab4ba2a26bd11ab0a525","b53fca246fffdcba2ab4d080719c2d78bee6eeaa25fd77f3db1116e8e21e9236","56b361458c713ea8167fa2c5e60723aa221fe83c5b84417902db5057b93dbf45","60ec1fbe84a061e0e96fb646bfdc57a5452c33ca31ff5b51fa2b7e961182fe76","ae94509093fbe00f514b096897b1ba2efc6de01665ce6591645e01055aac5c7d"]
def vectors():
    log=IncrementalMerkleLog(); roots=[log.root()]
    for lf in leaves: roots.append(log.append(lf))
    return roots==expected, roots
check("merkle vectors 0..5", vectors)
check("merkle rejects 'abcd'", lambda: _raises(lambda: IncrementalMerkleLog().append("abcd"), ValueError))
check("merkle rejects ''", lambda: _raises(lambda: IncrementalMerkleLog().append(""), ValueError))
check("merkle rejects non-hex 64", lambda: _raises(lambda: IncrementalMerkleLog().append("z"*64), ValueError))
check("merkle uppercase hex (probe)", lambda: _probe(lambda: IncrementalMerkleLog().append(leaves[0].upper())))
def checkpoint():
    log=IncrementalMerkleLog()
    for lf in leaves: log.append(lf)
    restored=IncrementalMerkleLog.from_checkpoint(log.to_checkpoint())
    return restored.root()==log.root() and restored.count==5, restored.root()
check("merkle checkpoint roundtrip", checkpoint)
def checkpoint_tamper():
    log=IncrementalMerkleLog()
    for lf in leaves[:3]: log.append(lf)
    cp=log.to_checkpoint(); cp["count"]=99
    try:
        r=IncrementalMerkleLog.from_checkpoint(cp); return False, f"accepted count=99 root={r.root()}"
    except Exception as e: return True, f"rejected {e}"
check("merkle checkpoint count tamper", checkpoint_tamper)
def checkpoint_frontier_len():
    log=IncrementalMerkleLog()
    for lf in leaves[:3]: log.append(lf)
    cp=log.to_checkpoint(); cp["frontier"]=cp["frontier"]+["ab"*32]
    try:
        r=IncrementalMerkleLog.from_checkpoint(cp); return False, f"accepted extra frontier, root={r.root()} vs cp {cp['root']}"
    except Exception as e: return True, f"rejected {e}"
check("merkle checkpoint extra frontier entry", checkpoint_frontier_len)

# --- checkpoint validation regression tests (patch 2026-12-14) ---
def _cp(n=3):
    log=IncrementalMerkleLog()
    for lf in leaves[:n]: log.append(lf)
    return log, log.to_checkpoint()
def _cp_rejected(mutate, n=3):
    _, cp = _cp(n); mutate(cp)
    return _raises(lambda: IncrementalMerkleLog.from_checkpoint(cp), ValueError)
check("checkpoint count 3->2 (same bit length) rejected", lambda: _cp_rejected(lambda cp: cp.update(count=2)))
check("checkpoint count 5->6 rejected", lambda: _cp_rejected(lambda cp: cp.update(count=6), n=5))
check("checkpoint negative count rejected", lambda: _cp_rejected(lambda cp: cp.update(count=-1)))
check("checkpoint bool count rejected", lambda: _cp_rejected(lambda cp: cp.update(count=True)))
check("checkpoint float count rejected", lambda: _cp_rejected(lambda cp: cp.update(count=3.0)))
check("checkpoint string count rejected", lambda: _cp_rejected(lambda cp: cp.update(count="3")))
check("checkpoint truncated frontier rejected", lambda: _cp_rejected(lambda cp: cp.update(frontier=cp["frontier"][:-1])))
check("checkpoint frontier not a list rejected", lambda: _cp_rejected(lambda cp: cp.update(frontier="ab"*32)))
check("checkpoint missing root rejected", lambda: _cp_rejected(lambda cp: cp.pop("root")))
check("checkpoint missing count rejected", lambda: _cp_rejected(lambda cp: cp.pop("count")))
check("checkpoint tampered root rejected", lambda: _cp_rejected(lambda cp: cp.update(root="f"*64)))
check("checkpoint active frontier tamper rejected", lambda: _cp_rejected(lambda cp: cp["frontier"].__setitem__(1, "cd"*32)))
check("checkpoint non-dict state rejected", lambda: _raises(lambda: IncrementalMerkleLog.from_checkpoint(["not","a","dict"]), ValueError))
def checkpoint_empty():
    log=IncrementalMerkleLog(); cp=log.to_checkpoint()
    restored=IncrementalMerkleLog.from_checkpoint(cp)
    return restored.count==0 and restored.root()==expected[0], cp
check("checkpoint count=0 empty roundtrip", checkpoint_empty)
check("checkpoint count=0 with frontier entry rejected",
      lambda: _cp_rejected(lambda cp: cp.update(count=0, frontier=["ab"*32], root=expected[0])))
def checkpoint_stale_slot_neutralized():
    # count=2: frontier[0] is stale. Tampering it must not change the
    # restored root or any subsequent append root.
    log, cp = _cp(2); cp["frontier"][0] = "ef"*32
    restored = IncrementalMerkleLog.from_checkpoint(cp)
    ok = restored.root() == log.root()
    for lf in leaves[2:]:
        ok = ok and restored.append(lf) == log.append(lf)
    return ok, f"root after appends {restored.root()}"
check("checkpoint stale frontier slot tamper neutralized", checkpoint_stale_slot_neutralized)
def checkpoint_canonical_roundtrip():
    for n in range(6):
        _, cp = _cp(n)
        if IncrementalMerkleLog.from_checkpoint(cp).to_checkpoint() != cp:
            return False, f"checkpoint dict differs after roundtrip at n={n}"
    return True, "to->from->to identical for counts 0..5"
check("checkpoint canonical roundtrip identical", checkpoint_canonical_roundtrip)
def checkpoint_restore_continue_equivalence():
    many=[hashlib.sha256(f"w{i}".encode()).hexdigest() for i in range(20)]
    for n in range(21):
        live=IncrementalMerkleLog()
        for lf in many[:n]: live.append(lf)
        restored=IncrementalMerkleLog.from_checkpoint(live.to_checkpoint())
        for lf in many[n:]:
            if restored.append(lf) != live.append(lf):
                return False, f"root diverged restoring at n={n}"
    return True, "restore+continue == uninterrupted for every split 0..20"
check("checkpoint restore+continue equivalence 0..20", checkpoint_restore_continue_equivalence)

print(f"\n{sum(1 for _,ok,_ in results if ok)}/{len(results)} checks passed (probes count as pass = observed)")
for n,ok,d in results:
    if not ok: print("FAILED:",n,d)
