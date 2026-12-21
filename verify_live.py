"""Run against a deployed match centre you own: python verify_live.py https://your-host"""
import asyncio
import sys
import time
from aiohttp import ClientSession

async def check(origin):
    async with ClientSession() as http:
        async with http.get(origin+"/api/matches") as res:
            res.raise_for_status()
            start=(await res.json())["matches"][0]["latest"]["seq"]
        async def fan():
            cursor=start
            arrivals={}
            async with http.ws_connect(origin+"/ws",params={"matchId":"demo","since":start}) as ws:
                while cursor<start+8:
                    event=await ws.receive_json(timeout=12)
                    if event["type"]=="ball":
                        assert event["seq"]==cursor+1, "Missing or unordered ball"
                        cursor=event["seq"]
                        arrivals[cursor]=time.time()-event["ts"]
            return arrivals
        samples=await asyncio.gather(*(fan() for _ in range(50)))
        worst=max(value for sample in samples for seq,value in sample.items() if seq>start+3)
        print(f"50 sockets, 5 measured deliveries each; maximum age {worst:.3f}s (requires synced clocks)")
        assert worst<1,"One-second target missed"
        async with http.ws_connect(origin+"/ws",params={"matchId":"demo","since":start+5}) as replay:
            for seq in range(start+6,start+9):
                assert (await replay.receive_json(timeout=5))["seq"]==seq
        print("Ordered reconnect replay passed")

if __name__=="__main__":
    asyncio.run(check(sys.argv[1].rstrip("/")))
