"""
Batch CL / TL signal extractor.

Reads every saved scan .json in a folder and outputs the CONTROL LINE and
TEST LINE signal for each one -- the baseline-subtracted values, not the raw
peaks:

    signal = average of the peak region  -  average of the two baseline regions

This is the same calculation the reader firmware and the trace software use
(via SigProc.py), so the numbers match.

Usage (either way works):
    python batch_signals.py
        -> asks you to pick the scan folder and the assay config JSON

    python batch_signals.py <scan_folder> <assay_config.json>
    python batch_signals.py <scan_folder> <assay_config.json> <output.csv>

Output: saved inside the scan folder, as signals_<folder name>.csv unless you
give an output name. A full path for the output name saves it there instead.

Needs SigProc.py (the corrected version) in the same folder as this script.
"""

import os
import sys
import json
import glob
import pandas as pd

from SigProc import SignalProcessing, get_idx_of_max


# Signal-processing settings. These should match the reader firmware:
#   kz_k = 3 (KZ filter window), kz_n = 8 (KZ filter passes)
#   reflectance = the reader's calibration reflectance value
READER_SETTINGS = {
    'reflectance': 0.18,
    'kz_n': 8,
    'kz_k': 3,
    'peak_method': 'argmax',
}

# Search for the control line between these two pixels instead of the assay
# config's CL window. The config window (e.g. 503-627) can miss a control line
# sitting around 650; ending at 700 keeps the test line out.
# Set to None to use the assay config's CL window, like the reader does.
CL_SEARCH_RANGE = (500, 700)

# Search for the test line between these two pixels instead of the window the
# reader uses (which is placed relative to the control line peak and can cut
# the test line off). Set to None to use the reader's window.
TL_SEARCH_RANGE = (700, 850)


def load_assay_config(path):
    """Accepts a full assay config JSON (ControlRoiConfig + Assays[].RoiConfig)."""
    with open(path, 'r') as f:
        ac = json.load(f)
    control = dict(ac['ControlRoiConfig'])
    if CL_SEARCH_RANGE is not None:
        # SigProc centres the CL window on ScanLocationOffset, so a window from
        # start to end = offset of the midpoint and a width of (end - start).
        start, end = CL_SEARCH_RANGE
        control['ScanLocationOffset'] = (start + end) / 2
        control['ScanWindowSize'] = end - start
    return {
        'ControlRoiConfig': control,
        'Assays': [
            {'Name': a.get('Identifier', {}).get('Name', 'TL'), 'RoiConfig': a['RoiConfig']}
            for a in ac['Assays']
        ],
    }


def process_scan(json_path, assay_config):
    with open(json_path, 'r') as f:
        data = json.load(f)

    arrays = data.get('Arrays', {})
    signal_arrays = {
        'scan': arrays.get('Linear Sensor'),
        'profile': arrays.get('Profile Signal'),
        'grey': arrays.get('Grey Signal'),
    }
    if not all(signal_arrays.values()):
        raise ValueError("missing Linear Sensor / Profile / Grey arrays")

    sp = SignalProcessing(signal_arrays, READER_SETTINGS, assay_config)
    if sp.processRawSignal() is None:
        raise ValueError("signal processing failed")
    sp.getSignalValues()

    cl = sp.CL
    tl = sp.TLs[0]
    if TL_SEARCH_RANGE is not None:
        start, end = TL_SEARCH_RANGE
        tl['scan_window_start'], tl['scan_window_end'] = start, end
        tl['peak_loc'] = get_idx_of_max(sp.filtered_array, start, end - start,
                                        READER_SETTINGS.get('peak_method', 'argmax'))
        sp.getSignalValue(sp.filtered_array, tl)
    return {
        'File': os.path.basename(json_path),
        'ReaderID': data.get('ReaderID', ''),
        'Experiment': data.get('Experiment', ''),
        'Concentration': data.get('Concentration', ''),
        'Comment': data.get('Comment', ''),
        'CL': cl['signal_value'],
        'TL': tl['signal_value'],
        'CL_peak': cl['peak_value'],
        'CL_baseline': cl['baseline_value'],
        'TL_peak': tl['peak_value'],
        'TL_baseline': tl['baseline_value'],
        'CL_peak_px': cl['peak_loc'],
        'TL_peak_px': tl['peak_loc'],
        'CL_clipped': cl.get('peak_clipped'),
        'TL_clipped': tl.get('peak_clipped'),
    }


def pick_paths_with_dialogs():
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    folder = filedialog.askdirectory(title="Select the folder of scan JSONs")
    if not folder:
        sys.exit("No folder selected.")
    ac_path = filedialog.askopenfilename(title="Select the assay config JSON",
                                         filetypes=[("JSON files", "*.json")])
    if not ac_path:
        sys.exit("No assay config selected.")
    return folder, ac_path


def main():
    out_arg = None
    if len(sys.argv) in (3, 4):
        folder, ac_path = sys.argv[1], sys.argv[2]
        if len(sys.argv) == 4:
            out_arg = sys.argv[3]
    elif len(sys.argv) == 1:
        folder, ac_path = pick_paths_with_dialogs()
    else:
        sys.exit("Usage: python batch_signals.py <scan_folder> <assay_config.json> [output.csv]")

    if not os.path.isdir(folder):
        sys.exit(f"Scan folder not found: {folder}")
    if not os.path.isfile(ac_path):
        sys.exit(f"Assay config not found: {ac_path}")

    assay_config = load_assay_config(ac_path)

    json_files = sorted(glob.glob(os.path.join(folder, '*.json')))
    # don't try to process the assay config itself if it lives in the same folder
    json_files = [f for f in json_files if os.path.abspath(f) != os.path.abspath(ac_path)]
    print(f"Found {len(json_files)} JSON files in {folder}")

    rows, skipped = [], []
    for jf in json_files:
        try:
            rows.append(process_scan(jf, assay_config))
        except Exception as e:
            skipped.append(os.path.basename(jf))
            print(f"  SKIPPED {os.path.basename(jf)}: {e}")

    if not rows:
        sys.exit("No scans could be processed.")

    df = pd.DataFrame(rows)
    out_name = out_arg or f"signals_{os.path.basename(os.path.normpath(folder))}.csv"
    if not out_name.lower().endswith('.csv'):
        out_name += '.csv'
    out_path = out_name if os.path.isabs(out_name) else os.path.join(folder, out_name)
    df.to_csv(out_path, index=False)

    print(f"\nProcessed {len(rows)} scans, skipped {len(skipped)}.")
    clipped = df[(df['CL_clipped'] == True) | (df['TL_clipped'] == True)]
    if len(clipped):
        print(f"WARNING: {len(clipped)} scan(s) have a peak at the edge of its search window "
              f"(see CL_clipped / TL_clipped columns) -- check those traces.")
    print(f"Saved: {out_path}")


if __name__ == '__main__':
    main()
