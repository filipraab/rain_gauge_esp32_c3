# 🌧️ IoT Srážkoměr s ESP32-C3 SuperMini (v0.5)

Tento projekt představuje ultra-úsporný autonomní srážkoměr postavený na mikrokontroléru **ESP32-C3 SuperMini** a firmwaru v **MicroPythonu**. Zařízení je navrženo pro dlouhodobý bateriový provoz s využitím hlubokého spánku (`Deep Sleep`) a odesíláním dat na lokální API server.

---

## 🔌 Hardwarové zapojení & Schémata

### 1. Zapojení srážkoměru (GPIO1 + Pull-Up)
Srážkoměr funguje na principu jazýčkového kontaktu (reed switch), který sepne při každém překlopení člunku. Protože je pin **GPIO1** nastaven tak, aby budil ESP při přechodu do stavu `LOW`, je nutné zajistit stabilní `HIGH` úroveň pomocí externího pull-up rezistoru.

```
                  +3.3V
                    │
                   [R]  10kΩ (Externí Pull-Up)
                    │
 GPIO1 ─────────────┴───────〇 Srážkoměr (Jazýčkový kontakt)
                            〇
                            │
                           GND
```
*Poznámka: Kód obsahuje 100ms softwarovou pauzu (`time.sleep_ms(100)`) hned po probuzení, která spolehlivě odfiltruje mechanické zákmity kontaktu (debounce).*

### 2. Lineární stabilizátor (Napájení z baterie)
Pro napájení z Li-Ion / LiFePO4 baterie nebo externího zdroje s vyšším napětím je použit úsporný lineární stabilizátor s nízkým vlastním odběrem (LDO).

**Zapojení nožiček (Pinout LDO):**
```
     ┌──────────────┐
     │   [ LDO ]    │
     │  STABILIZÁTOR│
     └──────────────┘
       │    │    │
      GND  VOUT  VIN
       │    │    │
       │    │    └─► Vstupní napětí (Baterie +)
       │    └──────► Výstup +3.3V (VCC pro ESP32-C3)
       └───────────► Společná zem (GND)
```

---

## 🚀 Hlavní vlastnosti a optimalizace firmwaru

* **Pokročilý Deep Sleep management:** Zařízení většinu času spí. Probouzí se buď impulsem překlopení člunku (GPIO), nebo časovačem.
* **Stavový automat deště:** Rozlišuje stav klidu (`STATE_IDLE`) a stav deště (`STATE_RAINING`). Při první kapce okamžitě posílá signál "start", při trvalém dešti akumuluje data do dávek (`BATCH_SIZE`), a po skončení deště (vypršení časovače) odešle zbytek a přejde do klidu.
* **Statická IP v RTC paměti:** Při prvním startu (DHCP) si ESP uloží síťová data a IP adresu do RTC paměti (která přežije deep sleep). Každé další připojení během deště tak trvá **méně než 1 sekundu**, což dramaticky šetří baterii.
* **Safe Mode:** Ochranný mechanismus při startu. Podržením tlačítka BOOT (GPIO3) lze přerušit spuštění hlavní smyčky a bezpečně editovat soubory přes REPL, pokud by se kód zacyklil.
* **Asynchronní indikace:** Integrovaná LED blikne při probuzení, ale zhasíná pomocí hardwarového časovače, takže neblokuje provádění kódu.

---

## 📂 Struktura a popis kódu

Projekt je rozdělen do 4 logických souborů, což umožňuje snadnou konfiguraci bez nutnosti zasahovat do hlavní logiky.

### 1. `boot.py` (Záchranná brzda / Safe Mode)
Spouští se jako úplně první po každém startu (i po probuzení z hlubokého spánku).
* Kontroluje stav **GPIO3** (tlačítko BOOT na desce SuperMini).
* Pokud je tlačítko při startu stisknuté (`LOW`), aktivuje se **SAFE MODE**, ukončí se vykonávání skriptů pomocí `sys.exit()` a uživatel získá přístup k REPL. Tím se předchází "bricknutí" zacyklením v Deep Sleepu.

