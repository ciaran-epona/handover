import logging
import sys
import os
import re
import tkinter as tk
import tkinter.ttk as ttk
from . import TGS_utils
from tkinter import filedialog, messagebox
import pandas as pd
import time
import matplotlib
import json
import numpy as np
import openpyxl
import datetime
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.pyplot as plt
from . import SigProc as sp
from . import gold_standard_check
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "json" / f"0017.json"
JSON_DIR = BASE_DIR / "json"

log = logging.getLogger(__name__)


# ----------------------------------------------------------------------------
# Resolves the folder this app is actually running from, independent of
# whatever the OS decided the working directory should be for a given launch
# (double-click, shortcut, terminal from another folder, etc). This is what
# 0017.json (and any other sibling config file) should be located relative
# to -- not a bare relative path like open('0017.json'), which silently
# breaks depending on how/where the program was launched from.
# ----------------------------------------------------------------------------
def safe_filename(text):
    """
    Make text safe to use in a Windows file or folder name. Characters like
    / \\ : * ? " < > | are not allowed (e.g. '5ul/cm' would be read as a
    folder '5ul' plus a file 'cm'), so replace them with '-'. Trailing
    spaces/dots are also stripped, which Windows doesn't allow either.
    """
    cleaned = re.sub(r'[\\/:*?"<>|]', '-', str(text))
    return cleaned.rstrip(' .')


def get_app_dir():
    if getattr(sys, 'frozen', False):
        # Running as a bundled PyInstaller .exe
        return os.path.dirname(sys.executable)
    else:
        # Running as a plain .py script
        return os.path.dirname(os.path.abspath(__file__))


