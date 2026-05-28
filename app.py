#!/usr/bin/env python3
"""HarshadFire — SMC Analysis Server"""

import os, json
from flask import Flask, request, jsonify, render_template_string
from flask_cors import CORS
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

app  = Flask(__name__)
CORS(app)

# ── Config (Render Environment Variables থেকে আসবে) ────────
API_KEY   = os.environ.get("API_KEY",   "YOUR_API_KEY")
PIN       = os.environ.get("PIN",       "1234")

# ── Daily token — memory-তে রাখা হয় ───────────────────────
_token = os.environ.get("KITE_TOKEN", "")

try:
    from kiteconnect import KiteConnect
    kite   = KiteConnect(api_key=API_KEY)
    kite.set_access_token(_token)
    KITE   = True
except Exception:
    KITE   = False

_instruments = None

# ══════════════════════════════════════════════════════════
#  Token Update Page
# ══════════════════════════════════════════════════════════
TOKEN_PAGE = """<!DOCTYPE html>
<html><head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Token Update</title>
<style>
*{margin:0;padding:0;box-sizing:border-box;}
body{background:#0a0a08;color:#e8e5dc;font-family:monospace;
     display:flex;align-items:center;justify-content:center;min-height:100vh;padding:20px;}
.box{background:#111;border:1px solid #222;border-radius:10px;padding:28px;width:100%;max-width:420px;}
h2{color:#d4a853;font-size:18px;margin-bottom:20px;letter-spacing:1px;}
label{font-size:11px;color:#666;letter-spacing:2px;display:block;margin-bottom:6px;}
input{width:100%;background:#1a1a1a;border:1px solid #333;border-radius:6px;
      padding:12px;color:#fff;font-family:monospace;font-size:13px;margin-bottom:14px;outline:none;}
input:focus{border-color:#d4a853;}
button{width:100%;background:#d4a853;color:#000;border:none;border-radius:6px;
       padding:13px;font-family:monospace;font-weight:700;font-size:14px;cursor:pointer;letter-spacing:1px;}
.msg{margin-top:14px;padding:10px;border-radius:6px;font-size:13px;text-align:center;}
.ok{background:#052010;border:1px solid #22c55e44;color:#4ade80;}
.err{background:#180606;border:1px solid #ef444444;color:#f87171;}
</style></head><body>
<div class="box">
  <h2>🔑 KITE TOKEN UPDATE</h2>
  <form method="POST">
    <label>PIN</label>
    <input type="password" name="pin" placeholder="Enter PIN"/>
    <label>ACCESS TOKEN</label>
    <input type="text" name="token" placeholder="Paste today's Kite token"/>
    <button type="submit">UPDATE TOKEN</button>
  </form>
  {% if msg %}<div class="msg {{ cls }}">{{ msg }}</div>{% endif %}
</div></body></html>"""

@app.route("/token", methods=["GET","POST"])
def token_page():
    global _token, kite
    msg, cls = "", "ok"
    if request.method == "POST":
        pin   = request.form.get("pin","")
        token = request.form.get("token","").strip()
        if pin != PIN:
            msg, cls = "❌ Wrong PIN", "err"
        elif not token:
            msg, cls = "❌ Token empty", "err"
        else:
            _token = token
            if KITE:
                kite.set_access_token(token)
            msg, cls = "✅ Token updated! Analysis ready.", "ok"
    return render_template_string(TOKEN_PAGE, msg=msg, cls=cls)

# ══════════════════════════════════════════════════════════
#  Kite Data
# ══════════════════════════════════════════════════════════
def get_token(sym):
    global _instruments
    if _instruments is None:
        raw = kite.instruments("NSE")
        _instruments = {i['tradingsymbol']: i for i in raw}
    inst = _instruments.get(sym.upper())
    if not inst: raise ValueError(f"'{sym}' NSE-এ পাওয়া যায়নি")
    return inst['instrument_token']

def get_ohlcv(sym, days=400):
    tok    = get_token(sym)
    to_dt  = datetime.now()
    fr_dt  = to_dt - timedelta(days=days)
    data   = kite.historical_data(
        instrument_token=tok,
        from_date=fr_dt.strftime("%Y-%m-%d"),
        to_date=to_dt.strftime("%Y-%m-%d"),
        interval="day"
    )
    df = pd.DataFrame(data)
    df['date'] = pd.to_datetime(df['date'])
    return df.sort_values('date').reset_index(drop=True)

def get_live(sym):
    try:
        q = kite.ltp([f"NSE:{sym.upper()}"])
        return float(q[f"NSE:{sym.upper()}"]['last_price'])
    except: return 0.0

# ══════════════════════════════════════════════════════════
#  Indicators
# ══════════════════════════════════════════════════════════
def add_ind(df):
    df['e20']  = df['close'].ewm(span=20,  adjust=False).mean()
    df['e50']  = df['close'].ewm(span=50,  adjust=False).mean()
    df['e200'] = df['close'].ewm(span=200, adjust=False).mean()
    d  = df['close'].diff()
    g  = d.clip(lower=0).ewm(span=14, adjust=False).mean()
    l  = (-d.clip(upper=0)).ewm(span=14, adjust=False).mean()
    df['rsi']  = 100 - (100/(1+g/l.replace(0,1e-9)))
    df['v20']  = df['volume'].rolling(20).mean()
    return df

