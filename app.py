# app.py

from flask import Flask, render_template, jsonify, request, Response
from apscheduler.schedulers.background import BackgroundScheduler
import time
import atexit
import datetime
import sys
import io 

# Charting dependencies
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np 

# Import core logic functions and variables from main.py
from main import (
    FIREBASE_DATABASE_URL, MOISTURE_THRESHOLD, # MOISTURE_THRESHOLD is the global display variable
    fetch_raw_data, 
    run_control_logic_and_write_to_firebase,
    write_single_valve_state_to_firebase,
    read_all_valve_states,
    update_global_threshold,
    read_water_metrics, 
    write_water_metrics,
    PHYSICAL_MAX_READING # Needed for plotting
)

app = Flask(__name__)

# --- METRIC CONSTANTS ---
FLOW_RATE_PER_VALVE_LPS = 0.5 
SCHEDULER_INTERVAL_SECONDS = 10 
TOTAL_VALVES = 100 

# Global status variable
last_run_status = {
    "timestamp": datetime.datetime.now().isoformat(),
    "message": "Scheduler Initializing...",
    "open_valves_count": 0,
    "threshold": MOISTURE_THRESHOLD,
    "sensor_warning": False, 
    "consumed_liters": 0.0,  
    "saved_liters": 0.0      
}

# --- SCHEDULER JOB (RUNS AUTOMATICALLY) ---
def scheduled_job():
    """The function that runs the core control logic and updates metrics."""
    global last_run_status
    start_time = time.time()
    sensor_warning = False
    expected_sensor_count = 25
    
    print("\n--- SCHEDULER STARTING CONTROL LOGIC ---")
    
    # 1. Fetch Data
    moisture_values = fetch_raw_data()
    current_sensor_count = len(moisture_values) if moisture_values is not None else 0
    
    if current_sensor_count != expected_sensor_count:
        sensor_warning = True
        msg = f"FATAL ERROR: Sensor data incomplete ({current_sensor_count}/{expected_sensor_count} readings). Skipping control logic."
        open_valves_count = 0
    elif moisture_values is None or current_sensor_count == 0:
        sensor_warning = True
        msg = "FATAL ERROR: Could not retrieve any moisture data."
        open_valves_count = 0
    else:
        # 2. Run IDW, Control Logic, and Write to Firebase
        try:
            open_valves_count = run_control_logic_and_write_to_firebase(
                FIREBASE_DATABASE_URL, moisture_values
            )
            msg = f"Last run successful. Execution time: {time.time() - start_time:.2f} seconds."
        except Exception as e:
            msg = f"Error during control logic execution: {e}"
            open_valves_count = 0 
            sensor_warning = True
    
    # --- 3. WATER METRICS CALCULATION ---
    liters_consumed_in_interval = open_valves_count * FLOW_RATE_PER_VALVE_LPS * SCHEDULER_INTERVAL_SECONDS
    potential_total_consumption = TOTAL_VALVES * FLOW_RATE_PER_VALVE_LPS * SCHEDULER_INTERVAL_SECONDS
    liters_saved_in_interval = potential_total_consumption - liters_consumed_in_interval
    
    metrics = read_water_metrics(FIREBASE_DATABASE_URL)
    
    metrics['total_consumed_liters'] += liters_consumed_in_interval
    metrics['saved_liters'] += liters_saved_in_interval
    
    write_water_metrics(FIREBASE_DATABASE_URL, metrics)

    # --- 4. UPDATE GLOBAL STATUS ---
    current_threshold = update_global_threshold(MOISTURE_THRESHOLD) # ⭐️ FIX IS HERE ⭐️

    last_run_status.update({
        "timestamp": datetime.datetime.now().isoformat(),
        "message": msg,
        "open_valves_count": open_valves_count,
        "threshold": current_threshold,
        "sensor_warning": sensor_warning, 
        "consumed_liters": metrics['total_consumed_liters'], 
        "saved_liters": metrics['saved_liters'] 
    })
    
    if sensor_warning:
        print(f"🚨 WARNING: {msg}")
    else:
        print(f"✅ Metrics Updated. Consumed: {liters_consumed_in_interval:.2f}L")


