import serial
import json
import numpy as np
import pandas as pd
from serial.tools import list_ports
from .SigProc import SignalProcessing

### --- Serial + Decoder --- ###

def find_ftdi_serial_port():
    for port in list_ports.comports():
        if port.manufacturer == 'FTDI':
            return port.device
    raise Exception("FTDI device not found")

def decode_raw_data(encoded_data, length=1846):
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
            if decodeByteIndex % 2 > 0:
                currByte *= 256
            decoded_data.append(currByte)
            currByte = 0

    if (decodeBitIndex != 0):
        decoded_data.append(currByte)

    return [a + b for a, b in zip(decoded_data[::2], decoded_data[1::2])]

def send_and_receive_serial(serial_port, cmd, expected_prefix, payload_length):
    serial_port.reset_input_buffer()
    serial_port.reset_output_buffer()
    serial_port.write((cmd + '\r').encode('raw_unicode_escape'))

    read_buffer = b''
    while True:
        if serial_port.inWaiting() > 0:
            read_buffer += serial_port.read(serial_port.inWaiting())
            text_data, payload_data = decode_raw_message(read_buffer)
            if expected_prefix in text_data:
                return decode_raw_data(payload_data[0:-5], payload_length)
        else:
            continue

def decode_raw_message(data):
    payload_index = -1
    for i in range(len(data)):
        if b'\x02' in data[i:i+1] or b'\x03' in data[i:i+1] or b'\x04' in data[i:i+1]:
            payload_index = i
            break

    if payload_index > 0:
        return data[:payload_index].decode(), data[payload_index:]
    else:
        return data.decode(), None

### --- Main Logic --- ###

def main():
    # Connect
    port = find_ftdi_serial_port()
    ser = serial.Serial(port, 115200)
    print(f"Connected to {port}")

    # Read traces
    profile = send_and_receive_serial(ser, '25,getData,extra,12288,1846', '25,,0,12288,1846', 1846)
    dark = send_and_receive_serial(ser, '25,getData,extra,4096,1846', '25,,0,4096,1846', 1846)
    grey = send_and_receive_serial(ser, '25,getData,extra,20480,1846', '25,,0,20480,1846', 1846)
    ser.write(b'10,setDir,1\r')  # Start scan
    scan = send_and_receive_serial(ser, '10,getData,extra,0,1846', '10,,0,0,1846', 1846)

    # Package as arrays
    signal_arrays = {
        'scan': np.array(scan),
        'profile': np.array(profile),
        'grey': np.array(grey),
        'dark': np.array(dark)
    }

    # ROI config
    assay_config = {
        "ControlRoiConfig": {
            "ScanLocationOffset": 565,
            "ScanWindowSize": 124,
            "BaselineROIOffset": 62,
            "BaselineROIWidth": 13,
            "PeakROIWidth": 13
        },
        "Assays": [
            {
                "RoiConfig": {
                    "ScanLocationOffset": 162,
                    "ScanWindowSize": 100,
                    "BaselineROIOffset": 62,
                    "BaselineROIWidth": 13,
                    "PeakROIWidth": 13
                }
            }
        ]
    }

    reader_settings = {
        'reflectance': 0.18,
        'kz_n': 8,
        'kz_k': 2
    }

    # Process
    processor = SignalProcessing(signal_arrays, reader_settings, assay_config)
    processor.processRawSignal()
    cl_val, tl_val = processor.getSignalValues()

    # Save to Excel
    df = pd.DataFrame([{'Control Line': cl_val, 'Test Line': tl_val}])
    df.to_excel('serial_trace_result.xlsx', index=False)
    print("Results saved to serial_trace_result.xlsx")

    ser.close()

if __name__ == '__main__':
    main()
