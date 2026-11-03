"""Камера, точки кисти и кадр для предпросмотра."""

import time
from pathlib import Path

import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision

from gestures import GestureHold, classify

MODEL_PATH = Path(__file__).parent / "models" / "hand_landmarker.task"
HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15),
    (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
]


def make_detector():
    options = vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(MODEL_PATH)),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2,
        min_hand_detection_confidence=0.6,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    return vision.HandLandmarker.create_from_options(options)


def read_gesture(detector, frame, timestamp):
    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb_frame)
    result = detector.detect_for_video(image, timestamp)
    hands = [[(point.x, point.y) for point in hand]
             for hand in (result.hand_landmarks or [])]

    if not hands:
        return None, hands

    # Предпочитаем правую руку. Если метки нет, используем первую.
    selected_hand = hands[0]
    for points, labels in zip(hands, result.handedness or []):
        if labels and labels[0].category_name == "Right":
            selected_hand = points
            break

    height, width = frame.shape[:2]
    pixels = [(x * width, y * height) for x, y in selected_hand]
    return classify(pixels), hands


def draw_hand(frame, points):
    height, width = frame.shape[:2]
    pixels = [(int(x * width), int(y * height)) for x, y in points]

    for start, end in HAND_CONNECTIONS:
        cv2.line(frame, pixels[start], pixels[end], (80, 220, 255), 2, cv2.LINE_AA)

    for point in pixels:
        cv2.circle(frame, point, 3, (255, 80, 200), -1, cv2.LINE_AA)


def draw_status(frame, label, progress, hand_seen, telemetry):
    height, width = frame.shape[:2]
    status = telemetry.get("onboard", "—")
    if telemetry.get("paused", False):
        status += "  [PAUSED]"

    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.rectangle(frame, (0, 0), (width, 36), (10, 10, 10), -1)
    cv2.putText(frame, f"GESTURE: {label}", (10, 25),
                font, 0.6, (120, 240, 255), 1, cv2.LINE_AA)
    cv2.putText(frame, f"DRONE: {status}", (width - 340, 25),
                font, 0.6, (255, 180, 80), 1, cv2.LINE_AA)

    if progress > 0:
        cv2.ellipse(frame, (width // 2, height // 2), (70, 70),
                    0, -90, -90 + int(360 * progress), (255, 220, 60), 4)

    if not hand_seen:
        cv2.putText(frame, "SHOW YOUR HAND TO THE CAMERA",
                    (width // 2 - 240, height - 30), font, 0.7,
                    (200, 200, 200), 1, cv2.LINE_AA)


def camera_loop(actions, latest_jpeg, camera_status, gesture_state, telemetry,
                stop_event=None):
    camera = cv2.VideoCapture(0)
    detector = None
    try:
        camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        if not camera.isOpened():
            camera_status["text"] = "КАМЕРА НЕ ДОСТУПНА"
            return

        detector = make_detector()
        camera_status["text"] = "камера ок"
        hold = GestureHold()
        started_at = time.monotonic()
        last_timestamp = -1

        while stop_event is None or not stop_event.is_set():
            frame_ok, frame = camera.read()
            if not frame_ok:
                # Разрыв видеопотока прерывает удержание жеста.
                if hold.update(None, time.monotonic()):
                    actions.put(("stop", time.monotonic()))
                gesture_state.update(label="—", progress=0.0)
                camera_status["text"] = "ожидание кадра"
                time.sleep(0.05)
                continue

            frame = cv2.flip(frame, 1)
            elapsed_ms = int((time.monotonic() - started_at) * 1000)
            timestamp = max(last_timestamp + 1, elapsed_ms)
            pose, hands = read_gesture(detector, frame, timestamp)
            last_timestamp = timestamp

            confirmed_pose = hold.update(pose, time.monotonic())
            if confirmed_pose:
                actions.put((confirmed_pose, time.monotonic()))

            label = pose.upper() if pose else "—"
            gesture_state.update(label=label, progress=hold.progress)
            camera_status["text"] = "камера ок"

            for points in hands:
                draw_hand(frame, points)
            draw_status(frame, label, hold.progress, bool(hands), telemetry)

            encoded, jpeg = cv2.imencode(
                ".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
            if encoded:
                latest_jpeg["buf"] = jpeg.tobytes()
    finally:
        actions.put(("stop", time.monotonic()))
        camera.release()
        if detector is not None:
            detector.close()
