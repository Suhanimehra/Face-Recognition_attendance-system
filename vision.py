"""Consent-based, account-scoped SFace verification. Never stores input images."""
import os
from pathlib import Path
from threading import Lock, BoundedSemaphore
from functools import lru_cache
import cv2
import numpy as np
from cryptography.fernet import Fernet, InvalidToken

PREFIX = b'SFACE1:'
ROOT = Path(__file__).resolve().parent
_LOCK = Lock()
_INFERENCE = BoundedSemaphore(2)

class VisionError(ValueError):
    pass


def is_current(model):
    return bool(model and model.startswith(PREFIX))


def _cipher():
    try:
        return Fernet(os.environ.get('BIOMETRIC_KEY', '').encode('ascii'))
    except (ValueError, UnicodeError) as exc:
        raise VisionError('Biometric encryption is not configured. Contact the administrator.') from exc


def _threshold():
    try:
        value = float(os.environ.get('SFACE_THRESHOLD', '0.5'))
        if not 0 < value <= 1:
            raise ValueError()
        return value
    except ValueError as exc:
        raise VisionError('Invalid verification configuration.') from exc


@lru_cache(maxsize=1)
def _models():
    root = Path(os.environ.get('FACE_MODEL_DIR', str(ROOT / 'models')))
    detector = root / 'face_detection_yunet_2023mar.onnx'
    recognizer = root / 'face_recognition_sface_2021dec.onnx'
    if not detector.is_file() or not recognizer.is_file():
        raise VisionError('Face models are missing. Contact the administrator.')
    try:
        # Avoid CPU oversubscription on small hosted instances.
        cv2.setNumThreads(1)
        return (cv2.FaceDetectorYN.create(str(detector), '', (320, 320), 0.85, 0.3, 5000),
                cv2.FaceRecognizerSF.create(str(recognizer), ''))
    except cv2.error as exc:
        raise VisionError('Face models could not be loaded.') from exc


def check_ready():
    _cipher()
    _threshold()
    _models()

def normalize(vector):
    v = np.asarray(vector, dtype=np.float32).reshape(-1)
    if v.size != 128 or not np.isfinite(v).all():
        raise VisionError('Invalid face embedding.')
    norm = np.linalg.norm(v)
    if not np.isfinite(norm) or norm < 1e-8:
        raise VisionError('Invalid face embedding.')
    return v / norm


def _detect_faces(detector, image):
    """Detect on a bounded input, then map all landmarks back to source pixels."""
    h, w = image.shape[:2]
    scale = min(1.0, 480 / max(h, w))
    dw, dh = max(1, round(w * scale)), max(1, round(h * scale))
    frame = cv2.resize(image, (dw, dh), interpolation=cv2.INTER_AREA) if scale < 1 else image
    detector.setInputSize((dw, dh))
    _, faces = detector.detect(frame)
    if faces is not None and len(faces):
        faces = faces.copy()
        faces[:, [0, 2, 4, 6, 8, 10, 12]] *= w / dw
        faces[:, [1, 3, 5, 7, 9, 11, 13]] *= h / dh
    return faces


def _detect_with_retry(detector, image):
    """Retry only a missed detection, preserving all in-region candidates."""
    faces = _detect_faces(detector, image)
    if faces is not None and len(faces):
        return faces
    # Mild contrast correction helps backlit or low-contrast mobile captures.
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lab[:, :, 0])
    enhanced = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    detector.setScoreThreshold(0.70)
    try:
        return _detect_faces(detector, enhanced)
    finally:
        detector.setScoreThreshold(0.85)


def _embedding(data):
    if not data or len(data) > 512_000:
        raise VisionError('Invalid image size.')
    try:
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None or max(image.shape[:2]) > 1920 or min(image.shape[:2]) < 80:
            raise VisionError('Invalid image dimensions.')
        with _LOCK:
            detector, recognizer = _models()
            h, w = image.shape[:2]
            faces = _detect_with_retry(detector, image)
            if faces is None or len(faces) == 0:
                raise VisionError('No clear face detected. Center your entire face in the capture area and improve lighting.')
            if len(faces) > 1:
                raise VisionError('Multiple faces detected. Only one face may be inside the capture area.')
            row = faces[0]
            x, y, bw, bh = row[:4]
            if min(bw, bh) < 80 or x < 0 or y < 0 or x+bw > w or y+bh > h:
                raise VisionError('Keep your entire face inside the capture area. Adjust your distance from the camera.')
            roi = image[int(y):int(y+bh), int(x):int(x+bw)]
            gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
            if not 45 <= float(gray.mean()) <= 215:
                raise VisionError('Improve lighting on your face.')
            aligned = recognizer.alignCrop(image, row)
            return normalize(recognizer.feature(aligned))
    except cv2.error as exc:
        raise VisionError('Could not process image.') from exc


class VisionBusy(VisionError):
    pass


def embedding(data):
    if not _INFERENCE.acquire(blocking=False):
        raise VisionBusy("Camera service busy. Retry shortly.")
    try:
        return _embedding(data)
    finally:
        _INFERENCE.release()


def enroll(images):
    if len(images) != 3 or len(set(images)) != 3:
        raise VisionError('Capture three distinct images.')
    cipher = _cipher()
    vectors = np.stack([embedding(image) for image in images])
    threshold = _threshold()
    if np.min(vectors @ vectors.T) < threshold:
        raise VisionError('Enrollment samples are inconsistent. Capture your own face again.')
    centroid = normalize(vectors.mean(axis=0))
    return PREFIX + cipher.encrypt(centroid.astype('<f4').tobytes())


def verify(image, model):
    if not is_current(model):
        raise VisionError('Legacy enrollment. Please enroll again.')
    try:
        payload = _cipher().decrypt(model[len(PREFIX):])
        if len(payload) != 128 * 4:
            raise VisionError('Invalid stored embedding.')
        reference = normalize(np.frombuffer(payload, dtype='<f4'))
    except InvalidToken as exc:
        raise VisionError('Stored enrollment cannot be decrypted. Contact the administrator.') from exc
    return float(embedding(image) @ reference) >= _threshold()
