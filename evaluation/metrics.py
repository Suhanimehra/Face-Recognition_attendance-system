"""Evaluate a CSV of consented, held-out verification pair scores.
Columns: score (cosine similarity), genuine (1 same person, 0 different).
No images or identities are required by this script.
"""
import argparse
import csv
import numpy as np


def metrics(scores, labels, threshold):
    scores = np.asarray(scores, dtype=float)
    labels = np.asarray(labels, dtype=int)
    if scores.ndim != 1 or scores.shape != labels.shape or not np.isfinite(scores).all() or np.any(abs(scores)>1.000001) or set(labels) != {0,1}:
        raise ValueError('Provide valid scores and both genuine and impostor pairs.')
    positive = scores[labels == 1]
    negative = scores[labels == 0]
    far = float(np.mean(negative >= threshold))
    frr = float(np.mean(positive < threshold))
    thresholds = np.r_[np.inf, np.unique(scores)[::-1], -np.inf]
    sorted_neg, sorted_pos = np.sort(negative), np.sort(positive)
    fars = 1 - np.searchsorted(sorted_neg, thresholds, side='left') / len(negative)
    frrs = np.searchsorted(sorted_pos, thresholds, side='left') / len(positive)
    k = np.argmin(abs(fars-frrs))
    auc = float(np.sum(np.diff(fars) * ((1-frrs[:-1]) + (1-frrs[1:])) / 2))
    return {'FAR':far,'FRR':frr,'approx_EER':float((fars[k]+frrs[k])/2),'ROC_AUC':auc}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv_file')
    parser.add_argument('--threshold',type=float,default=0.5)
    args=parser.parse_args()
    with open(args.csv_file, newline='', encoding='utf-8') as f:
        rows=list(csv.DictReader(f))
    print(metrics([float(r['score']) for r in rows],[int(r['genuine']) for r in rows],args.threshold))
