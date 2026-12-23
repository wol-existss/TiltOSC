# PythonOSC
from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import BlockingOSCUDPServer
# Numpy
import numpy as np
# gamepad
import vgamepad as vg
# Other perhiperals
import pyvjoystick
from pyvjoystick import vjoy
from wheel_filter import WheelAngleKalmanFilter
# vjoystick particulates
vjoy_value = 0.0
# System Tray (windows only)
import pystray
from PIL import Image
import threading
# Misc libraries
import math
import time
import json
import os
import sys
import subprocess
# Debug
master_debug = False
debug_gravity = False
debug_gyro = False
debug_wheel = False
debug_pitch = False
debug_calibration = False
debug_controller = False
dispatcher_map = True # So that the gigantic field with the dispatcher mappings can be toggled
debug_perhiperals = True
ghost_mode = False # For outputs without a debug variable
# Master debug handling statement

if master_debug:
    debug_gravity = True
    debug_gyro = True
    debug_wheel = True
    debug_pitch = True
    debug_calibration = True
    debug_perhiperals = True

# Ghost mode?
if ghost_mode:
    debug_gravity = False
    debug_gyro = False
    debug_wheel = False
    debug_pitch = False
    debug_calibration = False
    debug_perhiperals = False

# Debug buffer
gravity_frames = 0
gyro_frames = 0
buffer_length = 100
# Latest sensor values and outputs
latest_gravity = np.zeros(3)
latest_gyro = np.zeros(3)
wheel_angle = 0.0
pitch_deg = 0.0 # Smoothed pitch in degrees, only gets updated when tilt_xy_mode is on

# Calibration
calibrated_angle = 0.0

# Gamepad
gamepad = vg.VX360Gamepad() # Always created, the buttons, triggers and right stick use it regardless of which backend the tilt is on

# Miscellaneous
kill_flag = False

last_update_time = time.monotonic()
wheel_angle_filter = WheelAngleKalmanFilter()

# Configuration
if getattr(sys, 'frozen', False):           # Ensure that the configuration file can be found in the compiled executable
    CONFIG_DIR = os.path.dirname(sys.executable)
else:
    CONFIG_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_CONFIG = {
    "receive_port": 4646,
    "use_digital_lstick": False,
    "use_digital_rstick": True,
    "invert_y_axis": True,
    "controller_enabled": True,
    "wheel_angle_offset": 0.0,
    "wheel_angle_scale": 1.0,
    "tilt_xy_mode": False,          # False is the legacy framework (X only), True is the new one (X and Y)
    "output_backend": "xbox360",    # "xbox360" or "vjoy", only matters when tilt_xy_mode is True
    "invert_tilt_y": False,         # Flip if tilting forward moves Y the wrong way
    "tilt_y_range_deg": 35.0,       # Degrees of pitch for full Y, smaller is more sensitive
    "tilt_y_offset": 0.0,           # Neutral pitch, set by the landscape calibration
    "tilt_x_axes": ["X"],           # vJoy axes that all get the wheel value, e.g. ["X", "Z", "RX"]
    "tilt_y_axes": ["Y"],           # vJoy axes that all get the pitch value, e.g. ["Y", "RY", "SL0"]
}

# Configuration load/save handlers
def load_config():
    try:
        with open(CONFIG_PATH, "r") as file:
            return json.load(file)
    except FileNotFoundError:
        print("Config file not found. Creating default settings.")
        with open(CONFIG_PATH, "w") as file:
            json.dump(DEFAULT_CONFIG, file, indent=4)
        return DEFAULT_CONFIG
    except json.JSONDecodeError:
        print("Error decoding JSON config file. Resetting to default settings.")
        with open(CONFIG_PATH, "w") as file:
            json.dump(DEFAULT_CONFIG, file, indent=4)
        return DEFAULT_CONFIG

