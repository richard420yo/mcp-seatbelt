import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from safety_core import *
key=b"hardware-core-test-key-32-bytes!!"
checks=[]
def check(name, cond): checks.append((name,bool(cond))); print(("PASS" if cond else "FAIL"),name)
# quorum bounds regression
check("quorum 11/16 passes", evaluate_quorum([True]*11+[False]*21,16))
check("quorum 10/16 fails", not evaluate_quorum([True]*10+[False]*22,16))
check("quorum active=32 no OOB", evaluate_quorum([True]*32,32))
check("quorum active=33 rejected", not evaluate_quorum([True]*32,33))
check("quorum active=0 rejected", not evaluate_quorum([True]*32,0))
check("quorum votes beyond active ignored", not evaluate_quorum([False]*16+[True]*16,16))
# auth fail-closed
f=b"telemetry-frame"; tag=sign_frame(f,key)
check("auth valid", verify_frame_auth(f,tag,key))
check("auth tampered frame rejected", not verify_frame_auth(f+b"x",tag,key))
check("auth wrong key rejected", not verify_frame_auth(f,tag,b"wrong-key-material-32-bytes-long!"))
check("auth empty tag rejected", not verify_frame_auth(f,b"",key))
check("auth short key rejected", not verify_frame_auth(f,tag,b"short"))
# framing
p=FrameParser(); good=encode_frame(b"hello")
check("frame roundtrip", p.feed(good)==[b"hello"])
bad=bytearray(encode_frame(b"hello")); bad[5]^=1
check("frame bitflip rejected", p.feed(bytes(bad))==[] and p.rejected>=1)
p2=FrameParser(); check("frame resync after noise", p2.feed(b"\x00\xffnoise"+good)==[b"hello"])
p3=FrameParser(); check("frame truncated waits", p3.feed(good[:5])==[] and p3.feed(good[5:])==[b"hello"])
# welford
w=Welford(); [w.push(x) for x in (2,4,4,4,5,5,7,9)]
check("welford mean/var", abs(w.mean-5)<1e-9 and abs(w.variance-4)<1e-9)
check("welford NaN rejected", not w.push(float('nan')))
# gate
g=SafetyGate(21000,60,10)
check("gate nominal verified", g.evaluate(tick=0,seq=1,blade_mv=18000,temp_c=40,corroborated=True,pii_flag=0)==(True,"VERIFIED"))
check("gate replay held", g.evaluate(tick=1,seq=1,blade_mv=18000,temp_c=40,corroborated=True,pii_flag=0)[1]=="REPLAY")
check("gate NaN held", g.evaluate(tick=1,seq=2,blade_mv=float('nan'),temp_c=40,corroborated=True,pii_flag=0)[1]=="NON_FINITE")
check("gate stale held", g.evaluate(tick=100,seq=3,blade_mv=18000,temp_c=40,corroborated=True,pii_flag=0)[1]=="STALE")
g2=SafetyGate(21000,60,10)
check("gate uncorroborated held", g2.evaluate(tick=0,seq=1,blade_mv=18000,temp_c=40,corroborated=False,pii_flag=0)[1]=="NEEDS_MORE_INFORMATION")
check("gate overvoltage CBF breach", g2.evaluate(tick=0,seq=2,blade_mv=25000,temp_c=40,corroborated=True,pii_flag=0)[1]=="CBF_BREACH")
check("gate PII held", g2.evaluate(tick=0,seq=3,blade_mv=18000,temp_c=40,corroborated=True,pii_flag=1)[1]=="PII_FLAG")
# dual bank
db=DualBank(key); db.commit_recent({"seq":10,"wh":500}); db.promote_to_cleared()
db.commit_recent({"seq":11,"wh":999})
check("resume returns last cleared not recent", db.resume()=={"seq":10,"wh":500})
db.cleared=({"seq":99,"wh":999999},db.cleared[1])
check("forged cleared bank rejected", db.resume() is None)
print(f"\n{sum(c for _,c in checks)}/{len(checks)} checks passed")

