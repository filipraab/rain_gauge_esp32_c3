"""
Srážkoměr optimalizovaný pro ESP32-C3 (revize v0.5) s funkčním Deep Sleepem.
Využívá metodu esp32.wake_on_gpio na pinu GPIO1 a rychlé statické Wi-Fi připojení.
"""

import time
import machine
import struct
import network
import urequests
import esp32
from config import WIFI_NETWORKS, API_URL, CALIBRATION_MM, LED_PIN, SLEEP_MS, BATCH_SIZE

# ============================================================
# KONFIGURACE (hardwired - nemění se)
# ============================================================

# Pin srážkoměru (Pro C3 zvolen tvůj ověřený GPIO1)
RAIN_PIN = 1



# ============================================================
# RTC MEMORY LAYOUT (Upraveno pro uložení IP konfigurace)
# ============================================================
# bytes 0-1:   MAGIC (uint16) = 0xDE57
# bytes 2-5:   tip_count (uint32)
# bytes 6-9:   state (uint32)
# bytes 10-41: wifi_ssid (32 bytes)
# bytes 42-105: wifi_pass (64 bytes)
# bytes 106-121: ip_addr (16 bytes, null-padded řetězec)
# bytes 122-137: ip_mask (16 bytes, null-padded řetězec)
# bytes 138-153: ip_gate (16 bytes, null-padded řetězec)
# bytes 154-169: ip_dns  (16 bytes, null-padded řetězec)

MAGIC = 0xDE57
RTC_FORMAT = '<HII32s64s16s16s16s16s'
RTC_SIZE = struct.calcsize(RTC_FORMAT)

STATE_IDLE = 0
STATE_RAINING = 1

rtc = machine.RTC()


def rtc_read():
    try:
        data = rtc.memory()
        if len(data) >= RTC_SIZE:
            unpacked = struct.unpack(RTC_FORMAT, data[:RTC_SIZE])
            magic = unpacked[0]
            tip_count = unpacked[1]
            state = unpacked[2]

            if magic == MAGIC:
                ssid = unpacked[3].rstrip(b'\x00').decode()
                pwd = unpacked[4].rstrip(b'\x00').decode()
                ip = unpacked[5].rstrip(b'\x00').decode()
                mask = unpacked[6].rstrip(b'\x00').decode()
                gate = unpacked[7].rstrip(b'\x00').decode()
                dns = unpacked[8].rstrip(b'\x00').decode()
                return True, tip_count, state, ssid, pwd, (ip, mask, gate, dns)
    except:
        pass
    return False, 0, STATE_IDLE, "", "", ("0.0.0.0", "255.255.255.0", "0.0.0.0", "0.0.0.0")


def rtc_write(tip_count, state, wifi_ssid="", wifi_pass="", ip_cfg=None):
    if ip_cfg is None:
        ip_cfg = ("0.0.0.0", "255.255.255.0", "0.0.0.0", "0.0.0.0")

    ssid_b = wifi_ssid.encode() + b'\x00' * (32 - len(wifi_ssid.encode()))
    pass_b = wifi_pass.encode() + b'\x00' * (64 - len(wifi_pass.encode()))
    ip_b = ip_cfg[0].encode() + b'\x00' * (16 - len(ip_cfg[0].encode()))
    mask_b = ip_cfg[1].encode() + b'\x00' * (16 - len(ip_cfg[1].encode()))
    gate_b = ip_cfg[2].encode() + b'\x00' * (16 - len(ip_cfg[2].encode()))
    dns_b = ip_cfg[3].encode() + b'\x00' * (16 - len(ip_cfg[3].encode()))

    data = struct.pack(RTC_FORMAT, MAGIC, tip_count, state, ssid_b[:32], pass_b[:64], ip_b[:16], mask_b[:16], gate_b[:16], dns_b[:16])
    rtc.memory(data)


def rtc_clear():
    rtc.memory(b'')


# ============================================================
# LED OVLÁDÁNÍ (auto-off po 0.5s bez aktivního čekání)
# ============================================================
_led_timer = machine.Timer(0)


def _led_off_callback(t):
    if LED_PIN is not None:
        machine.Pin(LED_PIN, machine.Pin.OUT).value(1)


def led_on():
    """Rozsvítí LED na max 0.5s - timer ji automaticky zhasne."""
    if LED_PIN is not None:
        machine.Pin(LED_PIN, machine.Pin.OUT).value(0)
        _led_timer.init(mode=machine.Timer.ONE_SHOT, period=500, callback=_led_off_callback)


