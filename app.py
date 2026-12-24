import os, re, time, uuid, base64, sqlite3, subprocess, threading
from datetime import datetime
import requests
from flask import Flask, request, redirect, render_template, session, abort

DB = os.environ.get("SW4N_DB", "/var/lib/sw4n/sw4n.db")
LEASES = "/run/sw4n/leases"
PASS = os.environ.get("SW4N_PASS") or uuid.uuid4().hex
app = Flask(__name__)
app.secret_key = os.urandom(24)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
LOCK = threading.RLock()

def q(sql, args=()):
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        with c:
            cur = c.execute(sql, args)
            return cur.fetchall() if sql.startswith("SELECT") else cur.rowcount
    finally:
        c.close()

def one(sql, args=()):
    r = q(sql, args)
    return r[0] if r else None

def init():
    q("CREATE TABLE IF NOT EXISTS packages(id INTEGER PRIMARY KEY,name TEXT,price INT,mins INT,down REAL,up REAL)")
    q("CREATE TABLE IF NOT EXISTS vouchers(code TEXT PRIMARY KEY,pkg INT,used INT DEFAULT 0)")
    q("CREATE TABLE IF NOT EXISTS sessions(mac TEXT PRIMARY KEY,ip TEXT,pkg TEXT,down REAL,up REAL,expires INT,cid INT)")
    q("CREATE TABLE IF NOT EXISTS tx(id TEXT PRIMARY KEY,mac TEXT,ip TEXT,pkg INT,status TEXT,created INT)")
    q("CREATE TABLE IF NOT EXISTS cfg(k TEXT PRIMARY KEY,v TEXT)")
    q("CREATE TABLE IF NOT EXISTS moves(code TEXT PRIMARY KEY,mac TEXT)")
    for col in ("phone TEXT", "amount INT", "item TEXT", "connected INT DEFAULT 0"):
        try:
            q("ALTER TABLE tx ADD " + col)
        except sqlite3.OperationalError:
            pass
    try:
        q("ALTER TABLE packages ADD devices INT DEFAULT 1")
    except sqlite3.OperationalError:
        pass
    q("CREATE TABLE IF NOT EXISTS shares(code TEXT PRIMARY KEY,owner TEXT,pkg TEXT,down REAL,up REAL,expires INT,used INT DEFAULT 0)")
    if not q("SELECT 1 FROM packages"):
        for p in (("1 Hour", 5, 60, 3, 1.5, 1), ("2 Hours", 10, 120, 4, 2, 1), ("24 Hours", 30, 1440, 4, 2, 1),
                  ("24 Hours, 2 devices", 40, 1440, 4, 2, 2), ("Weekly", 150, 10080, 5, 2.5, 1), ("Monthly", 500, 43200, 5, 2.5, 1)):
            q("INSERT INTO packages(name,price,mins,down,up,devices) VALUES(?,?,?,?,?,?)", p)

def sh(cmd):
    subprocess.run(cmd.split(), stdout=subprocess.DEVNULL, check=False)

def unshape(mac, cid):
    sh(f"iptables -D SW4N_FWD -m mac --mac-source {mac} -j ACCEPT")
    sh(f"iptables -t nat -D SW4N_NAT -m mac --mac-source {mac} -j ACCEPT")
    for dev in ("ap1", "ifb0"):
        sh(f"tc filter del dev {dev} parent 1: protocol ip prio {cid}")
        sh(f"tc class del dev {dev} classid 1:{cid}")

def shape(s):
    unshape(s["mac"], s["cid"])
    sh(f"iptables -A SW4N_FWD -m mac --mac-source {s['mac']} -j ACCEPT")
    sh(f"iptables -t nat -A SW4N_NAT -m mac --mac-source {s['mac']} -j ACCEPT")
    for dev, rate, way in (("ap1", s["down"], "dst"), ("ifb0", s["up"], "src")):
        sh(f"tc class add dev {dev} parent 1:1 classid 1:{s['cid']} htb rate {rate}mbit")
        sh(f"tc filter add dev {dev} parent 1: protocol ip prio {s['cid']} u32 match ip {way} {s['ip']}/32 flowid 1:{s['cid']}")

