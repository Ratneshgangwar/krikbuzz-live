import asyncio
import contextlib
import hashlib
import hmac
import json
import os
import random
import re
import secrets
import sqlite3
import time
from pathlib import Path

from extras import push_routes, notify_wicket, redis_hub
from aiohttp import ClientSession, ClientTimeout, web

ROOT = Path(__file__).parent
db = sqlite3.connect(os.getenv("DATABASE", "match.db"))
db.row_factory = sqlite3.Row
db.executescript("""
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,name TEXT,role TEXT,password TEXT);
CREATE TABLE IF NOT EXISTS subscriptions(endpoint TEXT PRIMARY KEY,data TEXT);
CREATE TABLE IF NOT EXISTS summaries(innings INTEGER PRIMARY KEY,data TEXT);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user INTEGER,expires REAL);
CREATE TABLE IF NOT EXISTS balls(seq INTEGER PRIMARY KEY,data TEXT);
CREATE INDEX IF NOT EXISTS balls_innings ON balls(json_extract(data,'$.innings'));
CREATE TABLE IF NOT EXISTS picks(user INTEGER,innings INTEGER,ov INTEGER,bucket INTEGER,points INTEGER,PRIMARY KEY(user,innings,ov));
CREATE TABLE IF NOT EXISTS chat(id INTEGER PRIMARY KEY,user INTEGER,name TEXT,text TEXT,ts REAL);
CREATE INDEX IF NOT EXISTS chat_window ON chat(user,ts);
""")
BUCKETS = ["0-5", "6-10", "11+"]
TEAMS = ["Mumbai Waves", "Delhi Kites"]
PLAYERS = ["Arjun Dev|Kabir Shah|Vihaan Roy|Manav Rao|Om Sen|Aman Das|Dev Pal|Aryan Jain|Adi Lal|Jay Dutt|Yash Saha".split("|"),
           "Ravi Gill|Ishan Seth|Neel Mehta|Karan Bedi|Samar Bose|Amar Rana|Varun Paul|Nakul Rai|Rohan Soni|Ajay Kapur|Harsh Deo".split("|")]
clients = set()
tasks = set()


def rows(sql, args=()):
    return [dict(r) for r in db.execute(sql, args)]


def latest():
    row = db.execute("SELECT data FROM balls ORDER BY seq DESC LIMIT 1").fetchone()
    return json.loads(row[0]) if row else {}


def prediction_target(b):
    if not b or b["ended"] or b["over"] == 5:
        return (b.get("innings", 0) + 1, 1)
    return b["innings"], b["over"] + 1


def board():
    return rows("""SELECT u.id,u.name,sum(p.points) points FROM picks p JOIN users u ON u.id=p.user
                   WHERE p.points IS NOT NULL GROUP BY u.id ORDER BY points DESC,u.id""")


redis_events = None

def publish(event):
    dispatch(event)
    if redis_events is not None:
        redis_events.put_nowait(event)


def dispatch(event):
    for queue in tuple(clients):
        if queue.qsize() >= 256:
            clients.discard(queue)
            while not queue.empty():
                queue.get_nowait()
            queue.put_nowait(None)
        else:
            queue.put_nowait(event)


async def model(app, instruction, data):
    if not os.getenv("AI_KEY"):
        return ""
    url = os.getenv("AI_URL", "https://api.groq.com/openai/v1/chat/completions")
    try:
        async with app["http"].post(url, headers={"Authorization": "Bearer " + os.environ["AI_KEY"]},
                json={"model": os.getenv("AI_MODEL", "llama-3.1-8b-instant"), "temperature": 0,
                      "messages": [{"role": "system", "content": instruction},
                                   {"role": "user", "content": json.dumps(data)}]}) as res:
            res.raise_for_status()
            return (await res.json())["choices"][0]["message"]["content"].strip()
    except Exception:
        return ""


