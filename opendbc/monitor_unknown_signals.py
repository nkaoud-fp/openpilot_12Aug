import argparse
import time
import os
from collections import defaultdict

import cereal.messaging as messaging
from opendbc.can.parser import CANParser
from opendbc.can.dbc_out import DBC_FILES

LOG_FILENAME = "unknown_signals.log"

#
## On your Comma device's terminal
## python3 /data/monitor_unknown_signals.py toyota_nodsu_pt_generated
#
#  The script will print any detected signal changes directly to your terminal screen.
#
#  At the same time, it will save a complete record to the unknown_signals.log file in the same directory. You can view this file later with cat /data/unknown_signals.log.
#
#  To stop the script from running, simply press Ctrl + C.
#
#  The script is designed to automatically find the correct DBC file using Openpilot's library, regardless of which folder you run the script from.
#
#
#
#

def find_unknown_signals(dbc_name, dbc_file_path):
    """Finds all UNKNOWN_ signals and the messages that contain them."""
    messages_to_monitor = []
    unknown_signals_map = defaultdict(list)

    from cantools import database
    db = database.load_file(dbc_file_path)

    for message in db.messages:
        has_unknown = False
        for signal in message.signals:
            if signal.name.startswith("UNKNOWN_"):
                has_unknown = True
                unknown_signals_map[message.name].append(signal.name)

        if has_unknown:
            messages_to_monitor.append((message.name, 100))

    return messages_to_monitor, unknown_signals_map

def check_for_toggles(can_parser, unknown_signals_map, last_values, log_file_handle, log_time=None):
    """Checks the latest CAN values for any signals that have changed and logs them."""
    for msg_name in can_parser.vl:
        for sig_name in unknown_signals_map.get(msg_name, []):
            value_key = f"{msg_name}:{sig_name}"

            new_value = can_parser.vl[msg_name][sig_name]
            last_value = last_values.get(value_key)

            if new_value != last_value:
                timestamp = f"{log_time:.2f}s" if log_time is not None else time.strftime('%Y-%m-%d %H:%M:%S')
                old_val_str = f"'{last_value}'" if last_value is not None else "None"

                output_line = f"[{timestamp}] {msg_name} | '{sig_name}' toggled: {old_val_str} -> '{new_value}'"

                # Print to screen
                print(output_line)

                # Write to the log file
                log_file_handle.write(output_line + "\n")

                last_values[value_key] = new_value

def monitor_live_bus(dbc_name, messages_to_monitor, unknown_signals_map, log_file_handle):
    """Monitors the live CAN bus for signal changes."""
    can_parser = CANParser(dbc_name, messages_to_monitor, 0)
    can_sock = messaging.sub_sock('can', timeout=100)
    last_values = {}

    print("\nMonitoring for value changes on live bus. Press Ctrl+C to exit.")
    while True:
        can_msgs = messaging.drain_sock_raw(can_sock)
        can_parser.update_strings(can_msgs)
        check_for_toggles(can_parser, unknown_signals_map, last_values, log_file_handle)
        time.sleep(0.1)# <-- This line controls the refresh rate 10Hz, for 2 Hz (2 cycles per second) set sleep to 0.5

def parse_log_file(dbc_name, messages_to_monitor, unknown_signals_map, file_path, log_file_handle):
    """Parses a log file and prints/logs signal changes."""
    can_parser = CANParser(dbc_name, messages_to_monitor, 0)
    last_values = {}

    print(f"\nParsing log file: {file_path}")
    try:
        lr = messaging.log_reader(file_path)
        for msg in lr:
            if msg.which() == 'can':
                can_parser.update_strings([msg.as_builder().to_bytes()])
                check_for_toggles(can_parser, unknown_signals_map, last_values, log_file_handle, msg.logMonoTime / 1e9)
        print("Log file parsing complete.")
    except Exception as e:
        print(f"Error parsing log file: {e}")

def main():
    parser = argparse.ArgumentParser(
        description="Monitor UNKNOWN signals from a live bus or log file and save output to unknown_signals.log.",
        formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("dbc_file", help="Name of the DBC file to use (e.g., 'toyota_nodsu_pt_generated').")
    parser.add_argument("-f", "--file", help="Path to an rlog or qlog file to parse instead of live monitoring.")
    args = parser.parse_args()

    dbc_name = args.dbc_file.replace('.dbc', '')

    try:
        dbc_file_path = DBC_FILES[dbc_name]
    except KeyError:
        print(f"Error: DBC name '{dbc_name}' not found. Please use a valid generated DBC name.")
        return

    messages_to_monitor, unknown_signals_map = find_unknown_signals(dbc_name, dbc_file_path)
    if not messages_to_monitor:
        print("No signals with the prefix 'UNKNOWN_' found in the DBC file. Exiting.")
        return

    print(f"Found {sum(len(s) for s in unknown_signals_map.values())} UNKNOWN signals to monitor.")

    # Delete old log file if it exists
    if os.path.exists(LOG_FILENAME):
        os.remove(LOG_FILENAME)

    log_file_handle = None
    try:
        # Open the new log file in append mode
        log_file_handle = open(LOG_FILENAME, 'a', encoding='utf-8')
        print(f"Output will be saved to: {LOG_FILENAME}")

        if args.file:
            parse_log_file(dbc_name, messages_to_monitor, unknown_signals_map, args.file, log_file_handle)
        else:
            monitor_live_bus(dbc_name, messages_to_monitor, unknown_signals_map, log_file_handle)

    except KeyboardInterrupt:
        print("\nMonitoring stopped by user. Exiting.")
    finally:
        if log_file_handle:
            log_file_handle.close()
            print(f"Log file saved to {LOG_FILENAME}")

if __name__ == "__main__":
    main()