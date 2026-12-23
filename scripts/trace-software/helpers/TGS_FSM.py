'''
TODOS:

reconnecting:
- maybe send 2 or 3 "connection checks"? Use the same as NOW.
- Maybe flush the entire serial if 'miss-check' happens to ensure theres no leftover message fragments
- maybe also if reconnect happens, save the state of the current data saving? maybe just the folder name, and then retrieve files
- keep launcher window open? and add relaunch button to force close and restart?


'''

import logging
import tkinter as tk
import tkinter.ttk as ttk
import win32gui
from . import TGS_utils
from tkinter import filedialog, messagebox
import pandas as pd
import re
from serial.tools import list_ports
import serial
import time
import matplotlib
import json
import numpy as np
import openpyxl

# matplotlib.use('TkAgg')


import os
import datetime

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import matplotlib.pyplot as plt

log = logging.getLogger(__name__)


class State(object):
    def __init__(self, FSM_system):
        self.is_finished = False
        self.FSM_system = FSM_system
        log.debug(f'Entering state: {str(self)}')

    def process(self):
        pass

    def __repr__(self):
        return self.__str__()

    def __str__(self):
        return self.__class__.__name__


class FailedState(State):

    def process(self):
        try:
            self.FSM_system._serial.close()
        except:
            log.error("Failed to close serial")

        self.FSM_system.is_finished = True
        return self


