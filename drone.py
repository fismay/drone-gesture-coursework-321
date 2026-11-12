"""Четыре команды готовому симулятору: взлёт, стоп, влево, вправо."""

import math
import time

TAKEOFF_HEIGHT = 1.5
MOVE_SPEED = 0.6
MAX_SIDE_DISTANCE = 10.0
TELEMETRY_TIMEOUT = 2.0


class Drone:
    def __init__(self, send):
        self.send = send
        self.request_number = 0
        self.reset()

    def reset(self):
        self.position = None
        self.armed = False
        self.updated_at = None
        self.target = None
        self.ready = False
        self.motion = None
        self.flight_x = None

    def update(self, data):
        values = [data.get(axis) for axis in ("x", "y", "z")]
        if not all(isinstance(value, (int, float)) and not isinstance(value, bool)
                   and math.isfinite(value) for value in values):
            return

        self.position = values
        self.armed = bool(data.get("armed"))
        self.updated_at = time.monotonic()

    async def command(self, name):
        fresh = (self.updated_at is not None
                 and time.monotonic() - self.updated_at <= TELEMETRY_TIMEOUT)
        if not self.ready or not fresh:
            return False
        if name not in ("takeoff", "stop", "left", "right"):
            return False

        if name == "takeoff":
            if self.armed and self.position[2] > 0.5:
                return False
            self.flight_x = self.position[0]
            self.target = None
            message = {"type": "takeoff", "altitudeM": TAKEOFF_HEIGHT}
        else:
            if not self.armed or self.position[2] < 0.3:
                return False
            if name in ("left", "right") and self.position[2] < 1.2:
                return False
            if name == self.motion:
                return True
            if self.flight_x is None:
                self.flight_x = self.position[0]

            # X и высота фиксированы. Меняется только боковая координата Y.
            side = self.position[1]
            if name == "right":
                side = MAX_SIDE_DISTANCE
            elif name == "left":
                side = -MAX_SIDE_DISTANCE

            self.target = [self.flight_x, side, TAKEOFF_HEIGHT]
            message = {
                "type": "navigate",
                "target": dict(zip(("x", "y", "z"), self.target)),
                "autoArm": False,
            }
            # Для стопа сразу задаём точку зависания, без плавного маршрута.
            if name != "stop":
                message["speedMps"] = MOVE_SPEED

        self.request_number += 1
        message["requestId"] = f"hand-{self.request_number}"
        await self.send({"type": "flight_cmd", "command": message})
        self.motion = name
        return True
