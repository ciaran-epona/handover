import tkinter as tk
from tkinter import filedialog, messagebox
import pandas as pd
import numpy as np
from .SigProc import SignalProcessing  # Make sure SigProc.py is in the same folder

# Simulated FSM device
class FakeFSM:
    def __init__(self):
        self.traces = {
            'scan': np.random.randint(1000, 2000, 923).tolist(),
            'profile': np.random.randint(100, 200, 923).tolist(),
            'grey': np.random.randint(500, 800, 923).tolist(),
        }

def generate_reader_settings():
    return {
        'reflectance': 0.1,
        'kz_n': 2,
        'kz_k': 5
    }

def generate_assay_config():
    return {
        'ControlRoiConfig': {
            'ScanWindowSize': 40,
            'ScanLocationOffset': 100,
            'BaselineROIOffset': 20,
            'BaselineROIWidth': 20,
            'PeakROIWidth': 15
        },
        'Assays': [
            {
                'RoiConfig': {
                    'ScanWindowSize': 40,
                    'ScanLocationOffset': 100,
                    'BaselineROIOffset': 20,
                    'BaselineROIWidth': 20,
                    'PeakROIWidth': 15
                }
            }
        ]
    }

def write_results_to_excel(filepath, cl_value, tl_value):
    df = pd.DataFrame([{
        'Control Line': cl_value,
        'Test Line': tl_value
    }])
    df.to_excel(filepath, index=False)

def on_run_scan_and_save():
    fsm = FakeFSM()
    reader_settings = generate_reader_settings()
    assay_config = generate_assay_config()

    sp = SignalProcessing(
        signal_arrays=fsm.traces,
        reader_settings=reader_settings,
        assay_config=assay_config
    )

    sp.processRawSignal()
    cl_val, tl_val = sp.getSignalValues()

    filepath = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel files", "*.xlsx")])
    if filepath:
        write_results_to_excel(filepath, cl_val, tl_val)
        messagebox.showinfo("Success", f"Results saved to:\n{filepath}")

def launch_gui():
    root = tk.Tk()
    root.title("Scan and Save")

    tk.Label(root, text="USB Signal Scanner", font=("Arial", 16)).pack(pady=10)
    tk.Button(root, text="Run Scan & Save to Excel", font=("Arial", 12), command=on_run_scan_and_save).pack(pady=20)

    root.mainloop()

if __name__ == '__main__':
    launch_gui()
