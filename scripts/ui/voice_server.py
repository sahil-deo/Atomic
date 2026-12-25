"""Atomic with a stand-in for Gemini, for the live voice UI checks. POST /test/gemini {"call", "args"} makes the stand-in
call a tool and answers with the result; {"speak": seconds} and {"interrupt": true} make it talk and stop."""
from __future__ import annotations

import asyncio
import base64
import json
import sys

import uvicorn
from starlette.responses import JSONResponse
from starlette.routing import Route
from websockets.asyncio.server import serve

from atomic.server import Server, create_app


class Gemini:
    def __init__(self):
        self.ws, self.results, self.n, self.chunks, self.loud = None, {}, 0, 0, 0

    async def say(self, **msg):
        await self.ws.send(json.dumps(msg))

    async def handle(self, ws):
        self.ws = ws
        await ws.recv()
        await self.say(setupComplete={})
        async for raw in ws:
            msg = json.loads(raw)
            if "realtimeInput" in msg:
                pcm = memoryview(base64.b64decode(msg["realtimeInput"]["audio"]["data"])).cast("h")
                self.chunks += 1
                self.loud += max(map(abs, pcm), default=0) > 500
            for r in msg.get("toolResponse", {}).get("functionResponses", []):
                self.results[r["id"]].set_result(r["response"])

    async def control(self, req):
        b = await req.json()
        if b.get("call"):
            self.n += 1
            done = self.results[str(self.n)] = asyncio.get_running_loop().create_future()
            await self.say(toolCall={"functionCalls": [{"id": str(self.n), "name": b["call"], "args": b.get("args") or {}}]})
            if b.get("wait", True):
                return JSONResponse(await asyncio.wait_for(done, 20))
        if b.get("speak"):
            data = base64.b64encode(b"\x00\x10\x00\xf0" * int(b["speak"] * 12000)).decode()
            await self.say(serverContent={"modelTurn": {"parts": [{"inlineData": {"data": data}}]}})
        if b.get("interrupt"):
            await self.say(serverContent={"interrupted": True})
        if b.get("turn"):
            await self.say(serverContent={"turnComplete": True})
        heard = {"chunks": self.chunks, "loud": self.loud}
        self.chunks = self.loud = 0
        return JSONResponse(heard)


async def main(port: int) -> None:
    srv, gemini = Server(), Gemini()
    srv.routes_extra.append(Route("/test/gemini", gemini.control, methods=["POST"]))
    srv.core.secrets.set("model:gem", "test-key")
    async with serve(gemini.handle, "127.0.0.1", 0) as g:
        srv.voice.url = f"ws://127.0.0.1:{g.sockets[0].getsockname()[1]}"
        await uvicorn.Server(uvicorn.Config(create_app(srv), host="127.0.0.1", port=port, log_level="warning")).serve()


asyncio.run(main(int(sys.argv[1])))
