from . import SigProc as sp
import json
import numpy as np

reader_settings = {
    'reflectance': 0.18,
    'kz_n': 8,
    'kz_k': 2
}

with open('0017.json') as f:
    assay_config = json.load(f)

with open('[2024_7_12][13h_16m_59s]_.json') as f:
    saved_trace = json.load(f)

arrays = {}
arrays['profile'] = np.array(saved_trace['Arrays']['Profile Signal'])
arrays['dark'] = np.array(saved_trace['Arrays']['Dark Signal'])
arrays['grey'] = np.array(saved_trace['Arrays']['Grey Signal'])
arrays['scan'] = np.array(saved_trace['Arrays']['Linear Sensor'])

trace = sp.SignalProcessing(arrays, reader_settings, assay_config)

cl, tl = trace.processRawSignal()
print(cl, tl)