# ══════════════════════════════════════════════════════════
#  SMC
# ══════════════════════════════════════════════════════════
def mkt_structure(df):
    w=5; sh=[]; sl=[]
    for i in range(w, len(df)-w):
        if df['high'].iloc[i]==df['high'].iloc[i-w:i+w+1].max(): sh.append(i)
        if df['low'].iloc[i] ==df['low'].iloc[i-w:i+w+1].min():  sl.append(i)
    if len(sh)<2 or len(sl)<2:
        return {"s":"UNKNOWN","n":"Data insufficient","hh":False,"hl":False}
    rh=[df['high'].iloc[i] for i in sh[-3:]]
    rl=[df['low'].iloc[i]  for i in sl[-3:]]
    hh=rh[-1]>rh[-2]; hl=rl[-1]>rl[-2]
    ll=rl[-1]<rl[-2]; lh=rh[-1]<rh[-2]
    if hh and hl: return {"s":"BULLISH","n":"HH + HL intact ✅","hh":True,"hl":True}
    elif ll and lh: return {"s":"BEARISH","n":"LH + LL — avoid ❌","hh":False,"hl":False}
    else: return {"s":"SIDEWAYS","n":"Mixed structure ⚠️","hh":hh,"hl":hl}

def find_obs(df):
    obs=[]
    for i in range(5, len(df)-2):
        c=df.iloc[i]; n=df.iloc[i+1]
        if c['close']<c['open'] and (n['close']-c['low'])/(c['low']+1e-6)>0.018:
            obs.append({'date':str(c['date'].date()),'high':round(float(c['high']),2),'low':round(float(c['low']),2)})
    return obs[-5:]

def find_fvg(df):
    fvgs=[]
    for i in range(1, len(df)-1):
        p=df.iloc[i-1]; n=df.iloc[i+1]; c=df.iloc[i]
        if n['low']>p['high']:
            filled=df['low'].iloc[i+1:].min()<=p['high']
            fvgs.append({'date':str(c['date'].date()),'top':round(float(n['low']),2),
                         'bottom':round(float(p['high']),2),'filled':bool(filled)})
    unf=[f for f in fvgs[-15:] if not f['filled']]
    return unf[-3:] if unf else fvgs[-3:]

def find_sweeps(df):
    sw=[]; r=df.tail(30).reset_index(drop=True)
    for i in range(5, len(r)-1):
        c=r.iloc[i]; pl=r['low'].iloc[max(0,i-10):i].min()
        wick=c['close']-c['low']; rng=c['high']-c['low']+1e-9
        if c['low']<pl and c['close']>pl and wick/rng>0.55:
            sw.append({'date':str(c['date'].date()),'low':round(float(c['low']),2)})
    return sw[-2:]

def vol_analysis(df):
    avg=float(df['v20'].iloc[-1])
    tv=float(df['volume'].iloc[-1])
    ratio=tv/avg if avg>0 else 1
    red=df.tail(5); red=red[red['close']<red['open']]
    pv=float(red['volume'].mean()) if len(red)>0 else avg
    dec=pv<avg*0.85
    sc=0
    if dec: sc+=2
    if ratio>1.5: sc+=2
    elif ratio>1.0: sc+=1
    note=("Volume spike 💥" if ratio>1.5 else "Volume OK" if ratio>1.0 else "Low volume" if ratio<0.7 else "Average")
    return {'avg':round(avg,0),'today':round(tv,0),'ratio':round(ratio,2),'dec':bool(dec),'score':sc,'note':note}

def candle_ana(df):
    t=df.iloc[-1]; p=df.iloc[-2]
    rng=t['high']-t['low']+1e-9
    body=abs(t['close']-t['open'])
    bp=body/rng*100
    lw=min(t['close'],t['open'])-t['low']
    uw=t['high']-max(t['close'],t['open'])
    bull=t['close']>t['open']
    chg=(t['close']-p['close'])/p['close']*100
    if bp>70 and bull:         ct,cs="Strong Bullish","strong"
    elif bp>50 and bull:       ct,cs="Bullish Candle","good"
    elif lw>body*2 and lw>uw:  ct,cs="Hammer/Pin Bar","good"
    elif t['close']>p['high'] and bull: ct,cs="Bullish Engulfing","strong"
    elif bp<15:                ct,cs="Doji","weak"
    elif uw>body*1.5 and not bull: ct,cs="Shooting Star ⚠️","warning"
    else:                      ct,cs="Bearish Candle","weak"
    return {'type':ct,'strength':cs,'bull':bool(bull),'bp':round(bp,1),
            'chg':round(float(chg),2),'o':round(float(t['open']),2),
            'h':round(float(t['high']),2),'l':round(float(t['low']),2),
            'c':round(float(t['close']),2)}