def activate(mac, ip, p, end=None):
    with LOCK:
        now = int(time.time())
        old = one("SELECT * FROM sessions WHERE mac=?", (mac,))
        used = {r["cid"] for r in q("SELECT cid FROM sessions")}
        cid = old["cid"] if old else next(i for i in range(10, 9000) if i not in used)
        end = max(old["expires"] if old else 0, end) if end else max(now, old["expires"] if old else 0) + p["mins"] * 60
        q("REPLACE INTO sessions VALUES(?,?,?,?,?,?,?)", (mac, ip, p["name"], p["down"], p["up"], end, cid))
        shape(one("SELECT * FROM sessions WHERE mac=?", (mac,)))
        if "devices" in p.keys() and p["devices"] > 1:
            q("DELETE FROM shares WHERE owner=? AND used=0", (mac,))
            q("INSERT INTO shares VALUES(?,?,?,?,?,?,0)",
              ("PAIR-" + uuid.uuid4().hex[:6].upper(), mac, p["name"], p["down"], p["up"], end))

def client_mac(ip):
    try:
        with open(LEASES) as f:
            for line in f:
                p = line.split()
                if len(p) > 2 and p[2] == ip and re.fullmatch(r"([0-9a-f]{2}:){5}[0-9a-f]{2}", p[1]):
                    return p[1]
    except OSError:
        pass

def cfg():
    d = dict(env="sandbox", tx_type="CustomerPayBillOnline", shortcode="174379", key="", secret="", passkey="", till="", sms_user="", sms_key="", sms_from="", licence="")
    d.update({r["k"]: r["v"] for r in q("SELECT * FROM cfg")})
    return d

def daraja(c, path, body):
    base = "https://api.safaricom.co.ke" if c["env"] == "production" else "https://sandbox.safaricom.co.ke"
    r = requests.get(base + "/oauth/v1/generate?grant_type=client_credentials", auth=(c["key"], c["secret"]), timeout=15)
    r.raise_for_status()
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    pwd = base64.b64encode((c["shortcode"] + c["passkey"] + ts).encode()).decode()
    body.update(BusinessShortCode=c["shortcode"], Password=pwd, Timestamp=ts)
    return requests.post(base + path, json=body, timeout=15,
                         headers={"Authorization": "Bearer " + r.json()["access_token"]}).json()

RECENT = {}

def norm(phone):
    n = re.sub(r"\D", "", phone)
    return re.sub(r"^(0|254)?(?=[17]\d{8}$)", "254", n)

def stk(phone, p):
    n = norm(phone)
    if not re.fullmatch(r"254[17]\d{8}", n):
        raise ValueError("Enter a number like 0712345678")
    c = cfg()
    if not (c["key"] and c["secret"] and c["passkey"]):
        raise ValueError("M-Pesa is not set up yet")
    till = c["tx_type"] == "CustomerBuyGoodsOnline"
    if till and not c["till"]:
        raise ValueError("Add the Till number on the admin page")
    r = daraja(c, "/mpesa/stkpush/v1/processrequest", dict(
        TransactionType=c["tx_type"], Amount=p["price"], PartyA=n, PartyB=c["till"] if till else c["shortcode"], PhoneNumber=n,
        CallBackURL="https://example.com/cb", AccountReference="SW4NWIFI", TransactionDesc="WiFi"))
    print("STK reply:", r, flush=True)
    if r.get("ResponseCode") != "0":
        raise ValueError(r.get("errorMessage") or "M-Pesa rejected the request")
    return r["CheckoutRequestID"]

def connect(t):
    p = one("SELECT * FROM packages WHERE id=?", (t["pkg"],))
    if p:
        activate(t["mac"], t["ip"], p)
        q("UPDATE tx SET connected=1 WHERE id=?", (t["id"],))
        notify(t, p)

def notify(t, p):
    c, s = cfg(), one("SELECT * FROM sessions WHERE mac=?", (t["mac"],))
    if not (c["sms_user"] and c["sms_key"] and t["phone"] and s):
        return
    code = "BACK-" + uuid.uuid4().hex[:6].upper()
    q("INSERT INTO moves VALUES(?,?)", (code, t["mac"]))
    pair = one("SELECT code FROM shares WHERE owner=? AND used=0", (t["mac"],))
    msg = f"SW4N WIFI: {p['name']} paid. Ends {datetime.fromtimestamp(s['expires']):%d %b %H:%M}. Reconnect code {code}."
    if pair and p["devices"] > 1:
        msg += f" 2nd device: {pair['code']}."
    msg += " Help 0117506878"
    data = {"username": c["sms_user"], "to": "+" + t["phone"], "message": msg}
    if c["sms_from"]:
        data["from"] = c["sms_from"]
    threading.Thread(target=send_sms, args=(c["sms_key"], data), daemon=True).start()