def fit_geometry(window, desired_w=None, desired_h=None, margin=0.92):
    """
    Sizes and centers `window` to fit the ACTUAL screen it's displayed on,
    instead of a hardcoded pixel size that may exceed a small laptop's real
    resolution. A window bigger than the screen doesn't get resized down
    automatically -- it just opens with part of itself (often the bottom
    or right edge, where buttons commonly live) off-screen and hard to
    reach, which is exactly the "can't find the buttons" symptom this
    fixes.

    If desired_w/desired_h are omitted, uses the window's own natural
    requested size (based on the widgets already placed in it) -- this
    keeps sizing self-maintaining as buttons/sections are added later,
    rather than a stale hardcoded guess that falls out of date.

    margin: fraction of screen size never to exceed (0.92 leaves a little
    room for the OS taskbar/window chrome).

    Returns the (width, height) actually used, so callers can also scale
    other content (e.g. a matplotlib figure) to match.
    """
    window.update_idletasks()
    if desired_w is None:
        desired_w = window.winfo_reqwidth()
    if desired_h is None:
        desired_h = window.winfo_reqheight()

    screen_w = window.winfo_screenwidth()
    screen_h = window.winfo_screenheight()

    w = min(desired_w, int(screen_w * margin))
    h = min(desired_h, int(screen_h * margin))
    x = max(0, (screen_w - w) // 2)
    y = max(0, (screen_h - h) // 2)

    window.geometry(f"{w}x{h}+{x}+{y}")
    return w, h


class LauncherWindow:
    def __init__(self, master, FSM_system):
        self.master = master
        self.master.attributes('-topmost', True)

        self.FSM_system = FSM_system

        self.frame = tk.Frame(self.master, width=250, height=250)

        # self.master.iconphoto(False, tk.PhotoImage(file=icon_dir))
        self.master.title("Launcher")

        self.messageLabel = tk.Label(self.frame, text="Ready")
        self.messageLabel.config(font=("Courier", 11))
        self.messageLabel.pack()

        self.buttonStart = tk.Button(self.frame, text='Start', width=25, command=self.new_window)
        self.buttonStart.pack()
        self.frame.place(relx=.5, rely=.5, anchor="center")
        log.info("Launcher started.")

    def new_window(self):

        if TGS_utils.checkIfThisSoftwareIsRunning():
            self.messageLabel.config(
                text='Another instance of this program found.\nYou must close it before proceeding.')
            log.info("Another instance of this program is open.")
        else:
            self.master.destroy()
            self.master = tk.Tk()
            # NOTE: no geometry() call here -- sizing this before MainWindow
            # has created any of its widgets means it can only guess, and
            # that guess (previously a hardcoded "375x500") goes stale the
            # moment a new section gets added to MainWindow later. Sizing
            # now happens at the END of MainWindow.__init__ instead, once
            # its real widget layout exists, via fit_geometry().
            self.app = MainWindow(self.master, self.FSM_system)

            self.master.mainloop()


class MainWindow:
    def __init__(self, master, FSM_system):
        self.master = master
        self.master.protocol("WM_DELETE_WINDOW", self.close_window)
        self.master.attributes('-topmost', True)

        self.master.title(TGS_utils.WINDOW_TITLE)

        self.FSM_system = FSM_system
        self.FSM_system.master = master
        self.blankCheck_window = None
        self.dataCapture_window = None
        self.reconnecting_window = None
        self.calibrationCheck_window = None
        self.kinetics_window = None
        self.task_id = None
        self.save_root_dir = None  # set once per session on first save-location prompt

        ## connection status section
        self.connection_frame = tk.Frame(self.master, borderwidth=1, relief=tk.SUNKEN)
        self.connection_frame.grid(row=0, column=0, padx=10, pady=10)
        self.connection_canvas = tk.Canvas(self.connection_frame, width=350, height=150)  # , bg="white")

        self.connecting_text = self.connection_canvas.create_text((70, 20), text="Looking for the device")
        self.connecting_indicator = self.connection_canvas.create_rectangle(200, 10, 300, 30, fill='grey')
        self.connecting_indicator_text = self.connection_canvas.create_text((250, 20), text="Inactive",
                                                                            font=("Purisa", 9))

        self.connection_canvas.create_text((70, 60), text="Device setup")  # This text never changes.
        self.setup_indicator = self.connection_canvas.create_rectangle(200, 50, 300, 70, fill='grey')
        self.setup_indicator_text = self.connection_canvas.create_text((250, 60), text="Not completed",
                                                                       font=("Purisa", 9))

        self.connection_canvas.pack()

        ## blank check section
        self.blankCheck_frame = tk.Frame(self.master, borderwidth=1, relief=tk.SUNKEN)
        self.blankCheck_frame.grid(row=1, column=0, padx=10, pady=10)
        # self.blankCheck_canvas = tk.Canvas(self.blankCheck_frame, width=350, height=300)#, bg="white")

        # self.blankCheckVar = tk.IntVar()

        # self.blankCheck_checkbox = ttk.Checkbutton(self.blankCheck_frame, text="Run blank check",
        #                                           variable=self.blankCheckVar, command=self.blankCheck_toggle_section)
        # self.blankCheck_checkbox.grid(row=0, column=0, padx=10, pady=10)

        self.blankCheck_label = tk.Label(self.blankCheck_frame, text="Blank pre-check")
        self.blankCheck_label.grid(row=1, column=0, padx=10, pady=10)

        # self.blankCheck_indicator = tk.Label(self.blankCheck_frame, text="", width=2, height=1, bg='lightgrey',
        #                                     relief='solid')
        # self.blankCheck_indicator.grid(row=1, column=1, padx=10, pady=10)

        self.blankCheck_button = ttk.Button(self.blankCheck_frame, text="Run", command=self.open_BlankCheckWindow)
        self.blankCheck_button.grid(row=1, column=2, padx=10, pady=10)

        # self.blankCheck_canvas.pack()
        # self.blankCheck_toggle_section()

        ## calibration check section
        self.calibrationCheck_frame = tk.Frame(self.master, borderwidth=1, relief=tk.SUNKEN)
        self.calibrationCheck_frame.grid(row=2, column=0, padx=10, pady=10)

        self.calibrationCheck_label = tk.Label(self.calibrationCheck_frame, text="Calibration check")
        self.calibrationCheck_label.grid(row=1, column=0, padx=10, pady=10)

        self.calibrationCheck_button = ttk.Button(self.calibrationCheck_frame, text="Run",
                                                  command=self.open_CalibrationCheckWindow)
        self.calibrationCheck_button.grid(row=1, column=2, padx=10, pady=10)

        ## kinetics timecourse section
        self.kinetics_frame = tk.Frame(self.master, borderwidth=1, relief=tk.SUNKEN)
        self.kinetics_frame.grid(row=3, column=0, padx=10, pady=10)

        self.kinetics_label = tk.Label(self.kinetics_frame, text="Kinetics timecourse")
        self.kinetics_label.grid(row=1, column=0, padx=10, pady=10)

        self.kinetics_button = ttk.Button(self.kinetics_frame, text="Run",
                                          command=self.open_KineticsWindow)
        self.kinetics_button.grid(row=1, column=2, padx=10, pady=10)

        ## template load section
        self.templateLoad_frame = tk.Frame(self.master, borderwidth=1, relief=tk.SUNKEN)
        self.templateLoad_frame.grid(row=4, column=0, padx=10, pady=10)
        # self.templateLoad_canvas = tk.Canvas(self.templateLoad_frame, width=350, height=150)#, bg="white")

        self.templateLoad_button = tk.Button(self.templateLoad_frame, text="Load template", command=self.get_template)
        # self.templateLoad_canvas.create_window(275, 30, window=self.templateLoad_button)
        self.templateLoad_button.grid(row=2, column=0, padx=10, pady=2)

        self.templateLoad_checkbox_var = tk.IntVar()
        self.templateLoad_checkbox = tk.Checkbutton(self.templateLoad_frame, text="Increment instead",
                                                    variable=self.templateLoad_checkbox_var,
                                                    command=self.templateLoad_toggle_section)
        # self.templateLoad_canvas.create_window(275, 65, window=self.templateLoad_checkbox)
        self.templateLoad_checkbox.grid(row=3, column=0, padx=10, pady=2)

        self.templateLoad_label = tk.Label(self.templateLoad_frame, text="No template selected", bg="lightgrey")
        # self.templateLoad_canvas.create_window(200, 75, window=self.templateLoad_label)
        self.templateLoad_label.grid(row=3, column=1, padx=10, pady=2, columnspan=2)

        self.templateLoad_experiment_label = tk.Label(self.templateLoad_frame, text="Experiment name:")
        self.templateLoad_experiment_label.grid(row=1, column=0, padx=10, pady=10)

        vcmd = (self.templateLoad_frame.register(TGS_utils.validate_input_alphanum), '%P')

        self.templateLoad_text_box = tk.Entry(self.templateLoad_frame, width=25, validate='key', validatecommand=vcmd)
        # self.templateLoad_canvas.create_window(75, 50, window=self.text_box)
        self.templateLoad_text_box.grid(row=1, column=1, padx=10, pady=10)

        ## bottom nav
        self.bottomNav_frame = tk.Frame(self.master)
        self.bottomNav_frame.grid(row=5, column=0, padx=10, pady=10)

        self.bottomNav_run_button = tk.Button(self.bottomNav_frame, text="Start", command=self.open_DataCaptureWindow)
        self.bottomNav_run_button.grid(row=0, column=1, padx=10, pady=2)

        self.bottomNav_exit_button = tk.Button(self.bottomNav_frame, text="Exit", command=self.close_window)
        self.bottomNav_exit_button.grid(row=0, column=0, padx=10, pady=2)

        # Lets you swap to a different physical reader without restarting
        # the whole app. Calls FSM_system.reconnect() -- the same method
        # the software already uses internally if a connection drops
        # unexpectedly -- but FIRST clears the cached profile/grey/dark
        # traces.
        #
        # This clearing step is required because of a real bug found in
        # InitState (523_FSM... TGS_FSM.py): after reconnecting, it checks
        # checkAllCalTraces() to decide whether to re-fetch calibration
        # data -- but that check only asks "do we have SOME cached data",
        # not "is it fresh / from THIS reader". Since reconnect() never
        # clears self.traces, the previous reader's profile/grey/dark stay
        # non-None, checkAllCalTraces() returns True, and
        # GetCalibrationTracesState gets skipped entirely -- the new
        # reader's scan then gets normalized against the OLD reader's
        # calibration data, producing exactly the bumpy/out-of-phase trace
        # symptom this was built to fix. Clearing traces here forces
        # checkAllCalTraces() to correctly return False, so the real
        # GetCalibrationTracesState state machine step (already-tested,
        # unmodified) runs again and pulls fresh data for whichever reader
        # is now connected.
        self.testNewReader_button = tk.Button(self.bottomNav_frame, text="Test New Reader",
                                              command=self.test_new_reader)
        self.testNewReader_button.grid(row=0, column=2, padx=10, pady=2)

        self.FSM_system.main_window = self
        self.setActionButtons('disabled')

        # Sized here (not before widgets existed) so it reflects the real,
        # current widget layout -- and capped/centered to the actual screen
        # so it can't open partially off-screen on a small laptop.
        fit_geometry(self.master)

        self.FSM_system.start()
        self.FSM_system.process()

    def test_new_reader(self):
        # Clear cached calibration data from whatever reader was previously
        # connected -- see the long comment where this button is created
        # for exactly why this is necessary (a real bug in InitState's
        # checkAllCalTraces() check, otherwise causing the new reader's
        # scans to be normalized against the OLD reader's profile/grey).
        self.FSM_system.traces['profile'] = None
        self.FSM_system.traces['grey'] = None
        self.FSM_system.traces['dark'] = None
        self.FSM_system.reconnect()

    def close_window(self):
        if self.task_id is not None:
            self.master.after_cancel(self.task_id)
            self.task_id = None
        self.FSM_system.is_finished = True
        self.master.destroy()

    def templateLoad_toggle_section(self):
        if self.templateLoad_checkbox_var.get():
            self.templateLoad_button.config(state='disabled')
            self.templateLoad_label.config(text=f"Using simple increment")
            self.template_df = pd.DataFrame({
                'Condition': [str(x) for x in range(1, 6)],
                'Concentration': ['none'] * 5,
                'Rep': ['none'] * 5,
                'CL': [''] * 5,
                'TL': [''] * 5,
                'result': ['Pending'] * 5
            })
            # NOTE: CL/TL start as all-empty-string columns. On pandas
            # versions that default to the strict "string" dtype (rather
            # than the old loose "object" dtype), that locks these columns
            # to string-only -- writing a real float signal value into them
            # later then raises TypeError instead of silently upcasting.
            # Force them to 'object' dtype so both '' placeholders and
            # float results can coexist, matching pre-strict-dtype behavior.
            for col in ['CL', 'TL']:
                self.template_df[col] = self.template_df[col].astype(object)
            self.template_df.attrs['extra_row_num'] = 5
        else:
            self.templateLoad_button.config(state='normal')
            self.templateLoad_label.config(text=f"No template selected")
            self.template_df = None

    def blankCheck_toggle_section(self):
        state = 'normal' if self.blankCheckVar.get() else 'disabled'
        self.blankCheck_label.config(state=state)
        self.blankCheck_indicator.config(state=state)
        self.blankCheck_button.config(state=state)
        blankCheck_indicator_color = '#cccccc' if self.blankCheckVar.get() else '#bbbbbb'
        self.blankCheck_indicator.config(bg=blankCheck_indicator_color)

    def get_template(self):
        self.template_df = None
        self.templateLoad_label.config(text=f"No template selected")

        # NOTE: same fix as DataCaptureWindow's save-folder picker -- a
        # topmost window can hide the native dialog it just opened.
        self.master.attributes('-topmost', False)
        file_path = filedialog.askopenfilename(initialdir=self.FSM_system.get_absolute_dir(),
                                               filetypes=[("Excel files", "*.xlsx;*.xls")])
        self.master.attributes('-topmost', True)
        self.master.lift()
        self.master.focus_force()
        if file_path:
            try:
                df = pd.read_excel(file_path)
                ret, error = self.check_template_integrity(df)
                if ret:
                    df['result'] = 'Pending'
                    df['CL'] = ''
                    df['TL'] = ''
                    # Same fix as the increment-mode template: force object
                    # dtype so these columns can later hold float signal
                    # values, not just the initial empty-string placeholder.
                    for col in ['CL', 'TL']:
                        df[col] = df[col].astype(object)
                    self.template_df = df
                    self.template_df.attrs['extra_row_num'] = 0
                    pd.set_option('display.colheader_justify', 'center')
                    pd.set_option('display.width', 1000)

                    messagebox.showinfo("Success", f"File loaded successfully.\n"
                                                   f"{df.to_string()}")
                    file_name = str(file_path).split("/")[-1]
                    self.templateLoad_label.config(text=f"Using template:\n{file_name}")

                else:
                    messagebox.showinfo("Error", f"Template is not formatted correctly\n{error}")

            except Exception as e:
                messagebox.showerror("Error", f"Failed to load file:\n{e}")
        else:
            messagebox.showwarning("Warning", "No file selected")

    def check_template_integrity(self, df):
        """
        Checks whether the loaded file is a valid test template
        :param df:
        :return:
        """
        for heading in ['Condition', 'Concentration', 'Rep']:
            if heading not in df.columns:
                return False, f"Missing heading: {heading}"
        if len(df) <= 0:
            return False, f"No rows found in template"

        return True, None

    def open_BlankCheckWindow(self):
        if self.blankCheck_window is None:
            self.blankCheck_window = BlankCheckWindow(self.master, self)

    def open_CalibrationCheckWindow(self):
        if self.calibrationCheck_window is None:
            self.calibrationCheck_window = CalibrationCheckWindow(self.master, self)

    def open_KineticsWindow(self):
        if self.kinetics_window is None:
            self.kinetics_window = KineticsWindow(self.master, self)

    def open_DataCaptureWindow(self):
        if self.dataCapture_window is None:
            self.templateLoad_text_box.config(state='disabled')
            self.dataCapture_window = DataCaptureWindow(self.master, self,
                                                        experiment_name=self.templateLoad_text_box.get())

    def open_ReconnectingWindow(self):
        if self.reconnecting_window is None:
            self.reconnecting_window = ReconnectingWindow(self.master, self)

    def setActionButtons(self, state):
        """
        Nomal / disabled
        :param state:
        :return:
        """
        self.blankCheck_button.config(state=state)
        self.bottomNav_run_button.config(state=state)
        # self.blankCheck_checkbox.config(state=state)


class BlankCheckWindow:
    def __init__(self, master, MainWindow):
        self.master = master
        self.parent_window = MainWindow
        self.window = tk.Toplevel(master)
        self.window.protocol("WM_DELETE_WINDOW", self.close_window)
        self.window.title("Blank Check")
        self.window.attributes('-topmost', True)
        self.USE_TRUE_TRACES = False
        self.scan_trace_line = None

        self.label = tk.Label(self.window, text="Use blank cartridge")
        self.label.grid(row=0, column=0, padx=20, pady=20)

        self.scan_button = tk.Button(self.window, text="Scan", command=self.scan)
        self.scan_button.grid(row=2, column=1, padx=20, pady=20)

        self.exit_button = tk.Button(self.window, text="Exit", command=self.close_window)
        self.exit_button.grid(row=4, column=4, padx=20, pady=20)

        self.initialize_graph()

    def initialize_graph(self):
        self.fig, self.ax = plt.subplots()

        if self.USE_TRUE_TRACES:

            self.profile_scan_line = self.ax.plot(self.parent_window.FSM_system.view_traces['profile'], label='Profile')

        self.ax.set_title("Blank Check trace view")
        self.ax.set_xlabel("Px")
        self.ax.set_ylabel("Value")

        if self.USE_TRUE_TRACES:
            self.ax.set_ylim([800, 1200])
        else:
            self.ax.set_ylim([-200, 200])

        upper_lim = 50
        lower_lim = -50
        self.ax.fill_between([-0,425], -1000, lower_lim, color='red', alpha=0.1)
        self.ax.fill_between([-0,425], upper_lim, 1000, color='red', alpha=0.1)
        self.ax.legend()

        self.canvas = FigureCanvasTkAgg(self.fig, master=self.window)
        self.canvas.draw()
        self.canvas.get_tk_widget().grid(row=1, column=0, padx=20, pady=20, columnspan=4)

    def close_window(self):
        self.parent_window.blankCheck_window = None
        self.window.destroy()

    def scan(self):
        self.parent_window.FSM_system.trigger_new_state('ScanState')

        if self.parent_window.FSM_system.view_traces['scan'] is not None:
            if self.scan_trace_line is None:
                if self.USE_TRUE_TRACES:
                    self.scan_trace_line, = self.ax.plot(self.parent_window.FSM_system.view_traces['scan'],
                                                         label='Scan')
                else:
                    trace_minus_profile = minus_profile(self.parent_window.FSM_system.traces['scan'],
                                                        self.parent_window.FSM_system.traces['profile'])
                    self.scan_trace_line, = self.ax.plot(trace_minus_profile,
                                                         label='Scan')
                self.ax.legend()
                self.canvas.draw()
            else:
                if self.USE_TRUE_TRACES:
                    self.scan_trace_line.set_ydata(self.parent_window.FSM_system.view_traces['scan'])
                    self.scan_trace_line.set_xdata(range(len(self.parent_window.FSM_system.view_traces['scan'])))
                else:
                    trace_minus_profile = minus_profile(self.parent_window.FSM_system.traces['scan'],
                                                        self.parent_window.FSM_system.traces['profile'])

                    self.scan_trace_line.set_ydata(trace_minus_profile)
                    self.scan_trace_line.set_xdata(range(len(trace_minus_profile)))

                self.canvas.draw()


class CalibrationCheckWindow:
    """
    Shows whether the reader's currently-stored Profile (white) and Grey
    (dark) calibration data matches the gold_standard.json reference.

    IMPORTANT LIMITATION: this reads FSM_system.traces['profile'] / ['grey'],
    which are only populated once, automatically, during the app's normal
    startup/connection sequence (GetCalibrationTracesState). There is
    currently no way to re-trigger a fresh pull of that data on demand
    without reconnecting to the reader -- trigger_new_state() only exposes
    'ScanState'. So this window reports on the calibration data fetched at
    the most recent connection, not a brand-new live capture triggered by
    opening this window or clicking a button here.
    """
    def __init__(self, master, MainWindow):
        self.master = master
        self.parent_window = MainWindow
        self.window = tk.Toplevel(master)
        self.window.protocol("WM_DELETE_WINDOW", self.close_window)
        self.window.title("Calibration Check")
        self.window.attributes('-topmost', True)
        fit_geometry(self.window, 950, 680)

        gold_path = os.path.join(JSON_DIR, 'gold_standard.json')
        self.gold_standard = None
        if os.path.exists(gold_path):
            with open(gold_path) as f:
                self.gold_standard = json.load(f)
        else:
            log.warning(f"gold_standard.json not found at {gold_path}")

        # Reader serial number -- read directly from the live FSM
        # instrumentData, set during the connection handshake (matches the
        # 'ReaderID' field saved into every scan JSON elsewhere).
        reader_id = self.parent_window.FSM_system.instrumentData.get('readerID', 'Unknown')
        tk.Label(self.window, text=f"Reader Serial Number: {reader_id}",
                font=("Courier", 12, "bold")).pack(pady=(10, 0))
        tk.Label(self.window, text="Calibration data from most recent reader connection",
                font=("Courier", 10)).pack(pady=(0, 5))

        self.result_frame = tk.Frame(self.window)
        self.result_frame.pack(pady=10)

        self.profile_result_label = tk.Label(self.result_frame, text="", font=("Courier", 10),
                                             justify="left", anchor="w")
        self.profile_result_label.grid(row=0, column=0, padx=20, sticky='w')

        self.grey_result_label = tk.Label(self.result_frame, text="", font=("Courier", 10),
                                          justify="left", anchor="w")
        self.grey_result_label.grid(row=0, column=1, padx=20, sticky='w')

        self.refresh_button = tk.Button(self.window, text="Re-check current data", command=self.run_check)
        self.refresh_button.pack(pady=5)

        self.fig, (self.ax1, self.ax2) = plt.subplots(1, 2, figsize=(9.2, 4.2))
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.window)
        self.canvas.get_tk_widget().pack(pady=10, fill='both', expand=True)

        self.exit_button = tk.Button(self.window, text="Exit", command=self.close_window)
        self.exit_button.pack(pady=10)

        self.run_check()

    def close_window(self):
        self.parent_window.calibrationCheck_window = None
        self.window.destroy()

    def run_check(self):
        self.ax1.clear()
        self.ax2.clear()

        self._check_one(self.ax1, 'Profile Signal', 'profile', self.profile_result_label,
                        title="White cartridge (Profile)")
        self._check_one(self.ax2, 'Grey Signal', 'grey', self.grey_result_label,
                        title="Grey/dark cartridge (Grey)")

        self.fig.tight_layout()
        self.canvas.draw()

    def _check_one(self, ax, gold_target, trace_key, label_widget, title):
        raw_scan = self.parent_window.FSM_system.traces.get(trace_key)

        if self.gold_standard is None:
            label_widget.config(text=f"{title}\n(no gold_standard.json found)", fg="grey")
            ax.set_title(title)
            return

        if raw_scan is None:
            label_widget.config(text=f"{title}\nNo data yet -- reader may still be connecting, "
                                     f"or connection hasn't completed calibration fetch.", fg="orange")
            ax.set_title(title)
            return

        result = gold_standard_check.compare_to_gold_standard(raw_scan, self.gold_standard, gold_target)

        gold_mean = np.array(self.gold_standard[gold_target]['mean'])
        ax.plot(gold_mean, color='grey', linewidth=1, label='Gold standard mean')
        ax.plot(raw_scan, color='black', linewidth=1, label='Current data')
        ax.legend(fontsize=7)
        ax.set_title(title)
        ax.set_xlabel("Px")

        status = "PASS" if result['pass'] else "FAIL"
        color = "green" if result['pass'] else "red"
        text = (f"{title}: {status}\n"
                f"Avg deviation: {result['avg_deviation']:.1f} counts "
                f"(avg z: {result['avg_z_score']:.2f})\n"
                f"Worst pixel: {result['worst_pixel']} (z={result['worst_z_score']:.1f})\n"
                f"Outlier pixels: {result['n_outlier_pixels']}")
        if result['reasons']:
            text += "\n" + "\n".join(result['reasons'])
        label_widget.config(text=text, fg=color)


class KineticsWindow:
    """
    Repeatedly scans ONE strip left in the reader at a fixed interval for a
    fixed total duration -- e.g. every 10 seconds for 15 minutes -- saving
    a trace image + raw JSON at every timepoint, plus a running Excel log
    of CL/TL vs elapsed time. Built to test whether an assay is still
    developing at the normal read time, by watching how TL/CL actually
    change over the full development window instead of reading once.

    Reuses the exact same scan-trigger / signal-processing / JSON-saving
    code paths as DataCaptureWindow (trigger_new_state('ScanState'),
    sp.SignalProcessing, the same JSON structure via a local makeJson())
    rather than any new hardware-interaction logic -- lower risk given
    this can't be tested against real hardware here.

    Uses self.window.after(...) for timing (non-blocking, correct Tkinter
    pattern) -- NOT time.sleep(), which would freeze the whole GUI for the
    entire 15 minutes.
    """
    def __init__(self, master, MainWindow):
        self.master = master
        self.parent_window = MainWindow
        self.window = tk.Toplevel(master)
        self.window.protocol("WM_DELETE_WINDOW", self.close_window)
        self.window.title("Kinetics Timecourse")
        self.window.attributes('-topmost', True)
        fit_geometry(self.window, 1000, 750)

        self.running = False
        self.after_id = None
        self.step = 0
        self.total_steps = 0
        self.interval_seconds = 10
        self.results = []
        self.save_dir = None
        self.scan_trace_line = None

        # --- settings ---
        settings_frame = tk.Frame(self.window)
        settings_frame.pack(pady=10)

        tk.Label(settings_frame, text="Experiment name:").grid(row=0, column=0, padx=5, pady=3, sticky='e')
        self.experiment_entry = tk.Entry(settings_frame, width=25)
        self.experiment_entry.insert(0, "Kinetics")
        self.experiment_entry.grid(row=0, column=1, padx=5, pady=3)

        tk.Label(settings_frame, text="Interval (seconds):").grid(row=1, column=0, padx=5, pady=3, sticky='e')
        self.interval_entry = tk.Entry(settings_frame, width=10)
        self.interval_entry.insert(0, "10")
        self.interval_entry.grid(row=1, column=1, padx=5, pady=3, sticky='w')

        tk.Label(settings_frame, text="Duration (minutes):").grid(row=2, column=0, padx=5, pady=3, sticky='e')
        self.duration_entry = tk.Entry(settings_frame, width=10)
        self.duration_entry.insert(0, "15")
        self.duration_entry.grid(row=2, column=1, padx=5, pady=3, sticky='w')

        # Saving a PNG every cycle adds real overhead -- optional so a
        # dense run (e.g. every 2s) isn't forced to pay that cost 450
        # times. The Excel log (CL/TL/Peak/Baseline/time) is saved either
        # way regardless of this setting.
        self.save_images_var = tk.BooleanVar(value=True)
        self.save_images_check = tk.Checkbutton(settings_frame, text="Save a trace image every scan",
                                                variable=self.save_images_var)
        self.save_images_check.grid(row=3, column=0, columnspan=2, padx=5, pady=3)

        # --- controls ---
        control_frame = tk.Frame(self.window)
        control_frame.pack(pady=5)

        self.start_button = tk.Button(control_frame, text="Start", command=self.start)
        self.start_button.grid(row=0, column=0, padx=10)

        self.stop_button = tk.Button(control_frame, text="Stop", command=self.stop, state='disabled')
        self.stop_button.grid(row=0, column=1, padx=10)

        self.exit_button = tk.Button(control_frame, text="Exit", command=self.close_window)
        self.exit_button.grid(row=0, column=2, padx=10)

        # --- status ---
        self.status_label = tk.Label(self.window, text="Ready.", font=("Courier", 11))
        self.status_label.pack(pady=5)

        # --- live plot ---
        self.fig, self.ax = plt.subplots(figsize=(9.0, 5))
        self.ax.set_ylim([-0.2, 1.0])
        self.ax.set_xlim([450, 900])  # TEMP: widened from 425-850 for diagnostic viewing
        self.ax.set_xlabel("Px")
        self.ax.set_ylabel("Value")
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.window)
        self.canvas.get_tk_widget().pack(pady=10, fill='both', expand=True)

    def close_window(self):
        if self.after_id is not None:
            self.window.after_cancel(self.after_id)
            self.after_id = None
        self.parent_window.kinetics_window = None
        self.window.destroy()

    def start(self):
        try:
            self.interval_seconds = int(self.interval_entry.get())
            duration_minutes = float(self.duration_entry.get())
        except ValueError:
            messagebox.showerror("Invalid input", "Interval and Duration must be numbers.")
            return
        if self.interval_seconds <= 0 or duration_minutes <= 0:
            messagebox.showerror("Invalid input", "Interval and Duration must be positive.")
            return

        self.experiment_name = self.experiment_entry.get() or "Kinetics"
        self.total_steps = int(round((duration_minutes * 60) / self.interval_seconds)) + 1  # include t=0
        self.step = 0
        self.results = []
        # Real wall-clock start time -- everything below is timed against
        # this, not against "whenever the previous processing finished",
        # so a slow scan/save cycle doesn't compound into growing drift
        # over a long, dense run (this matters far more at a 2s interval
        # than it did at 10s, since processing overhead is a much bigger
        # fraction of the budget).
        self.start_time = time.time()

        self.experiment_entry.config(state='disabled')
        self.interval_entry.config(state='disabled')
        self.duration_entry.config(state='disabled')
        self.start_button.config(state='disabled')
        self.stop_button.config(state='normal')

        self._make_save_dir()
        self.running = True
        self.status_label.config(text="Starting...", fg="black")
        self.after_id = self.window.after(0, self._take_scan)

    def stop(self):
        self.running = False
        if self.after_id is not None:
            self.window.after_cancel(self.after_id)
            self.after_id = None
        self._finish("Stopped by user.")

    def _finish(self, message):
        self.status_label.config(text=message, fg="blue")
        self.experiment_entry.config(state='normal')
        self.interval_entry.config(state='normal')
        self.duration_entry.config(state='normal')
        self.start_button.config(state='normal')
        self.stop_button.config(state='disabled')
        self._write_excel()

    def _make_save_dir(self):
        # Same session-wide save-location pattern as DataCaptureWindow --
        # asks once, reuses the choice for the rest of the session.
        if getattr(self.parent_window, 'save_root_dir', None) is None:
            self.window.attributes('-topmost', False)
            chosen = filedialog.askdirectory(
                title="Select a folder to save experiment data (used for this session)")
            self.window.attributes('-topmost', True)
            self.window.lift()
            self.window.focus_force()
            if chosen:
                self.parent_window.save_root_dir = chosen
            else:
                messagebox.showwarning("No folder selected",
                                       "No save location was chosen -- using the default location instead.")
                self.parent_window.save_root_dir = self.parent_window.FSM_system.get_absolute_dir()

        current_date_time = datetime.datetime.now().strftime('%Y%m%dT%H%M%S')
        folder_name = f"{current_date_time}_{safe_filename(self.experiment_name)}"
        self.save_dir = os.path.join(self.parent_window.save_root_dir, folder_name)
        if not os.path.exists(self.save_dir):
            os.makedirs(self.save_dir)

    def _take_scan(self):
        nominal_seconds = self.step * self.interval_seconds
        # Real elapsed time, not the nominal step*interval schedule -- this
        # is what actually gets recorded, so a curve-fit downstream isn't
        # silently fed a slightly-wrong time axis if any cycle ran long.
        actual_elapsed_seconds = time.time() - self.start_time
        elapsed_minutes = actual_elapsed_seconds / 60.0
        self.status_label.config(
            text=f"Scan {self.step + 1}/{self.total_steps}  --  t = {actual_elapsed_seconds:.1f}s "
                 f"({elapsed_minutes:.2f} min, target was {nominal_seconds}s)",
            fg="black")
        self.window.update_idletasks()

        ret = self.parent_window.FSM_system.trigger_new_state('ScanState')
        row = {'Elapsed (s)': round(actual_elapsed_seconds, 2), 'Elapsed (min)': round(elapsed_minutes, 4),
               'CL': '', 'TL': '', 'TL Peak': '', 'TL Baseline Avg': '', 'Status': ''}

        if not ret or self.parent_window.FSM_system.traces.get('scan') is None:
            # A single failed scan shouldn't abort an unattended 15-minute
            # run -- log it and keep going on schedule.
            row['Status'] = 'Scan failed'
            print(f"[Kinetics] t={actual_elapsed_seconds:.1f}s: scan failed, continuing.")
        else:
            try:
                # Same defaults DataCaptureWindow uses -- this window is
                # independent of whether a DataCaptureWindow is even open.
                reader_settings = {'reflectance': 0.18, 'kz_n': 8, 'kz_k': 3, 'peak_method': 'argmax'}
                scan_signal = sp.SignalProcessing(self.parent_window.FSM_system.traces,
                                                  reader_settings, self._get_assay_config())
                processed_signal = scan_signal.processRawSignal()
                CL_signal, TL_signal = scan_signal.getSignalValues()

                row['CL'] = CL_signal
                row['TL'] = TL_signal
                # scan_signal.TLs[0]['peak_value'] is already computed as a
                # side effect inside getSignalValue() (see SigProc.py) --
                # just reading it out here, not recomputing anything.
                row['TL Peak'] = scan_signal.TLs[0].get('peak_value', '')
                row['TL Baseline Avg'] = scan_signal.TLs[0].get('baseline_value', '')
                # NOTE: Status intentionally stays '' on success -- only
                # ever populated with an actual error message, so the log
                # doesn't fill up with a redundant "OK" on every good row.

                self._update_plot(processed_signal, actual_elapsed_seconds, elapsed_minutes)
                # Saving a PNG every cycle adds real overhead that matters
                # much more at a dense interval (e.g. 2s) than at 10s --
                # optional via the checkbox for high-frequency runs.
                if self.save_images_var.get():
                    self._save_scan_image(actual_elapsed_seconds, elapsed_minutes)
                self._save_scan_json(actual_elapsed_seconds)
            except Exception as e:
                row['Status'] = f'Processing error: {e}'
                print(f"[Kinetics] t={actual_elapsed_seconds:.1f}s: processing error -- {e}")

        self.results.append(row)
        self._write_excel()  # write progressively so an interruption doesn't lose data

        self.step += 1
        if self.running and self.step < self.total_steps:
            # Schedule against the ORIGINAL absolute schedule (start_time +
            # step*interval), not a fresh delay counted from now -- if this
            # cycle ran long, the next one is shortened to compensate,
            # instead of every future scan permanently drifting later.
            # Never negative: a badly-overrun cycle just fires immediately
            # rather than scheduling into the past.
            next_target_time = self.start_time + (self.step * self.interval_seconds)
            delay_ms = max(0, int((next_target_time - time.time()) * 1000))
            self.after_id = self.window.after(delay_ms, self._take_scan)
        else:
            self._finish("Complete." if self.step >= self.total_steps else "Stopped.")

    def _get_assay_config(self):
        with open(CONFIG_PATH) as f:
            return json.load(f)

    def _update_plot(self, processed_signal, elapsed_seconds, elapsed_minutes):
        if self.scan_trace_line is None:
            self.scan_trace_line, = self.ax.plot(processed_signal, color='black', linewidth=1)
        else:
            self.scan_trace_line.set_ydata(processed_signal)
            self.scan_trace_line.set_xdata(range(len(processed_signal)))
        self.ax.set_title(f"{self.experiment_name} -- t = {elapsed_seconds:.1f}s ({elapsed_minutes:.2f} min)")
        self.canvas.draw()

    def _save_scan_image(self, elapsed_seconds, elapsed_minutes):
        fname = f"{safe_filename(self.experiment_name)}_t{elapsed_seconds:07.2f}s.png"
        # title already set in _update_plot(), includes elapsed time
        self.fig.savefig(os.path.join(self.save_dir, fname), dpi=130)

    def _save_scan_json(self, elapsed_seconds):
        fname = f"{safe_filename(self.experiment_name)}_t{elapsed_seconds:07.2f}s.json"
        contents = {
            'ReaderID': self.parent_window.FSM_system.instrumentData.get('readerID', 'Unknown'),
            'Experiment': self.experiment_name,
            'ElapsedSeconds': elapsed_seconds,
            'Comment': f"t={elapsed_seconds}s",
            'IntegrationTime': self.parent_window.FSM_system.instrumentData.get('intfactor_mem', ''),
            'LedStates': 'None',
            'Arrays': {
                'Linear Sensor': self.parent_window.FSM_system.traces['scan'],
                'Dark Signal': self.parent_window.FSM_system.traces['dark'],
                'Grey Signal': self.parent_window.FSM_system.traces['grey'],
                'Profile Signal': self.parent_window.FSM_system.traces['profile'],
                'Port Signal': [],
            }
        }

        def convert_ints_to_floats(obj):
            if isinstance(obj, dict):
                return {k: convert_ints_to_floats(v) for k, v in obj.items()}
            elif isinstance(obj, list):
                return [convert_ints_to_floats(i) for i in obj]
            elif isinstance(obj, np.ndarray):
                return [convert_ints_to_floats(i) for i in obj.tolist()]
            elif isinstance(obj, (np.integer, int)):
                return float(obj)
            elif isinstance(obj, (np.floating, float)):
                return float(obj)
            else:
                return obj

        with open(os.path.join(self.save_dir, fname), 'w', encoding='utf-8') as f:
            json.dump(convert_ints_to_floats(contents), f, ensure_ascii=False, indent=2)

    def _write_excel(self):
        if not self.results:
            return
        df = pd.DataFrame(self.results)
        out_path = os.path.join(self.save_dir, f"{safe_filename(self.experiment_name)}_timecourse.xlsx")
        df.to_excel(out_path, index=False)