class FSM(object):
    _serial = None
    _serial_port = None
    _baudrate = 115200
    _init_total_steps = 8

    def __init__(self, CWD):
        self.CWD = CWD
        self.is_finished = False
        self.is_started = False

        self.main_window = None
        self.trace_capture_window = None
        self.blank_check_window = None

        self.instrumentData = {}

        self.traces = {
            'profile': None,
            'dark': None,
            'grey': None,
            'scan': None
        }

        self.view_traces = {
            'profile': None,
            'dark': None,
            'grey': None,
            'scan': None
        }

        self.serial_commands_dict = {
            # 'internal name' : ('send_command', 'expected_response')
            'debug_mode_on': ('6,setDir,1', '6,,1'),
            'debug_mode_off': ('6,setDir,0', None),
            'developer_mode_on': ('5,setDir,1', '5,,1'),
            'developer_mode_off': ('5,setDir,0', '5,,0'),
            'get_dark': ('25,getData,extra,4096,1846', '25,,0,4096,1846'),
            'get_grey': ('25,getData,extra,20480,1846', '25,,0,20480,1846'),
            'get_profile': ('25,getData,extra,12288,1846', '25,,0,12288,1846'),
            'get_port': ('25,getData,extra,28672,1846', '25,,0,28672,1846'),
            'get_scan': ('10,getData,extra,0,1846', '10,,0,0,1846'),
            '10,setDir,0': ('10,setDir,0', '10,,0'),
            'scan1': ('10,setDir,1', '10,,1'),
            '10,setP2,1': ('10,setP2,1', '10,,1'),
            '10,sysQ': ('10,sysQ', '10,,1'),
            '5,sysQ':('5,sysQ','5,sysQ'),
            'get_instrumentdata':('25,getData,extra,0,96', '25,,0,0,96'),
            'set_intfactor':('10,setP1,{}', '10,,{}')
        }
        self.initialized = False
        self.reconnecting = False

    def get_absolute_dir(self, path=None):
        if path is None:
            return self.CWD
        else:
            return os.path.join(self.CWD, path)

    def checkConnection(self):
        for i in range(3):
            if self.send_and_receive_serial('5,sysQ'):
                return True
            else:
                continue
        return False  # If end of the loop is reached without success, return False

    def send_and_receive_serial(self, msg, payload=None, return_response=False):
        if self._serial is None:
            return False
        if not self._serial.is_open:
            return False

        self._serial.reset_input_buffer()
        self._serial.reset_output_buffer()
        if msg in self.serial_commands_dict:
            outgoing_msg, expected_response = [x.format(payload) for x in self.serial_commands_dict[msg]]
            if not self.send_serial(outgoing_msg):
                # TODO perhaps failure to send due to socket should be handled differently to failure to get desired response
                return False
            ret, response = self.read_serial(expected_response)
            if return_response:
                return ret, response
            else:
                return ret

    def send_serial(self, msg):
        log.debug(f"Sending to serial: {msg}")
        if self._serial.is_open:
            try:
                self._serial.write('{}\r'.format(msg).encode('raw_unicode_escape'))
            except serial.SerialException as e:
                self._serial = None
                log.error(f"Serial write error: {e}")
                return False
            return True
        else:
            return False

    def read_serial(self, expected_response):
        log.debug(f"reading serial for: {expected_response}")
        if expected_response is None:
            return True, None
        read_buffer = b''
        start_time = time.time()
        while time.time() - start_time < 2:
            if self._serial is not None:
                try:
                    if self._serial.inWaiting() > 0:
                        # received = self._serial.read(self._serial.inWaiting()).decode('ascii')
                        received = self._serial.read(self._serial.inWaiting())
                        read_buffer += received
                        text_data, payload_data = self.decode_raw_message(read_buffer)

                        log.debug(f"Received text data: {text_data}\npayload: {payload_data}")
                        if expected_response in text_data:
                            return True, {'text': text_data,
                                          'payload': payload_data}
                except Exception as e:
                    log.error(f"Reading serial exception: {e}")
                    # return False, None
            else:
                return False, None # Serial is none - return False
            time.sleep(0.01)
        return False, None  # False if loop ended without a match

    def decode_raw_message(self, data):
        payload_index = -1
        for i in range(len(data)):
            string = str(b'%c' % data[i])
            string = string.replace('\\x02', '')
            string = string.replace('\\x03', '')

            if '\\x' in string:
                # TODO: above is a hacky way to strip start msg character - this needs to be handled higher up
                # if '\\x' in str(b'%c' % data[i]):  # Check if byte contains hex escape character.
                payload_index = i
                break
            else:
                pass

        if payload_index > 0:
            text_data = data[:payload_index].decode()
            payload_data = data[payload_index:]
        else:
            text_data = data.decode()
            payload_data = None
        return text_data, payload_data

    def start(self):
        self.is_started = True
        self.state = ConnectionSearchingState(self)

    def reconnect(self):
        self.main_window.connection_canvas.itemconfig(self.main_window.setup_indicator,
                                                      fill='red')
        self.main_window.connection_canvas.itemconfig(self.main_window.setup_indicator_text,
                                                      text=f'Reconnecting')
        self.main_window.open_ReconnectingWindow()
        self.reconnecting = True
        self.state = ConnectionSearchingState(self)
        self.main_window.setActionButtons('disabled')

    def process(self):
        if self.main_window.task_id is not None:
            self.master.after_cancel(self.main_window.task_id)
            self.main_window.task_id = None

        if self.is_finished:
            return

        if not self.reconnecting:  # If we are reconnecting, proceed as normal with process()
            if self.initialized:  # If we are not initialised, proceed as normal
                if self.checkConnection() == False:
                    self.reconnect()  # This will override the current state
                else:
                    self.reconnecting = False

        if not self.state.is_finished:
            try:
                self.state = self.state.process()
            except Exception as e:
                log.error(f"FSM process exception: {e}")
                self.state = FailedState(self)

        self.main_window.task_id = self.master.after(250, self.process)

    def trigger_new_state(self, new_state):
        # TODO: logic here about how states are interconnected?
        if self.reconnecting or not self.initialized:
            # If we are initializing, do not allow any new states
            return False
        states = {
            'ScanState': ScanState(self)
        }

        self.state = states[new_state]
        # note, state.is_finished inits as False, so as soon as new state is assigned, its due to be picked up by .process()
        self.process()
        return True #TODO is there a way to actually check if processed succesfully here?

    def checkAllCalTraces(self):
        cal_traces = ['profile', 'grey',
                      'dark']  # TODO this needs to be moved to self and combined with the getTraces State
        for trace in cal_traces:
            if self.traces[trace] is None:
                return False
        return True

    def processTraceForViewing(self, trace):
        return TGS_utils.savgol_trace(trace[425:], 41)


