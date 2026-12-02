import numpy as np
import pytest
from cryptography.fernet import Fernet
import vision

@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv('BIOMETRIC_KEY', Fernet.generate_key().decode())
    monkeypatch.setenv('SFACE_THRESHOLD','0.5')


def test_encrypted_enrollment_and_match(key, monkeypatch):
    a = np.eye(128, dtype=np.float32)[0]
    b = np.eye(128, dtype=np.float32)[1]
    monkeypatch.setattr(vision, 'embedding', lambda image: b if image == b'other' else a)
    model = vision.enroll([b'a', b'b', b'c'])
    assert vision.is_current(model)
    assert a.tobytes() not in model
    assert vision.verify(b'a', model)
    assert not vision.verify(b'other', model)
    with pytest.raises(vision.VisionError):
        vision.verify(b'a', model[:-1] + b'!')
    monkeypatch.setenv('BIOMETRIC_KEY', Fernet.generate_key().decode())
    with pytest.raises(vision.VisionError):
        vision.verify(b'a', model)


def test_enrollment_rejects_duplicates_and_inconsistent_samples(key, monkeypatch):
    monkeypatch.setattr(vision, 'embedding', lambda image: np.eye(128,dtype=np.float32)[image[0]])
    with pytest.raises(vision.VisionError):
        vision.enroll([b'a', b'a', b'b'])
    with pytest.raises(vision.VisionError):
        vision.enroll([b'a', b'b', b'c'])


def test_invalid_inputs_and_legacy(key):
    with pytest.raises(vision.VisionError): vision.embedding(b'not an image')
    with pytest.raises(vision.VisionError): vision.normalize(np.zeros(128))
    with pytest.raises(vision.VisionError): vision.verify(b'a', b'legacy')


def test_inference_capacity(monkeypatch):
    monkeypatch.setattr(vision, '_embedding', lambda data: data)
    assert vision.embedding(b'good') == b'good'
    assert vision._INFERENCE.acquire(blocking=False)
    assert vision._INFERENCE.acquire(blocking=False)
    try:
        with pytest.raises(vision.VisionBusy): vision.embedding(b'good')
    finally:
        vision._INFERENCE.release()
        vision._INFERENCE.release()
    assert vision.embedding(b'good') == b'good'


@pytest.mark.parametrize('faces, message', [
    (None, 'No clear face detected'),
    (np.empty((0, 15)), 'No clear face detected'),
    (np.zeros((2, 15)), 'Multiple faces detected'),
])
def test_face_count_feedback(monkeypatch, faces, message):
    class Detector:
        def setInputSize(self, size):
            pass
        def detect(self, image):
            return 1, faces
    monkeypatch.setattr(vision, '_models', lambda: (Detector(), None))
    ok, image = vision.cv2.imencode('.jpg', np.full((240, 240, 3), 128, dtype=np.uint8))
    assert ok
    with pytest.raises(vision.VisionError, match=message):
        vision.embedding(image.tobytes())