# ══════════════════════════════════════════════════════════
#  Full Analysis
# ══════════════════════════════════════════════════════════
def analyze(sym):
    if not _token: raise ValueError("Kite token নেই — /token page-এ update করো")
    df=get_ohlcv(sym); df=add_ind(df)
    px=get_live(sym) or float(df.iloc[-1]['close'])
    last=df.iloc[-1]
    e20,e50,e200=float(last['e20']),float(last['e50']),float(last['e200'])
    rsi=float(last['rsi'])

    st=mkt_structure(df); obs=find_obs(df); fvgs=find_fvg(df)
    sw=find_sweeps(df); vol=vol_analysis(df); can=candle_ana(df)

    ea=e20>e50>e200; a50=px>e50
    ne20=abs(px-e20)/e20<0.04; ne50=abs(px-e50)/e50<0.04
    ri=35<=rsi<=72; rh=rsi>76

    nob,obz=False,None
    for ob in reversed(obs):
        if ob['low']<=px<=ob['high']*1.025: nob,obz=True,ob; break

    nfvg,fvgz=False,None
    for f in reversed(fvgs):
        if f['bottom']<=px<=f['top']*1.02: nfvg,fvgz=True,f; break

    cut=(datetime.now()-timedelta(days=7)).strftime("%Y-%m-%d")
    swept=any(s['date']>=cut for s in sw)

    sc=0
    sc+= 3 if ea             else 0
    sc+= 2 if st['s']=="BULLISH" else (-2 if st['s']=="BEARISH" else 0)
    sc+= 2 if (ne20 or ne50) else 0
    sc+= 2 if nob            else 0
    sc+= 1 if nfvg           else 0
    sc+= 2 if vol['dec']     else 0
    sc+= vol['score']
    sc+= 2 if can['strength']=="strong" else (1 if can['strength']=="good" else 0)
    sc+= 1 if swept          else 0
    sc+= 2 if ri             else 0
    sc-= 3 if rh             else 0
    sc-= 2 if can['strength']=="warning" else 0
    sc-= 2 if not a50        else 0

    traps=[]
    if can['chg']>7:         traps.append("Already moved 7%+ — chase trap ⚠️")
    if rh:                   traps.append("RSI overbought ⚠️")
    if st['s']=="BEARISH":   traps.append("Broken structure ❌")
    if not a50:              traps.append("Below EMA 50 ❌")
    if can['strength']=="warning": traps.append("Shooting star — reversal risk ⚠️")

    tr="LOW" if not traps else ("HIGH" if len(traps)>=2 else "MEDIUM")

    if len(traps)>=2 or sc<5:   v,g="SKIP","C"
    elif sc>=13 and not traps:  v,g="ENTER","A+"
    elif sc>=10 and not traps:  v,g="ENTER","A"
    elif sc>=7:                 v,g="WAIT","B"
    else:                       v,g="SKIP","C"

    sl=round((obz['low']*0.99 if obz else e50*0.985),2)
    risk=px-sl
    t1=round(px+risk*2.0,2); t2=round(px+risk*3.5,2)
    rr=round((t1-px)/(risk+1e-9),1)

    return {"sym":sym.upper(),"px":round(px,2),"v":v,"g":g,"sc":sc,
            "st":st,"ema":{"e20":round(e20,2),"e50":round(e50,2),"e200":round(e200,2)},
            "ea":bool(ea),"rsi":round(rsi,1),"ri":bool(ri),
            "can":can,"vol":vol,"obs":obs,"nob":bool(nob),"obz":obz,
            "fvgs":fvgs,"nfvg":bool(nfvg),"fvgz":fvgz,
            "sw":sw,"swept":bool(swept),"tr":tr,"traps":traps,
            "trade":{"entry":round(px,2),"sl":sl,"t1":t1,"t2":t2,"rr":rr}}

# ══════════════════════════════════════════════════════════
#  HTML Dashboard (embedded)
# ══════════════════════════════════════════════════════════
HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>HarshadFire — SMC Analysis</title>
<link href="https://fonts.googleapis.com/css2?family=Syne:wght@400;600;700;800&family=DM+Mono:wght@400;500&family=Inter:wght@300;400;500&display=swap" rel="stylesheet"/>
<style>
*{margin:0;padding:0;box-sizing:border-box;}
:root{
  --bg:#080808;--s1:#111;--s2:#161616;--s3:#1e1e1e;
  --gold:#d4a853;--gold2:#f0c97a;--green:#22c55e;
  --red:#ef4444;--blue:#3b82f6;--text:#e8e5dc;--dim:#666;
  --border:#222;
}
body{background:var(--bg);color:var(--text);font-family:'Inter',sans-serif;
     min-height:100vh;overflow-x:hidden;}

/* ─── HEADER ─── */
header{
  padding:20px 28px;border-bottom:1px solid var(--border);
  display:flex;align-items:center;justify-content:space-between;
  position:sticky;top:0;z-index:99;background:#080808ee;
  backdrop-filter:blur(12px);
}
.brand{font-family:'Syne',sans-serif;font-weight:800;font-size:18px;
       letter-spacing:1px;color:var(--gold);}
