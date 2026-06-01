import machine
import time
import sys

# Záchranný pin - GPIO3 (BOOT tlačítko na ESP32-C3 SuperMini)
SAFE_MODE_PIN = 3

safe_pin = machine.Pin(SAFE_MODE_PIN, machine.Pin.IN, machine.Pin.PULL_UP)

print("Bootování ESP... Kontrola Safe Mode.")
time.sleep_ms(100)  # Krátká pauza na ustálení napětí

if safe_pin.value() == 0:
    print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
    print("SAFE MODE AKTIVOVÁN! GPIO{} je LOW.".format(SAFE_MODE_PIN))
    print("Spouštění main.py bylo zrušeno.")
    print("Nyní můžeš bezpečně editovat soubory přes REPL.")
    print("!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!")
    sys.exit()
else:
    print("Safe Mode neaktivní. Pokračuji na main.py...")


# This file is executed on every boot (including wake-boot from deepsleep)
#import esp
#esp.osdebug(None)
#import webrepl
#webrepl.start()