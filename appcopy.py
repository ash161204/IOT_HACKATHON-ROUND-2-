import streamlit as st
import numpy as np
import matplotlib.pyplot as plt
from scipy.interpolate import griddata
from scipy.spatial.distance import cdist # Required for IDW

# Note: You MUST install pykrige for the kriging option to work: pip install pykrige
try:
    from pykrige.ok import OrdinaryKriging
except ImportError:
    st.warning("Krigeing library not found. Please install: pip install pykrige")
    OrdinaryKriging = None

# --- CONFIGURATION (Fixed parameters for plotting context) ---
GRID_SIZE = 100 
FIELD_RANGE = 10.0 
PLOT_SIZE = 4.5 # Final reduced plot size for better screen fit
X = np.linspace(0, FIELD_RANGE, GRID_SIZE)
Y = np.linspace(0, FIELD_RANGE, GRID_SIZE)
XX, YY = np.meshgrid(X, Y)

# --- CRITICAL POINT DATA (TAW Model Defaults) ---
CROP_THRESHOLD_DATA = {
    'Wheat (Rabi)': {
        'PWP (vol%)': 10.0,
        'FC (vol%)': 25.0,
        'AWD (%)': 40.0,
    },
    'Paddy/Rice (Kharif)': {
        'PWP (vol%)': 12.0,
        'FC (vol%)': 30.0,
        'AWD (%)': 30.0,
    }
}
# -----------------------------------------------------------

# --- HELPER FUNCTION: Polygon Area ---
def polygon_area(vertices):
    """Calculates the area of a polygon using the Shoelace formula."""
    x = [v[0] for v in vertices]
    y = [v[1] for v in vertices]
    area = 0.5 * np.abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))
    return area

# --- HELPER FUNCTION: Polygon Check (Ray Casting Algorithm) ---
def is_point_in_polygon(x, y, poly_vertices):
    """Checks if a point (x, y) is inside a polygon defined by poly_vertices."""
    num_vertices = len(poly_vertices)
    inside = False
    p1x, p1y = poly_vertices[num_vertices - 1] 
    
    for i in range(num_vertices):
        p2x, p2y = poly_vertices[i]
        
        if y > min(p1y, p2y) and y <= max(p1y, p2y) and x <= max(p1x, p2x):
            if p1y != p2y:
                xinters = (y - p1y) * (p2x - p1x) / (p2y - p1y) + p1x
            else:
                xinters = max(p1x, p2x)
                
            if p1x == p2x or x <= xinters:
                inside = not inside
                
        p1x, p1y = p2x, p2y 
    return inside

# --- CORE FUNCTION: Generate True Map ---
def generate_true_moisture_map(freq_x, freq_y, amp_g, center_x, center_y, sigma):
    """Simulates actual soil moisture across the fixed fine grid (XX, YY)."""
    wave = 0.5 * (np.sin(freq_x * XX) + np.cos(freq_y * YY))
    gaussian_2d = amp_g * np.exp(-((XX - center_x)**2 / (2 * sigma**2) + (YY - center_y)**2 / (2 * sigma**2)))
    raw_moisture = wave + gaussian_2d
    min_m, max_m = raw_moisture.min(), raw_moisture.max()
    true_map = (raw_moisture - min_m) / (max_m - min_m) # Normalize to 0-1
    return true_map

# --- CORE FUNCTION: Inverse Distance Weighting (IDW) ---
def idw_interpolation(sensor_points, sensor_readings, target_points, power=2):
    """Performs Inverse Distance Weighting (IDW) interpolation."""
    distances = cdist(target_points, sensor_points)
    distances[distances < 1e-10] = 1e-10 
    weights = 1.0 / (distances ** power)
    sum_of_weights = np.sum(weights, axis=1, keepdims=True)
    normalized_weights = weights / sum_of_weights
    interpolated_values = np.dot(normalized_weights, sensor_readings)
    return interpolated_values

