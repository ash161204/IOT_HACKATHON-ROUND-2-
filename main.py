# main.py

import firebase_admin
from firebase_admin import credentials, db
import pandas as pd
import numpy as np
from sklearn.preprocessing import MinMaxScaler
import datetime
import os 
import json 
import sys 
import time
import re 

# --- CONFIGURATION & GLOBAL VARIABLES ---
SERVICE_ACCOUNT_KEY_PATH = "C:/IOT_HAckathon/WEBAPP/iot-hackathon-2977c-firebase-adminsdk-fbsvc-2d3e6adc22.json" 
FIREBASE_DATABASE_URL = "https://iot-hackathon-2977c-default-rtdb.firebaseio.com/"
DATA_REFERENCE_PATH = "farm_data/moisture_readings"
COMPLEX_OUTPUT_REF_PATH = "farm_data/valve_states" 
SIMPLE_OUTPUT_REF_PATH = "farm_data/valve_control_simple" 
WATER_USAGE_REF_PATH = "farm_data/water_metrics" 

# --- DYNAMIC THRESHOLD GLOBALS ---
RAW_THRESHOLD_PERCENT = 50 
PHYSICAL_MAX_READING = 1023 
MOISTURE_THRESHOLD_RAW = (RAW_THRESHOLD_PERCENT / 100) * PHYSICAL_MAX_READING
MOISTURE_THRESHOLD = RAW_THRESHOLD_PERCENT 

# --- SPATIAL GRID PARAMETERS ---
L = 10 
GRID_SIZE = 5 
INTERP_RESOLUTION = 0.2 
grid_step = L / 10 
num_interp_points = int(L / INTERP_RESOLUTION) + 1
x_interp = np.linspace(0, L, num_interp_points)
y_interp = np.linspace(0, L, num_interp_points)
X_interp, Y_interp = np.meshgrid(x_interp, y_interp) 

# ⭐️ STABLE GLOBAL FIREBASE INITIALIZATION ⭐️
print("Starting Firebase initialization...")
try:
    if os.getenv("FIREBASE_SERVICE_ACCOUNT"):
        print("Using credentials from Environment Variable.")
        cred_dict = json.loads(os.getenv("FIREBASE_SERVICE_ACCOUNT"))
        cred = credentials.Certificate(cred_dict)
    
    elif os.path.exists(SERVICE_ACCOUNT_KEY_PATH):
        print(f"Using local credentials file: {SERVICE_ACCOUNT_KEY_PATH}")
        cred = credentials.Certificate(SERVICE_ACCOUNT_KEY_PATH)
    
    else:
        raise FileNotFoundError("Firebase credentials not found. Check key file path or ENV var.")

    if not firebase_admin._apps:
        firebase_admin.initialize_app(cred, {'databaseURL': FIREBASE_DATABASE_URL})
    print("✅ Firebase initialized successfully.")

except Exception as e:
    print(f"❌ main.py: Fatal Initialization Error: {e}")
    sys.exit(1)


# --- DYNAMIC THRESHOLD MANAGEMENT FUNCTION ---
def update_global_threshold(new_percent):
    """Updates the global threshold variables and recalculates the RAW threshold."""
    global RAW_THRESHOLD_PERCENT
    global MOISTURE_THRESHOLD_RAW
    global MOISTURE_THRESHOLD 
    
    if 0 <= new_percent <= 100:
        RAW_THRESHOLD_PERCENT = new_percent
        MOISTURE_THRESHOLD_RAW = (new_percent / 100) * PHYSICAL_MAX_READING
        MOISTURE_THRESHOLD = new_percent 
    
    return RAW_THRESHOLD_PERCENT


# --- 1. DATA FETCH FUNCTION ---
def fetch_raw_data():
    """Fetches and cleans raw sensor data (0-1023 range)."""
    df = pd.DataFrame() 
    try:
        ref = db.reference(DATA_REFERENCE_PATH, url=FIREBASE_DATABASE_URL)
        raw_data = ref.get()
        if raw_data:
            sensor_data = [{'Sensor_ID': k, 'Moisture_Value': v} for k, v in raw_data.items() if str(k).startswith('S')]
            df = pd.DataFrame(sensor_data)
    except Exception as e:
        print(f"❌ Error during Firebase fetch: {e}")
        return None 
        
    df_filtered = df[df['Sensor_ID'].astype(str).str.match(r'^S\d+')].copy() 
    df_filtered['Moisture_Value'] = pd.to_numeric(df_filtered['Moisture_Value'], errors='coerce')
    df_filtered.dropna(subset=['Moisture_Value'], inplace=True)
    
    if len(df_filtered) != 25:
        print(f"🚨 WARNING: Fetched {len(df_filtered)} sensors, expected 25.")

    return df_filtered['Moisture_Value'].values


