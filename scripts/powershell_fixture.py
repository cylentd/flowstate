"""Interpreter for fixtures executing the remaining PowerShell implementations."""
import os

POWERSHELL = "powershell" if os.name == "nt" else "pwsh"