def save_calibration():
    config["wheel_angle_offset"] = wheel_angle_offset
    config["wheel_angle_scale"] = wheel_angle_scale
    config["tilt_y_offset"] = pitch_offset

    with open(CONFIG_PATH, "w") as file:
        json.dump(config, file, indent=4)

config = load_config()

# Add any keys an older config.json is missing, so the new options show up in the file
config_changed = False
for key, value in DEFAULT_CONFIG.items():
    if key not in config:
        config[key] = value
        config_changed = True
if config_changed:
    with open(CONFIG_PATH, "w") as file:
        json.dump(config, file, indent=4)

# Settings loaded from config.json
receive_port = config.get("receive_port", 4646) # .get to avoid weird errors where a perfectly good configuration would render itself unreadable.
use_digital_lstick = config.get("use_digital_lstick", False)
use_digital_rstick = config.get("use_digital_rstick", True)
invert_y_axis = config.get("invert_y_axis", True)
controller_enabled = config.get("controller_enabled", True)

# Wheel calibration
wheel_angle_offset = config.get("wheel_angle_offset", 0.0)
wheel_angle_scale = config.get("wheel_angle_scale", 1.0)

# Tilt settings
tilt_xy_mode = config.get("tilt_xy_mode", False)
output_backend = str(config.get("output_backend", "xbox360")).lower() # .lower() so capitalization can't break it
invert_tilt_y = config.get("invert_tilt_y", False)
tilt_y_range_deg = max(1.0, float(config.get("tilt_y_range_deg", 35.0))) # Minimum of 1.0 to avoid dividing by zero
pitch_offset = config.get("tilt_y_offset", 0.0)

# Fall back to xbox360 if the backend isn't recognized
if output_backend not in ("xbox360", "vjoy"):
    print(f"Unknown output_backend '{output_backend}'. Falling back to xbox360.")
    output_backend = "xbox360"

# Joystick
# Only grabs vJoy if something is actually going to use it, so xbox360 only setups don't need it installed
# Legacy always uses it like before, the new framework only does if the backend is vjoy
use_vjoy = (not tilt_xy_mode) or output_backend == "vjoy"
joystick = vjoy.VJoyDevice(1) if use_vjoy else None

# Turns axis names from the config ("X", "RZ", "SL0", etc.) into the actual vJoy axis constants
def resolve_axes(names):
    if isinstance(names, str): # A single name instead of a list works too
        names = [names]
    return [getattr(vjoy.HID_USAGE, name.upper()) for name in names] # A typo fails at startup with the bad name in the error, instead of halfway through using it

# Which vJoy axes get the wheel (X) and the pitch (Y)
# Only resolved when vJoy is in use, so a typo can't stop an xbox360 only setup from starting
# Every axis in a list gets the exact same value, so one tilt can show up as several axes for X-Plane to assign
tilt_x_axes = resolve_axes(config.get("tilt_x_axes", ["X"])) if use_vjoy else []
tilt_y_axes = resolve_axes(config.get("tilt_y_axes", ["Y"])) if use_vjoy else []

# Virtual perhiperal debug
if debug_perhiperals:
    print(gamepad)
    print(joystick if use_vjoy else "joystick (vJoy not in use)")



# Button address table for XUSB_BUTTON
button_map = {
    "/y_button": vg.XUSB_BUTTON.XUSB_GAMEPAD_Y, # Cluster buttons
    "/x_button": vg.XUSB_BUTTON.XUSB_GAMEPAD_X,
    "/b_button": vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
    "/a_button": vg.XUSB_BUTTON.XUSB_GAMEPAD_A,
    "/lb": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER,   # Shoulders
    "/rb": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
    "/up_button": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP,  # DPad
    "/down_button": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN,
    "/left_button": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT,
    "/right_button": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT,
    "/back": vg.XUSB_BUTTON.XUSB_GAMEPAD_BACK,  # Auxiliary
    "/guide": vg.XUSB_BUTTON.XUSB_GAMEPAD_GUIDE,
    "/start": vg.XUSB_BUTTON.XUSB_GAMEPAD_START,
}

