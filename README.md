# EV CAN Network Prototype

A Python simulation of a electric-vehicle CAN network. Three simulated ECUs (ENGINE, ABS, BODY) send periodic frames on a shared virtual bus while a scripted drive plays out. A monitor decodes every frame and logs it in several formats, and can stream it live into Wireshark.

It uses python-can's in-process `virtual` interface, so it runs on Windows, macOS and Linux.

---

## Requirements

- Python 3.8 or newer
- [python-can](https://python-can.readthedocs.io/)
- Wireshark

```bash
pip install python-can
```

## Usage

```bash
python ev_can.py                 # run 20 s and open Wireshark with a live feed
python ev_can.py --no-live       # run without Wireshark, logs only
python ev_can.py --duration 30   # run for 30 s
```

The script looks for Wireshark on your `PATH`, then in the default install locations on Windows (`C:\Program Files\Wireshark\Wireshark.exe`) and macOS (`/Applications/Wireshark.app`). If it can't find Wireshark, it exits with a message. Run it with `--no-live` instead.

## Output

Everything goes into a `logs/` folder next to the script:

| File | Format | Open with |
|---|---|---|
| `logs/decoded.txt` | One human-readable line per frame, with physical values | Any text editor |
| `logs/capture.log` | candump `-L` text: `(timestamp) vcan0 ID#DATA` | Text editor, `canplayer`, recent Wireshark versions |
| Wireshark window | Live pcap stream (link type 227, SocketCAN) | Save from Wireshark as `.pcapng` if you want to keep it |

Example lines from `decoded.txt`:

```
   0.000 s | ENGINE 0x100 ENGINE_DATA  | EngineSpeed=800.25 rpm, Throttle=50 %  [ctr=1]
   0.001 s | ABS    0x200 ABS_DATA     | VehicleSpeed=0.01 km/h  [ctr=1]
   0.001 s | ENGINE 0x300 ENGINE_TEMP  | CoolantTemp=60 degC
   0.001 s | BODY   0x400 BODY_STATUS  | BatteryVoltage=14.1 V
```

---

## Network definition

The messages are defined in the `DB` dictionary at the top of `ev_can.py`.

| ID | Message | Sender | Period | Counter | Signals (scale, offset, unit) |
|---|---|---|---|---|---|
| `0x100` | `ENGINE_DATA` | ENGINE | 10 ms | Yes | EngineSpeed ×0.25 rpm, Throttle ×0.4 % |
| `0x200` | `ABS_DATA` | ABS | 20 ms | Yes | VehicleSpeed ×0.01 km/h |
| `0x300` | `ENGINE_TEMP` | ENGINE | 100 ms | No | CoolantTemp ×1, −40 °C |
| `0x400` | `BODY_STATUS` | BODY | 1 s | No | BatteryVoltage ×0.1 V |


### Frame layout

- Each signal is an **unsigned 16-bit little-endian** word, in the order listed: bytes 0–1, then 2–3.
- Messages with a counter add **one byte** after the signals: a rolling counter from 0 to 15.
- Encoding: `raw = round((value − offset) / scale)`
- Decoding: `value = raw × scale + offset`

Worked example, `100#810C7D0001`:

| Bytes | Raw | Value |
|---|---|---|
| `81 0C` | 0x0C81 = 3201 | EngineSpeed = 3201 × 0.25 = **800.25 rpm** |
| `7D 00` | 0x007D = 125 | Throttle = 125 × 0.4 = **50 %** |
| `01` | 1 | Rolling counter = **1** |

### Drive scenario

`scenario(t)` produces the signal values for each moment of the run:

| Time | Phase | Vehicle speed | Throttle |
|---|---|---|---|
| 0–6 s | Accelerate | 0 → 80 km/h | 50 % |
| 6–12 s | Cruise | 80 km/h | 20 % |
| 12–17 s | Brake | 80 → 0 km/h | 0 % |
| 17 s on | Stopped | 0 km/h | 0 % |

- Engine speed follows vehicle speed: `RPM = 800 + speed × 25`
- Coolant starts at 60 °C and rises 1.5 °C per second
- Battery voltage stays at 14.1 V

---

## How it works

1. **Buses.** Each ECU opens its own `can.Bus(interface="virtual", channel="car")`, and a fourth bus (`mon_bus`) opens on the same channel. python-can copies every frame sent on a channel to every *other* bus on it, so `mon_bus` receives all three ECUs' traffic, like a sniffer on the wire.
2. **Scheduler.** About once a millisecond, the main loop checks each message. When `now >= due[cid]`, it encodes the current scenario values, sends the frame from that message's ECU, and sets `due[cid] += period`. Adding the period to the previous due time, instead of resetting it from `now`, stops timing errors from piling up. Timestamps jitter by about 1 ms (for example 0.010, 0.020, 0.031 s), but the average rate stays exact.
3. **Notifier and listeners.** A `can.Notifier` thread reads `mon_bus` and passes each frame to every listener:
   - `Monitor` decodes the frame and writes `decoded.txt`
   - `CandumpWriter` writes `capture.log`
   - `can.Logger` writes `capture.blf`
   - `PcapStream` writes a pcap stream to Wireshark's stdin (`wireshark -k -i -`). If you close Wireshark, it stops writing and the simulation keeps running.

---
