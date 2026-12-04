import os

# Chroma sends anonymous usage data by default; this app should not.
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