# Gravity handler
def gravity_handler(address, *args):
    global gravity_frames
    global latest_gravity
    latest_gravity = np.array(args)
    gravity_frames += 1
    if gravity_frames >= buffer_length and debug_gravity:
       pass
       gravity_frames = 0
       print(f"{address}: {args}")

# Gyro handler and wheel calculations
def gyro_handler(address, *args):
    global gyro_frames
    global latest_gyro
    global wheel_angle
    global last_update_time
    global calibrated_angle
    global pitch_deg

    latest_gyro = np.array(args)

    # Timer
    now = time.monotonic()
    delta = now - last_update_time
    last_update_time = now

    # Latest sensor readings
    gx, gy, gz = latest_gravity
    gyro_z = latest_gyro[2]

    # Wheel angle calculation math
    accel_wheel_angle = wheel_angle_filter.gravity_angle(gx, gy, gz)
    filtered_angle = wheel_angle_filter.update(gyro_z, delta, accel_wheel_angle)
    if filtered_angle is not None:
        wheel_angle = filtered_angle

    # Pitch angle calculation math
    if tilt_xy_mode: # Skipped in legacy so it does the same work as before
        raw_pitch = math.degrees(math.atan2(gz, math.hypot(gx, gy))) # hypot of gx and gy so that steering doesn't leak into the pitch
        pitch_deg = 0.8 * pitch_deg + 0.2 * raw_pitch # Smoothing so the Y axis doesn't jitter

    # Debug
    gyro_frames += 1
    if gyro_frames >= buffer_length and (debug_wheel or debug_pitch):
        gyro_frames = 0
        if debug_wheel:
            print(f"wheel_angle: {wheel_angle}")
        if debug_pitch:
            print(f"pitch_deg: {pitch_deg}")

    # Offset logic
    calibrated_angle = (wheel_angle - wheel_angle_offset) * wheel_angle_scale
    calibrated_angle = max(-1.0, min(1.0, calibrated_angle))  # Clamped due to scale functionality potentially resulting in exceedance of ±1.0

    # Pitch offset logic
    tilt_y = None # Stays None in legacy, output_tilt reads that as no Y axis
    if tilt_xy_mode:
        tilt_y = (pitch_deg - pitch_offset) / tilt_y_range_deg
        tilt_y = max(-1.0, min(1.0, tilt_y))  # Clamped, same reason as the wheel
        if invert_tilt_y:
            tilt_y = -tilt_y  # Separate from invert_y_axis, that one is only for the digital sticks

    output_tilt(calibrated_angle, tilt_y) # Send it to whichever backend is selected

# Calibration handlers
def landscape_handler(address, *args):
    global wheel_angle_offset
    global pitch_offset
    global pitch_deg
    global wheel_angle
    global calibrated_angle

    gravity_angle = wheel_angle_filter.gravity_angle(*latest_gravity)
    if gravity_angle is None:
        print(
            "Calibration not applied: tilt the tablet enough for gravity to "
            "provide a stable steering angle, then calibrate again."
        )
        return

    wheel_angle = wheel_angle_filter.angle_for_gravity(gravity_angle)
    wheel_angle_filter.align_to_gravity(gravity_angle, wheel_angle)
    wheel_angle_offset = wheel_angle
    if tilt_xy_mode:
        pitch_deg = math.degrees(
            math.atan2(latest_gravity[2], math.hypot(*latest_gravity[:2]))
        )
        pitch_offset = pitch_deg

    save_calibration()
    calibrated_angle = 0.0
    output_tilt(0.0, 0.0 if tilt_xy_mode else None)

    if debug_calibration:
        print(f"landscape_handler: {wheel_angle_offset}, pitch offset: {pitch_offset}")