class DataCaptureWindow:
    def __init__(self, master, MainWindow, experiment_name):
        self.USE_TRUE_TRACES = False
        self.master = master
        self.parent_window = MainWindow
        self.window = tk.Toplevel(master)
        self.window.protocol("WM_DELETE_WINDOW", self.close_window)
        self.window.title("Data capture")
        self.window.attributes('-topmost', True)
        DESIRED_W, DESIRED_H = 1300, 820
        w, h = fit_geometry(self.window, DESIRED_W, DESIRED_H)
        # Still used to keep the plot reasonably proportioned on a small
        # screen -- but scrolling (below) is now the real safety net, not
        # this scale factor. Even if this undershoots, nothing becomes
        # unreachable anymore.
        self.plot_scale = min(w / DESIRED_W, h / DESIRED_H)
        self.experiment_name = experiment_name

        # --- Whole-GUI zoom state ---
        # base_tk_scaling captures Tk's own pixels-per-point setting before
        # any zoom adjustment, so each zoom click can compute the new
        # scaling fresh from this fixed baseline (base * ui_scale) rather
        # than repeatedly compounding an already-modified value, which
        # would drift over many clicks.
        self.ui_scale = 1.0
        self.base_tk_scaling = self.window.tk.call('tk', 'scaling')

        # --- Scrollable content container ---
        # Previously every widget (table, buttons, entry fields, plot) was
        # placed directly on self.window. If their combined size exceeded
        # the window (very possible on a small screen even after capping
        # the window itself to the screen size), there was no scrollbar to
        # reach the parts that didn't fit -- they were just cut off.
        # This wraps everything in a Canvas + Scrollbars, with the actual
        # content living in self.content_frame (placed inside the canvas).
        # Every widget below is now parented to self.content_frame, not
        # self.window directly.
        self.window.grid_rowconfigure(0, weight=1)
        self.window.grid_columnconfigure(0, weight=1)

        outer_canvas = tk.Canvas(self.window)
        outer_canvas.grid(row=0, column=0, sticky='nsew')

        v_scroll = ttk.Scrollbar(self.window, orient='vertical', command=outer_canvas.yview)
        v_scroll.grid(row=0, column=1, sticky='ns')
        h_scroll = ttk.Scrollbar(self.window, orient='horizontal', command=outer_canvas.xview)
        h_scroll.grid(row=1, column=0, sticky='ew')
        outer_canvas.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        self.content_frame = tk.Frame(outer_canvas)
        outer_canvas.create_window((0, 0), window=self.content_frame, anchor='nw')

        def _update_scrollregion(event):
            outer_canvas.configure(scrollregion=outer_canvas.bbox('all'))
        self.content_frame.bind('<Configure>', _update_scrollregion)

        # Mouse wheel scrolling when hovering over the window background
        # (the Treeview keeps its own independent scroll behavior for its
        # rows specifically -- this is only bound to the outer canvas, not
        # globally, so the two don't fight each other).
        def _on_mousewheel(event):
            outer_canvas.yview_scroll(int(-1 * (event.delta / 120)), 'units')
        outer_canvas.bind('<MouseWheel>', _on_mousewheel)

        # --- Whole-GUI zoom controls ---
        # Placed on self.window directly (not content_frame, which lives
        # inside the scrollable canvas) so they stay fixed in the top-right
        # corner regardless of scroll position, rather than scrolling away.
        self.zoom_frame = tk.Frame(self.window)
        self.zoom_frame.place(relx=1.0, x=-10, y=5, anchor='ne')

        self.zoom_out_button = tk.Button(self.zoom_frame, text="-", width=2,
                                         command=lambda: self.adjust_zoom(1 / 1.1))
        self.zoom_out_button.pack(side='left')

        self.zoom_in_button = tk.Button(self.zoom_frame, text="+", width=2,
                                        command=lambda: self.adjust_zoom(1.1))
        self.zoom_in_button.pack(side='left')

        # TODO fix this: load reader settings from config?
        # TODO same with the assay config - either from file or hardcode value so file cant be seen
        self.reader_settings = {
            'reflectance': 0.18,
            'kz_n': 8,
            'kz_k': 2,
            'peak_method': 'argmax',   # set to 'centroid' to try the centroid-based peak finder
        }
        # NOTE: was open('0017.json') -- a bare relative path that resolves
        # against the OS-chosen working directory, which is NOT guaranteed to
        # be the folder this script/exe lives in (depends on how it was
        # launched -- double-click, shortcut, terminal elsewhere, etc). Using
        # CONFIG_PATH (built from __file__ / sys.executable at module import
        # time, near the top of this file) makes this work regardless of
        # launch method or machine.
        with open(CONFIG_PATH) as f:
            self.assay_config = json.load(f)

        self.makeSaveDir()

        self.current_row = 0

        self.table_frame = tk.Frame(self.content_frame)
        self.table_frame.grid(row=1, column=0, rowspan=6, padx=(0, 5))

        self.tree = ttk.Treeview(self.table_frame, columns=('Condition', 'Concentration', 'Rep', 'CL', 'TL', 'Status'),
                                 show='headings', height=20)
        self.tree.heading('Condition', text='Condition')
        self.tree.heading('Concentration', text='Concentration')
        self.tree.heading('Rep', text='Rep')
        self.tree.heading('CL', text='CL')
        self.tree.heading('TL', text='TL')
        self.tree.heading('Status', text='Status')

        # NOTE: no width was ever set before -- ttk was using its own
        # unset default (fairly wide, ~150-200px per column depending on
        # platform/theme), so 6 columns alone could easily consume most of
        # a small screen's width before the buttons/entry column even had
        # a chance to show. Explicit widths here are roughly half that,
        # sized per column's typical content rather than a uniform cut.
        # stretch=False stops ttk from re-expanding these to fill any
        # leftover Treeview width, which would undo the narrowing.
        # Widths widened 25% from the previous narrower set (70->88 etc.),
        # per request -- still explicit + stretch=False so they hold this
        # exact size rather than ttk re-expanding or shrinking them.
        self.tree.column('Condition', anchor='center', width=88, minwidth=62, stretch=False)
        self.tree.column('Concentration', anchor='center', width=100, minwidth=62, stretch=False)
        self.tree.column('Rep', anchor='center', width=75, minwidth=50, stretch=False)
        self.tree.column('CL', anchor='center', width=81, minwidth=56, stretch=False)
        self.tree.column('TL', anchor='center', width=81, minwidth=56, stretch=False)
        self.tree.column('Status', anchor='center', width=100, minwidth=69, stretch=False)

        vsb = ttk.Scrollbar(self.table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        vsb.grid(row=0, column=1, sticky='ns')

        self.table_frame.grid_rowconfigure(0, weight=1)
        self.table_frame.grid_columnconfigure(0, weight=1)

        self.add_rows()
        self.highlight_row(self.current_row)

        self.scan_trace_line = None
        self.roi_artists = []  # holds matplotlib artists for peak/baseline overlays, cleared each scan

        # --- Live data entry fields (item 3) ---
        # These let the user type/override Condition, Concentration, and Rep
        # for the CURRENT row directly, instead of relying solely on a
        # pre-loaded template. Works alongside template import: if a
        # template is loaded, these pre-fill from it and can still be
        # edited/corrected before scanning; in simple-increment mode, these
        # are the primary way to enter real values live.
        self.entry_frame = tk.Frame(self.content_frame, borderwidth=2, relief=tk.SOLID)
        # NOTE: row=0 here shares a grid row with the plot (also row=0, in
        # column 0), and grid rows are sized to their TALLEST occupant --
        # so this row is as tall as the plot, not just as tall as this
        # frame. sticky='s' anchors the frame to the BOTTOM of that tall
        # row, right where row=1 (Test Scan) begins, instead of 'n' which
        # anchored it to the top -- next to the plot's top edge -- leaving
        # a large empty gap above the buttons. This puts it snug directly
        # above Test Scan with no gap, sharing its left edge.
        self.content_frame.grid_columnconfigure(1, minsize=220)
        self.entry_frame.grid(row=0, column=1, padx=(8, 15), pady=(15, 10), sticky='s')

        tk.Label(self.entry_frame, text="Current row data:").grid(row=0, column=0, columnspan=2, pady=(5, 8))

        tk.Label(self.entry_frame, text="Condition:").grid(row=1, column=0, sticky='e', padx=5, pady=3)
        self.condition_entry = tk.Entry(self.entry_frame, width=15)
        self.condition_entry.grid(row=1, column=1, padx=5, pady=3)

        tk.Label(self.entry_frame, text="Concentration:").grid(row=2, column=0, sticky='e', padx=5, pady=3)
        self.concentration_entry = tk.Entry(self.entry_frame, width=15)
        self.concentration_entry.grid(row=2, column=1, padx=5, pady=3)

        tk.Label(self.entry_frame, text="Rep:").grid(row=3, column=0, sticky='e', padx=5, pady=3)
        self.rep_entry = tk.Entry(self.entry_frame, width=15)
        self.rep_entry.grid(row=3, column=1, padx=5, pady=3)

        self.refresh_entry_fields()

        # self.label = tk.Label(self.window, text="This is the second window")
        # self.label.grid(row=0, column=0, padx=20, pady=20)

        # --- item 5: Test Scan / Scan & Save / Re-Scan / Exit, arranged as
        # a 2x2 square (Test Scan top-left, Scan & Save top-right, Re-Scan
        # bottom-left under Test Scan, Exit bottom-right under Scan & Save)
        # instead of a single column of 4. Column 1 stays as the left half
        # (same column entry_frame sits above); column 2 is new, added to
        # the right rather than the left, since column 0 is already the
        # plot/table and can't be used here without colliding with them.
        self.content_frame.grid_columnconfigure(2, minsize=140)

        self.test_scan_button = tk.Button(self.content_frame, text="Test Scan", command=self.test_scan)
        self.test_scan_button.grid(row=1, column=1, padx=(20, 5), pady=(10, 2))

        self.scan_button = tk.Button(self.content_frame, text="Scan & Save", command=self.scan)
        self.scan_button.grid(row=1, column=2, padx=(5, 20), pady=(10, 2))

        self.rescan_button = tk.Button(self.content_frame, text="Re-Scan previous", command=self.reScan)
        self.rescan_button.grid(row=2, column=1, padx=(20, 5), pady=2)

        self.exit_button = tk.Button(self.content_frame, text="Exit", command=self.close_window)
        self.exit_button.grid(row=2, column=2, padx=(5, 20), pady=2)

        # Toggleable, default on -- same pattern as KineticsWindow's image
        # save option. Saved image lands in the same self.save_dir folder
        # as the JSON/CSV output for this scan.
        self.save_trace_image_var = tk.BooleanVar(value=True)
        self.save_trace_image_check = tk.Checkbutton(self.content_frame, text="Save a trace image every Scan & Save",
                                                      variable=self.save_trace_image_var)
        self.save_trace_image_check.grid(row=3, column=1, columnspan=2, pady=(2, 10))

        self.initialize_graph()

    def refresh_entry_fields(self):
        """
        Populates the live-entry fields from whatever's currently in the
        dataframe for self.current_row (template values, increment-mode
        defaults, or whatever was previously typed) so the user sees the
        current row's values and can edit them before scanning.
        """
        row = self.parent_window.template_df.iloc[self.current_row]
        for entry, col in ((self.condition_entry, 'Condition'),
                           (self.concentration_entry, 'Concentration'),
                           (self.rep_entry, 'Rep')):
            entry.delete(0, tk.END)
            entry.insert(0, str(row[col]))

    def apply_entry_fields_to_row(self):
        """
        Writes whatever is currently typed in the live-entry fields into the
        dataframe for self.current_row, overriding any template/increment
        default. Called right before a scan (test or save) is triggered, so
        the row reflects what the user actually typed at scan time.
        """
        df = self.parent_window.template_df
        entries = {
            'Condition': self.condition_entry.get(),
            'Concentration': self.concentration_entry.get(),
            'Rep': self.rep_entry.get(),
        }

        for col, raw_val in entries.items():
            dtype = df[col].dtype
            if pd.api.types.is_integer_dtype(dtype):
                val = int(float(raw_val)) if raw_val.strip() else 0
            elif pd.api.types.is_float_dtype(dtype):
                val = float(raw_val) if raw_val.strip() else 0.0
            else:
                val = raw_val
            df.at[self.current_row, col] = val

    def makeSaveDir(self):

        current_date_time = datetime.datetime.now().strftime('%Y%m%dT%H%M%S')

        folder_name = f"{current_date_time}_{safe_filename(self.experiment_name)}"

        # Ask once per MainWindow session where to save data. Stored on the
        # parent (MainWindow) so re-opening DataCaptureWindow later in the
        # same session reuses the same chosen root instead of asking again.
        if getattr(self.parent_window, 'save_root_dir', None) is None:
            # NOTE: temporarily drop 'topmost' while the native folder-picker
            # is open. A Toplevel with topmost=True can end up covering the
            # native dialog it just spawned (a known Tkinter/Windows
            # interaction), which looks exactly like "the window is blank
            # and nothing happens" -- the dialog is actually open, just
            # hidden behind this window, silently blocking the rest of
            # __init__ from ever running.
            self.window.attributes('-topmost', False)
            chosen = filedialog.askdirectory(
                title="Select a folder to save experiment data (used for this session)")
            self.window.attributes('-topmost', True)
            self.window.lift()
            self.window.focus_force()

            if chosen:
                self.parent_window.save_root_dir = chosen
            else:
                # User cancelled -- fall back to the previous default
                # location rather than failing outright.
                messagebox.showwarning(
                    "No folder selected",
                    "No save location was chosen -- using the default location instead.")
                self.parent_window.save_root_dir = self.parent_window.FSM_system.get_absolute_dir()

        folder_path = os.path.join(self.parent_window.save_root_dir, folder_name)

        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
            log.info(f"Folder '{folder_path}' created.")
        else:
            log.info(f"Folder '{folder_path}' already exists.")
        self.save_dir = folder_path

    def initialize_graph(self):
        # Bigger figure (inches) and higher DPI so it renders larger on screen.
        # Bump PLOT_WIDTH_IN / PLOT_HEIGHT_IN / PLOT_DPI to taste -- e.g. a
        # second monitor can comfortably take 12x7 @ 110.
        # Stored on self so adjust_zoom() can scale relative to these,
        # rather than compounding the scale on top of itself repeatedly.
        self.base_plot_width_in = 10.06 * self.plot_scale  # TEMP: scaled up from 9.5 to match widened xlim (450-900) resolution
        self.base_plot_height_in = 6.0 * self.plot_scale
        self.plot_dpi = 100

        self.fig, self.ax = plt.subplots(figsize=(self.base_plot_width_in, self.base_plot_height_in),
                                         dpi=self.plot_dpi)

        if self.USE_TRUE_TRACES:
            self.ax.plot(self.parent_window.FSM_system.view_traces['profile'], label='Profile')
            self.ax.set_ylim([-50, 550])
        else:
            self.ax.set_ylim([-0.2, 1.0])
            self.ax.set_xlim([450, 900])  # TEMP: widened from 425-850 for diagnostic viewing

        self.ax.set_title("Data capture scan trace view")
        self.ax.set_xlabel("Px")
        self.ax.set_ylabel("Value")

        self.ax.legend()
        self.fig.tight_layout()

        self.canvas = FigureCanvasTkAgg(self.fig, master=self.content_frame)
        self.canvas.draw()
        # NOTE: no longer spans into column 1 -- the plot is now purely the
        # left column, with a small gap (padx) before the entry-fields/
        # buttons column starts to its right.
        self.canvas.get_tk_widget().grid(row=0, column=0, padx=(15, 8), pady=15)

    def adjust_zoom(self, factor):
        """
        Zooms the WHOLE window -- fonts, buttons, entry fields, table rows,
        and the trace plot -- not just one element. ui_scale is clamped to
        a sensible range so repeated clicking can't shrink everything to
        illegibility or blow it up past the screen.

        Mechanism:
        - Tk's own 'scaling' setting (pixels-per-point) is the standard way
          to scale an entire Tk application's default fonts and any
          widget sizing derived from them (which covers most buttons,
          labels, and entry fields here, since they use default fonts
          rather than fixed pixel sizes).
        - ttk.Treeview's row height isn't covered by Tk's scaling
          automatically -- set explicitly here so table rows grow/shrink
          to match the new font size instead of looking cramped or
          oversized relative to the text inside them.
        - The trace plot is a matplotlib figure, entirely independent of
          Tk's scaling -- resized manually here so it changes size along
          with everything else instead of staying fixed while the rest of
          the window zooms around it.
        """
        self.ui_scale = max(0.7, min(1.6, self.ui_scale * factor))

        self.window.tk.call('tk', 'scaling', self.base_tk_scaling * self.ui_scale)

        style = ttk.Style()
        style.configure('Treeview', rowheight=int(22 * self.ui_scale))

        new_w = self.base_plot_width_in * self.ui_scale
        new_h = self.base_plot_height_in * self.ui_scale
        self.fig.set_size_inches(new_w, new_h)
        self.fig.tight_layout()
        self.canvas.draw()
        self.canvas.get_tk_widget().config(
            width=int(new_w * self.plot_dpi), height=int(new_h * self.plot_dpi))

    def close_window(self):
        self.parent_window.dataCapture_window = None
        self.parent_window.templateLoad_text_box.config(state='normal')
        self.window.destroy()

    def reScan(self):
        if (self.current_row > 0):
            self.current_row -= 1
        self.update_table('Re-scanning')
        self.highlight_row(self.current_row)
        self.refresh_entry_fields()
        self.scan()

    def scan(self):
        self.apply_entry_fields_to_row()  # commit whatever's typed live before scanning

        self.scan_button.config(state='disabled')
        self.test_scan_button.config(state='disabled')
        self.rescan_button.config(state='disabled')
        self.master.update_idletasks()

        # NOTE: the whole body is now wrapped in try/finally. Previously, any
        # exception raised between disabling the buttons and re-enabling them
        # at the bottom (e.g. the pandas dtype error) would unwind straight
        # out of this function and skip the re-enable calls entirely --
        # leaving Scan/Re-Scan permanently disabled after just one error,
        # which is exactly the "only lets me take one trace" symptom. The
        # finally block guarantees the buttons come back regardless of
        # whether the scan succeeded, so a bug elsewhere can't brick the UI.
        ret = False
        try:
            ret = self.parent_window.FSM_system.trigger_new_state('ScanState')
            if not ret:
                # NOTE (item 2 fix): previously this failed completely
                # silently -- the row just never updated, with no
                # indication to the user of why. Now surfaced directly.
                messagebox.showerror(
                    "Scan Failed",
                    "The scan could not be completed. Please check that the "
                    "reader is connected and try again.")
                return ret

            if self.parent_window.FSM_system.traces['scan'] is None:
                messagebox.showerror(
                    "Scan Failed",
                    "The scan reported success but no data was returned. "
                    "Please check the reader connection and try again.")
                ret = False
                return ret

            self.update_scan_trace()
            self.update_signal_values()
            self.draw_roi_markers()          # overlay peak/baseline windows

            if self.save_trace_image_var.get():
                try:
                    self._save_trace_image()
                except Exception as e:
                    messagebox.showerror("Image Save Failed",
                                         f"Could not save the trace image:\n{e}")

            self.update_table('Saving...')

            try:
                ret = self.save_json_data()
            except Exception as e:
                messagebox.showerror("Save Failed",
                                     f"The scan succeeded but saving the JSON failed:\n{e}")
                return False
            if not ret:
                messagebox.showerror("Save Failed",
                                     "The scan succeeded but the data could not be saved.")
                return ret

            self.update_table('Saved')
            self.save_output_table()
            self.increment_table()
        finally:
            # Update buttons to prevent any queued clicks from working
            self.scan_button.update()
            self.test_scan_button.update()
            self.rescan_button.update()

            self.scan_button.config(state='normal')
            self.test_scan_button.config(state='normal')
            self.rescan_button.config(state='normal')

        return ret

    def test_scan(self):
        """
        Item 5: scans and shows the trace/ROI overlay so the user can verify
        the reader is connected and working, WITHOUT touching the data
        table, WITHOUT saving anything, and WITHOUT advancing to the next
        row. Useful for a quick connectivity check before committing to a
        real, saved measurement.
        """
        self.scan_button.config(state='disabled')
        self.test_scan_button.config(state='disabled')
        self.rescan_button.config(state='disabled')
        self.master.update_idletasks()

        try:
            ret = self.parent_window.FSM_system.trigger_new_state('ScanState')
            if not ret:
                messagebox.showerror(
                    "Scan Failed",
                    "The scan could not be completed. Please check that the "
                    "reader is connected and try again.")
                return

            if self.parent_window.FSM_system.traces['scan'] is None:
                messagebox.showerror(
                    "Scan Failed",
                    "The scan reported success but no data was returned. "
                    "Please check the reader connection and try again.")
                return

            self.update_scan_trace()
            self.draw_roi_markers()
            # deliberately no update_signal_values / update_table / save /
            # increment_table -- this is a look-only connectivity check
        finally:
            self.scan_button.update()
            self.test_scan_button.update()
            self.rescan_button.update()

            self.scan_button.config(state='normal')
            self.test_scan_button.config(state='normal')
            self.rescan_button.config(state='normal')

    def update_signal_values(self):

        scan_signal = self.parent_window.FSM_system.scan_signal
        CL_signal, TL_signal = scan_signal.getSignalValues()

        self.parent_window.template_df.at[self.current_row, 'TL'] = TL_signal
        self.parent_window.template_df.at[self.current_row, 'CL'] = CL_signal

    def draw_roi_markers(self):
        """
        Overlays, for each line (CL + every TL):
          - dotted grey vlines  : the scan search window boundaries
          - shaded band         : the peak averaging ROI
          - shaded orange bands : the two baseline averaging ROIs
          - solid vline         : the exact peak pixel found
          - text labels         : peak/baseline/signal values printed on plot
        Peak lines are colored red instead of the normal color, and a
        warning is printed, if the peak landed at/near its scan window
        edge (possible clipping).
        """
        # clear previous overlay artists
        for artist in self.roi_artists:
            try:
                artist.remove()
            except Exception:
                pass
        self.roi_artists = []

        scan_signal = self.parent_window.FSM_system.scan_signal
        markers = scan_signal.get_roi_markers()
        print("CL config:", scan_signal.assay_config['ControlRoiConfig'])
        print("CL window:", scan_signal.CL['scan_window_start'], scan_signal.CL['scan_window_end'])
        print("CL peak:", scan_signal.CL['peak_loc'])

        colors = {'CL': 'tab:blue'}
        default_tl_color = 'tab:green'

        for line in markers:
            name = line.get('name', 'line')
            color = colors.get(name, default_tl_color)
            if line.get('peak_clipped'):
                color = 'red'
                print(f"[WARNING] {name}: peak (px {line['peak_loc']}) is at/near the edge of its "
                      f"scan window (px {line['scan_window_start']}-{line['scan_window_end']}). "
                      f"Peak may be clipped -- widen ScanWindowSize or check strip registration.")

            # scan search window (dotted, thin, grey)
            for x in (line['scan_window_start'], line['scan_window_end']):
                self.roi_artists.append(
                    self.ax.axvline(x, color='grey', linestyle=':', linewidth=1, alpha=0.7))

            # peak ROI (shaded band)
            self.roi_artists.append(
                self.ax.axvspan(line['peak_roi_start'], line['peak_roi_end'],
                                 color=color, alpha=0.25))

            # baseline ROIs (shaded orange bands)
            self.roi_artists.append(
                self.ax.axvspan(line['bl1_roi_start'], line['bl1_roi_end'],
                                 color='orange', alpha=0.25))
            self.roi_artists.append(
                self.ax.axvspan(line['bl2_roi_start'], line['bl2_roi_end'],
                                 color='orange', alpha=0.25))

            # exact peak pixel found
            self.roi_artists.append(
                self.ax.axvline(line['peak_loc'], color=color, linestyle='-', linewidth=1.5,
                                 label=f"{name} peak ({line['peak_loc']})"))

            # --- value labels on the plot itself ---
            self.roi_artists.append(
                self.ax.annotate(f"{name} peak\n{line['peak_value']:.4f}",
                                  xy=(line['peak_loc'], line['peak_value']),
                                  xytext=(0, 12), textcoords='offset points',
                                  ha='center', fontsize=7, color=color,
                                  fontweight='bold'))

            bl1_center = (line['bl1_roi_start'] + line['bl1_roi_end']) / 2
            self.roi_artists.append(
                self.ax.annotate(f"{name} BL1\n{line['bl1_value']:.4f}",
                                  xy=(bl1_center, line['bl1_value']),
                                  xytext=(0, -22), textcoords='offset points',
                                  ha='center', fontsize=7, color='darkorange'))

            bl2_center = (line['bl2_roi_start'] + line['bl2_roi_end']) / 2
            self.roi_artists.append(
                self.ax.annotate(f"{name} BL2\n{line['bl2_value']:.4f}",
                                  xy=(bl2_center, line['bl2_value']),
                                  xytext=(0, -22), textcoords='offset points',
                                  ha='center', fontsize=7, color='darkorange'))

            self.roi_artists.append(
                self.ax.annotate(
                    f"{name} baseline avg: {line['baseline_value']:.4f}\n"
                    f"{name} signal: {line['signal_value']:.4f}",
                    xy=(line['peak_loc'], 0.9 if name == 'CL' else 0.8),
                    xycoords=('data', 'axes fraction'),
                    ha='center', fontsize=7.5, color=color,
                    bbox=dict(boxstyle='round,pad=0.2', fc='white', ec=color, alpha=0.85)))

            print(f"[{name}] peak_loc={line['peak_loc']}  "
                  f"peak_avg={line['peak_value']:.4f}  "
                  f"BL1={line['bl1_value']:.4f}  BL2={line['bl2_value']:.4f}  "
                  f"baseline_avg={line['baseline_value']:.4f}  "
                  f"signal={line['signal_value']:.4f}")

        self.ax.legend(loc='upper right', fontsize=8)
        self.canvas.draw()

    def _save_trace_image(self):
        condition = self.parent_window.template_df.iloc[self.current_row]['Condition']
        concentration = self.parent_window.template_df.iloc[self.current_row]['Concentration']
        rep = self.parent_window.template_df.iloc[self.current_row]['Rep']
        current_date_time = datetime.datetime.now().strftime('%Y%m%dT%H%M%S')

        fname = safe_filename(f"{current_date_time}_Condition {condition}_Conc {concentration}_Rep {rep}") + ".png"
        file_path = os.path.join(self.save_dir, fname)

        # Same collision-avoidance pattern as save_json_data, in case two
        # scans land in the same second.
        if os.path.exists(file_path):
            base, ext = os.path.splitext(fname)
            index = 1
            while index < 5:
                new_fname = f"{base}_{index}{ext}"
                new_file_path = os.path.join(self.save_dir, new_fname)
                if not os.path.exists(new_file_path):
                    fname = new_fname
                    break
                index += 1
            file_path = os.path.join(self.save_dir, fname)

        self.fig.savefig(file_path, dpi=130)

    def save_output_table(self):
        save_path = os.path.join(self.save_dir, f'Output_{safe_filename(self.experiment_name)}.csv')
        self.parent_window.template_df.to_csv(save_path)

        return self.checkSaveFile(save_path)

    def save_json_data(self):
        current_date_time = datetime.datetime.now().strftime('%Y%m%dT%H%M%S')
        condition = self.parent_window.template_df.iloc[self.current_row]['Condition']

        fname = safe_filename(f"{current_date_time}_Condition {condition}") + ".json"

        file_path = os.path.join(self.save_dir, fname)

        if os.path.exists(file_path):
            base, ext = os.path.splitext(fname)
            index = 1
            while index < 5:
                new_fname = f"{base}_{index}{ext}"
                new_file_path = os.path.join(self.save_dir, new_fname)
                if not os.path.exists(new_file_path):
                    fname = new_fname
                    break
                index += 1

        save_path = os.path.join(self.save_dir, fname)

        data = self.makeJson()

        with open(save_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        return self.checkSaveFile(save_path)

    def checkSaveFile(self, path):
        #TODO check
        return True


    def makeJson(self):
        contents = {'ReaderID': self.parent_window.FSM_system.instrumentData['readerID'],
                    'Experiment': self.experiment_name,
                    'Concentration': str(self.parent_window.template_df.iloc[self.current_row]['Concentration']),
                    'Strip': self.parent_window.template_df.iloc[self.current_row]['Rep'],
                    'Comment': self.parent_window.template_df.iloc[self.current_row]['Condition'],
                    'IntegrationTime': self.parent_window.FSM_system.instrumentData['intfactor_mem'],
                    'LedStates': 'None', 'Arrays': {
                'Linear Sensor': self.parent_window.FSM_system.traces['scan'],
                'Dark Signal': self.parent_window.FSM_system.traces['dark'],
                'Grey Signal': self.parent_window.FSM_system.traces['grey'],
                'Profile Signal': self.parent_window.FSM_system.traces['profile'],
                'Port Signal': []
            }}

        def convert_ints_to_floats(obj):
            if isinstance(obj, dict):
                return {k: convert_ints_to_floats(v) for k, v in obj.items()}
            elif isinstance(obj, list):
                return [convert_ints_to_floats(i) for i in obj]
            elif isinstance(obj, np.ndarray):
                return [convert_ints_to_floats(i) for i in obj.tolist()]
            elif isinstance(obj, (np.integer, int)):
                return float(obj)
            elif isinstance(obj, (np.floating, float)):
                return float(obj)
            else:
                return obj

        data = convert_ints_to_floats(contents)

        return data

    def update_scan_trace(self):
        self.parent_window.FSM_system.scan_signal = sp.SignalProcessing(self.parent_window.FSM_system.traces,
                                                                        self.reader_settings, self.assay_config)
        processed_signal = self.parent_window.FSM_system.scan_signal.processRawSignal()

        if self.scan_trace_line is None:

            if self.USE_TRUE_TRACES:
                self.scan_trace_line, = self.ax.plot(self.parent_window.FSM_system.view_traces['scan'],
                                                     label='Scan')
            else:
                self.scan_trace_line, = self.ax.plot(processed_signal, label='Scan', color='black', linewidth=1)
            self.ax.legend()
        else:
            if self.USE_TRUE_TRACES:
                self.scan_trace_line.set_ydata(self.parent_window.FSM_system.view_traces['scan'])
                self.scan_trace_line.set_xdata(range(len(self.parent_window.FSM_system.view_traces['scan'])))
            else:
                self.scan_trace_line.set_ydata(processed_signal)
                self.scan_trace_line.set_xdata(range(len(processed_signal)))

        self.canvas.draw()

    def update_table(self, result=None):

        if self.current_row < len(self.parent_window.template_df):
            self.tree.selection_remove(self.tree.get_children()[self.current_row])

            if result is not None:
                self.parent_window.template_df.at[self.current_row, 'result'] = result
            row = self.parent_window.template_df.iloc[self.current_row]

            # NOTE (item 2 fix): TL's formatting used to check
            # isinstance(row['CL'], float) -- i.e. whether CL succeeded --
            # to decide whether to format TL as well. That meant TL's
            # display depended on CL's success/failure, not its own. Now
            # each column checks its own value's type independently.
            self.tree.item(self.tree.get_children()[self.current_row],
                           values=(row['Condition'], row['Concentration'], row['Rep'],
                                   f"{float(row['CL']):.{4}f}" if isinstance(row['CL'], float) else row['CL'],
                                   f"{float(row['TL']):.{4}f}" if isinstance(row['TL'], float) else row['TL'],
                                   row['result']))
            # NOTE: previously printed a "FLOAT TRUNCATION ERROR PREVENTED"
            # message to the console here whenever CL wasn't a float yet
            # (e.g. row not scanned, or a scan silently failed). That was a
            # confusing leftover debug message with no actionable
            # information, and the real problem (a failed scan) is now
            # surfaced directly to the user via messagebox in scan()/
            # test_scan() instead, so this branch is intentionally removed.

    def increment_table(self):
        self.current_row += 1

        if self.current_row >= len(self.parent_window.template_df):
            self.add_extra_row()
        self.highlight_row(self.current_row)
        self.refresh_entry_fields()

    def add_extra_row(self):

        row_num = self.parent_window.template_df.attrs['extra_row_num'] + 1

        new_row = {'Condition': f'extra'+str(self.parent_window.template_df.attrs['extra_row_num']),
                   'Concentration': 'none',
                   'Rep': 'none',
                   'CL': '',
                   'TL': '',
                   'result': 'Pending'}


        self.tree.insert("", "end", values=(new_row['Condition'], new_row['Concentration'], new_row['Rep'],
                                            new_row['CL'], new_row['TL'], new_row['result']))
        self.parent_window.template_df = pd.concat([self.parent_window.template_df, pd.DataFrame.from_records([new_row])]
                                                   , ignore_index=True)
        self.parent_window.template_df.attrs['extra_row_num'] = row_num

        #self.parent_window.template_df = self.parent_window.template_df.append(new_row, ignore_index=True)
        #self.master.update_idletasks()


    def add_rows(self):
        for idx, row in self.parent_window.template_df.iterrows():
            self.tree.insert("", "end", values=(row['Condition'], row['Concentration'], row['Rep'],
                                                row['CL'], row['TL'], row['result']))

    def highlight_row(self, row_idx):

        children = self.tree.get_children()
        self.tree.selection_set(children[row_idx])
        self.tree.focus(children[row_idx])

        # NOTE (item 1 fix): previously this tried to keep a couple of rows
        # of "lookahead" visible below the current row (e.g. self.tree.see(
        # children[row_idx + 2])). Treeview's see() already scrolls the
        # MINIMUM amount needed to bring the target row into view -- jumping
        # ahead by 2 rows instead could push the just-completed row (row_idx
        # - 1, with real data) further up and out of the visible area,
        # which is exactly the "does not fully scroll down to see latest
        # data line" symptom. Seeing row_idx directly avoids that
        # unnecessary extra scroll.
        self.tree.see(children[row_idx])


class ReconnectingWindow:

    def __init__(self, master, MainWindow):
        self.master = master
        self.parent_window = MainWindow
        self.window = tk.Toplevel(master)
        self.window.attributes('-topmost', True)
        self.window.title("Warning")

        self.label = tk.Label(self.window, text="Reconnecting...", padx=20, pady=20)
        self.label.pack()

        self.window.protocol("WM_DELETE_WINDOW", self.disable_event)

    def disable_event(self):
        pass

    def close(self):
        self.parent_window.reconnecting_window = None
        self.window.destroy()


def minus_profile(scan, profile):
    return TGS_utils.savgol_trace((np.array(scan) - np.array(profile))[425:],41)
