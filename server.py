"""Камера и мост к готовому web-sim. Запуск: python server.py."""

import asyncio
import os
import queue
import threading
import time
from pathlib import Path

from aiohttp import ClientSession, WSMsgType, web

from drone import Drone

ROOT = Path(__file__).parent
SIM_URL = os.environ.get("WEB_SIM_URL", "http://127.0.0.1:3003")
PORT = 8391


class Station:
    def __init__(self):
        self.socket = None
        self.actions = queue.Queue()
        self.jpeg = {"buf": None}
        self.camera_status = {"text": "ожидание камеры"}
        self.gesture = {"label": "—", "progress": 0.0}
        self.stop_event = threading.Event()
        self.message = "Покажите ладонь для взлёта"
        self.drone = Drone(self.send)
        self.direction = None
        self.manual_stop = False
        self.last_direction_at = 0.0
        self.last_sent_at = 0.0

    async def send(self, message):
        if self.socket is not None and not self.socket.closed:
            await self.socket.send_json(message)

    async def perform(self, name):
        accepted = await self.drone.command(name)
        self.message = f"Команда: {name}" if accepted else "Команда не отправлена: проверьте готовность и высоту"
        return accepted

    async def action_loop(self):
        while True:
            now = time.monotonic()
            try:
                while True:
                    name, captured_at = self.actions.get_nowait()
                    if now - captured_at > 0.4:
                        continue
                    if name in ("left", "right"):
                        if self.manual_stop:
                            continue
                        self.direction = name
                        self.last_direction_at = captured_at
                    else:
                        self.manual_stop = False
                        self.direction = None
                        await self.perform(name)
            except queue.Empty:
                pass

            try:
                if self.direction and now - self.last_direction_at > 0.4:
                    self.direction = None
                    await self.perform("stop")
                elif self.direction and now - self.last_sent_at >= 0.2:
                    await self.perform(self.direction)
                    self.last_sent_at = now
            except Exception as error:
                self.direction = None
                self.message = f"Ошибка отправки: {error}"
            await asyncio.sleep(0.03)

    def read_camera(self):
        try:
            from camera import camera_loop
            camera_loop(self.actions, self.jpeg, self.camera_status,
                        self.gesture, {}, self.stop_event)
        except Exception as error:
            self.camera_status["text"] = f"Ошибка камеры: {error}"


@web.middleware
async def isolation(request, handler):
    response = await handler(request)
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Embedder-Policy", "require-corp")
    return response


async def page(request):
    return web.FileResponse(ROOT / "static" / "index.html")


async def view_script(request):
    return web.FileResponse(ROOT / "static" / "view.js")


async def map_file(request):
    return web.FileResponse(ROOT / "static" / "map.json")


async def status(request):
    station = request.app["station"]
    return web.json_response({
        "ready": station.drone.ready,
        "position": station.drone.position,
        "cam": station.camera_status["text"],
        "gesture": station.gesture,
        "message": station.message,
    })


async def command(request):
    try:
        data = await request.json()
    except ValueError:
        return web.json_response({"error": "Ожидается JSON"}, status=400)
    if not isinstance(data, dict) or data.get("cmd") not in ("takeoff", "stop", "left", "right"):
        return web.json_response({"error": "Неизвестная команда"}, status=400)
    station = request.app["station"]
    if data["cmd"] in ("left", "right"):
        station.manual_stop = False
        station.actions.put((data["cmd"], time.monotonic()))
        accepted = True
    else:
        station.manual_stop = data["cmd"] == "stop"
        station.direction = None
        accepted = await station.perform(data["cmd"])
    return web.json_response({"ok": accepted})


async def socket_handler(request):
    station = request.app["station"]
    if station.socket is not None and not station.socket.closed:
        return web.Response(status=409, text="Оставьте одну вкладку управления")
    socket = web.WebSocketResponse(heartbeat=20)
    await socket.prepare(request)
    station.socket = socket
    station.drone.reset()
    try:
        async for message in socket:
            if message.type != WSMsgType.TEXT:
                continue
            try:
                data = message.json()
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            if data.get("type") == "booted":
                station.drone.ready = True
            elif data.get("type") == "telemetry" and isinstance(data.get("data"), dict):
                station.drone.update(data["data"])
            elif data.get("type") == "ack":
                station.message = "Ответ симулятора: " + str(data.get("data"))[:160]
    finally:
        station.direction = None
        station.socket = None
        station.drone.reset()
    return socket


async def video(request):
    response = web.StreamResponse(headers={
        "Content-Type": "multipart/x-mixed-replace; boundary=frame",
        "Cache-Control": "no-cache",
    })
    await response.prepare(request)
    last_frame = None
    try:
        while True:
            frame = request.app["station"].jpeg["buf"]
            if frame and frame != last_frame:
                await response.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n")
                last_frame = frame
            await asyncio.sleep(0.05)
    except ConnectionResetError:
        pass
    return response


async def proxy(request):
    # Этот же origin нужен iframe для SharedArrayBuffer и WASM-потоков.
    ignored = {"connection", "keep-alive", "transfer-encoding", "content-length", "content-encoding"}
    response = None
    try:
        async with request.app["session"].get(SIM_URL + request.path_qs) as upstream:
            headers = {key: value for key, value in upstream.headers.items()
                       if key.lower() not in ignored}
            response = web.StreamResponse(status=upstream.status, headers=headers)
            await response.prepare(request)
            async for chunk in upstream.content.iter_chunked(65536):
                await response.write(chunk)
            await response.write_eof()
            return response
    except Exception as error:
        if response is not None and response.prepared:
            return response
        return web.json_response({"error": f"Web-sim недоступен: {error}"}, status=502)


async def startup(app):
    app["session"] = ClientSession()
    station = app["station"]
    app["task"] = asyncio.create_task(station.action_loop())
    if app["camera_enabled"]:
        app["thread"] = threading.Thread(target=station.read_camera, daemon=True)
        app["thread"].start()


async def cleanup(app):
    app["station"].stop_event.set()
    app["task"].cancel()
    await asyncio.gather(app["task"], return_exceptions=True)
    if app["station"].socket is not None:
        await app["station"].socket.close()
    await app["session"].close()
    if "thread" in app:
        await asyncio.to_thread(app["thread"].join, 2)


def create_app(camera_enabled=True):
    app = web.Application(middlewares=[isolation])
    app["station"] = Station()
    app["camera_enabled"] = camera_enabled
    app.add_routes([
        web.get("/", page), web.get("/static/map.json", map_file),
        web.get("/static/view.js", view_script),
        web.get("/api/status", status), web.post("/api/cmd", command),
        web.get("/ws", socket_handler), web.get("/video.mjpg", video),
        web.get("/{path:.*}", proxy),
    ])
    app.on_startup.append(startup)
    app.on_cleanup.append(cleanup)
    return app


if __name__ == "__main__":
    enabled = os.environ.get("AEROMANCER_CAMERA", "1") != "0"
    web.run_app(create_app(enabled), host="127.0.0.1", port=PORT)
