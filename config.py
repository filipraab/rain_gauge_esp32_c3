"""
Konfigurace srážkoměru - tento soubor lze nahrát samostatně bez přehrávání hlavního skriptu.
"""

WIFI_NETWORKS = [
    {"ssid": "SSID1", "password": "pass1"},
    {"ssid": "SSID2", "password": "pass2"},
]

API_URL = "http://192.168.28.53:2828/srazka"
CALIBRATION_MM = 0.2794

# LED pin (U C3 SuperMini bývá vestavěná modrá LED na GPIO8)
LED_PIN = 8

# Deep sleep timeout (15 minut)
SLEEP_MS = 15 * 60 * 1000

# Kolik překlopení akumulovat před odesláním
BATCH_SIZE = 10