# --- 2. IDW and CONTROL LOGIC ---
def run_idw_interpolation(moisture_values):
    """Performs 1/d IDW interpolation using raw values."""
    cell_size = L / GRID_SIZE 
    x_centers = np.arange(cell_size/2, L, cell_size)
    y_centers = np.arange(cell_size/2, L, cell_size)
    Xc, Yc = np.meshgrid(x_centers, y_centers)
    center_points = np.column_stack((Xc.ravel(), Yc.ravel()))

    if len(moisture_values) != len(center_points):
        return None, None, None

    moisture_interpolated = np.zeros_like(X_interp)

    for i in range(X_interp.shape[0]):
        for j in range(X_interp.shape[1]):
            x_point = X_interp[i, j]
            y_point = Y_interp[i, j]
            
            distances = np.sqrt((center_points[:, 0] - x_point)**2 + 
                                (center_points[:, 1] - y_point)**2)
            
            epsilon = 1e-6
            
            if np.any(distances < epsilon):
                zero_idx = np.argmin(distances)
                moisture_interpolated[i, j] = moisture_values[zero_idx]
            else:
                weights = 1.0 / distances
                moisture_interpolated[i, j] = np.sum(weights * moisture_values) / np.sum(weights)

    return moisture_interpolated, x_interp, y_interp


def run_control_logic_and_write_to_firebase(db_url, moisture_values):
    """Main function that runs IDW and writes both complex and simple nodes."""
    
    moisture_interpolated, x_interp, y_interp = run_idw_interpolation(moisture_values)
    
    if moisture_interpolated is None:
        return 0 
    
    grid_step = L / 10
    control_x_centers = np.arange(grid_step/2, L, grid_step)
    control_y_centers = np.arange(grid_step/2, L, grid_step)
    
    complete_valve_status = {}
    simple_control_dict = {}
    open_valves_count = 0
    
    for row_idx, cy in enumerate(control_y_centers): 
        for col_idx, cx in enumerate(control_x_centers):
            
            valve_num = (row_idx * 10) + col_idx + 1 
            key = f"V{valve_num:03d}" 
            
            idx_x = np.argmin(np.abs(x_interp - cx))
            idx_y = np.argmin(np.abs(y_interp - cy))
            moisture_val = moisture_interpolated[idx_y, idx_x]
            
            moisture_percent = (moisture_val / PHYSICAL_MAX_READING) * 100
            
            status = 1 if moisture_val < MOISTURE_THRESHOLD_RAW else 0
            
            if status == 1:
                open_valves_count += 1
            
            complete_valve_status[key] = {
                "status": status,
                "moisture_raw": round(moisture_val, 2),
                "moisture_percent": round(moisture_percent, 2),
                "threshold_percent": RAW_THRESHOLD_PERCENT 
            }
            
            simple_control_dict[key] = status

    # --- FIREBASE WRITE ---
    payload_complex = {
        "last_updated": datetime.datetime.now().isoformat(),
        "total_valves": 100,
        "count": open_valves_count,
        "control_grid": complete_valve_status
    }

    try:
        db.reference(COMPLEX_OUTPUT_REF_PATH, url=db_url).set(payload_complex)
        db.reference(SIMPLE_OUTPUT_REF_PATH, url=db_url).set(simple_control_dict) 
        return open_valves_count 
        
    except Exception as e:
        print(f"❌ WRITE ERROR: {e}")
        return 0 

# --- 3. UTILITY FUNCTIONS ---
def write_single_valve_state_to_firebase(db_url, valve_key, new_status):
    """Writes a manual override status to both nodes."""
    timestamp = datetime.datetime.now().isoformat()
    
    ref_simple = db.reference(f"{SIMPLE_OUTPUT_REF_PATH}/{valve_key}", url=db_url)
    ref_simple.set(new_status)
    
    ref_complex_status = db.reference(f"{COMPLEX_OUTPUT_REF_PATH}/control_grid/{valve_key}", url=db_url)
    ref_complex_status.update({
        "status": new_status,
        "last_manual_override": timestamp
    })
    
    db.reference(f"{COMPLEX_OUTPUT_REF_PATH}/last_updated", url=db_url).set(timestamp)

def read_all_valve_states(db_url):
    """Reads the detailed valve state from the complex node for the API."""
    try:
        ref = db.reference(COMPLEX_OUTPUT_REF_PATH, url=db_url)
        return ref.get()
    except Exception as e:
        return None

# --- 4. WATER USAGE UTILITY ---
def read_water_metrics(db_url):
    """Reads current water consumption metrics from Firebase."""
    try:
        ref = db.reference(WATER_USAGE_REF_PATH, url=db_url)
        data = ref.get()
        return data if data else {"total_consumed_liters": 0.0, "saved_liters": 0.0, "last_update": None}
    except Exception as e:
        print(f"❌ ERROR reading water metrics: {e}")
        return {"total_consumed_liters": 0.0, "saved_liters": 0.0, "last_update": None}

def write_water_metrics(db_url, metrics):
    """Writes updated water consumption metrics to Firebase."""
    try:
        ref = db.reference(WATER_USAGE_REF_PATH, url=db_url)
        metrics["last_update"] = datetime.datetime.now().isoformat()
        ref.set(metrics)
        return True
    except Exception as e:
        print(f"❌ ERROR writing water metrics: {e}")
        return False