### 2. `config.py` (Uživatelské nastavení)
Obsahuje veškeré proměnné specifické pro tvé prostředí. Tento soubor lze upravovat samostatně.
* `WIFI_NETWORKS`: Seznam dostupných Wi-Fi sítí (SSID a hesla) pro automatické skenování.
* `API_URL`: Cílový endpoint pro odesílání srážek (formát `GET` požadavku s parametry).
* `CALIBRATION_MM`: Objem srážek na jedno překlopení člunku (např. `0.2794 mm`).
* `LED_PIN`: Pin vestavěné LED diody (GPIO8 pro C3 SuperMini).
* `SLEEP_MS`: Časový limit (např. 15 minut). Pokud během této doby nepřijde další kapka, déšť je považován za ukončený.
* `BATCH_SIZE`: Počet překlopení, která se akumulují v paměti předtím, než se hromadně odešlou.

### 3. `main.py` (Spouštěč)
Jednoduchý wrapper chráněný blokem `try/except`. Jeho jediným úkolem je bezpečně naimportovat hlavní modul srážkoměru a spustit funkci `run()`. Pokud kód havaruje, vypíše chybu do konzole a nezasekne mikrokontrolér.

### 4. `rain_sensor_esp32_c3.py` (Hlavní logika)
Jádro celého systému, které řídí stavový automat a úsporné režimy.
* **Struktura RTC paměti:** Pomocí modulu `struct` definuje přesný binární layout v RTC paměti pro bezpečné uchování počtu překlopení (`tip_count`), stavu deště (`state`) a kompletní síťové konfigurace včetně statické IP, masky a brány.
* **Síťový management:** Obsahuje dvě funkce pro Wi-Fi. `wifi_connect_scan()` pro plný scan při tvrdém startu a `wifi_connect_direct()`, která okamžitě aplikuje uloženou IP a připojí se k AP v řádu stovek milisekund.
* **Hlavní stavový automat (`run()`):** Rozpozná příčinu probuzení (`machine.wake_reason()`):
    * **Tvrdý reset / Zapnutí:** Spustí `handle_power_on()`, naskenuje síť, uloží IP do RTC a usne na neurčito (čeká na GPIO).
    * **Probuzení impulsem (GPIO1):** Pokud byl stav `IDLE`, spouští `handle_first_drop()` (pošle typ *start*). Pokud už pršelo, spouští `handle_rain_tip()`, inkrementuje počítadlo a při dosažení `BATCH_SIZE` odešle data (typ *batch*). Následně usíná s časovačem na `SLEEP_MS`.
    * **Probuzení časovačem (Timer):** Znamená, že po dobu `SLEEP_MS` nepřišel žádný impuls. Spustí se `handle_timer_wake()`, odešle se případný zbytek srážek (typ *end*) a systém přechází zpět do režimu spánku na neurčito.

---

## 📊 Formát API požadavků

Data jsou odesílána jako HTTP GET požadavky na adresu definovanou v `config.py`. Skript rozlišuje tři typy zpráv:

1.  **Start deště:** `{API_URL}?hodnota_mm=0.2794&typ=start` (Odesílá se okamžitě při první kapce).
2.  **Průběžná dávka:** `{API_URL}?hodnota_mm=2.7940&typ=batch` (Odesílá se po akumulaci `BATCH_SIZE` tipů).
3.  **Konec deště:** `{API_URL}?hodnota_mm=0.5588&typ=end` (Odesílá se po vyschnutí/ukončení deště a obsahuje zbývající kapky, které nedosáhly plné dávky).

---

## 🛠️ Jak začít / Instalace

1. Uprav soubor `config.py` a zadej své Wi-Fi údaje a IP adresu tvého serveru.
2. Nahraj všechny 4 soubory (`boot.py`, `config.py`, `main.py`, `rain_sensor_esp32_c3.py`) do kořenového adresáře ESP32-C3 (např. pomocí Thonny, mpremote nebo Ampy).
3. Vytvoř lokální Git repozitář, propoj ho s GitHubem a nahraj kód (příkazy viz úvodní nápověda).
4. Po prvním zapnutí ESP provede úvodní kalibrační sken a usne. Od té doby je srážkoměr připraven v pohotovostním režimu.
