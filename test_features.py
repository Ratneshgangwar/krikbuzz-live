import os
import unittest
from unittest.mock import AsyncMock, patch

os.environ["DATABASE"]=":memory:"
from aiohttp.test_utils import TestClient, TestServer
import server


class Features(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for table in ("sessions","users","picks","chat","summaries","balls"):
            server.db.execute("DELETE FROM "+table)
        server.db.commit()
        self.client=TestClient(TestServer(server.application()))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def test_portals_and_revocation(self):
        for role in ("fan","admin"):
            email=role+"@example.test"
            password="test-password-123"
            await server.create_user(email,password,role,role)
            credentials=dict(email=email,password=password)
            wrong="fan" if role=="admin" else "admin"
            fail=await self.client.post("/api/auth/login",json=dict(credentials,portal=wrong))
            self.assertEqual(fail.status,403)
            result=await (await self.client.post("/api/auth/login",json=dict(credentials,portal=role))).json()
            headers={"Authorization":"Bearer "+result["token"]}
            self.assertEqual((await (await self.client.get("/api/auth/me",headers=headers)).json())["user"]["role"],role)
            sim=await self.client.post("/api/matches/demo/simulate",headers=headers)
            self.assertEqual(sim.status,200 if role=="admin" else 403)
            await self.client.post("/api/auth/logout",headers=headers)
            self.assertEqual((await self.client.get("/api/auth/me",headers=headers)).status,401)

    async def test_safe_commentary(self):
        ball=server.latest()
        with patch.object(server,"model",AsyncMock(return_value="Unrecorded century!")):
            await server.commentary(self.client.server.app,ball)
        self.assertEqual(server.latest()["source"],"template")
        ball=server.deliver(self.client.server.app,"4")
        line=f"{ball['batter']} — four runs."
        with patch.object(server,"model",AsyncMock(return_value=line)):
            await server.commentary(self.client.server.app,ball)
        self.assertEqual(server.latest()["commentary"],line)

    async def test_extras_and_summary(self):
        app=self.client.server.app
        before=server.latest()
        for outcome in ("Wd","Nb"):
            event=server.deliver(app,outcome)
            self.assertEqual(event["legalBalls"],before["legalBalls"])
        while not server.latest()["ended"]:
            server.deliver(app,"0")
        end=server.latest()
        facts=server.summary_facts(end)
        with patch.object(server,"model",AsyncMock(return_value="[3,2,0]")):
            await server.ai_summary(app,end["innings"],facts)
        summary=(await (await self.client.get("/api/matches/demo/summary")).json())["summary"]
        self.assertEqual(summary["highlights"],[facts[3],facts[2],facts[0]])
        self.assertEqual(server.deliver(app,"1")["target"],end["runs"]+1)

    async def test_static_and_provider_moderation(self):
        for path in ("/","/sw.js","/assets/manifest.json","/assets/icon.svg"):
            self.assertEqual((await self.client.get(path)).status,200)
        session=await (await self.client.post("/api/auth/signup",json=dict(name="Fan",email="mod@example.test",password="test-password"))).json()
        headers={"Authorization":"Bearer "+session["token"]}
        for response,expected in (("BLOCK",422),("",503),("ALLOW",200)):
            with patch.dict(os.environ,AI_KEY="mock"),patch.object(server,"model",AsyncMock(return_value=response)):
                result=await self.client.post("/api/matches/demo/chat",json={"text":"Test message"},headers=headers)
                self.assertEqual(result.status,expected)
