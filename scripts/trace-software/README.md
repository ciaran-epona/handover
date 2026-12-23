# Setup

```
python -m venv .venv

Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip

python -m pip install -r requirements.txt
```

python .\main.py
```

# Updating requirements.txt

```
python -m pip freeze | Select-String -Pattern "^(matplotlib|numpy|openpyxl|pandas|pyserial|pywin32|scipy)=="
```

# Where to find Usage Guide

```
C:\..\The A Team Dropbox\<USERNAME>\Engineering Team\Software\Trace Software\TraceAutoSoftware - CR
```