# --- FLASK ROUTES ---
# ... (all routes remain as defined previously) ...
@app.route('/')
def index():
    """Main dashboard route."""
    return render_template(
        'index.html', 
        status=last_run_status,
        FIREBASE_DB_URL=FIREBASE_DATABASE_URL 
    )

@app.route('/api/valve_map_data', methods=['GET'])
def get_valve_map_data():
    """API endpoint to get the latest valve state data from Firebase."""
    data = read_all_valve_states(FIREBASE_DATABASE_URL)
    if data:
        return jsonify(data) 
    else:
        return jsonify({"error": "Could not retrieve valve data from Firebase."}), 500

@app.route('/api/moisture_chart.png')
def moisture_chart():
    """Generates a histogram of current moisture levels."""
    
    data = read_all_valve_states(FIREBASE_DATABASE_URL)
    
    if not data or not data.get('control_grid'):
        return Response(status=204) # No Content
        
    moisture_percents = [
        v['moisture_percent'] 
        for v in data['control_grid'].values() 
        if 'moisture_percent' in v
    ]
    
    current_threshold = data['control_grid'][list(data['control_grid'].keys())[0]].get('threshold_percent', 50)

    fig, ax = plt.subplots(figsize=(7, 5))
    
    ax.hist(moisture_percents, bins=15, color='#4c72b0', edgecolor='black', alpha=0.7)
    
    ax.axvline(current_threshold, color='red', linestyle='--', linewidth=2, label=f'Threshold ({current_threshold}%)')
    
    ax.set_title('Moisture Distribution Across 100 Zones', fontsize=14)
    ax.set_xlabel('Moisture Percentage (%)')
    ax.set_ylabel('Number of Zones')
    ax.set_xlim(0, 100)
    ax.grid(axis='y', alpha=0.5)
    ax.legend()
    
    img = io.BytesIO()
    plt.savefig(img, format='png', bbox_inches='tight')
    plt.close(fig)
    img.seek(0)
    
    return Response(img.getvalue(), mimetype='image/png')


@app.route('/api/update_threshold/<int:new_threshold_percent>', methods=['POST'])
def update_threshold_api(new_threshold_percent):
    """Handles updating the dynamic moisture threshold, forcing a recalculation."""
    if not 0 <= new_threshold_percent <= 100:
        return jsonify({"success": False, "message": "Threshold must be between 0 and 100."}), 400
    
    updated_val = update_global_threshold(new_threshold_percent)
    
    scheduler.modify(id="iot_valve_job", next_run_time=datetime.datetime.now())
    
    last_run_status["threshold"] = updated_val

    return jsonify({"success": True, "new_threshold": updated_val, "message": "Threshold updated successfully."})


@app.route('/api/toggle_valve/<int:valve_num>/<int:new_status>', methods=['POST'])
def toggle_valve_api(valve_num, new_status):
    """Handles manual valve toggle."""
    if not 1 <= valve_num <= 100 or new_status not in [0, 1]:
        return jsonify({"success": False, "message": "Invalid parameters."}), 400

    valve_key = f"V{valve_num:03d}"
    
    try:
        write_single_valve_state_to_firebase(
            FIREBASE_DATABASE_URL, valve_key, new_status
        )
        status_text = "ON" if new_status == 1 else "OFF"
        print(f"✅ MANUAL OVERRIDE: Valve {valve_key} set to {status_text}.")
        return jsonify({"success": True, "message": f"Valve {valve_key} set to {status_text}."})
    except Exception as e:
        print(f"❌ MANUAL OVERRIDE ERROR: {e}")
        return jsonify({"success": False, "message": f"Firebase update failed: {str(e)}"}), 500


# --- SCHEDULER SETUP ---
scheduler = BackgroundScheduler()
scheduler.add_job(func=scheduled_job, trigger="interval", seconds=10, id="iot_valve_job")
scheduler.start()

# Run initial job immediately upon startup
print("Running initial job...")
scheduled_job() 

atexit.register(lambda: scheduler.shutdown())

# --- RUN THE APP ---
if __name__ == '__main__':
    print("Starting Flask web server...")
    app.run(host='0.0.0.0', port=5000, debug=False, use_reloader=False)