class EnterDevModeState(State):
    def process(self):
        if self.FSM_system.send_and_receive_serial('debug_mode_on'):
            if self.FSM_system.send_and_receive_serial('developer_mode_on'):
                return InitState(self.FSM_system)

        return self


class InitState(State):
    def process(self):
        if self.FSM_system.send_and_receive_serial('10,setP2,1'):  # has to be called first
            self.updateGraphics(1)
            if self.FSM_system.send_and_receive_serial('10,setDir,0'):
                self.updateGraphics(2)
                ret, response = self.FSM_system.send_and_receive_serial('get_instrumentdata', return_response=True)
                if ret:
                    valid, data = checkAndDecodeInstrumentData(response['payload'])
                    if valid:
                        self.FSM_system.instrumentData['readerID'] = data[13]
                        self.FSM_system.instrumentData['intfactor_mem'] = data[32]
                        self.updateGraphics(3)
                        if self.FSM_system.send_and_receive_serial('set_intfactor', payload=data[32]):
                            self.updateGraphics(4)
                            if self.FSM_system.checkAllCalTraces():  # Traces already present - this happens during reconnect
                                return FullyInitWaitingState(self.FSM_system)  # skip getting traces
                            else:
                                return GetCalibrationTracesState(self.FSM_system)

        return self

    def updateGraphics(self, num):
        self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.setup_indicator,
                                                                 fill='white')
        self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.setup_indicator_text,
                                                                 text=f'{num} / {self.FSM_system._init_total_steps}')


class ConnectionSearchingState(State):
    text_labels = ['Connect device via USB', 'Connect device via USB', 'Searching for device', 'Searching for device']
    indicator_texts = ['...', '.', '..']

    def get_text(self):
        self.text_labels.append(self.text_labels.pop(0))
        self.indicator_texts.append(self.indicator_texts.pop(0))
        return self.text_labels[0], self.indicator_texts[0]

    def process(self):

        if self.FSM_system._serial is not None:
            try:
                self.FSM_system._serial.close()
            except:
                log.error(f"Failed to close serial in ConnectionSearchingState")
            self.FSM_system._serial = None

        text, indicator_text = self.get_text()
        self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.connecting_indicator,
                                                                 fill='white')
        self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.connecting_text,
                                                                 text=text)
        self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.connecting_indicator_text,
                                                                 text=indicator_text)
        num_ports, found_ports = self.findPorts()

        if num_ports == 0:
            return self
        # if num_ports > 1:
        #    # TODO handle too many ports error
        #    return FailedState(self.display)
        else:
            self.FSM_system._serial_port = found_ports[0]
            self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.connecting_indicator,
                                                                     fill='green')
            return OpenSerialState(self.FSM_system)

    def findPorts(self):
        found_ports = []
        for port in list_ports.comports():
            log.info(f".device: {port.device}\n"
                     f".name: {port.name}\n"
                     f".hwid: {port.hwid}\n"
                     f".serial_number: {port.serial_number}\n"
                     f".manufacturer: {port.manufacturer}\n"
                     f".description: {port.description}\n"
                     f".product: {port.product}\n")
            if port.manufacturer == 'FTDI':
                found_ports.append(port.device)
            return len(found_ports), found_ports
        return 0, None


class OpenSerialState(State):
    def process(self):
        try:
            self.FSM_system._serial = serial.Serial(self.FSM_system._serial_port, self.FSM_system._baudrate)
            self.updateGraphics('completed')
            return EnterDevModeState(self.FSM_system)
        except Exception as e:
            log.error(f"OpenSerialState exception: {e}")
            return self
    def updateGraphics(self, msg):
        if msg == 'completed':
            self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.connecting_indicator,
                                                                     fill='green')
            self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.connecting_indicator_text,
                                                                     text=f'{msg}')
        else:
            self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.connecting_indicator,
                                                                     fill='red')
            self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.connecting_indicator_text,
                                                                     text=f'{msg}')



