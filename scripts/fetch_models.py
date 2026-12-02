"""Download official OpenCV Zoo models; reject LFS pointers and invalid ONNX files."""
import os
import tempfile
import urllib.request
from pathlib import Path
import cv2

ROOT = Path(__file__).resolve().parents[1]
MODELS = {
    'face_detection_yunet_2023mar.onnx': ('face_detection_yunet', 100_000, 2_000_000),
    'face_recognition_sface_2021dec.onnx': ('face_recognition_sface', 30_000_000, 60_000_000),
}

def main():
    folder = Path(os.environ.get('FACE_MODEL_DIR', ROOT / 'models'))
    folder.mkdir(parents=True, exist_ok=True)
    for name, (category, minimum, maximum) in MODELS.items():
        target = folder / name
        if target.exists() and minimum <= target.stat().st_size <= maximum:
            cv2.dnn.readNetFromONNX(str(target))
            continue
        url = f'https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/{category}/{name}'
        with tempfile.NamedTemporaryFile(dir=folder, suffix='.onnx', delete=False) as temp:
            path = Path(temp.name)
            try:
                with urllib.request.urlopen(url, timeout=120) as response:
                    content = response.read(maximum + 1)
                if not minimum <= len(content) <= maximum:
                    raise RuntimeError(f'Unexpected model size: {name}')
                temp.write(content)
                temp.close()
                cv2.dnn.readNetFromONNX(str(path))
                path.replace(target)
            finally:
                path.unlink(missing_ok=True)
        print(f'Provisioned {name}')

if __name__ == '__main__':
    main()