.brand span{color:#555;font-weight:400;}
.hstatus{font-family:'DM Mono',monospace;font-size:11px;
         color:#22c55e;display:flex;align-items:center;gap:6px;}
.hsdot{width:7px;height:7px;border-radius:50%;background:#22c55e;
       animation:pulse 2s infinite;}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}

/* ─── SEARCH ─── */
.search-wrap{
  max-width:680px;margin:40px auto 0;padding:0 20px;
}
.search-label{font-family:'DM Mono',monospace;font-size:10px;
              letter-spacing:3px;color:var(--dim);margin-bottom:12px;}
.search-row{display:flex;gap:10px;}
.search-input{
  flex:1;background:var(--s1);border:1px solid var(--border);
  border-radius:6px;padding:14px 18px;color:var(--text);
  font-family:'Syne',sans-serif;font-size:18px;font-weight:700;
  letter-spacing:2px;outline:none;transition:border-color .2s;
  text-transform:uppercase;
}
.search-input:focus{border-color:var(--gold);}
.search-input::placeholder{color:#333;font-size:15px;font-weight:400;letter-spacing:1px;}
.search-btn{
  background:var(--gold);color:#000;border:none;
  border-radius:6px;padding:14px 28px;cursor:pointer;
  font-family:'Syne',sans-serif;font-size:14px;font-weight:800;
  letter-spacing:1px;transition:all .2s;white-space:nowrap;
}
.search-btn:hover{background:var(--gold2);}
.search-btn:disabled{opacity:.5;cursor:not-allowed;}
.quick-chips{display:flex;gap:8px;margin-top:12px;flex-wrap:wrap;}
.chip{
  background:var(--s2);border:1px solid var(--border);
  border-radius:4px;padding:5px 12px;cursor:pointer;
  font-family:'DM Mono',monospace;font-size:11px;color:var(--dim);
  transition:all .2s;
}
.chip:hover{border-color:var(--gold);color:var(--gold);}

/* ─── LOADING ─── */
.loading{
  text-align:center;padding:60px 20px;display:none;
  font-family:'DM Mono',monospace;font-size:13px;color:var(--dim);
}
.spinner{
  width:32px;height:32px;border:2px solid #222;
  border-top-color:var(--gold);border-radius:50%;
  animation:spin 0.8s linear infinite;margin:0 auto 16px;
}
@keyframes spin{to{transform:rotate(360deg)}}

/* ─── ERROR ─── */
.error-box{
  max-width:680px;margin:20px auto;padding:0 20px;display:none;
}
.error-inner{
  background:#1a0a0a;border:1px solid #3a1515;border-radius:6px;
  padding:16px 20px;font-family:'DM Mono',monospace;font-size:13px;color:#f87171;
}

/* ─── RESULT ─── */
.result{max-width:880px;margin:28px auto 60px;padding:0 16px;display:none;}

/* Verdict */
.verdict-card{
  border-radius:10px;padding:28px 28px 24px;margin-bottom:16px;
  display:flex;align-items:flex-start;gap:24px;
}
.vc-enter{background:#052010;border:1px solid #16532d;}
.vc-wait{background:#1a1300;border:1px solid #713f12;}
.vc-skip{background:#180606;border:1px solid #7f1d1d;}
.v-icon{font-size:44px;flex-shrink:0;line-height:1;}
.v-body{flex:1;}
.v-label{font-family:'DM Mono',monospace;font-size:10px;letter-spacing:3px;
         margin-bottom:6px;}
.vc-enter .v-label{color:#4ade80;}
.vc-wait .v-label{color:#fbbf24;}
.vc-skip .v-label{color:#f87171;}
.v-word{font-family:'Syne',sans-serif;font-weight:800;font-size:32px;line-height:1;}
.vc-enter .v-word{color:#4ade80;}
.vc-wait .v-word{color:#fbbf24;}
.vc-skip .v-word{color:#f87171;}
.v-sub{font-size:14px;color:#aaa;margin-top:8px;}
.v-grade{
  font-family:'Syne',sans-serif;font-size:28px;font-weight:800;
  text-align:right;flex-shrink:0;
}

/* Price bar */
.price-bar{
  background:var(--s1);border:1px solid var(--border);
  border-radius:8px;padding:16px 20px;margin-bottom:16px;
  display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:16px;
}
.pb-sym{font-family:'Syne',sans-serif;font-weight:800;font-size:22px;}
.pb-px{font-family:'DM Mono',monospace;font-size:24px;color:var(--gold);}
.pb-chg{font-family:'DM Mono',monospace;font-size:14px;}
.pb-chg.up{color:#4ade80;} .pb-chg.dn{color:#f87171;}
.pb-ohlc{display:flex;gap:20px;flex-wrap:wrap;}
.pb-o{text-align:center;}
.pb-o-lbl{font-family:'DM Mono',monospace;font-size:9px;color:var(--dim);letter-spacing:2px;}
.pb-o-val{font-family:'DM Mono',monospace;font-size:13px;color:#ccc;}

/* Grid */
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px;}
@media(max-width:560px){.grid2{grid-template-columns:1fr;}}
.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-bottom:12px;}
@media(max-width:660px){.grid3{grid-template-columns:1fr;}}

/* Analysis card */
.acard{
  background:var(--s1);border:1px solid var(--border);
  border-radius:8px;overflow:hidden;
}
.acard-head{
  padding:12px 16px;border-bottom:1px solid var(--border);
  display:flex;align-items:center;justify-content:space-between;
}
.acard-title{font-family:'DM Mono',monospace;font-size:10px;letter-spacing:2px;color:var(--dim);}
.acard-status{font-family:'DM Mono',monospace;font-size:11px;font-weight:500;}
.status-ok{color:#4ade80;} .status-warn{color:#fbbf24;} .status-bad{color:#f87171;}
.acard-body{padding:14px 16px;}

/* Check rows */
.cr{display:flex;align-items:flex-start;gap:10px;padding:7px 0;
    border-bottom:1px solid #161616;font-size:13px;}
.cr:last-child{border-bottom:none;}
.cr-dot{width:6px;height:6px;border-radius:50%;margin-top:6px;flex-shrink:0;}
.cr-ok{background:#4ade80;} .cr-warn{background:#fbbf24;} .cr-bad{background:#f87171;} .cr-dim{background:#444;}
.cr-text{color:#bbb;line-height:1.4;flex:1;}
.cr strong{color:var(--text);}

/* EMA bar */
.ema-viz{
  display:flex;gap:8px;align-items:center;padding:10px 0;flex-wrap:wrap;
}
.ema-pill{
  font-family:'DM Mono',monospace;font-size:11px;
  padding:4px 10px;border-radius:4px;
}
.ema-20{background:#1e3a2a;border:1px solid #22c55e44;color:#4ade80;}
.ema-50{background:#1a2a3a;border:1px solid #3b82f644;color:#60a5fa;}
.ema-200{background:#2a1a2a;border:1px solid #a855f744;color:#c084fc;}
.ema-arrow{color:#555;font-size:14px;}

/* Trade box */
.trade-box{
  background:#030d06;border:1px solid #16532d;
  border-radius:8px;padding:20px;margin-bottom:12px;
}
.trade-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;}
@media(max-width:500px){.trade-grid{grid-template-columns:1fr 1fr;}}
.tg-item{text-align:center;}
.tg-lbl{font-family:'DM Mono',monospace;font-size:9px;letter-spacing:2px;color:var(--dim);margin-bottom:4px;}
.tg-val{font-family:'DM Mono',monospace;font-size:16px;font-weight:500;}
.tg-entry{color:var(--gold);}
.tg-sl{color:#f87171;}
.tg-t1{color:#4ade80;}
.tg-t2{color:#60a5fa;}

/* Zone cards */
.zone-row{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0;}
.zone-pill{
  font-family:'DM Mono',monospace;font-size:11px;
  padding:6px 12px;border-radius:4px;line-height:1.4;
}
.zone-ob{background:#1a1000;border:1px solid #d4a85344;color:#d4a853;}
.zone-fvg{background:#0a1a0a;border:1px solid #22c55e44;color:#4ade80;}
.zone-sweep{background:#0a0a1a;border:1px solid #3b82f644;color:#60a5fa;}

/* Trap box */
.trap-box{
  padding:12px 16px;border-radius:6px;margin:8px 0;
}
.trap-low{background:#0a180a;border:1px solid #22c55e33;}
.trap-med{background:#1a1200;border:1px solid #fbbf2433;}
.trap-high{background:#1a0505;border:1px solid #f8717133;}
.trap-title{font-family:'DM Mono',monospace;font-size:10px;letter-spacing:2px;margin-bottom:8px;}
.trap-low .trap-title{color:#4ade80;}
.trap-med .trap-title{color:#fbbf24;}
.trap-high .trap-title{color:#f87171;}
.trap-flag{font-size:12px;color:#f87171;margin:3px 0;}

/* Score bar */
.score-wrap{padding:12px 16px;}
.score-bar-bg{background:#1a1a1a;border-radius:20px;height:6px;overflow:hidden;}
.score-bar-fill{height:100%;border-radius:20px;transition:width .8s ease;}
.score-ends{display:flex;justify-content:space-between;font-family:'DM Mono',monospace;
            font-size:10px;color:var(--dim);margin-top:5px;}
</style>
</head>
<body>

<header>
  <div class="brand">HARSHAD<span>FIRE</span></div>
  <div class="hstatus">
    <div class="hsdot"></div>
    <span id="hStatusText">Connecting...</span>
  </div>
</header>

<div class="search-wrap">
  <div class="search-label">NSE STOCK SYMBOL</div>
  <div class="search-row">
    <input class="search-input" id="sym" type="text"
           placeholder="Type symbol... e.g. RELIANCE"
           onkeydown="if(event.key==='Enter')analyze()"/>
    <button class="search-btn" id="btn" onclick="analyze()">ANALYZE</button>
  </div>
  <div class="quick-chips">
    <div class="chip" onclick="quick('RELIANCE')">RELIANCE</div>
    <div class="chip" onclick="quick('TATAMOTORS')">TATAMOTORS</div>
    <div class="chip" onclick="quick('HDFCBANK')">HDFCBANK</div>
    <div class="chip" onclick="quick('INFY')">INFY</div>
    <div class="chip" onclick="quick('ICICIBANK')">ICICIBANK</div>
    <div class="chip" onclick="quick('AXISBANK')">AXISBANK</div>
  </div>
</div>

<div class="loading" id="loading">
  <div class="spinner"></div>
  <div>Kite থেকে live data আনছি...</div>
  <div style="margin-top:6px;font-size:11px">SMC analysis চলছে</div>
</div>

<div class="error-box" id="errBox">
  <div class="error-inner" id="errText"></div>
</div>

<div class="result" id="result"></div>

<script>
const BASE = '';

// Health check
async function checkHealth() {
  try {
    const r = await fetch(`${BASE}/health`);
    if (r.ok) {
      document.getElementById('hStatusText').textContent = 'Live';
    }
  } catch {
    document.getElementById('hStatusText').textContent = 'Backend offline — python backend.py চালাও';
    document.getElementById('hStatusText').style.color = '#ef4444';
  }
}
checkHealth();
setInterval(checkHealth, 30000);

function quick(sym) {
  document.getElementById('sym').value = sym;
  analyze();
}

async function analyze() {
  const sym = document.getElementById('sym').value.trim().toUpperCase();
  if (!sym) return;

  document.getElementById('loading').style.display = 'block';
  document.getElementById('result').style.display = 'none';
  document.getElementById('errBox').style.display = 'none';
  document.getElementById('btn').disabled = true;

  try {
    const r = await fetch(`${BASE}/analyze?symbol=${sym}`);
    const d = await r.json();

    if (d.error) {
      showError(d.error);
      return;
    }
    renderResult(d);
  } catch (e) {
    showError('Backend চালু নেই। CMD-এ "python backend.py" run করো।');
  } finally {
    document.getElementById('loading').style.display = 'none';
    document.getElementById('btn').disabled = false;
  }
}

function showError(msg) {
  document.getElementById('errText').textContent = '❌ ' + msg;
  document.getElementById('errBox').style.display = 'block';
  document.getElementById('loading').style.display = 'none';
}

function fp(n) { return '₹' + parseFloat(n).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2}); }
function fc(n) { return (n >= 0 ? '+' : '') + parseFloat(n).toFixed(2) + '%'; }

function renderResult(d) {
  const res = document.getElementById('result');
  const v = d.verdict;
  const g = d.grade;

  const vcls = v === 'ENTER' ? 'vc-enter' : v === 'WAIT' ? 'vc-wait' : 'vc-skip';
  const vico = v === 'ENTER' ? '✅' : v === 'WAIT' ? '⏳' : '🚫';
  const vsub = v === 'ENTER'
    ? `Grade ${g} setup — Entry নাও`
    : v === 'WAIT'
    ? 'Setup forming — একটু অপেক্ষা করো'
    : 'এই মুহূর্তে skip করো';

  const gcol = g === 'A+' ? '#d4a853' : g === 'A' ? '#4ade80' : g === 'B' ? '#fbbf24' : '#ef4444';

  // EMA section
  const ema = d.ema;
  const emaOk = d.ema_ok;
  const emaArrow = emaOk ? '✅' : '❌';

  // Order blocks
  let obHtml = '';
  if (d.near_ob && d.ob_zone) {
    obHtml = `<div class="zone-pill zone-ob">OB Zone: ${fp(d.ob_zone.low)} – ${fp(d.ob_zone.high)}</div>`;
  } else if (d.order_blocks.length) {
    const last = d.order_blocks[d.order_blocks.length - 1];
    obHtml = `<div class="zone-pill zone-ob" style="opacity:.6">Nearest OB: ${fp(last.low)} – ${fp(last.high)} (away)</div>`;
  } else {
    obHtml = `<div class="zone-pill zone-ob" style="opacity:.4">No OB identified</div>`;
  }

  // FVG section
  let fvgHtml = '';
  if (d.near_fvg && d.fvg_zone) {
    fvgHtml = `<div class="zone-pill zone-fvg">FVG: ${fp(d.fvg_zone.bottom)} – ${fp(d.fvg_zone.top)}</div>`;
  } else if (d.fvgs.length) {
    const lf = d.fvgs[d.fvgs.length - 1];
    fvgHtml = `<div class="zone-pill zone-fvg" style="opacity:.6">Nearest FVG: ${fp(lf.bottom)} – ${fp(lf.top)} (away)</div>`;
  } else {
    fvgHtml = `<div class="zone-pill zone-fvg" style="opacity:.4">No FVG nearby</div>`;
  }

  // Sweeps
  let sweepHtml = d.swept
    ? `<div class="zone-pill zone-sweep">Liquidity Swept ✅ (last 7 days)</div>`
    : `<div class="zone-pill zone-sweep" style="opacity:.5">No recent sweep</div>`;

  // Candle strength color
  const cStrColor = d.candle.strength === 'strong' ? '#4ade80'
    : d.candle.strength === 'good' ? '#86efac'
    : d.candle.strength === 'warning' ? '#f87171'
    : '#999';

  // Trap
  const trapCls = d.trap_risk === 'LOW' ? 'trap-low' : d.trap_risk === 'MEDIUM' ? 'trap-med' : 'trap-high';
  const trapFlags = d.traps.length
    ? d.traps.map(t => `<div class="trap-flag">• ${t}</div>`).join('')
    : '<div style="color:#4ade80;font-size:12px">No traps detected ✅</div>';

  // Score
  const maxScore = 20;
  const scorePct = Math.min(100, (d.score / maxScore) * 100);
  const scoreColor = scorePct >= 65 ? '#4ade80' : scorePct >= 40 ? '#fbbf24' : '#ef4444';

  // Trade box only if ENTER
  const tradeHtml = v === 'ENTER' ? `
    <div class="trade-box">
      <div style="font-family:'DM Mono',monospace;font-size:10px;letter-spacing:2px;color:#4ade80;margin-bottom:14px;">TRADE PLAN</div>
      <div class="trade-grid">
        <div class="tg-item"><div class="tg-lbl">ENTRY</div><div class="tg-val tg-entry">${fp(d.trade.entry)}</div></div>
        <div class="tg-item"><div class="tg-lbl">STOP LOSS</div><div class="tg-val tg-sl">${fp(d.trade.sl)}</div></div>
        <div class="tg-item"><div class="tg-lbl">TARGET 1</div><div class="tg-val tg-t1">${fp(d.trade.t1)}</div></div>
        <div class="tg-item"><div class="tg-lbl">TARGET 2</div><div class="tg-val tg-t2">${fp(d.trade.t2)}</div></div>
      </div>
      <div style="margin-top:12px;font-family:'DM Mono',monospace;font-size:11px;color:#555;text-align:center;">
        RR Ratio: 1:${d.trade.rr} &nbsp;|&nbsp; Hold: 2–15 days
      </div>
    </div>` : '';

  res.innerHTML = `
    <!-- Verdict -->
    <div class="verdict-card ${vcls}">
      <div class="v-icon">${vico}</div>
      <div class="v-body">
        <div class="v-label">${v === 'ENTER' ? 'ACTION' : v === 'WAIT' ? 'HOLD ON' : 'SKIP THIS'}</div>
        <div class="v-word">${v}</div>
        <div class="v-sub">${vsub}</div>
      </div>
      <div class="v-grade" style="color:${gcol}">${g}</div>
    </div>

    <!-- Trade Plan -->
    ${tradeHtml}

    <!-- Price Bar -->
    <div class="price-bar">
      <div style="display:flex;align-items:center;gap:16px;">
        <div class="pb-sym">${d.symbol}</div>
        <div class="pb-px">${fp(d.price)}</div>
        <div class="pb-chg ${d.candle.change >= 0 ? 'up' : 'dn'}">${fc(d.candle.change)}</div>
      </div>
      <div class="pb-ohlc">
        ${[['O',d.candle.open],['H',d.candle.high],['L',d.candle.low],['C',d.candle.close]].map(([l,v])=>
          `<div class="pb-o"><div class="pb-o-lbl">${l}</div><div class="pb-o-val">${fp(v)}</div></div>`
        ).join('')}
      </div>
    </div>

    <!-- Score -->
    <div class="acard" style="margin-bottom:12px;">
      <div class="acard-head">
        <div class="acard-title">CONFIDENCE SCORE</div>
        <div class="acard-status" style="color:${scoreColor}">${d.score} / ${maxScore}</div>
      </div>
      <div class="score-wrap">
        <div class="score-bar-bg">
          <div class="score-bar-fill" style="width:${scorePct}%;background:${scoreColor};box-shadow:0 0 8px ${scoreColor}60;"></div>
        </div>
        <div class="score-ends"><span>Weak</span><span>Strong</span></div>
      </div>
    </div>

    <!-- Grid Row 1 -->
    <div class="grid2">
      <!-- Structure -->
      <div class="acard">
        <div class="acard-head">
          <div class="acard-title">MARKET STRUCTURE</div>
          <div class="acard-status ${d.structure.status==='BULLISH'?'status-ok':d.structure.status==='BEARISH'?'status-bad':'status-warn'}">
            ${d.structure.status}
          </div>
        </div>
        <div class="acard-body">
          <div class="cr">
            <div class="cr-dot ${d.structure.hh?'cr-ok':'cr-bad'}"></div>
            <div class="cr-text"><strong>Higher Highs:</strong> ${d.structure.hh?'Confirmed ✅':'Missing ❌'}</div>
          </div>
          <div class="cr">
            <div class="cr-dot ${d.structure.hl?'cr-ok':'cr-bad'}"></div>
            <div class="cr-text"><strong>Higher Lows:</strong> ${d.structure.hl?'Confirmed ✅':'Missing ❌'}</div>
          </div>
          <div class="cr">
            <div class="cr-dot cr-dim"></div>
            <div class="cr-text">${d.structure.note}</div>
          </div>
        </div>
      </div>

      <!-- EMA -->
      <div class="acard">
        <div class="acard-head">
          <div class="acard-title">EMA ALIGNMENT</div>
          <div class="acard-status ${d.ema_ok?'status-ok':'status-bad'}">${d.ema_ok?'ALIGNED ✅':'BROKEN ❌'}</div>
        </div>
        <div class="acard-body">
          <div class="ema-viz">
            <span class="ema-pill ema-20">EMA20: ${fp(d.ema.e20)}</span>
            <span class="ema-arrow">${d.ema.e20>d.ema.e50?'>':'<'}</span>
            <span class="ema-pill ema-50">EMA50: ${fp(d.ema.e50)}</span>
            <span class="ema-arrow">${d.ema.e50>d.ema.e200?'>':'<'}</span>
            <span class="ema-pill ema-200">EMA200: ${fp(d.ema.e200)}</span>
          </div>
          <div class="cr" style="margin-top:4px;">
            <div class="cr-dot ${d.rsi_ok?'cr-ok':'cr-warn'}"></div>
            <div class="cr-text"><strong>RSI:</strong> ${d.rsi} — ${d.rsi_ok?'Ideal zone ✅':d.rsi>75?'Overbought ⚠️':'Check needed'}</div>
          </div>
        </div>
      </div>
    </div>

    <!-- Grid Row 2 -->
    <div class="grid2">
      <!-- Volume -->
      <div class="acard">
        <div class="acard-head">
          <div class="acard-title">VOLUME ANALYSIS</div>
          <div class="acard-status ${d.volume.score>=3?'status-ok':d.volume.score>=1?'status-warn':'status-bad'}">
            ${d.volume.ratio}× AVG
          </div>
        </div>
        <div class="acard-body">
          <div class="cr">
            <div class="cr-dot ${d.volume.declining_dip?'cr-ok':'cr-warn'}"></div>
            <div class="cr-text"><strong>Pullback volume:</strong> ${d.volume.declining_dip?'Declining ✅ (healthy dip)':'Not declining ⚠️'}</div>
          </div>
          <div class="cr">
            <div class="cr-dot ${d.volume.ratio>1.3?'cr-ok':d.volume.ratio>0.8?'cr-warn':'cr-bad'}"></div>
            <div class="cr-text"><strong>Today:</strong> ${d.volume.note}</div>
          </div>
        </div>
      </div>

      <!-- Candle -->
      <div class="acard">
        <div class="acard-head">
          <div class="acard-title">CANDLE ANALYSIS</div>
          <div class="acard-status" style="color:${cStrColor}">${d.candle.type}</div>
        </div>
        <div class="acard-body">
          <div class="cr">
            <div class="cr-dot ${d.candle.bullish?'cr-ok':'cr-bad'}"></div>
            <div class="cr-text"><strong>Direction:</strong> ${d.candle.bullish?'Bullish ✅':'Bearish ❌'}</div>
          </div>
          <div class="cr">
            <div class="cr-dot ${d.candle.body_pct>50?'cr-ok':d.candle.body_pct>25?'cr-warn':'cr-bad'}"></div>
            <div class="cr-text"><strong>Body:</strong> ${d.candle.body_pct}% of range ${d.candle.body_pct>50?'— Strong':'— Weak'}</div>
          </div>
        </div>
      </div>
    </div>

    <!-- SMC Zones -->
    <div class="acard" style="margin-bottom:12px;">
      <div class="acard-head">
        <div class="acard-title">SMC ZONES</div>
        <div class="acard-status ${(d.near_ob||d.near_fvg||d.swept)?'status-ok':'status-warn'}">
          ${d.near_ob?'IN OB ZONE':d.near_fvg?'IN FVG ZONE':d.swept?'SWEPT':'WATCH'}
        </div>
      </div>
      <div class="acard-body">
        <div class="cr">
          <div class="cr-dot ${d.near_ob?'cr-ok':'cr-dim'}"></div>
          <div class="cr-text"><strong>Order Block:</strong> ${d.near_ob?'✅ Price in OB zone — institutional support':'Not in OB zone'}</div>
        </div>
        <div class="zone-row" style="padding-left:16px;">${obHtml}</div>
        <div class="cr">
          <div class="cr-dot ${d.near_fvg?'cr-ok':'cr-dim'}"></div>
          <div class="cr-text"><strong>Fair Value Gap:</strong> ${d.near_fvg?'✅ FVG fill in progress':'Not near FVG'}</div>
        </div>
        <div class="zone-row" style="padding-left:16px;">${fvgHtml}</div>
        <div class="cr">
          <div class="cr-dot ${d.swept?'cr-ok':'cr-dim'}"></div>
          <div class="cr-text"><strong>Liquidity Sweep:</strong> ${d.swept?'✅ Stop hunt complete — trap finished':'No recent sweep'}</div>
        </div>
        <div class="zone-row" style="padding-left:16px;">${sweepHtml}</div>
      </div>
    </div>

    <!-- Trap Detector -->
    <div class="acard" style="margin-bottom:12px;">
      <div class="acard-head">
        <div class="acard-title">TRAP DETECTOR</div>
        <div class="acard-status ${d.trap_risk==='LOW'?'status-ok':d.trap_risk==='MEDIUM'?'status-warn':'status-bad'}">
          ${d.trap_risk} RISK
        </div>
      </div>
      <div class="acard-body">
        <div class="trap-box ${trapCls}">
          <div class="trap-title">TRAP RISK: ${d.trap_risk}</div>
          ${trapFlags}
        </div>
      </div>
    </div>
  `;

  res.style.display = 'block';
  res.scrollIntoView({behavior:'smooth', block:'start'});
}
</script>
</body>
</html>
"""

@app.route("/")
def index():
    return HTML

@app.route("/analyze")
def api_analyze():
    sym=request.args.get("symbol","").upper().strip()
    if not sym: return jsonify({"error":"Symbol দাও"}),400
    try: return jsonify(analyze(sym))
    except Exception as e: return jsonify({"error":str(e)}),500

@app.route("/health")
def health():
    tok_ok = bool(_token and len(_token)>10)
    return jsonify({"status":"running","token_set":tok_ok,
                    "time":datetime.now().strftime("%H:%M:%S")})

if __name__=="__main__":
    port=int(os.environ.get("PORT",8080))
    print(f"HarshadFire running on port {port}")
    app.run(host="0.0.0.0",port=port)