# --- CORE FUNCTION: Interpolation and Validation ---
def interpolate_and_validate(true_map, is_inside_mask, sensor_x_coords, sensor_y_coords, sensor_readings, interp_method):
    """Calculates interpolation result and Mean Absolute Error (MAE)."""
    
    sensor_points = np.vstack((sensor_x_coords, sensor_y_coords)).T
    target_points = np.vstack((XX.flatten(), YY.flatten())).T
    
    if interp_method == 'idw':
        interpolated_values_flat = idw_interpolation(sensor_points, sensor_readings, target_points, power=2)
    
    elif interp_method == 'kriging':
        if OrdinaryKriging is None:
            interpolated_values_flat = np.full(target_points.shape[0], np.nan)
        else:
            try:
                OK = OrdinaryKriging(sensor_x_coords, sensor_y_coords, sensor_readings,
                                     variogram_model='spherical', verbose=False, enable_plotting=False)
                z, ss = OK.execute('grid', X, Y)
                interpolated_values_flat = z.flatten()
            except Exception as e:
                interpolated_values_flat = np.full(target_points.shape[0], np.nan)
    
    else:
        interpolated_values_flat = griddata(points=sensor_points, values=sensor_readings, xi=target_points, method='linear') 

    interpolated_map = interpolated_values_flat.reshape(GRID_SIZE, GRID_SIZE)

    valid_mask_flat = is_inside_mask.flatten()
    true_values_valid = true_map.flatten()[valid_mask_flat]
    interp_values_valid = interpolated_map.flatten()[valid_mask_flat]
    
    mae = np.nanmean(np.abs(true_values_valid - interp_values_valid))
    
    return np.where(is_inside_mask, interpolated_map, np.nan), mae

# --- STREAMLIT GUI AND EXECUTION ---

st.set_page_config(layout="wide", page_title="Dynamic Grid Interpolation")
st.title("🗺️ Soil Moisture Simulation and Validation")

# --- SECTION 1: User Interaction and Dynamic Sensor Grid Setup ---
st.header("1. Field Area and Dynamic Sensor Grid Setup")

# --- Sidebar Inputs: Field Outline ---
st.sidebar.header("1. Define Land Outline & Sensors")
polygon_input = st.sidebar.text_input("Polygon Vertices (x,y; x,y;...)", "1,1; 9,1; 7,9; 3,9")
num_sensors = st.sidebar.slider("Desired Number of Sensors (N)", 5, 100, 25)

# Parse the polygon input
vertices = []
try:
    for pair in polygon_input.split(';'):
        if pair.strip():
            x, y = map(float, pair.split(','))
            vertices.append((x, y))
    if len(vertices) < 3: vertices = [(0,0), (10,0), (10,10), (0,10)]
except Exception: vertices = [(1,1), (9,1), (7,9), (3,9)]

# --- Sidebar Inputs: Moisture Pattern ---
st.sidebar.header("2. Define 'True' Moisture Pattern")
freq_x = st.sidebar.slider("Sine Wave Frequency (X)", 0.5, 5.0, 2.0)
freq_y = st.sidebar.slider("Sine Wave Frequency (Y)", 0.5, 5.0, 1.5)
amp_g = st.sidebar.slider("Gaussian Peak Amplitude", 0.0, 5.0, 3.0)
center_x = st.sidebar.slider("Gaussian Center (X)", 0.0, FIELD_RANGE, 8.0)
center_y = st.sidebar.slider("Gaussian Center (Y)", 0.0, FIELD_RANGE, 2.0)
sigma = st.sidebar.slider("Gaussian Spread ($\sigma$)", 0.1, 3.0, 1.0)

# --- Sidebar Inputs: Crop and Interpolation ---
st.sidebar.header("3. Crop Thresholds & Method")
crop_type = st.sidebar.selectbox("Select Crop Type (Initial PWP/FC)", list(CROP_THRESHOLD_DATA.keys()))

initial_data = CROP_THRESHOLD_DATA[crop_type]

st.sidebar.markdown("---")
st.sidebar.markdown("#### **Threshold Model Inputs**")

# Dynamic Sliders for Threshold Parameters
dynamic_pwp = st.sidebar.slider(
    "Permanent Wilting Point (PWP, vol%)", 
    5.0, 
    20.0, 
    value=initial_data['PWP (vol%)']
)

dynamic_fc = st.sidebar.slider(
    "Field Capacity (FC, vol%)", 
    20.0, 
    40.0, 
    value=initial_data['FC (vol%)']
)

dynamic_awd = st.sidebar.slider(
    "Allowable Water Depletion (AWD, %)", 
    10.0, 
    70.0, 
    value=initial_data['AWD (%)']
)