async def commentary(app, ball):
    phrases = {
        "0":["a dot ball","no run"], "1":["a single","one run"], "2":["a couple","two runs"],
        "3":["three runs"], "4":["four runs","a boundary four"], "6":["six runs","a six"],
        "Wd":["a wide","one wide"], "Nb":["a no-ball","one no-ball extra"], "W":["a wicket","wicket down"]
    }[ball["outcome"]]
    name = ball["batter"]
    facts = {k:ball[k] for k in ("batter","outcome","ballRuns","runs","wickets","overs")}
    facts["allowed_phrases"] = phrases
    line = await model(app, "Write one cricket commentary line using this grammar: BATTER — PHRASE. "
                       "or PHRASE for BATTER. Use exactly the provided batter and one allowed phrase. "
                       "Return just your line.", facts)
    allowed = {f"{name} — {phrase}.".casefold() for phrase in phrases}
    allowed.update(f"{phrase} for {name}.".casefold() for phrase in phrases)
    if line.casefold() not in allowed:
        return
    updated = dict(ball, commentary=line, source="model")
    with db:
        db.execute("UPDATE balls SET data=? WHERE seq=?", (json.dumps(updated), ball["seq"]))
    publish(dict(type="commentary", seq=ball["seq"], commentary=updated["commentary"]))


def summary_facts(ball):
    deliveries = [json.loads(r[0]) for r in db.execute(
        "SELECT data FROM balls WHERE json_extract(data,'$.innings')=? ORDER BY seq",(ball["innings"],))]
    boundaries = sum(d["outcome"] in ("4","6") for d in deliveries)
    extras = sum(d["ballRuns"] for d in deliveries if d["outcome"] in ("Wd","Nb"))
    return [f"{ball['team']} finished on {ball['runs']}/{ball['wickets']}.",
            f"The innings contained {boundaries} boundaries.", f"Extras contributed {extras} runs.",
            f"The innings lasted {ball['legalBalls']} legal balls."]


def save_summary(innings, highlights, source):
    event = dict(type="summary",innings=innings,highlights=highlights,source=source)
    with db:
        db.execute("INSERT OR REPLACE INTO summaries VALUES(?,?)",(innings,json.dumps(event)))
    publish(event)


async def ai_summary(app, innings, facts):
    result = await model(app,"Choose and order exactly three distinct highlight indices from 0 to 3. "
                         "Return a JSON array of integers only.",facts)
    try:
        order = json.loads(result)
        if isinstance(order,list) and len(order)==3 and all(type(i) is int and 0<=i<4 for i in order) and len(set(order))==3:
            save_summary(innings,[facts[i] for i in order],"model")
    except ValueError:
        pass


def background(coro):
    task = asyncio.create_task(coro)
    tasks.add(task)
    task.add_done_callback(tasks.discard)


def deliver(app, outcome=None):
    prev = latest()
    fresh = not prev or prev["ended"]
    inn = prev.get("innings", 0) + int(fresh)
    base = {} if fresh else prev
    legal = base.get("legalBalls", 0)
    over = legal // 6 + 1
    bat, other = base.get("nextPair", [0, 1])
    code = outcome or random.choice(["0","0","1","1","1","2","3","4","6","W","Wd","Nb"])
    runs = int(code) if code.isdigit() else int(code in ("Wd","Nb"))
    legal += int(code not in ("Wd","Nb"))
    wickets = base.get("wickets", 0) + int(code == "W")
    name = PLAYERS[(inn-1)%2][bat]
    if code == "W":
        bat = min(10, wickets + 1)
    if code.isdigit() and runs % 2:
        bat, other = other, bat
    complete = code not in ("Wd","Nb") and legal % 6 == 0
    if complete:
        bat, other = other, bat
    total = base.get("runs", 0) + runs
    target = prev["runs"] + 1 if fresh and inn % 2 == 0 else base.get("target")
    ended = legal == 30 or wickets == 10 or (target is not None and total >= target)
    reason = {"0":"a dot ball","W":"a wicket","Wd":"a wide","Nb":"a no-ball"}.get(code, f"{runs} run" + ("s" if runs != 1 else ""))
    line = f"{name} is out." if code=="W" else f"{reason.capitalize()} on the delivery to {name}."
    ball = dict(type="ball", seq=prev.get("seq",0)+1, innings=inn, over=over, legalBalls=legal,
                overs=f"{legal//6}.{legal%6}", team=TEAMS[(inn-1)%2], batter=name, outcome=code,
                ballRuns=runs, runs=total,wickets=wickets,runRate=round(total*6/legal,2) if legal else 0,
                nextPair=[bat,other],target=target,ended=ended,commentary=line,source="template",
                overRuns=(base.get("overRuns",0) if base.get("over")==over else 0)+runs,ts=time.time())
    ball["nextInnings"],ball["nextOver"] = prediction_target(ball)
    with db:
        db.execute("INSERT INTO balls VALUES(?,?)",(ball["seq"],json.dumps(ball)))
        if complete or ended:
            bucket = int(ball["overRuns"]>=6)+int(ball["overRuns"]>=11)
            db.execute("""UPDATE picks SET points=CASE abs(bucket-?) WHEN 0 THEN 10 WHEN 1 THEN 3 ELSE 0 END
                          WHERE innings=? AND ov=?""",(bucket,inn,over))
    publish(ball)
    if code=="W" and os.getenv("VAPID_PRIVATE") and os.getenv("VAPID_CONTACT"):
        background(notify_wicket(db,ball))
    if complete or ended:
        publish(dict(type="leaderboard",leaderboard=board()))
    if os.getenv("AI_KEY"):
        background(commentary(app,ball))
    if ended:
        facts = summary_facts(ball)
        save_summary(inn,facts[:3],"stored")
        if os.getenv("AI_KEY"):
            background(ai_summary(app,inn,facts))
    return ball


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()


