Set-Location $PSScriptRoot
python -m venv .venv
if ($LASTEXITCODE -ne 0) { throw "Cannot create Python virtual environment" }
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Cannot install dependencies" }
& .\.venv\Scripts\python.exe app.py
