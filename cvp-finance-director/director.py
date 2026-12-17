"""Finance director boundary. Pure CPU; no trading, network, shell or model invocation.
Only explicitly public/synthetic observations. Model selects a bounded paper-research action.
"""
import hashlib, json, math, unittest
ACTIONS=("FEED_QUALITY","FORWARD_EVIDENCE","COST_AND_COVERAGE","EXPAND_FEATURES")
HORIZONS=(60,300,900)
FAMILIES=("trend","reversal","breakout","depth")
def canonical(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def digest(x):
    return hashlib.sha256(canonical(x).encode()).hexdigest()
def valid_obs(o):
    keys={"scope","hop","horizon","expected","valid","closed","positive","net_bps","mode","real_eur","extra_budget_eur","control"}
    if type(o)!=dict or set(o)!=keys: raise ValueError("OBS_SCHEMA")
    if o["scope"] not in ("PUBLIC_MARKET","SYNTHETIC") or o["mode"]!="PAPER_ONLY": raise ValueError("SCOPE")
    if any(type(o[k])!=int for k in ("hop","horizon","expected","valid","closed","positive","real_eur","extra_budget_eur")): raise ValueError("INT")
    if o["real_eur"] or o["extra_budget_eur"]: raise ValueError("BUDGET")
    if o["horizon"] not in HORIZONS or not 1<=o["hop"]<=10**9 or not 0<=o["valid"]<=o["expected"]<=10**6 or not 0<=o["positive"]<=o["closed"]<=10**6: raise ValueError("BOUNDS")
    b=o["net_bps"]
    if b is not None and (type(b) not in (int,float) or not math.isfinite(b) or abs(b)>10**6): raise ValueError("NET")
    if (b is None)!=(o["closed"]==0): raise ValueError("NET_MISSING")
    if o["control"] not in ("CONTINUE","STOP","PAUSE","DONE"): raise ValueError("CONTROL")
    return dict(o)
def eligible(o):
    if o["control"]!="CONTINUE": return []
    if not o["expected"] or 10*o["valid"]<9*o["expected"]: return ["FEED_QUALITY"]
    if o["closed"]==0: return ["FORWARD_EVIDENCE","EXPAND_FEATURES"]
    if o["net_bps"]<=0: return ["COST_AND_COVERAGE","EXPAND_FEATURES","FORWARD_EVIDENCE"]
    return ["FORWARD_EVIDENCE","COST_AND_COVERAGE"]
def request(o):
    o=valid_obs(o)
    a=eligible(o)
    if not a: return None
    d=digest(o)
    return {"schema":"CVP_GLM_FINANCE_REQUEST_V1","request_id":"finance-"+str(o["hop"])+"-"+d[:16],"ledger_digest":d,"observation":o,"eligible":a,"families":list(FAMILIES),"instruction":"Return only a JSON object with request_id, ledger_digest, action, family. Choose eligible action and listed family for prospective paper research. No commands, trades, promotion or budget changes."}
def validate(r,raw):
    if r is None: raise ValueError("TERMINAL")
    if type(raw)!=str or len(raw)>1024: raise ValueError("RESPONSE_SIZE")
    def unique(pairs):
        d={}
        for k,v in pairs:
            if k in d: raise ValueError("DUPLICATE")
            d[k]=v
        return d
    p=json.loads(raw,object_pairs_hook=unique)
    if type(p)!=dict or set(p)!={"request_id","ledger_digest","action","family"}: raise ValueError("PLAN_SCHEMA")
    if p["request_id"]!=r["request_id"] or p["ledger_digest"]!=r["ledger_digest"]: raise ValueError("STALE")
    if p["action"] not in r["eligible"] or p["family"] not in FAMILIES: raise ValueError("INELIGIBLE")
    return p
def cycle(o,infer):
    r=request(o)
    if r is None: return {"status":o["control"],"dispatch":False}
    try:
        p=validate(r,infer(r))
    except (ValueError,TypeError,KeyError,TimeoutError,ConnectionError):
        return {"status":"MODEL_REJECTED","request_id":r["request_id"],"dispatch":False,"fallback":eligible(o)[0],"model_qualified":False}
    return {"status":"PROPOSAL_ACCEPTED","request_id":r["request_id"],"plan":p,"dispatch":False,"model_qualified":False,"scope":"UNVERIFIED_PAPER_PROPOSAL","real_eur":0,"extra_budget_eur":0}
class Tests(unittest.TestCase):
    def setUp(self):
        self.o=dict(scope="SYNTHETIC",hop=1,horizon=60,expected=10,valid=10,closed=4,positive=0,net_bps=-12,mode="PAPER_ONLY",real_eur=0,extra_budget_eur=0,control="CONTINUE")
    def plan(self,r,action=None,**extra):
        return canonical(dict(request_id=r["request_id"],ledger_digest=r["ledger_digest"],action=action or r["eligible"][0],family="trend",**extra))
    def test_accept(self):
        self.assertEqual(cycle(self.o,self.plan)["status"],"PROPOSAL_ACCEPTED")
    def test_feed_first(self):
        o=dict(self.o,valid=8);self.assertEqual(request(o)["eligible"],["FEED_QUALITY"])
        self.assertEqual(cycle(o,lambda r:self.plan(r,"EXPAND_FEATURES"))["status"],"MODEL_REJECTED")
    def test_negative_not_promoted(self):
        self.assertFalse(cycle(self.o,self.plan)["model_qualified"])
    def test_no_trades(self):
        for k in ("real_eur","extra_budget_eur"):
            with self.assertRaises(ValueError):request(dict(self.o,**{k:1}))
    def test_stop(self):
        for c in ("STOP","PAUSE","DONE"):
            self.assertFalse(cycle(dict(self.o,control=c),lambda r:self.fail("called"))["dispatch"])
    def test_stale(self):
        raw=self.plan(request(self.o))
        self.assertEqual(cycle(dict(self.o,hop=2),lambda r:raw)["status"],"MODEL_REJECTED")
    def test_command(self):
        self.assertEqual(cycle(self.o,lambda r:self.plan(r,command="not allowed"))["status"],"MODEL_REJECTED")
    def test_timeout(self):
        def bad(r):raise TimeoutError()
        self.assertEqual(cycle(self.o,bad)["status"],"MODEL_REJECTED")
    def test_private(self):
        with self.assertRaises(ValueError):request(dict(self.o,scope="PRIVATE"))
    def test_duplicate(self):
        self.assertEqual(cycle(self.o,lambda r:self.plan(r)[:-1]+',"action":"FEED_QUALITY"}')["status"],"MODEL_REJECTED")
    def test_nonfinite(self):
        with self.assertRaises(ValueError):request(dict(self.o,net_bps=float("nan")))
    def test_zero_closed(self):
        self.assertIn("EXPAND_FEATURES",request(dict(self.o,closed=0,net_bps=None))["eligible"])
    def test_recursive_mock(self):
        seen=set()
        for hop in range(1,13):
            o=dict(self.o,hop=hop,horizon=HORIZONS[(hop-1)%3],valid=8 if hop%3==0 else 10)
            r=cycle(o,self.plan);self.assertEqual(r["status"],"PROPOSAL_ACCEPTED");seen.add(r["request_id"])
        self.assertEqual(len(seen),12)
if __name__=="__main__":unittest.main(verbosity=2)