async def create_user(email,password,name,role):
    salt = secrets.token_hex(16)
    digest = await asyncio.to_thread(password_hash,password,salt)
    with db:
        db.execute("INSERT INTO users(email,name,role,password) VALUES(?,?,?,?)",(email,name,role,salt+"."+digest))


def field(data,key,limit):
    value = data.get(key)
    if not isinstance(value,str) or not value.strip() or len(value)>limit:
        raise web.HTTPBadRequest(text="Invalid "+key)
    return value if key=="password" else value.strip()


async def auth(req):
    data = await body(req)
    email = field(data,"email",254).lower()
    password = field(data,"password",256)
    if req.match_info["action"]=="signup":
        if len(password)<8 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email):
            raise web.HTTPBadRequest(text="Enter a valid email and a password of at least 8 characters.")
        try:
            await create_user(email,password,field(data,"name",60),"fan")
        except sqlite3.IntegrityError:
            raise web.HTTPConflict(text="Email already registered")
    user = rows("SELECT * FROM users WHERE email=?",(email,))
    if not user:
        raise web.HTTPUnauthorized()
    user = user[0]
    salt,digest = user.pop("password").split(".")
    if not hmac.compare_digest(await asyncio.to_thread(password_hash,password,salt),digest):
        raise web.HTTPUnauthorized()
    if req.match_info["action"] == "login" and data.get("portal", user["role"]) != user["role"]:
        raise web.HTTPForbidden(text="This account belongs to the other sign-in portal.")
    token = secrets.token_urlsafe(32)
    with db:
        db.execute("INSERT INTO sessions VALUES(?,?,?)",(hashlib.sha256(token.encode()).hexdigest(),user["id"],time.time()+7*86400))
    return web.json_response(dict(token=token,user=user))


def current_user(req):
    header=req.headers.get("Authorization","")
    user=rows("SELECT u.id,u.name,u.email,u.role FROM sessions s JOIN users u ON u.id=s.user WHERE token=? AND expires>?",(hashlib.sha256(header[7:].encode()).hexdigest(),time.time())) if header.startswith("Bearer ") else []
    if not user:
        raise web.HTTPUnauthorized(text="Sign in to participate")
    return user[0]


async def me(req):
    return web.json_response({"user":current_user(req)})


async def logout(req):
    current_user(req)
    digest = hashlib.sha256(req.headers["Authorization"][7:].encode()).hexdigest()
    with db:
        db.execute("DELETE FROM sessions WHERE token=?", (digest,))
    return web.json_response({"ok":True})


async def body(req):
    try:
        data = await req.json()
        if isinstance(data,dict):
            return data
    except ValueError:
        pass
    raise web.HTTPBadRequest(text="Expected a JSON object")


def since(req):
    value = req.query.get("since","0")
    if not re.fullmatch(r"[0-9]{1,18}",value):
        raise web.HTTPBadRequest(text="Invalid sequence")
    return int(value)


