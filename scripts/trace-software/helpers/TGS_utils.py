import win32gui
import re
import time
import os
from scipy.signal import savgol_filter

SOFTWARE_VERSION_STRING = "0.1.1"
WINDOW_TITLE = f"AbacusLabs TAS Dev-only [{SOFTWARE_VERSION_STRING}]"

# Functions used to check if ProdSoftware is running at the moment
def winEnumHandler(hwnd, isOpenObj):
    if win32gui.IsWindowVisible(hwnd):
        if isOpenObj.name in win32gui.GetWindowText(hwnd):
            isOpenObj.isOpen = True
            #return False # This return is used to stop enumeration in EnumWindows - causes raised pywintypes.error

class isOpenObj(object):
    '''
    Python variables (like bool) are immutable, so they cannot be modified inside EnumWindows.
    This obj structure is used to make it a mutable object instead.
    '''
    def __init__(self, window_name):
        self.name = window_name
        self.isOpen = False

def checkIfThisSoftwareIsRunning():
    isThisAppOpen = isOpenObj(window_name=WINDOW_TITLE)
    win32gui.EnumWindows(winEnumHandler, isThisAppOpen)
    return isThisAppOpen.isOpen

def validate_input_alphanum(input_string):
    # Allow only alphanumeric characters and limit length to 20
    if re.match("^[a-zA-Z0-9_\- ]*$", input_string) and len(input_string) <= 20:
        return True
    return False

def timed_loop(duration, delay, action, *args, **kwargs):
    start_time = time.time()
    while time.time() - start_time < duration:
        action(*args, **kwargs)
        time.sleep(delay)

def savgol_trace(data, window_len):
    yhat = savgol_filter(data, window_len, 2)
    # Remove the window_length from both data and filtered data arrays (remove flat regions due to savgol).
    yhat = yhat[window_len:-window_len]

    return yhat