def send_sms(key, data):
    host = "api.sandbox.africastalking.com" if data["username"] == "sandbox" else "api.africastalking.com"
    try:
        r = requests.post(f"https://{host}/version1/messaging", data=data, timeout=20,
                          headers={"apiKey": key, "Accept": "application/json"})
        print("SMS reply:", r.status_code, r.text[:300], flush=True)
    except Exception as e:
        print("SMS error:", repr(e), flush=True)

def settle(t):
    r = daraja(cfg(), "/mpesa/stkpushquery/v1/query", {"CheckoutRequestID": t["id"]})
    code = str(r.get("ResultCode", ""))
    if code == "0":
        if q("UPDATE tx SET status='PAID' WHERE id=? AND status!='PAID'", (t["id"],)):
            connect(t)
    elif code not in ("", "4999"):
        q("UPDATE tx SET status='FAILED' WHERE id=? AND status!='PAID'", (t["id"],))

def sales():
    day = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    starts = (("Today", day.timestamp()), ("This week", day.timestamp() - day.weekday() * 86400),
              ("This month", day.replace(day=1).timestamp()))
    totals = [(n, one("SELECT COALESCE(SUM(amount),0) s, COUNT(*) c FROM tx WHERE status='PAID' AND created>=?", (t,))) for n, t in starts]
    rows = [dict(r, when=datetime.fromtimestamp(r["created"]).strftime("%d %b %H:%M"))
            for r in q("SELECT * FROM tx ORDER BY created DESC LIMIT 100")]
    return totals, rows

def worker():
    while True:
        try:
            now = int(time.time())
            with LOCK:
                for s in q("SELECT * FROM sessions WHERE expires<=?", (now,)):
                    unshape(s["mac"], s["cid"])
                    q("DELETE FROM sessions WHERE mac=?", (s["mac"],))
            q("UPDATE tx SET status='EXPIRED' WHERE status='PENDING' AND created<?", (now - 600,))
            q("DELETE FROM tx WHERE created<?", (now - 90 * 86400,))
            for t in q("SELECT * FROM tx WHERE status='PENDING'"):
                settle(t)
        except Exception as e:
            print("worker:", e, flush=True)
        time.sleep(8)

def home(msg=""):
    return redirect("http://10.88.0.1/?msg=" + requests.utils.quote(msg))

