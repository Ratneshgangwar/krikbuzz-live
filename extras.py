import asyncio
import base64
import json
import logging
import os
import re
from urllib.parse import urlsplit

from aiohttp import web

LOG = logging.getLogger(__name__)
CHANNEL = "krikbuzz.demo.events"


def push_routes(app, db):
    async def key(req):
        return web.json_response({"key":os.getenv("VAPID_PUBLIC","") if os.getenv("VAPID_PRIVATE") else ""})

    async def subscribe(req):
        if not os.getenv("VAPID_PRIVATE") or not os.getenv("VAPID_PUBLIC"):
            raise web.HTTPServiceUnavailable(text="Push is not configured")
        try:
            data = await req.json()
            endpoint = data["endpoint"]
            url = urlsplit(endpoint)
            providers = ("fcm.googleapis.com","updates.push.services.mozilla.com","web.push.apple.com")
            if (url.scheme != "https" or url.hostname not in providers or url.netloc != url.hostname
                    or not url.path.startswith("/") or len(endpoint)>2048):
                raise ValueError
            keys = data["keys"]
            for field,size in (("p256dh",65),("auth",16)):
                encoded = keys[field]
                if not re.fullmatch(r"[A-Za-z0-9_-]+",encoded) or len(base64.urlsafe_b64decode(encoded+"==="))!=size:
                    raise ValueError
            sub = {"endpoint":endpoint,"keys":{k:keys[k] for k in ("p256dh","auth")}}
        except (ValueError,TypeError,KeyError,AttributeError):
            raise web.HTTPBadRequest(text="Invalid push subscription")
        with db:
            db.execute("INSERT OR REPLACE INTO subscriptions VALUES(?,?)",(endpoint,json.dumps(sub)))
        return web.json_response({"ok":True})

    app.router.add_get("/api/push/key",key)
    app.router.add_post("/api/push/subscribe",subscribe)


async def notify_wicket(db, ball):
    from pywebpush import webpush, WebPushException
    payload=json.dumps({"seq":ball["seq"],"text":f"{ball['batter']} is out. {ball['team']} {ball['runs']}/{ball['wickets']}."})
    for endpoint,encoded in db.execute("SELECT endpoint,data FROM subscriptions").fetchall():
        try:
            await asyncio.to_thread(webpush,subscription_info=json.loads(encoded),data=payload,
                vapid_private_key=os.environ["VAPID_PRIVATE"],ttl=45,timeout=4,
                vapid_claims={"sub":os.environ["VAPID_CONTACT"]})
        except WebPushException as exc:
            if exc.response is not None and exc.response.status_code in (404,410):
                with db:
                    db.execute("DELETE FROM subscriptions WHERE endpoint=?",(endpoint,))
            else:
                LOG.warning("Wicket notification delivery failed")


async def redis_hub(url, gateway, events, dispatch, clients):
    from redis.asyncio import Redis
    redis=Redis.from_url(url,decode_responses=True)
    try:
        while True:
            try:
                if gateway is not None:
                    async with redis.pubsub() as stream:
                        await stream.subscribe(CHANNEL)
                        async for message in stream.listen():
                            if message["type"]=="subscribe":
                                gateway.set()
                            elif message["type"]=="message":
                                dispatch(json.loads(message["data"]))
                else:
                    event = await events.get()
                    await redis.publish(CHANNEL,json.dumps(event))
            except Exception as exc:
                LOG.warning("Redis link interrupted: %s",type(exc).__name__)
                if gateway is not None:
                    gateway.clear()
                    for queue in tuple(clients):
                        queue.put_nowait(None)
                await asyncio.sleep(0.5)
    finally:
        await redis.aclose()
