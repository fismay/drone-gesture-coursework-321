import time
import unittest
from gestures import classify, GestureHold
from drone import Drone


def hand(extended):
    points=[(0,0)]*21
    for base,joint,tip in ((5,6,8),(9,10,12),(13,14,16),(17,18,20)):
        points[base]=(0,0)
        points[joint]=(1,0)
        points[tip]=(2,0) if base in extended else (1,1)
    return points


class GestureTests(unittest.TestCase):
    def test_commands(self):
        self.assertEqual(classify(hand({5,9,13,17})),'takeoff')
        self.assertEqual(classify(hand(set())),'stop')
        self.assertEqual(classify(hand({5})),'right')
        self.assertEqual(classify([(-x,y) for x,y in hand({5})]),'left')

    def test_unknown(self):
        for points in [None,[],hand({5,9}),hand({5,9,13}),[(0,0)]*21]:
            self.assertIsNone(classify(points))

    def test_hold(self):
        hold=GestureHold()
        self.assertIsNone(hold.update('right',0))
        self.assertIsNone(hold.update('right',.6))
        self.assertEqual(hold.update('right',.7),'right')
        self.assertEqual(hold.update('right',2),'right')
        self.assertEqual(hold.update(None,3),'stop')
        self.assertIsNone(hold.update('right',4))
        self.assertEqual(hold.update('right',4.8),'right')


class DroneTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.messages=[]
        async def send(message):self.messages.append(message)
        self.drone=Drone(send)
        self.drone.ready=True
        self.drone.update(dict(x=2,y=3,z=1.5,armed=True))

    async def test_side_axes(self):
        await self.drone.command('right')
        self.assertEqual(self.messages[-1]['command']['target'],dict(x=2,y=10,z=1.5))
        await self.drone.command('left')
        self.assertEqual(self.messages[-1]['command']['target'],dict(x=2,y=-10,z=1.5))

    async def test_stop(self):
        await self.drone.command('right')
        await self.drone.command('stop')
        self.assertEqual(self.messages[-1]['command']['target'], dict(x=2,y=3,z=1.5))
        self.assertNotIn('speedMps', self.messages[-1]['command'])
        self.assertFalse(self.messages[-1]['command']['autoArm'])

    async def test_takeoff(self):
        self.assertFalse(await self.drone.command('takeoff'))
        self.drone.update(dict(x=2,y=3,z=.1,armed=False))
        self.assertTrue(await self.drone.command('takeoff'))
        self.assertEqual(self.messages[-1]['command']['altitudeM'],1.5)

    async def test_stale(self):
        self.drone.updated_at=time.monotonic()-3
        self.assertFalse(await self.drone.command('right'))
        self.drone.update(dict(x=2,y=3,z=1.5,armed=True))
        self.drone.ready=False
        self.assertFalse(await self.drone.command('right'))

    async def test_no_extra_commands(self):
        for name in ['land','orbit','wind','photo','fast','up','down']:
            self.assertFalse(await self.drone.command(name))
        self.drone.update(dict(x=2,y=3,z=.1,armed=False))
        self.assertFalse(await self.drone.command('left'))
        self.assertFalse(self.messages)

    async def test_steady_gesture_does_not_restart_route(self):
        await self.drone.command('right')
        first_target = self.drone.target.copy()
        self.drone.update(dict(x=2.2, y=3.1, z=1.25, armed=True))
        await self.drone.command('right')
        self.assertEqual(len(self.messages), 1)
        self.assertEqual(self.drone.target, first_target)

    async def test_turn_and_stop_keep_height_and_flight_line(self):
        await self.drone.command('left')
        self.drone.update(dict(x=2.4, y=2, z=1.25, armed=True))
        await self.drone.command('right')
        self.assertEqual(self.drone.target, [2, 10, 1.5])
        self.drone.update(dict(x=2.5, y=2.3, z=.8, armed=True))
        await self.drone.command('stop')
        self.assertEqual(self.drone.target, [2, 2.3, 1.5])
        self.assertNotIn('speedMps', self.messages[-1]['command'])

    async def test_limit(self):
        self.drone.update(dict(x=2,y=9.8,z=1.5,armed=True))
        await self.drone.command('right')
        self.assertEqual(self.drone.target[1],10)


class ContinuousTests(unittest.IsolatedAsyncioTestCase):
    async def test_camera_silence_stops_motion(self):
        import asyncio
        from server import Station
        station = Station()
        messages = []
        async def send(message):
            messages.append(message)
        station.drone.send = send
        station.drone.ready = True
        station.drone.update(dict(x=0, y=0, z=1.5, armed=True))
        task = asyncio.create_task(station.action_loop())
        try:
            station.actions.put(("right", time.monotonic()))
            await asyncio.sleep(.25)
            self.assertEqual(messages[-1]["command"]["type"], "navigate")
            await asyncio.sleep(.3)
            self.assertEqual(messages[-1]["command"]["target"], dict(x=0,y=0,z=1.5))
            self.assertNotIn("speedMps", messages[-1]["command"])
            count = len(messages)
            await asyncio.sleep(.25)
            self.assertEqual(len(messages), count)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def test_change_stops_before_new_direction(self):
        hold = GestureHold()
        hold.update("right", 0)
        self.assertEqual(hold.update("right", 1), "right")
        self.assertEqual(hold.update("left", 1.1), "stop")
        self.assertIsNone(hold.update("left", 1.2))
        self.assertEqual(hold.update("left", 2), "left")


    async def test_button_stop_is_not_cancelled_by_held_finger(self):
        import asyncio
        from server import Station
        station = Station()
        messages = []
        async def send(message):
            messages.append(message)
        station.drone.send = send
        station.drone.ready = True
        station.drone.update(dict(x=0, y=0, z=1.5, armed=True))
        await station.perform("right")
        station.manual_stop = True
        station.direction = None
        await station.perform("stop")
        task = asyncio.create_task(station.action_loop())
        try:
            station.actions.put(("right", time.monotonic()))
            await asyncio.sleep(.25)
            self.assertEqual(len(messages), 2)
            self.assertEqual(station.drone.motion, "stop")
            station.actions.put(("stop", time.monotonic()))
            station.actions.put(("right", time.monotonic()))
            await asyncio.sleep(.25)
            self.assertEqual(station.drone.motion, "right")
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
