# 🌱 Sensor Optimization for Sustainable Agriculture

> An end-to-end IoT + ML precision agriculture system that monitors real-time field conditions, evaluates crop health against data-driven thresholds, and actuates irrigation automatically or on manual command.

---

## 📌 Overview

This project builds a complete **precision agriculture pipeline** — from physical sensors in the field to a live web dashboard. A microcontroller reads soil and atmospheric conditions, pushes data to Firebase, and a Python backend evaluates readings against ML-derived crop thresholds to trigger irrigation or raise alerts.

The system supports both **automated actuation** (relay-triggered water valves or sprinklers when thresholds are breached) and **manual override** directly from the dashboard. The current implementation is a **mock simulation** of the full field deployment.

---

## 🏗️ System Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    Field Hardware                        │
│                                                         │
│   [Soil Moisture] [Temperature] [Humidity]  [...]       │
│          │               │            │                  │
│          └───────────────┴────────────┘                  │
│                          │                              │
│               ┌──────────▼──────────┐                   │
│               │  Arduino / ESP32    │  ← sketch_nov6b   │
│               │                     │                   │
│               │  ┌───────────────┐  │                   │
│               │  │  Relay Module │  │ ← actuator ctrl   │
│               │  │ (Valve/Pump)  │  │                   │
│               │  └───────────────┘  │                   │
│               └──────────┬──────────┘                   │
└──────────────────────────┼──────────────────────────────┘
                           │ (Wi-Fi)
                           ▼
                  ┌─────────────────┐
                  │    Firebase     │  ← firebase.ipynb
                  │  Realtime DB   │
                  └────────┬────────┘
                           │
              ┌────────────▼────────────┐
              │   Python Backend        │  ← app.py / main.py
              │                         │
              │  • Fetch sensor data    │
              │  • Load thresholds      │  ← crop_thresholds.pkl
              │  • Evaluate crop health │  ← model.ipynb
              │  • Trigger actuation    │
              │  • Serve API / alerts   │
              └────────────┬────────────┘
                           │
              ┌────────────▼────────────┐
              │    Web Dashboard        │  ← index.html
              │  Live readings, charts, │
              │  alerts, manual control │
              └─────────────────────────┘
```

---

## 📁 Repository Structure

```
Sensor-Optimization-for-Sustainable-Agriculture/
│
├── sketch_nov6b.ino        # Microcontroller code — sensor reading, Firebase push, relay control
├── firebase.ipynb          # Firebase setup, config, and data pipeline notebook
├── model.ipynb             # ML analysis — crop threshold extraction & serialization
├── crop_thresholds.pkl     # Serialized threshold model (loaded at runtime by backend)
├── app.py                  # Flask/FastAPI backend server
├── main.py                 # Entry point / supporting backend logic
└── index.html              # Frontend dashboard with manual actuation controls
```

---

## ⚙️ How It Works

1. **`sketch_nov6b.ino`** — runs on the microcontroller, polls sensors at a set interval, and pushes readings to Firebase over Wi-Fi. Also listens for actuation commands written back to Firebase by the backend or dashboard.
2. **Firebase** — acts as the real-time data store and two-way communication channel; sensor values flow up, actuation commands flow down.
3. **`model.ipynb`** — analyzes crop data to determine safe ranges (min/max soil moisture, temperature, humidity per crop type) and serializes them to `crop_thresholds.pkl`.
4. **`app.py` / `main.py`** — fetches live Firebase readings, evaluates them against thresholds, and automatically writes an actuation command (valve ON/OFF) back to Firebase when conditions are breached.
5. **`index.html`** — displays live sensor readings, time-series charts, and crop health status. Also provides manual controls to toggle irrigation independently of the automated logic.

---

## 💧 Actuation — Automated & Manual

### Automated
When soil moisture drops below the crop's minimum threshold, the backend writes an actuation command to Firebase. The microcontroller reads this and triggers the relay to open the water valve or start the pump. It closes again once the threshold is satisfied.

### Manual Override
The dashboard provides toggle controls that write directly to Firebase, allowing the operator to turn valves on or off regardless of sensor state — useful for maintenance, testing, or overriding the automated logic.

> **Note:** The current implementation is a **mock simulation**. Sensor values and actuation responses are simulated to demonstrate the full pipeline without physical field deployment.

---

## 🔧 Hardware Components

| Component | Role |
|---|---|
| Arduino / ESP32 / ESP8266 | Main microcontroller |
| Soil Moisture Sensor | Monitors irrigation need |
| DHT11 / DHT22 | Temperature & humidity readings |
| Relay Module | Switches water valve or pump on/off |
| Water Valve / Sprinkler | Irrigation actuator |
| Power Supply | Field-rated power (battery or solar) |
| Wi-Fi Module | Firebase data push & command receive |

---

## 🚀 Setup

### 1. Hardware

Flash `sketch_nov6b.ino` to your microcontroller via Arduino IDE. Configure Wi-Fi credentials and Firebase URL inside the `.ino` file:

```cpp
#define WIFI_SSID     "your_ssid"
#define WIFI_PASSWORD "your_password"
#define FIREBASE_URL  "https://your-project.firebaseio.com"
```

### 2. Firebase

Run `firebase.ipynb` to initialize your Firebase project and verify the data pipeline. Ensure Realtime Database rules allow reads/writes from the device and backend.

### 3. ML Model

Run `model.ipynb` to generate or update `crop_thresholds.pkl`. The notebook analyzes crop data and serializes threshold boundaries for runtime use.

### 4. Backend

```bash
pip install flask firebase-admin scikit-learn pandas
python app.py
```

### 5. Dashboard

Open `index.html` in a browser, or serve it through the Flask backend. The dashboard pulls live data, renders time-series charts, and exposes manual irrigation controls.

---

## 📊 Threshold Evaluation & Actuation Logic

```python
import pickle

with open("crop_thresholds.pkl", "rb") as f:
    thresholds = pickle.load(f)

def evaluate_and_actuate(crop, sensor_data, firebase_ref):
    t = thresholds[crop]
    if sensor_data["soil_moisture"] < t["soil_moisture"]["min"]:
        firebase_ref.child("actuator/valve").set("ON")
    elif sensor_data["soil_moisture"] >= t["soil_moisture"]["max"]:
        firebase_ref.child("actuator/valve").set("OFF")
```

---

## ✅ Implemented

- [x] Real-time sensor monitoring (soil moisture, temperature, humidity)
- [x] ML-derived crop threshold evaluation
- [x] Automated irrigation actuation via relay module
- [x] Manual actuation control from the dashboard
- [x] Mock simulation of full field pipeline

## 🔮 Potential Improvements

- [ ] SMS / push notification alerts on threshold breach
- [ ] Multi-crop switching from the dashboard
- [ ] OTA (over-the-air) firmware updates for the microcontroller
- [ ] Solar-powered field deployment
- [ ] Historical data visualization with time-series charts
- [ ] Backend deployed to cloud (Render / Railway / GCP)

---

## 📄 License

Open for academic and research use. See repository for licensing details.

---

## 🙋 Author

**Ashish** — [GitHub](https://github.com/ash161204)

*Built as an IoT + ML project combining embedded systems, real-time cloud data, automated actuation, and precision agriculture analytics.*
