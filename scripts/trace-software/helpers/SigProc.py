import numpy as np


class SignalProcessing:
    def __init__(self, signal_arrays, reader_settings, assay_config):
        self.signal_arrays = self.lists_to_arrays(signal_arrays)
        self.reader_settings = reader_settings
        self.assay_config = assay_config
        self.CL = {}
        self.TLs = []
        self.filtered_array = None

    def lists_to_arrays(self, input_dict):
        return {key: np.array(value) for key, value in input_dict.items()}

    def processRawSignal(self):
        try:
            scaled_array = self.scaleSignal()
            self.filtered_array = self.filterSignal(scaled_array)
            return self.filtered_array
        except Exception as e:
            print(e)
            return None

    def getSignalValues(self):
        try:
            self.findPeaks(self.filtered_array)

            self.CL['signal_value'] = self.getSignalValue(self.filtered_array, self.CL)

            for i in range(len(self.TLs)):
                self.TLs[i]['signal_value'] = self.getSignalValue(self.filtered_array, self.TLs[i])

            return self.CL['signal_value'], self.TLs[0]['signal_value']
        except Exception as e:
            print(e)
            return -1, -1

    def scaleSignal(self):
        grey_sub_profile = self.signal_arrays['grey'] - self.signal_arrays['profile']
        grey_sub_profile[:] = [1 if x == 0 else x for x in grey_sub_profile]

        # NOTE: firmware clamps this value to [-1, 1] before continuing
        # (SignalAnalysis523_ProcessSignalArray). This Python port did not.
        # An unclamped outlier pixel can sit inside a filter window and bias
        # everything near it. Clamping here to match firmware behavior.
        scaled = ((self.signal_arrays['scan'] - self.signal_arrays['profile']) / grey_sub_profile) * (
                    1 - self.reader_settings['reflectance'])
        return np.clip(scaled, -1.0, 1.0)

    def filterSignal(self, array):
        return kz_filter(array, self.reader_settings['kz_n'], self.reader_settings['kz_k'])

    def findPeaks(self, array):
        """
        Locates CL and each TL peak. In addition to peak_loc, this now records
        scan_window_start / scan_window_end -- the full range that was searched
        to find the peak. If peak_loc lands at or near either edge of that
        window, the true peak may be getting clipped (see GUI overlay).
        """
        peak_method = self.reader_settings.get('peak_method', 'argmax')

        self.CL['window_size'] = self.assay_config['ControlRoiConfig']['ScanWindowSize']
        cl_offset = self.assay_config['ControlRoiConfig']['ScanLocationOffset']
        # Firmware (SignalAnalysis523_GetPeakROI) centers the window on
        # ScanLocationOffset: scanStartPixel = offset - width/2. Matched here
        # -- this was previously treating the offset as the window START.
        cl_scan_start = cl_offset - (self.CL['window_size'] / 2)
        self.CL['scan_window_start'] = int(cl_scan_start)
        self.CL['scan_window_end'] = int(cl_scan_start + self.CL['window_size'])
        self.CL['peak_loc'] = get_idx_of_max(array, cl_scan_start, self.CL['window_size'], method=peak_method)
        self.CL['baseline_offset'] = self.assay_config['ControlRoiConfig']['BaselineROIOffset']
        self.CL['baseline_width'] = self.assay_config['ControlRoiConfig']['BaselineROIWidth']
        self.CL['peak_width'] = self.assay_config['ControlRoiConfig']['PeakROIWidth']
        self.CL['name'] = 'CL'

        self.TLs = []
        # Firmware (SignalAnalysis523_AnalyzeArray) chains startPixel from
        # whichever line was found immediately before it: CL -> TL1 -> TL2 ...
        # not always anchored back to CL. Matched here -- this was previously
        # anchoring every TL to self.CL['peak_loc'] unconditionally.
        previous_peak_loc = self.CL['peak_loc']
        for assay in self.assay_config['Assays']:
            TL = {}
            TL['name'] = assay.get('Name', 'TL')
            TL['window_size'] = assay['RoiConfig']['ScanWindowSize']
            window_start = previous_peak_loc + assay['RoiConfig']['ScanLocationOffset'] - (TL['window_size'] / 2)
            TL['scan_window_start'] = int(window_start)
            TL['scan_window_end'] = int(window_start + TL['window_size'])
            TL['peak_loc'] = get_idx_of_max(array, window_start, TL['window_size'], method=peak_method)
            TL['baseline_offset'] = assay['RoiConfig']['BaselineROIOffset']
            TL['baseline_width'] = assay['RoiConfig']['BaselineROIWidth']
            TL['peak_width'] = assay['RoiConfig']['PeakROIWidth']
            self.TLs.append(TL)
            previous_peak_loc = TL['peak_loc']

        return

    def getSignalValue(self, array, line):
        loc = line['peak_loc']
        width = line['peak_width']
        baseline_offset = line['baseline_offset']
        baseline_width = line['baseline_width']

        line_region, line_start, line_end = get_ROI(array, loc, width)
        line['peak_roi_start'], line['peak_roi_end'] = line_start, line_end
        line['peak_value'] = np.average(line_region)

        BL1_region, BL1_start, BL1_end = get_ROI(array, loc - baseline_offset, baseline_width)
        line['bl1_roi_start'], line['bl1_roi_end'] = BL1_start, BL1_end
        BL1_ROI_value = np.average(BL1_region)
        line['bl1_value'] = BL1_ROI_value

        BL2_region, BL2_start, BL2_end = get_ROI(array, loc + baseline_offset, baseline_width)
        line['bl2_roi_start'], line['bl2_roi_end'] = BL2_start, BL2_end
        BL2_ROI_value = np.average(BL2_region)
        line['bl2_value'] = BL2_ROI_value

        BL_val = (BL1_ROI_value + BL2_ROI_value) / 2
        line['baseline_value'] = BL_val
        line['signal_value'] = line['peak_value'] - BL_val

        # Flag if the found peak sits right at (or past) the edge of the
        # window it was searched in -- strong indicator of clipping.
        margin = 2  # pixels of tolerance before flagging
        line['peak_clipped'] = (
            loc <= line.get('scan_window_start', loc) + margin or
            loc >= line.get('scan_window_end', loc) - margin
        )

        return line['signal_value']

    def get_roi_markers(self):
        """
        Convenience for the GUI: returns a flat list of dicts, one per line
        (CL + each TL), each with all the boundary info needed to draw
        shaded spans / vertical markers on the trace plot.
        """
        markers = []
        for line in [self.CL] + self.TLs:
            if 'peak_roi_start' not in line:
                continue
            markers.append(dict(line))
        return markers


