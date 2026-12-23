import json

import matplotlib.pyplot as plt

with open('20240701T162109_Condition 1.json', 'r', encoding='utf-8') as f:
  new = json.load(f)['Arrays']

with open('[2024_7_1][16h_20m_30s]_OLD_F.json', 'r', encoding='utf-8') as f:
  old = json.load(f)['Arrays']


traces = ['Linear Sensor', 'Dark Signal', 'Grey Signal', 'Profile Signal', 'Port Signal']

for t in traces:
  fig, ax = plt.subplots()

  ax.plot(new[t], label=f"{t}_new")
  ax.plot(old[t], label=f"{t}_old")

  plt.show()
