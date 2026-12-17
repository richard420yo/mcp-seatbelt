"""Multi-domain public feed snapshot for the 30-day baseline.
Feeds: NOAA buoy via suite script separately; this adds river, tide, weather,
Kp, geomag. Each feed: fetch, schema sanity, finite-number check, verdict.
Honest labels: VERIFIED = fetched + sane; NEEDS_MORE_INFORMATION = fetched
but incomplete; HTTP_BLOCKED / ERROR recorded as-is."""
import json, math, urllib.request, datetime

def fetch(url):
    req=urllib.request.Request(url,headers={"User-Agent":"DecodedSpace-30day-baseline"})
    with urllib.request.urlopen(req,timeout=20) as r: return r.status, r.read()

def sane_numbers(vals):
    return all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in vals)

out={"timestamp_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"feeds":{}}
# USGS river
try:
    s,b=fetch("https://waterservices.usgs.gov/nwis/iv/?format=json&sites=02336000&parameterCd=00060,00065")
    d=json.loads(b); series=d["value"]["timeSeries"]; vals=[]
    times=[]
    for ts in series:
        pts=ts["values"][0]["value"]
        if pts:
            vals.append(float(pts[-1]["value"])); times.append(pts[-1].get("dateTime"))
    out["feeds"]["usgs_river_chattahoochee"]={"verdict":"VERIFIED" if vals and sane_numbers(vals) else "NEEDS_MORE_INFORMATION","latest_values":vals,"observation_times":times}
except Exception as e: out["feeds"]["usgs_river_chattahoochee"]={"verdict":"ERROR","error":str(e)}
# NOAA tide
try:
    s,b=fetch("https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?date=latest&station=8670870&product=water_level&datum=MLLW&units=english&time_zone=gmt&format=json")
    d=json.loads(b); v=float(d["data"][-1]["v"])
    out["feeds"]["noaa_tide_fort_pulaski"]={"verdict":"VERIFIED" if sane_numbers([v]) else "NEEDS_MORE_INFORMATION","water_level_ft":v,"time":d["data"][-1]["t"]}
except Exception as e: out["feeds"]["noaa_tide_fort_pulaski"]={"verdict":"ERROR","error":str(e)}
# Open-Meteo weather
try:
    s,b=fetch("https://api.open-meteo.com/v1/forecast?latitude=34.1&longitude=-83.1&current=temperature_2m,relative_humidity_2m,wind_speed_10m,pressure_msl,precipitation&timezone=UTC")
    d=json.loads(b); cur=d["current"]; vals=[cur[k] for k in ("temperature_2m","relative_humidity_2m","wind_speed_10m","pressure_msl","precipitation")]
    out["feeds"]["open_meteo_n_georgia"]={"verdict":"VERIFIED" if sane_numbers(vals) else "NEEDS_MORE_INFORMATION","current":cur}
except Exception as e: out["feeds"]["open_meteo_n_georgia"]={"verdict":"ERROR","error":str(e)}
# SWPC Kp
try:
    s,b=fetch("https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json")
    d=json.loads(b); kp=float(d[-1]["Kp"])
    out["feeds"]["swpc_kp"]={"verdict":"VERIFIED" if sane_numbers([kp]) else "NEEDS_MORE_INFORMATION","kp":kp,"time_tag":d[-1]["time_tag"]}
except Exception as e: out["feeds"]["swpc_kp"]={"verdict":"ERROR","error":str(e)}
# Law stack v2 (fixed 2026-12-14 night): use each feed's ACTUAL observation
# timestamp, not fetch time. v1 built every clock interval around the same
# "now", so overlap was trivially true -- a tautology, not corroboration.
# Correct semantics: feeds sample at different cadences, so cross-feed
# overlap is not expected. Each feed is checked for freshness against its
# own cadence budget; stale -> NEEDS_MORE_INFORMATION. Measurement bounds
# use the real observation age. Sigmas remain labeled ASSUMPTIONS.
import sys, os
sys.path.insert(0, os.path.expanduser("~/workspace/decoded-space-hardware-core"))
def parse_ts(v):
    if not v: return None
    try:
        if v.endswith("Z"): v=v[:-1]+"+00:00"
        d=datetime.datetime.fromisoformat(v)
        if d.tzinfo is None: d=d.replace(tzinfo=datetime.timezone.utc)
        return d.timestamp()
    except Exception:
        try:
            return datetime.datetime.strptime(v,"%Y-%m-%d %H:%M").replace(tzinfo=datetime.timezone.utc).timestamp()
        except Exception: return None
try:
    from safety_core import ClockInterval, Measurement
    now=datetime.datetime.now(datetime.timezone.utc).timestamp()
    # feed -> (observation epoch or None, max_age_s by cadence, resolution_s)
    f=out["feeds"]
    river_times=[parse_ts(t) for t in f.get("usgs_river_chattahoochee",{}).get("observation_times",[])]
    obs={
      "usgs_river_chattahoochee": (min([t for t in river_times if t],default=None), 7200, 900),
      "noaa_tide_fort_pulaski": (parse_ts(f.get("noaa_tide_fort_pulaski",{}).get("time")), 3600, 360),
      "open_meteo_n_georgia": (parse_ts(f.get("open_meteo_n_georgia",{}).get("current",{}).get("time")), 7200, 3600),
      "swpc_kp": (parse_ts(f.get("swpc_kp",{}).get("time_tag")), 21600, 10800),
    }
    per_feed={}; stale=[]
    for name,(t,max_age,res) in obs.items():
        if name not in f or f[name].get("verdict")=="ERROR": continue
        if t is None:
            per_feed[name]={"observation_time_utc":None,"fresh":False,"note":"no observation timestamp in payload"}
            stale.append(name); continue
        age=max(0.0, now-t)
        ci=ClockInterval(t, drift_ppm=15, since_sync_s=age)
        half=max(ci.t_max-t, res/2)
        fresh=age<=max_age
        per_feed[name]={
          "observation_time_utc":datetime.datetime.fromtimestamp(t,datetime.timezone.utc).isoformat(),
          "age_s":round(age,1),"max_age_s":max_age,"fresh":fresh,
          "clock_interval_utc":[datetime.datetime.fromtimestamp(t-half,datetime.timezone.utc).isoformat(),
                                datetime.datetime.fromtimestamp(t+half,datetime.timezone.utc).isoformat()]}
        if not fresh:
            stale.append(name)
            if f[name].get("verdict")=="VERIFIED": f[name]["verdict"]="NEEDS_MORE_INFORMATION"
            f[name]["stale_reason"]=f"observation age {round(age)}s exceeds cadence budget {max_age}s"
    def bound(name,value,sigma):
        t,max_age,_=obs[name]
        if t is None: return None
        m=Measurement(value,sigma=sigma,age_s=max(0.0,now-t),max_age_s=max_age)
        lo,hi=m.bounds(); return {"bounds":[lo,hi],"sigma_assumption":sigma,"age_s":round(m.age_s,1),"stale":m.stale}
    bounds={}
    tide=f.get("noaa_tide_fort_pulaski",{})
    if "water_level_ft" in tide: bounds["tide_ft_pessimistic"]=bound("noaa_tide_fort_pulaski",tide["water_level_ft"],0.1)
    wx=f.get("open_meteo_n_georgia",{}).get("current",{})
    if "temperature_2m" in wx: bounds["temp_c_pessimistic"]=bound("open_meteo_n_georgia",wx["temperature_2m"],0.5)
    river=f.get("usgs_river_chattahoochee",{}).get("latest_values",[])
    if river: bounds["river_flow_cfs_pessimistic"]=bound("usgs_river_chattahoochee",river[0],river[0]*0.05)
    out["law_stack"]={
      "version":"v2-actual-observation-times",
      "assumptions":"drift 15ppm; sigmas are assumptions until characterized; max_age budgets by feed cadence (river 2h, tide 1h, weather 2h, Kp 6h (3h cadence + publication lag))",
      "per_feed":per_feed,"stale_feeds":stale,"all_fresh":not stale,
      "measurement_bounds":bounds}
except Exception as e:
    out["law_stack"]={"error":str(e)}
print(json.dumps(out,indent=2))