def get_idx_of_max(array, start, size, method='argmax'):
    start = int(start)
    size = int(size)
    window = array[start:start + size]

    if len(window) == 0:
        return start

    if method == 'centroid':
        # Weighted-average (center-of-mass) location instead of a hard
        # single-pixel argmax. Less sensitive to small physical shifts of
        # the strip and to single-pixel noise picking a different "winner"
        # run to run. Only makes sense on positive-going data, so shift up
        # if the window contains negative values.
        w = window - np.min(window)
        if np.sum(w) == 0:
            return int(np.argmax(window)) + start
        idx = np.sum(np.arange(len(w)) * w) / np.sum(w)
        return int(round(idx)) + start

    return int(np.argmax(window)) + start


def get_ROI(array, loc, size):
    start = int(loc - size / 2) + 1
    end = int(loc + size / 2)
    return array[start:end], start, end


def kz_filter(a, n, k):
    a_filtered = a

    # NOTE: range(1, n) runs n-1 times, not n. Firmware's
    # SignalAnalysis523_KZFilter runs its rolling average exactly
    # KZ_NUM_ITERATIONS times. Fixed to range(0, n) so kz_n=8 means 8 passes.
    for x in range(0, n):
        a_filtered = moving_average(a_filtered, k)

    return a_filtered


def moving_average(a, n):
    # a is input array
    # n is size of moving average window

    alength = len(a)
    a = np.array(a)  # cast as numpy array
    b = []

    # iterate through whole array
    for x in range(0, alength):
        # handle case for x<window size for moving average
        if x < n:
            # NOTE: this used to be `val = a[1]` -- a fixed index, not a[x].
            # That wrote a constant value into the first n samples on every
            # filter pass, which np.roll() below then wraps around to the
            # TAIL of the array (circular shift), potentially corrupting
            # your actual ROI region. Pass the raw sample through instead,
            # matching the firmware's edge-replication intent.
            val = a[x]

        # else, perform standard moving average
        else:
            window = np.cumsum(a[x - n:x])
            val = window[-1] / n

        b.append(val)

    b = np.roll(b, int(-n / 2))  # re-index so it aligns w/ old array/ looks nice in plots

    return list(b)