class ScanState(State):
    def process(self):
        ret = False
        self.FSM_system.traces['scan'] = None
        if self.FSM_system.send_and_receive_serial('scan1'):
            # time.sleep(1)
            ret, response = self.FSM_system.send_and_receive_serial(f'get_scan', return_response=True)

        if ret:
            valid, data = checkAndDecodeTrace(response['payload'])
            if valid:
                self.FSM_system.traces['scan'] = data
                self.FSM_system.view_traces['scan'] = self.FSM_system.processTraceForViewing(data)
                self.is_finished = True
        return self


class GetCalibrationTracesState(State):
    def process(self):
        cal_traces = {'profile': False,
                      'grey': False,
                      'dark': False}
        # TODO maybe have a counter for failed number of tries etc move cal_traces to self.
        step_indicator = 4
        for trace in cal_traces:
            ret, response = self.FSM_system.send_and_receive_serial(f'get_{trace}', return_response=True)
            if ret:
                valid, data = checkAndDecodeTrace(response['payload'])
                if valid:
                    self.FSM_system.traces[trace] = data
                    self.FSM_system.view_traces[trace] = self.FSM_system.processTraceForViewing(data)
                    cal_traces[trace] = True
                    step_indicator += 1
                    self.updateGraphics(step_indicator)

                else:
                    log.error(f"Did not get a valid trace for get_{trace}")

        for trace, status in cal_traces.items():
            if status == False:
                return self
        self.is_finished = True

        return FullyInitWaitingState(self.FSM_system)

    def updateGraphics(self, num):
        self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.setup_indicator,
                                                                 fill='white')
        self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.setup_indicator_text,
                                                                 text=f'{num} / {self.FSM_system._init_total_steps}')


class FullyInitWaitingState(State):
    def process(self):
        # TODO add final check here?
        self.updateGraphics('completed')
        self.FSM_system.main_window.setActionButtons('normal')
        self.is_finished = True
        self.FSM_system.initialized = True
        self.FSM_system.reconnecting = False
        if self.FSM_system.main_window.reconnecting_window is not None:
            self.FSM_system.main_window.reconnecting_window.close()

        return self

    def updateGraphics(self, msg):
        if msg == 'completed':
            self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.setup_indicator,
                                                                     fill='green')
            self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.setup_indicator_text,
                                                                     text=f'{msg}')
        else:
            self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.setup_indicator,
                                                                     fill='red')
            self.FSM_system.main_window.connection_canvas.itemconfig(self.FSM_system.main_window.setup_indicator_text,
                                                                     text=f'{msg}')


def checkAndDecodeTrace(data):
    try:
        decoded = decode_input(data[0:-5], 1846)
        if len(decoded) == 923:
            return True, decoded
        else:
            return False, None
    except Exception as e:
        log.error(f"Exception in checkAndDecodeTrace: {e}")
        return False, None

def checkAndDecodeInstrumentData(data):
    try:
        decoded = decode_input(data[0:-5], 96)
        if len(decoded) == 48 and 100 < data[32] < 1000:
            return True, decoded
        else:
            return False, None
    except Exception as e:
        log.error(f"Exception in checkAndDecodeInstrumentData: {e}")
        return False, None

def decode_input(encoded_data, length):
    from ctypes import c_uint8
    def b(num):
        return c_uint8(num).value

    currByte = 0
    decoded_data = []
    decodeBitIndex = 0

    for i in range(0, length * 8):
        inByteIndex = int(i / 7)
        inBitIndex = int(6 - i % 7)
        decodeByteIndex = int(i / 8)
        decodeBitIndex = int(7 - i % 8)

        currChar = (encoded_data[inByteIndex])

        if ((b(currChar) & b(1 << inBitIndex)) > 0):
            currByte = (b(currByte) | b(1 << decodeBitIndex))

        if (decodeBitIndex == 0):
            # Data is encoded in two 8bit parts per pixel value. Even values are multiplied by 255.
            if decodeByteIndex % 2 > 0:
                currByte *= 256
            decoded_data.append(currByte)
            currByte = 0

    if (decodeBitIndex != 0):
        decoded_data.append(currByte)

    # Combine every 2 consecutive values into single value (upper 8 and lower 8 bit parts of a 16bit int).
    decoded_data = [a + b for a, b in zip(decoded_data[::2], decoded_data[1::2])]
    return decoded_data
