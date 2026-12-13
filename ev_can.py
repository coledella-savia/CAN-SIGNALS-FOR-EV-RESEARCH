"""
Cole Della-Savia
Electric Vehicle CAN network prototype
"""

import struct
import time
from pathlib import Path

import can

# ---- Signal database ------
# id: (message, sender, period, has_counter, [(signal, scale, offset, unit)])
# The lower the ID the higher the priority
DB = {
    0x100: ("ENGINE_DATA", "ENGINE", 0.010, True,
            [("EngineSpeed", 0.25, 0, "rpm"), ("Throttle", 0.4, 0, "%")]),
    0x200: ("ABS_DATA", "ABS", 0.020, True,
            [("VehicleSpeed", 0.01, 0, "km/h")]),
    0x300: ("ENGINE_TEMP", "ENGINE", 0.100, False,
            [("CoolantTemp", 1, -40, "degC")]),
    0x400: ("BODY_STATUS", "BODY", 1.000, False,
            [("BatteryVoltage", 0.1, 0, "V")]),
}
# Layout: each signal is a 16-bit little-endian word (bytes 0-1, 2-3).
# Messages with a counter: one extra byte after the signals = rolling counter (0-15).

DURATION = 20.0

# Converts values to bytes
def encode(can_id, values, counter):
    _, _, _, has_counter, sigs = DB[can_id]
    raws = [round((values[n] - off) / sc) for n, sc, off, _ in sigs] # Converts int values to raw integers
    data = struct.pack(f"<{len(raws)}H", *raws) # Packs raw ints as 16 bit unsigned ints (H) in little-endian
    if has_counter: # If it has a counter it adds one more byte
        data += bytes([counter & 0xF])
    return data

# ----- Scenario -------
# 0-6 seconds speed goes from 0 to 80 km/h with throttle at 50%
# 6-12s cruise at 80 km/h with throttle at 20%
# 12-17s Speed goes down to 0 with throttle at 0
# Rpm follows speed, Coolant warms slowly, battery voltage stays the same

def scenario(t):
    """accelerate -> cruise -> brake -> idle"""
    speed = 80 * t / 6 if t < 6 else 80 if t < 12 else max(0, 80 - 80 * (t - 12) / 5)
    return {"EngineSpeed": 800 + speed * 25, "Throttle": 50 if t < 6 else 20 if t < 12 else 0,
            "VehicleSpeed": speed, "CoolantTemp": 60 + t * 1.5, "BatteryVoltage": 14.1}


# ---- Monitor: decode every frame ------
class Monitor(can.Listener):
    def __init__(self, t0, path):
        self.t0, self.f = t0, open(path, "w")

    # Called by python-can everytime a new message arrives
    def on_message_received(self, msg):
        cid, t = msg.arbitration_id, msg.timestamp - self.t0
        name, sender, _, has_counter, sigs = DB[cid]
        raws = struct.unpack_from(f"<{len(sigs)}H", msg.data) # Unpacks bytes into raw ints
        values = ", ".join(f"{sig}={raw * sc + off:g} {unit}"   
                           for raw, (sig, sc, off, unit) in zip(raws, sigs))
        extra = f"  [ctr={msg.data[-1]}]" if has_counter else ""
        self.f.write(f"{t:8.3f} s | {sender:6} 0x{cid:03X} {name:12} | {values}{extra}\n")  # Writes one readable line per frame

# Writes each frame in plain text format for Wireshark to open
class CandumpWriter(can.Listener):
    """Plain `candump -L` format: (timestamp) vcan0 ID#DATA"""
    def __init__(self, path):
        self.f = open(path, "w", newline="\n")

    def on_message_received(self, msg):
        self.f.write(f"({msg.timestamp:.6f}) vcan0 {msg.arbitration_id:03X}#{msg.data.hex().upper()}\n")

    def stop(self):
        self.f.close()


# ---- Main ---------
# Each act as its own microcontroller
def main():
    Path("logs").mkdir(exist_ok=True)
    nodes = {n: can.Bus(interface="virtual", channel="car") for n in ("ENGINE", "ABS", "BODY")} # Creates four bus objects on the same virtual channel "car"
    mon_bus = can.Bus(interface="virtual", channel="car")

    t0 = time.time()
    monitor = Monitor(t0, "logs/decoded.txt")
    notifier = can.Notifier(mon_bus, [monitor, can.Logger("logs/capture.blf"),
                                      CandumpWriter("logs/capture.log")]) # reads mon_bus and passes every frame to the listeners
    due = {cid: t0 for cid in DB}
    counter = {cid: 0 for cid in DB}

    print(f"Running {DURATION:g} s ...")
    while (now := time.time()) - t0 < DURATION:
        for cid, (name, sender, period, *_) in DB.items():
            # Scheduler loop
            # Each message that is due is built with encode() and sent over virtual bus
            if now < due[cid]:
                continue
            due[cid] += period
            counter[cid] += 1
            data = encode(cid, scenario(now - t0), counter[cid])
            nodes[sender].send(can.Message(arbitration_id=cid, data=data, is_extended_id=False))
        time.sleep(0.001)

    time.sleep(0.05)
    notifier.stop()
    monitor.f.close()
    for b in (*nodes.values(), mon_bus):
        b.shutdown()
    print("Done.")
    print("see logs/decoded.txt for the decoded signal values.")


if __name__ == "__main__":
    main()
