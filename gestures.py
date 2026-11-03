"""Четыре жеста: взлёт, стоп и два направления."""

from math import hypot

FINGERS = ((5, 6, 8), (9, 10, 12), (13, 14, 16), (17, 18, 20))
HOLD_SECONDS = 0.7


def finger_angle(points, base, joint, tip):
    first_x = points[base][0] - points[joint][0]
    first_y = points[base][1] - points[joint][1]
    second_x = points[tip][0] - points[joint][0]
    second_y = points[tip][1] - points[joint][1]
    length = hypot(first_x, first_y) * hypot(second_x, second_y)
    if length == 0:
        return None
    return (first_x * second_x + first_y * second_y) / length


def classify(points):
    if points is None or len(points) != 21:
        return None

    angles = [finger_angle(points, *finger) for finger in FINGERS]
    if None in angles:
        return None
    if all(angle < -0.77 for angle in angles):
        return "takeoff"
    if all(angle > -0.5 for angle in angles):
        return "stop"

    index_straight = angles[0] < -0.77
    others_bent = all(angle > -0.5 for angle in angles[1:])
    if index_straight and others_bent:
        move_x = points[8][0] - points[5][0]
        move_y = points[8][1] - points[5][1]
        if abs(move_x) > abs(move_y):
            return "right" if move_x > 0 else "left"
    return None


class GestureHold:
    def __init__(self):
        self.pose = None
        self.started_at = 0.0
        self.sent = False
        self.progress = 0.0

    def update(self, pose, now):
        previous_pose = self.pose
        if pose is None or pose != self.pose:
            self.pose = pose
            self.started_at = now
            self.sent = False
            self.progress = 0.0
            # Смена направления или потеря руки сразу прекращает движение.
            return "stop" if previous_pose in ("left", "right") else None
        self.progress = min(1.0, (now - self.started_at) / HOLD_SECONDS)
        if self.progress < 1.0:
            return None
        if pose in ("left", "right"):
            return pose
        if self.sent:
            return None
        self.sent = True
        return pose