# --- time honesty + measurement noise (added 2026-12-14) ---
a=ClockInterval(1000.0, drift_ppm=15, since_sync_s=3600)
b=ClockInterval(1000.05, drift_ppm=15, since_sync_s=3600)
check("clock intervals overlap within drift", a.overlaps(b))
c=ClockInterval(2000.0, drift_ppm=15, since_sync_s=3600)
check("clock definitely_before", a.definitely_before(c) and not a.overlaps(c))
try:
    ClockInterval(float('nan'),15,10); check("clock NaN rejected", False)
except ValueError: check("clock NaN rejected", True)
m=Measurement(18000, sigma=50, age_s=1, max_age_s=10)
check("measurement within limit pessimistic", m.within_limit(21000))
m2=Measurement(20900, sigma=100, age_s=1, max_age_s=10)
check("measurement near limit held by noise", not m2.within_limit(21000))
m3=Measurement(18000, sigma=50, age_s=100, max_age_s=10)
check("stale measurement never within limit", m3.stale and not m3.within_limit(21000))
try:
    Measurement(float('inf'),1,0,10); check("measurement inf rejected", False)
except ValueError: check("measurement inf rejected", True)
print(f"\nTOTAL {sum(c for _,c in checks)}/{len(checks)} checks passed")

# --- resume references all states (added 2026-12-14) ---
sh=StateHistory(key)
sh.record_start({"seq":0,"wh":0})
sh.record_recent({"seq":11,"wh":999})
sh.record_held({"seq":11,"wh":999},"NEEDS_MORE_INFORMATION")
sh.promote_cleared({"seq":10,"wh":500})
ref=sh.resume_reference()
check("resume references start point", ref["start_point"]["state"]=={"seq":0,"wh":0})
check("resume references most recent", ref["most_recent"]["state"]["seq"]==11)
check("resume references held history", len(ref["held_history"])==1 and ref["held_history"][0]["reason"]=="NEEDS_MORE_INFORMATION")
check("actuation authority is last verified only", ref["actuation_authority"]=="last_verified" and ref["last_verified"]["state"]=={"seq":10,"wh":500})
sh.cleared=({"seq":99,"wh":999999}, sh.cleared[1])
ref2=sh.resume_reference()
check("tampered last verified loses authority but stays referenced", ref2["actuation_authority"] is None and ref2["last_verified"]["integrity"]=="TAMPERED")
print(f"\nTOTAL2 {sum(c for _,c in checks)}/{len(checks)} checks passed")

# --- concentration of energy (added 2026-12-15) ---
ec=EnergyConcentration(max_density=100.0, max_gradient=25.0, max_rate_per_s=5.0)
check("concentration nominal verified", ec.evaluate(density=50.0, neighbour_density=45.0, t=0.0)==(True,"VERIFIED"))
check("concentration over density held", ec.evaluate(density=150.0, neighbour_density=45.0, t=1.0)[1]=="CONCENTRATION_LIMIT")
check("concentration gradient held", ec.evaluate(density=90.0, neighbour_density=10.0, t=2.0)[1]=="GRADIENT_LIMIT")
ec2=EnergyConcentration(max_density=100.0, max_gradient=100.0, max_rate_per_s=5.0)
ec2.evaluate(density=10.0, neighbour_density=10.0, t=0.0)
check("concentration rate held", ec2.evaluate(density=40.0, neighbour_density=40.0, t=1.0)[1]=="CONCENTRATION_RATE")
check("concentration NaN held", ec2.evaluate(density=float('nan'), neighbour_density=10.0, t=2.0)[1]=="NON_FINITE")
check("concentration negative held", ec2.evaluate(density=-1.0, neighbour_density=10.0, t=2.0)[1]=="NEGATIVE_DENSITY")
try:
    EnergyConcentration(0,1,1); check("concentration invalid budget rejected", False)
except ValueError: check("concentration invalid budget rejected", True)
print(f"\nTOTAL3 {sum(c for _,c in checks)}/{len(checks)} checks passed")