@app.route("/")
def index():
    mac = client_mac(request.remote_addr)
    s = one("SELECT * FROM sessions WHERE mac=?", (mac,))
    return render_template("portal.html", licence=cfg()["licence"], packages=q("SELECT * FROM packages ORDER BY price"), active=s,
        mins=max(1, (s["expires"] - int(time.time())) // 60) if s else 0,
        pending=one("SELECT 1 FROM tx WHERE mac=? AND status='PENDING' AND created>?", (mac, time.time() - 90)),
        share=one("SELECT * FROM shares WHERE owner=? AND used=0 AND expires>?", (mac, time.time())),
        msg=request.args.get("msg"))

@app.post("/pay")
def pay():
    mac = client_mac(request.remote_addr)
    p = one("SELECT * FROM packages WHERE id=?", (request.form.get("id"),))
    if not (mac and p):
        return home("Reconnect to Wi-Fi and try again")
    keys = (mac, norm(request.form.get("phone", "")))
    if any(time.time() - RECENT.get(k, 0) < 60 for k in keys):
        return home("Please wait a minute before asking for another prompt")
    RECENT.update({k: time.time() for k in keys})
    try:
        tid = stk(request.form.get("phone", ""), p)
    except ValueError as e:
        return home(str(e))
    except Exception as e:
        print("STK error:", repr(e), flush=True)
        return home("Could not reach M-Pesa")
    q("INSERT INTO tx(id,mac,ip,pkg,status,created,phone,amount,item) VALUES(?,?,?,?,'PENDING',?,?,?,?)",
      (tid, mac, request.remote_addr, p["id"], int(time.time()), keys[1], p["price"], p["name"]))
    return home()

@app.post("/redeem")
def redeem():
    mac = client_mac(request.remote_addr)
    code = request.form.get("code", "").strip().upper()
    mv = one("SELECT * FROM moves WHERE code=?", (code,))
    old = mv and one("SELECT * FROM sessions WHERE mac=? AND expires>?", (mv["mac"], time.time()))
    if mac and old:
        if mv["mac"] != mac:
            with LOCK:
                unshape(old["mac"], old["cid"])
                q("DELETE FROM sessions WHERE mac=?", (old["mac"],))
                activate(mac, request.remote_addr, {"name": old["pkg"], "down": old["down"], "up": old["up"]}, old["expires"])
                q("UPDATE moves SET mac=? WHERE code=?", (mac, code))
        return home()
    sh2 = one("SELECT * FROM shares WHERE code=? AND expires>?", (code, time.time()))
    if mac and sh2 and sh2["owner"] != mac and q("UPDATE shares SET used=1 WHERE code=? AND used=0", (code,)):
        activate(mac, request.remote_addr, {"name": sh2["pkg"], "down": sh2["down"], "up": sh2["up"]}, sh2["expires"])
        return home()
    v = one("SELECT * FROM vouchers WHERE code=?", (code,))
    p = v and one("SELECT * FROM packages WHERE id=?", (v["pkg"],))
    if not (mac and p and q("UPDATE vouchers SET used=1 WHERE code=? AND used=0", (code,))):
        return home("Invalid or used voucher")
    activate(mac, request.remote_addr, p)
    return home()

@app.route("/admin", methods=["GET", "POST"])
def admin():
    if request.remote_addr != "127.0.0.1":
        abort(403)
    f = request.form
    if f.get("pw") == PASS:
        session["ok"] = True
    elif session.get("ok") and request.method == "POST":
        a = f.get("do")
        if a == "add":
            q("INSERT INTO packages(name,price,mins,down,up) VALUES(?,?,?,?,?)",
              (f["name"], int(f["price"]), int(f["mins"]), float(f["down"]), float(f["up"])))
        elif a == "del":
            q("DELETE FROM packages WHERE id=?", (f["id"],))
        elif a == "voucher":
            q("INSERT INTO vouchers(code,pkg) VALUES(?,?)", ("SWAN-" + uuid.uuid4().hex[:8].upper(), f["id"]))
        elif a == "kick":
            with LOCK:
                s = one("SELECT * FROM sessions WHERE mac=?", (f["mac"],))
                if s:
                    unshape(s["mac"], s["cid"])
                    q("DELETE FROM sessions WHERE mac=?", (s["mac"],))
        elif a == "mpesa":
            for k in ("env", "tx_type", "shortcode", "key", "secret", "passkey", "till"):
                q("REPLACE INTO cfg VALUES(?,?)", (k, f[k].strip()))
        elif a == "site":
            for k in ("sms_user", "sms_key", "sms_from", "licence"):
                q("REPLACE INTO cfg VALUES(?,?)", (k, f[k].strip()))
        elif a in ("check", "connect"):
            t = one("SELECT * FROM tx WHERE id=?", (f["id"],))
            try:
                if t and a == "check":
                    settle(t)
                elif t and t["status"] == "PAID" and not t["connected"]:
                    connect(t)
            except Exception as e:
                print("admin check:", repr(e), flush=True)
        return redirect("/admin")
    totals, rows = sales() if session.get("ok") else ([], [])
    return render_template("admin.html", totals=totals, rows=rows, ok=session.get("ok"), c=cfg(), packages=q("SELECT * FROM packages"),
        sessions=q("SELECT * FROM sessions"), vouchers=q("SELECT * FROM vouchers WHERE used=0"))

@app.errorhandler(404)
def lost(e):
    return home()

if __name__ == "__main__":
    init()
    for s in q("SELECT * FROM sessions WHERE expires>?", (int(time.time()),)):
        shape(s)
    threading.Thread(target=worker, daemon=True).start()
    app.run("0.0.0.0", 80, threaded=True)
