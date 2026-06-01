# main.py
print("Spouštím hlavní aplikaci...")

try:
    # Importujeme soubor srazkomer.py a spustíme jeho hlavní funkci
    import rain_sensor_esp32_c3 as code

    code.run()
except Exception as e:
    print("Chyba při běhu aplikace:", e)