def cw_handler(address, *args):
    global wheel_angle_scale
    raw_at_90 = wheel_angle - wheel_angle_offset

    if raw_at_90 != 0:
        wheel_angle_scale = 0.5 / raw_at_90
        save_calibration()

        if debug_calibration:
            print(f"cw_handler: {wheel_angle_scale}")


def reset_calibration(address, *args):
    global wheel_angle_offset
    global wheel_angle_scale
    global pitch_offset

    wheel_angle_offset = 0.0
    wheel_angle_scale = 1.0
    pitch_offset = 0.0

    save_calibration()

    if debug_calibration:
        print("reset_calibration")

def kill_desktop_handler(address, *args):
    print("killed TiltOSC")
    kill_flag = True
    if kill_flag:
        import os
        os._exit(0)

# Controller button handlers
# Shared handler for all digital buttons (press/release)
def controller_button_handler(address, *args):
    value = args[0] # Get float from OSC message, where 1.0 is pressed and 0.0 is released.
    xusb_button = button_map[address] # Look up the XUSB_BUTTON value in the table
    # Rounds to nearest 0.5
    if value >= 0.5:
        gamepad.press_button(button=xusb_button)
    else:
        gamepad.release_button(button=xusb_button)
    if controller_enabled:
        gamepad.update()
    # Output if debug calib is on
    if debug_calibration:
        print(f"{address}: {value}")

# Trigger handlers, convert digital input to analogue output
def lt_handler(address, *args):
    value = args[0]  # Get float from OSC message
    gamepad.left_trigger_float(value_float=value)  # Set left trigger position on the virtual gamepad
    if controller_enabled:
        gamepad.update()  #  Push the updated trigger state

def rt_handler(address, *args):
    value = args[0] # Same as last function
    gamepad.right_trigger_float(value_float=value)
    if controller_enabled:
        gamepad.update()

# Joystick handlers
def lstick_handler(address, *args):
    # Only used as left stick stand-in if digital_lstick is enabled
    if use_digital_lstick:
        x = args[0] # Extract X and Y axis values (-1.0 to 1.0) from the OSC message
        y = -args[1] if invert_y_axis else args[1]  # Invert Y axis if invert_y_axis is enabled
        gamepad.left_joystick_float(x_value_float=x, y_value_float=y)  # Set left stick position on the virtual gamepad
        if controller_enabled:
            gamepad.update()  # Push the updated stick position to the OS

def rstick_handler(address, *args):
    if use_digital_rstick: # The variable is solely for the settings menu.
        x = args[0]
        y = -args[1] if invert_y_axis else args[1]
        gamepad.right_joystick_float(x_value_float=x, y_value_float=y)
        if controller_enabled:
            gamepad.update()

# System tray handler
def open_launcher(icon, item):
    launcher_path = os.path.join(CONFIG_DIR, "LauncherApp.exe") # Set launcher directory
    subprocess.Popen([launcher_path]) # Open the launcher and return control to script immediately.

def quit_app(icon, item):
    icon.stop()
    os._exit(0)

def restart_backend(icon, item):
    icon.stop() # Clean tray shutdown
    server.shutdown() # Stop serve_forever so its loop exits
    server.server_close() # Let go of the port before the new copy starts, otherwise it can fail to bind
    python = sys.executable # Current running path
    os.execl(python, python, *sys.argv) # Ensure compatability regardless of compilation state.

# Actual wheel stuff
VJOY_AXIS_MIN = 0x0001
VJOY_AXIS_MAX = 0x8000
VJOY_AXIS_CENTER = 0x4000

def to_vjoy(value):
    value = max(-1.0, min(1.0, value)) # Normalize the value to +-1

    # Give vjoy the ability to read the data meaningfully
    raw = int(
        VJOY_AXIS_CENTER +
        value * (VJOY_AXIS_MAX - VJOY_AXIS_CENTER)

    )

    return max(VJOY_AXIS_MIN, raw) # Full left comes out as 0, which is under vjoy's minimum of 1

