import tkinter as tk
import logging
import sys
from helpers import TGS_gui
from helpers import TGS_FSM
import os.path

DEBUG = False
if DEBUG:
    import cProfile
    import pstats
    import io

if getattr(sys, 'frozen', False):
    CWD = os.path.dirname(os.path.abspath(sys.executable))
else:
    CWD = os.path.dirname(os.path.abspath(__file__))

logs_folder = os.path.join(CWD, 'logs')
os.makedirs(logs_folder, exist_ok=True)
logfile_dir = os.path.join(logs_folder, 'logfile.log')

def main():
    global system
    log.info("main() started.")
    root = tk.Tk()
    root.geometry("600x350")
    app = TGS_gui.LauncherWindow(root, system)
    root.mainloop()
    log.info("main() fnished.")

if __name__ == '__main__':
    logging.basicConfig(
        filename=logfile_dir,
        #stream=sys.stderr,
        level=logging.ERROR,  # logging.INFO
        format="[%(asctime)s] %(threadName)s:%(message)s")
    log = logging.getLogger(__name__)
    log.info("\n<Log started>")

    if DEBUG:
        pr = cProfile.Profile()
        pr.enable()

    system = TGS_FSM.FSM(CWD)
    main()

    log.debug("() finished.")
    log.info("<Program end>")

    if DEBUG:
        pr.disable()
        s = io.StringIO()
        sortby = 'cumulative'
        ps = pstats.Stats(pr, stream=s).sort_stats(sortby)
        ps.print_stats()
        print(s.getvalue())