def led_off():
    if LED_PIN is not None:
        _led_timer.deinit()
        machine.Pin(LED_PIN, machine.Pin.OUT).value(1)


# ============================================================
# WIFI OVLÁDÁNÍ (S podporou statické IP)
# ============================================================
def wifi_connect_scan():
    """Používá se pouze při hard startu. Získá konfiguraci z DHCP."""
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if wlan.isconnected():
        return True, wlan.config('ssid'), "", wlan.ifconfig()

    print("Skenuji Wi-Fi...")
    try:
        available = wlan.scan()
        available_ssids = [s[0].decode() for s in available]
    except Exception as e:
        print("Scan error:", e)
        available_ssids = []

    for net in WIFI_NETWORKS:
        ssid = net["ssid"]
        password = net["password"]
        if available_ssids and ssid not in available_ssids:
            continue

        print("Připojuji k '{}'...".format(ssid))
        wlan.connect(ssid, password)
        t0 = time.ticks_ms()
        while not wlan.isconnected():
            if time.ticks_diff(time.ticks_ms(), t0) > 10000:
                wlan.disconnect()
                break
            machine.idle()

        if wlan.isconnected():
            ip_info = wlan.ifconfig()
            print("WiFi OK (DHCP):", ip_info[0])
            return True, ssid, password, ip_info
    return False, "", "", None


def wifi_connect_direct(ssid, password, ip_cfg):
    """Rychlé připojení s natvrdo nastavenou statickou IP adresou."""
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if wlan.isconnected():
        return True

    if ip_cfg and ip_cfg[0] != "0.0.0.0":
        print("Aplikuji statickou IP z paměti:", ip_cfg[0])
        wlan.ifconfig(ip_cfg)

    print("Rychlé připojení k '{}'...".format(ssid))
    wlan.connect(ssid, password)
    t0 = time.ticks_ms()
    while not wlan.isconnected():
        if time.ticks_diff(time.ticks_ms(), t0) > 6000:
            print("Rychlé připojení selhalo.")
            wlan.disconnect()
            return False
        machine.idle()

    print("WiFi rychlé OK:", wlan.ifconfig()[0])
    return True


def wifi_disconnect():
    try:
        wlan = network.WLAN(network.STA_IF)
        if wlan.isconnected():
            wlan.disconnect()
        wlan.active(False)
    except:
        pass


# ============================================================
# API ODESÍLÁNÍ
# ============================================================
def send_to_api(value_mm, msg_type="batch"):
    url = "{}?hodnota_mm={:.4f}&typ={}".format(API_URL, value_mm, msg_type)
    print("-> API: {:.4f} mm ({})".format(value_mm, msg_type))
    try:
        r = urequests.get(url)
        ok = r.status_code == 200
        r.close()
        return ok
    except Exception as e:
        print("API error:", e)
        return False


# ============================================================
# OVLÁDÁNÍ SPÁNKU PRO ESP32-C3
# ============================================================
def setup_pin_wake():
    wake_pin = machine.Pin(RAIN_PIN, machine.Pin.IN, machine.Pin.PULL_UP, hold=True)
    esp32.wake_on_gpio((wake_pin,), esp32.WAKEUP_ALL_LOW)