def set_vjoy_axes(x, y=None): # Y is optional, legacy never sends one
    for axis in tilt_x_axes: # Every axis in the list gets the same wheel value
        joystick.set_axis(axis, to_vjoy(x)) # 'Save' the current value to the joystic(k) variable
    if y is not None:
        for axis in tilt_y_axes: # Same for pitch
            joystick.set_axis(axis, to_vjoy(y)) # Every axis used has to be enabled in vJoyConf or this does nothing

# Decides where the tilt output goes
# x is the calibrated wheel angle, y is the calibrated pitch (None when tilt_xy_mode is off)
def output_tilt(x, y):
    if not tilt_xy_mode:
        # Legacy framework, same as it always was
        set_vjoy_axes(x)
        if not use_digital_lstick:
            gamepad.left_joystick_float(x_value_float=x, y_value_float=0.0)
            if controller_enabled:
                gamepad.update()
    elif output_backend == "vjoy":
        # New framework on vJoy, X and Y both go to vJoy and the Xbox pad doesn't get touched
        set_vjoy_axes(x, y)
    else:
        # New framework on xbox360, X and Y both go to the left stick
        if not use_digital_lstick: # Digital lstick wins if it's enabled, so they don't fight over the same stick
            gamepad.left_joystick_float(x_value_float=x, y_value_float=y)
            if controller_enabled:
                gamepad.update()

# System tray server...?
tray_image = Image.open(os.path.join(CONFIG_DIR, "icon.ico"))

tray_menu = pystray.Menu(
    pystray.MenuItem("Open Launcher", open_launcher, default=True),
    pystray.MenuItem("Restart Backend", restart_backend),
    pystray.MenuItem("Quit", quit_app)
)

tray_icon = pystray.Icon("TiltOSC", tray_image, "TiltOSC", tray_menu)

# There is an if statement here so that it is collapsable
if dispatcher_map:
    # OSC dispatcher mapping
    dispatcher = Dispatcher()
    dispatcher.map("/gravity", gravity_handler)             # Sensors
    dispatcher.map("/gyro", gyro_handler)
    dispatcher.map("/landscape", landscape_handler)         # Calibration
    dispatcher.map("/cw", cw_handler)
    dispatcher.map("/reset", reset_calibration)
    dispatcher.map("/kill_desktop", kill_desktop_handler)   # Forced termination

    ## Dispatcher mapping for controller packets

    # Handlers for each trigger
    dispatcher.map("/lt", lt_handler)
    dispatcher.map("/rt", rt_handler)

    # Shoulder buttons
    dispatcher.map("/lb", controller_button_handler)
    dispatcher.map("/rb", controller_button_handler)

    # Cluster buttons
    dispatcher.map("/y_button", controller_button_handler)
    dispatcher.map("/x_button", controller_button_handler)
    dispatcher.map("/b_button", controller_button_handler)
    dispatcher.map("/a_button", controller_button_handler)

    # Directional buttons
    dispatcher.map("/up_button", controller_button_handler)
    dispatcher.map("/down_button", controller_button_handler)
    dispatcher.map("/left_button", controller_button_handler)
    dispatcher.map("/right_button", controller_button_handler)

    # Joysticks
    dispatcher.map("/lstick", lstick_handler)
    dispatcher.map("/rstick", rstick_handler)

    # Auxiliary buttons
    dispatcher.map("/back", controller_button_handler)
    dispatcher.map("/guide", controller_button_handler)
    dispatcher.map("/start", controller_button_handler)  # This is [...]


# OSC server
server = BlockingOSCUDPServer(("0.0.0.0", receive_port), dispatcher)

server_thread = threading.Thread(target=server.serve_forever, daemon=True) # Create new thread that runs the target command, makes into helper
server_thread.start() # Launches the newly created thread

tray_icon.run() # run tray icon