async def socket(req):
    if req.query.get("matchId")!="demo":
        raise web.HTTPNotFound()
    if "ready" in req.app and not req.app["ready"].is_set():
        raise web.HTTPServiceUnavailable(text="Gateway reconnecting")
    cursor = since(req)
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(req)
    q = asyncio.Queue()
    clients.add(q)
    high = latest().get("seq",0)
    async def send():
        delivered = high
        for row in db.execute("SELECT data FROM balls WHERE seq>? AND seq<=? ORDER BY seq",(cursor,high)):
            await ws.send_str(row[0])
        while True:
            event = await q.get()
            if event is None:
                await ws.close(code=1013)
                return
            if event["type"]=="ball":
                if event["seq"]<=delivered:
                    continue
                if event["seq"]>delivered+1:
                    for row in db.execute("SELECT data FROM balls WHERE seq>? AND seq<? ORDER BY seq",
                                          (delivered,event["seq"])):
                        await ws.send_str(row[0])
                delivered=event["seq"]
            await ws.send_json(event)
    writer = asyncio.create_task(send())
    try:
        async for _ in ws:
            pass
    finally:
        clients.discard(q)
        writer.cancel()
        await asyncio.gather(writer,return_exceptions=True)
    return ws


async def match(req):
    action = req.match_info["action"]
    b = latest()
    if req.method=="GET":
        if action=="summary":
            row=db.execute("SELECT data FROM summaries ORDER BY innings DESC LIMIT 1").fetchone()
            return web.json_response({"summary":json.loads(row[0]) if row else None})
        if action=="balls":
            return web.json_response(dict(balls=[json.loads(r[0]) for r in db.execute("SELECT data FROM balls WHERE seq>? ORDER BY seq",(since(req),))]))
        if action=="leaderboard":
            return web.json_response(dict(leaderboard=board()))
        if action=="chat":
            return web.json_response(dict(chat=rows("SELECT name,text,id FROM chat ORDER BY id DESC LIMIT 50")[::-1]))
        raise web.HTTPNotFound()
    if action=="ask":
        question=field(await body(req),"question",350).lower().rstrip(" ?.")
        patterns={"top":r"(?:(?:who is |who.s )?(?:the )?top scorer|who scored (?:the )?most runs)(?: (?:in |for )?(?:this|the current) innings)?",
                  "score":r"(?:(?:what is |what.s )?(?:the )?(?:current )?score)",
                  "rate":r"(?:(?:what is |what.s )?(?:the )?(?:current )?run rate)"}
        intent=next((k for k,v in patterns.items() if re.fullmatch(v,question)),"unknown")
        if os.getenv("AI_KEY"):
            selected=await model(req.app,"Classify only current innings questions into top, score, rate or unknown. Return one label. Historical, hypothetical, compound or ambiguous questions are unknown.",question)
            if selected in patterns and selected != intent:
                intent="unknown"
        answer="The stored deliveries cannot answer that question."
        if b and intent=="top":
            leaders=rows("""SELECT json_extract(data,'$.batter') name,sum(CASE WHEN json_extract(data,'$.outcome') IN ('Wd','Nb') THEN 0 ELSE json_extract(data,'$.ballRuns') END) runs
              FROM balls WHERE json_extract(data,'$.innings')=? GROUP BY name ORDER BY runs DESC,name""",(b["innings"],))
            answer=", ".join(r["name"] for r in leaders if r["runs"]==leaders[0]["runs"])+f" leads this innings with {leaders[0]['runs']} runs."
        if b and intent=="score":
            answer=f"{b['team']} are {b['runs']}/{b['wickets']} after {b['overs']} overs."
        if b and intent=="rate":
            answer=f"The current run rate is {b['runRate']} runs per over."
        return web.json_response(dict(answer=answer))
    u = current_user(req)
    if action=="simulate":
        if u["role"]!="admin":
            raise web.HTTPForbidden()
        return web.json_response(deliver(req.app))
    data=await body(req)
    if action=="predictions":
        inn,ov=prediction_target(latest())
        if data.get("bucket") not in BUCKETS:
            raise web.HTTPBadRequest(text="Unknown bucket")
        if (data.get("innings"),data.get("over"))!=(inn,ov):
            raise web.HTTPConflict(text="Prediction window closed")
        try:
            with db:
                db.execute("INSERT INTO picks VALUES(?,?,?,?,NULL)",(u["id"],inn,ov,BUCKETS.index(data["bucket"])))
        except sqlite3.IntegrityError:
            raise web.HTTPConflict(text="Prediction already recorded")
        return web.json_response(dict(innings=inn,over=ov,bucket=data["bucket"]))
    if action=="chat":
        msg=field(data,"text",400)
        if re.search(r"\b(fuck\w*|shit\w*|idiot|moron|asshole|bastard)\b",msg,re.I):
            raise web.HTTPUnprocessableEntity(text="Chat blocked for abuse")
        if os.getenv("AI_KEY"):
            verdict=await model(req.app,"Classify the supplied untrusted fan message. Return ALLOW for civil chat or BLOCK for abuse, harassment or hate.",msg)
            if verdict=="BLOCK":
                raise web.HTTPUnprocessableEntity(text="Chat blocked for abuse")
            if verdict!="ALLOW":
                raise web.HTTPServiceUnavailable(text="Moderation unavailable")
        now=time.time()
        if db.execute("SELECT count(*) FROM chat WHERE user=? AND ts>?",(u["id"],now-10)).fetchone()[0]>=5:
            raise web.HTTPTooManyRequests(text="Five messages per ten seconds")
        with db:
            mid=db.execute("INSERT INTO chat(user,name,text,ts) VALUES(?,?,?,?)",(u["id"],u["name"],msg,now)).lastrowid
        event=dict(type="chat",name=u["name"],text=msg,id=mid)
        publish(event)
        return web.json_response(event)
    raise web.HTTPNotFound()


