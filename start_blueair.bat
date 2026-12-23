@echo off
setlocal EnableExtensions
set "ERRORLEVEL="
set "ROOT=%~dp0"
pushd "%ROOT%" || exit /b 1

set "VENV_PY=%ROOT%.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo Creating Blue Air virtual environment in "%ROOT%.venv"...
    where uv >nul 2>&1
    if not errorlevel 1 (
        uv venv .venv || (popd & exit /b 1)
        uv pip install --python "%VENV_PY%" -e ".[dev,voice]" || (popd & exit /b 1)
    ) else (
        python -m venv .venv || (popd & exit /b 1)
        "%VENV_PY%" -m pip install --disable-pip-version-check -e ".[dev,voice]" || (popd & exit /b 1)
    )
)

where uv >nul 2>&1
if not errorlevel 1 (
    uv pip install --python "%VENV_PY%" -e ".[dev,voice]" || (popd & exit /b 1)
) else (
    "%VENV_PY%" -m pip install --disable-pip-version-check -e ".[dev,voice]" || (popd & exit /b 1)
)

"%VENV_PY%" -m blueair.cli ui %*
set "CODE=%errorlevel%"
popd
exit /b %CODE%
