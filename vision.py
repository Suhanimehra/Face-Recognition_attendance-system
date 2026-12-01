"""Per-account LBPH verification; no global identification or raw image storage."""
import os
import tempfile
from pathlib import Path

import cv2
import numpy as np


class VisionError(ValueError):
    pass


def face(data):
    if not data or len(data) > 512_000:
        raise VisionError('Invalid image size.')
    try:
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if image is None or max(image.shape) > 1920:
            raise VisionError('Invalid image dimensions.')
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        found = cascade.detectMultiScale(image, 1.1, 5, minSize=(80, 80))
        if len(found) != 1:
            raise VisionError('Exactly one clear face is required.')
        x, y, w, h = found[0]
        return cv2.resize(image[y:y+h, x:x+w], (128, 128))
    except cv2.error as exc:
        raise VisionError('Could not process image.') from exc


def enroll(images):
    if len(images) != 3 or len(set(images)) != 3:
        raise VisionError('Capture three distinct images.')
    faces = [face(image) for image in images]
    recognizer = cv2.face.LBPHFaceRecognizer_create()
    recognizer.train(faces, np.zeros(len(faces), dtype=np.int32))
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'model.yml'
        recognizer.save(str(path))
        return path.read_bytes()


def verify(image, model):
    roi = face(image)
    recognizer = cv2.face.LBPHFaceRecognizer_create()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'model.yml'
        path.write_bytes(model)
        recognizer.read(str(path))
        label, distance = recognizer.predict(roi)
    # Prototype threshold, not calibrated for real-world attendance.
    return label == 0 and distance < float(os.environ.get('LBPH_THRESHOLD', '65'))