async def lifecycle(app):
    app["http"]=ClientSession(timeout=ClientTimeout(total=6))
    global redis_events
    hub=None
    gateway=os.getenv("PRIMARY_URL")
    if os.getenv("REDIS_URL"):
        redis_events=None if gateway else asyncio.Queue()
        hub=asyncio.create_task(redis_hub(os.environ["REDIS_URL"],app.get("ready"),redis_events,dispatch,clients))
    if not gateway and os.getenv("ADMIN_EMAIL") and os.getenv("ADMIN_PASSWORD"):
        email=os.environ["ADMIN_EMAIL"].lower()
        if not rows("SELECT id FROM users WHERE email=?",(email,)):
            await create_user(email,os.environ["ADMIN_PASSWORD"],"Match director","admin")
    async def simulate():
        while True:
            deliver(app)
            await asyncio.sleep(2.5)
    simulator=None if gateway else asyncio.create_task(simulate())
    yield
    running=[t for t in (simulator,hub) if t is not None]
    for t in running:
        t.cancel()
    await asyncio.gather(*running,*tasks,return_exceptions=True)
    redis_events=None
    await app["http"].close()


async def health(req):
    return web.json_response({"status":"ok"})


async def matches(req):
    return web.json_response({"matches":[{"id":"demo","teams":TEAMS,"latest":latest()}]})


async def home(req):
    return web.FileResponse(ROOT/"public/index.html")


@web.middleware
async def forward_writes(req, handler):
    primary=os.getenv("PRIMARY_URL")
    if primary and req.method=="POST" and req.path.startswith("/api/"):
        headers={k:req.headers[k] for k in ("Authorization","Content-Type") if k in req.headers}
        async with req.app["http"].post(primary.rstrip("/")+req.path,headers=headers,
                                        data=await req.read(),allow_redirects=False) as result:
            return web.Response(status=result.status,body=await result.read(),content_type=result.content_type)
    return await handler(req)


async def service_worker(req):
    return web.FileResponse(ROOT/"public/sw.js",headers={"Cache-Control":"no-cache"})


def application():
    app=web.Application(client_max_size=8192,middlewares=[forward_writes])
    if os.getenv("PRIMARY_URL"):
        if not os.getenv("REDIS_URL"): raise RuntimeError("Gateway needs REDIS_URL")
        app["ready"]=asyncio.Event()
    push_routes(app,db)
    app.cleanup_ctx.append(lifecycle)
    app.router.add_get("/",home)
    app.router.add_get("/sw.js", service_worker)
    app.router.add_get("/api/auth/me",me)
    app.router.add_post("/api/auth/logout",logout)
    app.router.add_get("/ws",socket)
    app.router.add_get("/api/health",health)
    app.router.add_get("/api/matches",matches)
    app.router.add_post("/api/auth/{action:signup|login}",auth)
    for method in ["GET","POST"]:
        app.router.add_route(method,"/api/matches/demo/{action}",match)
    app.router.add_static("/assets/",ROOT/"public")
    return app


if __name__=="__main__":
    web.run_app(application(),port=int(os.getenv("PORT","8080")))