def deep_sleep_with_timer(ms):
    setup_pin_wake()
    print("Deep sleep {}s (timer + pin)".format(ms // 1000))
    machine.deepsleep(ms)


def deep_sleep_indefinite():
    setup_pin_wake()
    print("Deep sleep na neurčito (pouze pin)")
    machine.deepsleep()


# ============================================================
# WIFI CONNECT HELPER
# ============================================================
def wifi_connect(saved_ssid, saved_pass, saved_ip_cfg):
    """Připojí Wi-Fi - rychle pokud máme uložené údaje, jinak scan."""
    if saved_ssid:
        return wifi_connect_direct(saved_ssid, saved_pass, saved_ip_cfg)
    else:
        ok, _, _, _ = wifi_connect_scan()
        return ok


def wifi_connect_with_save(saved_ssid, saved_pass, saved_ip_cfg):
    """Připojí Wi-Fi a vrátí aktualizované údaje (pro první kapku/scan)."""
    if saved_ssid:
        ok = wifi_connect_direct(saved_ssid, saved_pass, saved_ip_cfg)
        return ok, saved_ssid, saved_pass, saved_ip_cfg
    else:
        ok, ssid, pwd, ip_info = wifi_connect_scan()
        return ok, ssid, pwd, ip_info


# ============================================================
# LOGICKÉ BLOKY HLAVNÍ PROCEDURY
# ============================================================
def handle_power_on():
    """Zpracování prvního spuštění (power-on / hard reset)."""
    print(">>> Inicializace (power-on / reset)")
    ok, ssid, password, ip_info = wifi_connect_scan()
    wifi_disconnect()

    if ok:
        if not password:
            for net in WIFI_NETWORKS:
                if net["ssid"] == ssid:
                    password = net["password"]
                    break
        print("WiFi a síťová konfigurace uložena.")
        rtc_write(0, STATE_IDLE, ssid, password, ip_info)
    else:
        print("WiFi nenalezena při inicializaci")
        rtc_clear()

    print("Čekám na první kapku...")
    led_off()
    deep_sleep_indefinite()


def handle_first_drop(saved_ssid, saved_pass, saved_ip_cfg):
    """Zpracování první kapky (přechod IDLE → RAINING)."""
    print(">>> PRVNÍ KAPKA - začátek deště!")
    ok, saved_ssid, saved_pass, saved_ip_cfg = wifi_connect_with_save(
        saved_ssid, saved_pass, saved_ip_cfg
    )
    if ok:
        send_to_api(CALIBRATION_MM, "start")
    wifi_disconnect()

    rtc_write(0, STATE_RAINING, saved_ssid, saved_pass, saved_ip_cfg)
    led_off()
    deep_sleep_with_timer(SLEEP_MS)


def handle_rain_tip(tip_count, saved_ssid, saved_pass, saved_ip_cfg):
    """Zpracování dalšího překlopení během deště."""
    tip_count += 1
    print(">>> Překlopení #{} (déšť pokračuje)".format(tip_count))

    if tip_count >= BATCH_SIZE:
        rain_mm = tip_count * CALIBRATION_MM
        print("Batch plný ({} tipů = {:.4f} mm)".format(tip_count, rain_mm))

        ok = wifi_connect(saved_ssid, saved_pass, saved_ip_cfg)
        if ok:
            send_to_api(rain_mm, "batch")
        wifi_disconnect()

        rtc_write(0, STATE_RAINING, saved_ssid, saved_pass, saved_ip_cfg)
    else:
        rtc_write(tip_count, STATE_RAINING, saved_ssid, saved_pass, saved_ip_cfg)

    led_off()
    deep_sleep_with_timer(SLEEP_MS)


def handle_timer_wake(tip_count, saved_ssid, saved_pass, saved_ip_cfg):
    """Zpracování timer wake - déšť skončil."""
    print(">>> Timer wake - déšť skončil. (tips={})".format(tip_count))

    if tip_count > 0:
        rain_mm = tip_count * CALIBRATION_MM
        print("Odesílám zbylá data: {:.4f} mm".format(rain_mm))

        ok = wifi_connect(saved_ssid, saved_pass, saved_ip_cfg)
        if ok:
            send_to_api(rain_mm, "end")
        wifi_disconnect()
    else:
        print("Časovač vypršel, ale paměť je čistá.")

    rtc_write(0, STATE_IDLE, saved_ssid, saved_pass, saved_ip_cfg)
    print("Čekám na další déšť...")
    led_off()
    deep_sleep_indefinite()


# ============================================================
# HLAVNÍ LOGIKA
# ============================================================
def run():
    time.sleep_ms(100)  # Pauza na odeznění zákmitů kontaktu
    led_on()


    reset_cause = machine.reset_cause()
    print("\n=== BOOT === reset_cause: {}".format(reset_cause))

    valid, tip_count, state, saved_ssid, saved_pass, saved_ip_cfg = rtc_read()
    print("RTC: valid={} tips={} state={} ssid='{}' ip='{}'".format(
        valid, tip_count, state, saved_ssid, saved_ip_cfg[0]))

    # Power-on / hard reset
    if reset_cause != machine.DEEPSLEEP_RESET:
        handle_power_on()
        return

    # Deep sleep wake - rozlišení příčiny
    wake_trigger = machine.wake_reason()

    if wake_trigger == 7:  # ESP_SLEEP_WAKEUP_GPIO (pin)
        print(">>> Probuzeno IMPULSEM (GPIO wakeup) <<<")
        if state == STATE_IDLE:
            handle_first_drop(saved_ssid, saved_pass, saved_ip_cfg)
        else:
            handle_rain_tip(tip_count, saved_ssid, saved_pass, saved_ip_cfg)

    elif wake_trigger == 4:  # ESP_SLEEP_WAKEUP_TIMER
        print(">>> Probuzeno ČASOVAČEM (Timer wakeup) <<<")
        handle_timer_wake(tip_count, saved_ssid, saved_pass, saved_ip_cfg)


if __name__ == "__main__":
    run()