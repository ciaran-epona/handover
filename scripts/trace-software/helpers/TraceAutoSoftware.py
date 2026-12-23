import tkinter as tk
import tkinter.ttk as ttk
import win32gui
import pywintypes
import threading
import time
import subprocess
from serial.tools import list_ports
import serial
from queue import SimpleQueue
import pickle as pkl
import datetime
import pathlib

import logging
import sys

import os.path



CWD = os.path.abspath(os.path.abspath(__file__))
logfile_dir = os.path.join(CWD, 'files', 'logs/logfile.log')

import TGS_FSM

def main():
    global system
    log.info("main() started.")
    root = tk.Tk()
    root.geometry("600x350")
    app = TGS_FSM.LauncherWindow(root, system)
    root.mainloop()
    log.info("main() fnished.")

if __name__ == '__main__':
    logging.basicConfig(
        #filename=logfile_dir,
        stream=sys.stderr,
        level=logging.DEBUG,  # logging.INFO
        format="[%(asctime)s] %(threadName)s:%(message)s")
    log = logging.getLogger(__name__)
    log.info("\n<Log started>")

    system = TGS_FSM.FSM(CWD)
    main()

    log.debug("() finished.")
    log.info("<Program end>")