interp_method = st.sidebar.selectbox("Select Interpolation Method", ('kriging', 'idw'))

# --- DYNAMIC SENSOR GRID CALCULATION (Same logic, but now defining SENSORS) ---
field_area = polygon_area(vertices)
valid_x_coords = []
valid_y_coords = []
required_spacing = 0.0 # Spacing for the SENSOR grid

if num_sensors > 0 and field_area > 0:
    required_spacing = np.sqrt(field_area / num_sensors)
    min_x, max_x = min(v[0] for v in vertices), max(v[0] for v in vertices)
    min_y, max_y = min(v[1] for v in vertices), max(v[1] for v in vertices)
    buffer = required_spacing / 2 
    base_x = np.arange(min_x - buffer, max_x + buffer, required_spacing)
    base_y = np.arange(min_y - buffer, max_y + buffer, required_spacing)
    XX_dynamic, YY_dynamic = np.meshgrid(base_x, base_y)

    for r in range(YY_dynamic.shape[0]):
        for c in range(XX_dynamic.shape[1]):
            x_coord = XX_dynamic[r, c]
            y_coord = YY_dynamic[r, c]
            if is_point_in_polygon(x_coord, y_coord, vertices):
                valid_x_coords.append(x_coord)
                valid_y_coords.append(y_coord)

# --- CORE LOGIC: FIXED VALVE GRID CALCULATION ---
VALVE_SPACING = 1.0 # Fixed spacing for the valve zones (e.g., 1 unit)
valve_x_coords = []
valve_y_coords = []

# Define the bounding box of the polygon
min_x = min(v[0] for v in vertices)
max_x = max(v[0] for v in vertices)
min_y = min(v[1] for v in vertices)
max_y = max(v[1] for v in vertices)

# Generate Valve Grid coordinates with fixed 1.0 spacing
buffer_valve = VALVE_SPACING / 2 
base_valve_x = np.arange(min_x - buffer_valve, max_x + buffer_valve, VALVE_SPACING)
base_valve_y = np.arange(min_y - buffer_valve, max_y + buffer_valve, VALVE_SPACING)
XX_valve, YY_valve = np.meshgrid(base_valve_x, base_valve_y)

# Constraint check for Valves
for r in range(YY_valve.shape[0]):
    for c in range(XX_valve.shape[1]):
        x_coord = XX_valve[r, c]
        y_coord = YY_valve[r, c]
        if is_point_in_polygon(x_coord, y_coord, vertices):
            valve_x_coords.append(x_coord)
            valve_y_coords.append(y_coord)

num_valves = len(valve_x_coords)
sensor_count = len(valid_x_coords) # Actual number of sensors placed

# --- Visualization for Section 1 (Interactive Plot) ---
st.subheader("Sensor Grid Placement")
st.markdown(f"**Field Area:** **{field_area:.2f}** | **Sensors Placed (N):** **{sensor_count}**")

col_plot1, col_space1 = st.columns([1, 2.5]) # Use columns to center the plot

with col_plot1:
    fig, ax = plt.subplots(figsize=(PLOT_SIZE, PLOT_SIZE)) 
    
    # Plot the full, fixed valve grid (faded dots) for context
    ax.scatter(valve_x_coords, valve_y_coords, s=5, c='gray', alpha=0.3, label='Fixed Valve Zones')
    
    # Overlay the sparse sensor locations (large red dots)
    ax.scatter(valid_x_coords, valid_y_coords, s=50, c='red', alpha=0.8, edgecolors='black', label='Sensor Locations (N)')
    
    # Plot polygon boundary
    poly_plot_x = [v[0] for v in vertices] + [vertices[0][0]] 
    poly_plot_y = [v[1] for v in vertices] + [vertices[0][1]] 
    ax.plot(poly_plot_x, poly_plot_y, 'k-', linewidth=2, label='Land Boundary') 
    
    ax.set_title(f"Sensors Spacing (S): {required_spacing:.3f}", fontsize=10)
    ax.set_xlabel("X Coordinate")
    ax.set_ylabel("Y Coordinate")
    ax.set_xlim(0, FIELD_RANGE)
    ax.set_ylim(0, FIELD_RANGE)
    ax.set_aspect('equal', adjustable='box')
    ax.legend(loc='upper left', bbox_to_anchor=(1.05, 1), fontsize=8) 
    st.pyplot(fig)

