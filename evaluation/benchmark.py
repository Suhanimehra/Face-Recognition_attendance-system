"""Measure actual CPU embedding latency using consented local images (no image output)."""
import argparse
import json
from pathlib import Path
from time import perf_counter
import numpy as np
from vision import embedding, VisionError


def benchmark(paths, repeats=3):
    timings, rejected = [], 0
    for path in paths:
        data = Path(path).read_bytes()
        for _ in range(repeats):
            start = perf_counter()
            try:
                embedding(data)
            except VisionError:
                rejected += 1
                continue
            timings.append((perf_counter() - start) * 1000)
    return {'successful': len(timings), 'rejected': rejected,
            'mean_ms': float(np.mean(timings)) if timings else None,
            'p95_ms': float(np.percentile(timings, 95)) if timings else None}

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', nargs='+', type=Path)
    parser.add_argument('--repeats', type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.repeats <= 100: parser.error('repeats must be 1–100')
    print(json.dumps(benchmark(args.images, args.repeats), indent=2))
