import asyncio
import os
import time
import unittest

os.environ["DATABASE"] = ":memory:"
os.environ["AI_KEY"] = ""
from aiohttp.test_utils import TestClient, TestServer
import server


class Contract(unittest.IsolatedAsyncioTestCase):
    async def test_match_day(self):
        client = TestClient(TestServer(server.application()))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        self.assertEqual(await (await client.get("/api/health")).json(), {"status":"ok"})
        base = "/api/matches/demo/"
        account = dict(name="Tester",email="tester@example.test",password="test-only-password",role="admin")
        session = await (await client.post("/api/auth/signup",json=account)).json()
        self.assertEqual(session["user"]["role"],"fan")
        login = await (await client.post("/api/auth/login",json=account)).json()
        headers = {"Authorization":"Bearer "+login["token"]}
        async def post(path,data):
            return await client.post(base+path,json=data,headers=headers)
        self.assertEqual((await post("simulate",{})).status,403)
        b = server.latest()
        pick = dict(innings=b["nextInnings"],over=b["nextOver"],bucket="6-10")
        self.assertEqual((await post("predictions",pick)).status,200)
        self.assertEqual((await post("predictions",pick)).status,409)
        sockets = await asyncio.gather(*(client.ws_connect("/ws?matchId=demo&since="+str(b["seq"])) for _ in range(50)))
        start=time.monotonic()
        balls=[server.deliver(client.server.app,"Wd"),server.deliver(client.server.app,"4")]
        async def read(ws):
            for ball in balls:
                event=await ws.receive_json(timeout=1)
                self.assertEqual(event["seq"],ball["seq"])
        await asyncio.gather(*(read(ws) for ws in sockets))
        elapsed=time.monotonic()-start
        print(f"50 clients, two sequenced deliveries: {elapsed*1000:.1f} ms")
        self.assertLess(elapsed,1)
        self.assertEqual(balls[0]["legalBalls"],b["legalBalls"])
        await asyncio.gather(*(ws.close() for ws in sockets))
        replay=await client.ws_connect("/ws?matchId=demo&since="+str(b["seq"]))
        await read(replay)
        await replay.close()
        stored=await (await client.get(base+"balls?since="+str(b["seq"]))).json()
        self.assertEqual([x["seq"] for x in stored["balls"][:2]],[x["seq"] for x in balls])
        while server.latest()["over"]<2:
            server.deliver(client.server.app,"1")
        self.assertEqual((await post("predictions",pick)).status,409)
        while server.latest()["legalBalls"]<12:
            server.deliver(client.server.app,"1")
        self.assertEqual(server.board()[0]["points"],10)
        self.assertEqual((await post("chat",{"text":"idiot"})).status,422)
        for i in range(5):
            self.assertEqual((await post("chat",{"text":f"Great over {i}"})).status,200)
        self.assertEqual((await post("chat",{"text":"One more"})).status,429)
        answer=await (await post("ask",{"question":"Who is the top scorer?"})).json()
        self.assertIn("runs",answer["answer"])
        unknown=await (await post("ask",{"question":"Who wins tomorrow?"})).json()
        self.assertIn("cannot",unknown["answer"])