# --- SECTION 2: True Moisture Map Generation & Thresholds ---
st.header("2. True Soil Moisture Map & Crop Thresholds")

# Generate True Map & Create constraint mask
true_moisture_map = generate_true_moisture_map(freq_x, freq_y, amp_g, center_x, center_y, sigma)

is_inside = np.zeros_like(true_moisture_map, dtype=bool)
for r in range(GRID_SIZE):
    for c in range(GRID_SIZE):
        if is_point_in_polygon(XX[r, c], YY[r, c], vertices):
            is_inside[r, c] = True
            
masked_map_true = np.where(is_inside, true_moisture_map, np.nan)

# Sample True Data at Sensor Locations
sensor_readings = griddata(
    points=np.vstack((XX.flatten(), YY.flatten())).T,
    values=true_moisture_map.flatten(),
    xi=np.vstack((valid_x_coords, valid_y_coords)).T,
    method='linear' 
)

# --- Dynamic Threshold Calculation ---
pwp = dynamic_pwp
fc = dynamic_fc

if pwp >= fc:
    st.error("PWP must be less than Field Capacity (FC) for a valid model.")
    taw = 0
    threshold = fc
else:
    taw = fc - pwp
    awd_rate = dynamic_awd / 100.0
    threshold = fc - (taw * awd_rate)
    threshold = max(threshold, pwp) # Ensure threshold is never below PWP


# --- Visualization for Section 2 (True Map Plot + Thresholds) ---
col_map, col_details = st.columns([2, 1])

with col_map:
    fig_true, ax_true = plt.subplots(figsize=(PLOT_SIZE, PLOT_SIZE))
    c_true = ax_true.imshow(np.flipud(masked_map_true), extent=[0, FIELD_RANGE, 0, FIELD_RANGE], aspect='auto', cmap='viridis', vmin=0, vmax=1)
    ax_true.plot(poly_plot_x, poly_plot_y, 'k-', linewidth=2)
    ax_true.set_title("True Soil Moisture Distribution (Baseline)")
    ax_true.set_xlabel("X Coordinate")
    ax_true.set_ylabel("Y Coordinate")
    plt.colorbar(c_true, ax=ax_true, label='Moisture Value (0-1)')
    st.pyplot(fig_true)

with col_details:
    st.markdown(f"#### **Moisture Management for {crop_type}**")
    
    st.markdown(f"**Permanent Wilting Point (PWP):** `{pwp:.1f}%`")
    st.markdown(f"**Field Capacity (FC):** `{fc:.1f}%`")
    st.markdown(f"**Total Available Water (TAW):** `{taw:.1f}%`")
    st.markdown(f"**Allowable Depletion (AWD):** `{dynamic_awd:.0f}%`")
    
    st.markdown("---")
    st.markdown("#### **Irrigation Trigger**")
    st.markdown(f"The moisture level must remain **above** this threshold to prevent crop stress:")
    st.markdown(f"## **Threshold:** <span style='color:green;'>{threshold:.1f}%</span>", unsafe_allow_html=True)
    
    # Visualize Thresholds
    fig_bar, ax_bar = plt.subplots(figsize=(4, 4))
    
    # Draw PWP bar (water below PWP is unavailable)
    ax_bar.bar(0, pwp, color='brown', alpha=0.5, label='PWP (Unavailable)')
    
    # Draw TAW bar (Total Available Water)
    awd_height = fc - threshold
    ax_bar.bar(0, taw, bottom=pwp, color='lightblue', label='TAW')
    ax_bar.bar(0, awd_height, bottom=threshold, color='red', alpha=0.6, label='Allowable Depletion')

    # Add lines for critical points
    ax_bar.axhline(pwp, color='brown', linestyle='--', linewidth=1)
    ax_bar.axhline(fc, color='blue', linestyle='--', linewidth=1, label='FC')
    ax_bar.axhline(threshold, color='green', linestyle='-', linewidth=2, label='Threshold')

    ax_bar.set_xticks([])
    ax_bar.set_ylabel("Volumetric Moisture Content (%)")
    ax_bar.set_title("Moisture Level Diagram")
    ax_bar.set_ylim(0, fc + 5)
    ax_bar.legend(fontsize=7, loc='upper left')
    st.pyplot(fig_bar)


