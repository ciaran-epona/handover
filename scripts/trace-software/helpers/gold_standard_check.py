"""
Compares a freshly-scanned blank-cartridge trace against the gold_standard.json
built by build_gold_standard.py (structure: gold['Profile Signal']['mean'/'std'],
gold['Grey Signal']['mean'/'std']).

Designed to be called directly with an in-memory pixel array (e.g. straight
from FSM_system.traces['scan']) -- no file writing/reading needed mid-scan.
"""
import numpy as np


def compare_to_gold_standard(scan_array, gold_standard, target,
                              z_score_limit=4.0, min_outlier_pixels=5,
                              min_std_floor_fraction=0.05):
    """
    scan_array: raw pixel array from the just-completed blank-cartridge scan
                (a list or numpy array).
    gold_standard: the loaded gold_standard.json dict (already json.load'ed).
    target: 'Profile Signal' (white cartridge) or 'Grey Signal' (grey/dark
            cartridge) -- must match a key in gold_standard.

    Returns a dict:
        pass: bool
        reasons: list of failure reasons (empty if pass)
        avg_deviation: average |scan - gold_mean| across all pixels, in raw
                       counts -- this is the direct "how far off" number.
        avg_z_score: same thing but in units of the gold standard's std
                     (unitless, comparable across different targets)
        n_outlier_pixels, worst_z_score, worst_pixel: per-pixel outlier detail
    """
    if target not in gold_standard:
        return {'pass': False, 'reasons': [f"'{target}' not found in gold standard file"]}

    scan = np.array(scan_array, dtype=float)
    gold_mean = np.array(gold_standard[target]['mean'])
    gold_std = np.array(gold_standard[target]['std'])

    if len(scan) != len(gold_mean):
        return {'pass': False, 'reasons': [f'Length mismatch: scan has {len(scan)} pixels, '
                                            f'gold standard has {len(gold_mean)}']}

    # floor to avoid small-sample std underestimation blowing up z-scores
    # (see calibration_qc.py for the empirical justification of this)
    min_std_floor = min_std_floor_fraction * gold_std.mean()
    gold_std_safe = np.maximum(gold_std, min_std_floor)

    deviation = np.abs(scan - gold_mean)
    z_scores = deviation / gold_std_safe

    avg_deviation = float(deviation.mean())
    avg_z_score = float(z_scores.mean())
    worst_z = float(z_scores.max())
    worst_px = int(np.argmax(z_scores))
    n_outliers = int(np.sum(z_scores > z_score_limit))

    reasons = []
    # require a minimum COUNT of outlier pixels, not just one -- with ~900
    # independent per-pixel tests, pure chance alone will trip a stray pixel
    # on some fraction of genuinely healthy scans (see calibration_qc.py)
    if n_outliers >= min_outlier_pixels:
        reasons.append(f'{n_outliers} pixel(s) exceed {z_score_limit} sigma from gold standard '
                        f'(worst: pixel {worst_px}, z={worst_z:.1f})')

    return {
        'pass': len(reasons) == 0,
        'reasons': reasons,
        'avg_deviation': avg_deviation,
        'avg_z_score': avg_z_score,
        'n_outlier_pixels': n_outliers,
        'worst_z_score': worst_z,
        'worst_pixel': worst_px,
    }