# --- SECTION 3: Interpolation and Final Validation ---
st.header("3. Interpolation and Validation")

# Interpolate and Validate
interpolated_map, mae = interpolate_and_validate(
    true_moisture_map, 
    is_inside, 
    valid_x_coords, 
    valid_y_coords, 
    sensor_readings,
    interp_method
)

# --- Visualization for Section 3 (Interpolated Map + MAE) ---
col_interp, col_error = st.columns([2, 1])

with col_interp:
    fig_interp, ax_interp = plt.subplots(figsize=(PLOT_SIZE, PLOT_SIZE))
    
    c_interp = ax_interp.imshow(np.flipud(interpolated_map), extent=[0, FIELD_RANGE, 0, FIELD_RANGE], aspect='auto', cmap='viridis', vmin=0, vmax=1)
    
    ax_interp.plot(poly_plot_x, poly_plot_y, 'k-', linewidth=2)
    ax_interp.set_title(f"Interpolated Map ({interp_method.title()})")
    ax_interp.set_xlabel("X Coordinate")
    ax_interp.set_ylabel("Y Coordinate")
    plt.colorbar(c_interp, ax=ax_interp, label='Moisture Value (0-1)')
    st.pyplot(fig_interp)

with col_error:
    st.markdown("#### **Interpolation Results**")
    st.markdown(f"**Method Used:** `{interp_method.title()}`")
    st.markdown("---")
    st.markdown("#### **Reconstruction Error**")
    st.markdown("The **Mean Absolute Error (MAE)** measures accuracy against the True Map.")
    st.markdown(f"## **MAE:** <span style='color:red;'>{mae:.4f}</span>", unsafe_allow_html=True)


# --- SECTION 4: Management Zones (Valve Placement) ---
st.header("4. Precision Irrigation Management Zones")
st.markdown(f"The field is divided into **{num_valves} Fixed Valve Zones** based on a **{VALVE_SPACING:.1f} unit spacing**.")

# Calculate the half-side length for the square management zone
half_spacing_valve = VALVE_SPACING / 2.0

fig_zones, ax_zones = plt.subplots(figsize=(PLOT_SIZE, PLOT_SIZE))
ax_zones.set_title("Fixed Valve Zones & Sensor Sample")
ax_zones.set_xlabel("X Coordinate")
ax_zones.set_ylabel("Y Coordinate")
ax_zones.set_xlim(0, FIELD_RANGE)
ax_zones.set_ylim(0, FIELD_RANGE)
ax_zones.set_aspect('equal', adjustable='box')

zones_drawn_count = 0

# Draw the user-defined land boundary for context
ax_zones.plot(poly_plot_x, poly_plot_y, 'k--', linewidth=1, label='Land Boundary')

# Iterate through all fixed valve coordinates
for vx, vy in zip(valve_x_coords, valve_y_coords):
    # Calculate the 4 corners of the square box centered at (vx, vy)
    x_min = vx - half_spacing_valve
    x_max = vx + half_spacing_valve
    y_min = vy - half_spacing_valve
    y_max = vy + half_spacing_valve
    
    # Define the square polygon vertices
    zone_poly = [
        (x_min, y_min), (x_max, y_min), 
        (x_max, y_max), (x_min, y_max), (x_min, y_min) # Close the loop
    ]
    
    # Draw the square zone
    zone_x = [p[0] for p in zone_poly]
    zone_y = [p[1] for p in zone_poly]
    ax_zones.plot(zone_x, zone_y, color='gray', linewidth=0.5, alpha=0.7)
    zones_drawn_count += 1
    
# Overlay the sparse sensor locations (red dots)
ax_zones.scatter(valid_x_coords, valid_y_coords, s=50, c='red', marker='o', edgecolors='black', zorder=5, label='Sensor Locations (N)')

# Add legend
ax_zones.legend(loc='upper left', bbox_to_anchor=(1.05, 1), fontsize=8)

st.markdown(f"**Total Valve Zones Created:** **{zones_drawn_count}**")
st.markdown(f"**Sensor to Valve Zone Ratio:** **{sensor_count}** Sensors / **{zones_drawn_count}** Zones")
st.pyplot(fig_zones)

st.markdown("""
---
**Note:** For the **Kriging** option to work, you must ensure the `pykrige` library is installed (`pip install pykrige`).
""")