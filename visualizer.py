import serial
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.widgets import Slider, RadioButtons
import time
import sounddevice as sd
from collections import deque

# --- Configuration ---
PORT = "/dev/cu.usbserial-130"
BAUD = 500000
SOUND_SPEED = 0.0343
BURST_SIZE = 400
HEADER = b"\xaa\x55\xaa\x55"

# --- TUNE THESE ---
TRIGGER_VAL = 400
MIN_ECHO_VAL = 250
MAX_DIST = 1000.0
BLANKING_SAMPLES = 10
HISTORY_LEN = 2000
WINDOW_SEC = 45.0

# Estimated ADC Sample Rate
ADC_RATE = 78000.0

# Smoothing factor (low pass filter factor to make sound less jumpy)
SMOOTHING_ALPHA = 0.2

# --- AUDIO STATE ---
audio_state = {
    "freq": 440.0,
    "vol": 0.0,
    "target_vol": 0.0,
    "user_gain": 0.5,
    "waveform": "sine",
    "harmony": "single",
    "quantize": "off",
    "running": True,
    "phases": np.array([0.0, 0.0, 0.0]),
    "sampling_rate": 48000,
}

# --- TELEMETRY BUFFERS ---
history = {
    "wall_time": deque(maxlen=HISTORY_LEN),
    "time": deque(maxlen=HISTORY_LEN),
    "dist": deque(maxlen=HISTORY_LEN),
    "freq": deque(maxlen=HISTORY_LEN),
}


def quantize_to_key(freq):
    """
    Quantizes a given frequency to the nearest note in the chromatic scale.
    Uses 12-tone equal temperament tuning with A4 = 440 Hz as the reference.
    """
    if freq <= 0:
        return 440.0
    n = 12 * np.log2(freq / 440.0) + 69
    return 440.0 * (2.0 ** ((round(n) - 69) / 12.0))


def generate_wave(shape, phases):
    if shape == "sine":
        return np.sin(phases)
    elif shape == "square":
        return np.sign(np.sin(phases))
    elif shape == "triangle":
        return (2.0 / np.pi) * np.arcsin(np.sin(phases))
    return np.sin(phases)


def audio_callback(outdata, frames, time_info, status):
    global audio_state
    sr = audio_state["sampling_rate"]
    # Smooth the volume to prevent clicks and pops
    audio_state["vol"] = 0.9 * audio_state["vol"] + 0.1 * audio_state["target_vol"]
    v = audio_state["vol"]
    root_f = audio_state["freq"]

    if audio_state["harmony"] == "major":
        multipliers = [1.0, 1.25, 1.5]
    elif audio_state["harmony"] == "minor":
        multipliers = [1.0, 1.2, 1.5]
    else:
        multipliers = [1.0, 0, 0]

    mixed_wave = np.zeros(frames)
    active_voices = 0

    # Generate audio for each active voice

    for i, mult in enumerate(multipliers):
        if mult == 0:
            continue
        active_voices += 1
        d_phi = 2.0 * np.pi * (root_f * mult) / sr
        phase_array = audio_state["phases"][i] + np.arange(1, frames + 1) * d_phi
        mixed_wave += generate_wave(audio_state["waveform"], phase_array)
        audio_state["phases"][i] = phase_array[-1] % (2.0 * np.pi)

    if active_voices > 1:
        mixed_wave /= np.sqrt(active_voices)
    outdata[:] = (v * mixed_wave).reshape(-1, 1)


def setup_scope_window():
    fig_scope, (ax_in, ax_out) = plt.subplots(2, 1, figsize=(8, 4))
    (line_in,) = ax_in.plot(np.zeros(BURST_SIZE), color="blue")
    (line_out,) = ax_out.plot(np.zeros(BURST_SIZE), color="green")
    (peak_dot,) = ax_out.plot([], [], "ro")

    for ax in [ax_in, ax_out]:
        ax.set_ylim(-50, 1100)
        ax.set_xlim(0, BURST_SIZE)
        ax.grid(True, alpha=0.2)
    ax_in.set_title("Real-Time Signal (A0/A1)")

    dist_txt = fig_scope.text(
        0.5, 0.95, "Distance: --", ha="center", fontsize=14, weight="bold"
    )

    return fig_scope, ax_in, ax_out, line_in, line_out, peak_dot, dist_txt


def setup_history_window():
    fig_hist, (ax_h_time, ax_h_dist, ax_h_freq) = plt.subplots(3, 1, figsize=(8, 8))
    (line_h_time,) = ax_h_time.plot([], [], color="purple")
    (line_h_dist,) = ax_h_dist.plot([], [], color="red")
    (line_h_freq,) = ax_h_freq.plot([], [], color="blue")

    ax_h_time.set_ylabel("Time difference dt (ms)")
    ax_h_dist.set_ylabel("Hand distance (cm)")
    ax_h_freq.set_ylabel("Sound Freq (Hz)")
    ax_h_freq.set_xlabel("t (seconds)")

    for ax in [ax_h_time, ax_h_dist, ax_h_freq]:
        ax.grid(True, alpha=0.2)
        ax.set_xlim(0, WINDOW_SEC)

    ax_h_time.set_title(f"Historical Telemetry (Fixed {int(WINDOW_SEC)}s Frame)")

    return (
        fig_hist,
        ax_h_time,
        ax_h_dist,
        ax_h_freq,
        line_h_time,
        line_h_dist,
        line_h_freq,
    )


def setup_audio_controller(audio_state):
    fig_audio = plt.figure("Audio Controller", figsize=(8, 4))
    vol_slider = Slider(
        fig_audio.add_axes([0.1, 0.8, 0.4, 0.05]),
        "Vol",
        0.0,
        1.0,
        valinit=audio_state["user_gain"],
    )
    radio_wave = RadioButtons(
        fig_audio.add_axes([0.05, 0.3, 0.25, 0.35]), ("sine", "square", "triangle")
    )
    radio_harmony = RadioButtons(
        fig_audio.add_axes([0.35, 0.3, 0.25, 0.35]), ("single", "major", "minor")
    )
    radio_quant = RadioButtons(
        fig_audio.add_axes([0.65, 0.3, 0.25, 0.35]), ("off", "on")
    )

    radio_wave.on_clicked(lambda l: audio_state.__setitem__("waveform", l))
    radio_harmony.on_clicked(lambda l: audio_state.__setitem__("harmony", l))
    radio_quant.on_clicked(lambda l: audio_state.__setitem__("quantize", l))

    return fig_audio, vol_slider, radio_wave, radio_harmony, radio_quant


def main():
    try:
        ser = serial.Serial(PORT, BAUD, timeout=1.0)
    except Exception as e:
        print(f"Error opening serial port: {e}")
        return

    start_wall_time = time.time()
    plt.ion()

    fig_scope, ax_in, ax_out, line_in, line_out, peak_dot, dist_txt = (
        setup_scope_window()
    )
    fig_hist, ax_h_time, ax_h_dist, ax_h_freq, line_h_time, line_h_dist, line_h_freq = (
        setup_history_window()
    )
    fig_audio, vol_slider, radio_wave, radio_harmony, radio_quant = (
        setup_audio_controller(audio_state)
    )

    try:
        stream = sd.OutputStream(
            channels=1, callback=audio_callback, samplerate=audio_state["sampling_rate"]
        )
        stream.start()
    except Exception as e:
        print(f"Audio failed: {e}")

    smoothed_dist = 25.0
    first_lock = True

    try:
        while True:
            audio_state["user_gain"] = vol_slider.val
            ser.reset_input_buffer()
            ser.write(b"G")
            found = ser.read_until(HEADER)
            if HEADER not in found:
                continue
            raw_data = ser.read(BURST_SIZE * 4)
            if len(raw_data) < (BURST_SIZE * 4):
                continue

            all_samples = np.frombuffer(raw_data, dtype="<u2").astype(np.int32)
            in_w = all_samples[:BURST_SIZE]
            out_w = all_samples[BURST_SIZE:]

            in_idx = np.where(in_w > TRIGGER_VAL)[0]
            if len(in_idx) > 0:
                t0 = in_idx[0]
                in_w_sync = np.concatenate([in_w[t0:], np.zeros(t0)])
                out_w_sync = np.concatenate([out_w[t0:], np.zeros(t0)])

                after_b = out_w_sync[BLANKING_SAMPLES:]
                if len(after_b) > 0:
                    t1_rel = np.argmax(after_b)
                    if after_b[t1_rel] > MIN_ECHO_VAL:
                        t1 = t1_rel + BLANKING_SAMPLES
                        raw_dist = (t1 * 26.0 * SOUND_SPEED) / 2.0

                        if first_lock:
                            smoothed_dist = raw_dist
                            first_lock = False
                        else:
                            smoothed_dist = (SMOOTHING_ALPHA * raw_dist) + (
                                (1.0 - SMOOTHING_ALPHA) * smoothed_dist
                            )

                        raw_f = (25.0 / max(smoothed_dist, 1.0)) * 440.0
                        final_f = (
                            quantize_to_key(raw_f)
                            if audio_state["quantize"] == "on"
                            else raw_f
                        )
                        audio_state["freq"] = max(50, min(4000, final_f))
                        audio_state["target_vol"] = audio_state["user_gain"]

                        # --- TELEMETRY ---
                        now = time.time() - start_wall_time
                        t1_ms = (t1 * 1000.0) / ADC_RATE

                        history["wall_time"].append(now)
                        history["time"].append(t1_ms)
                        history["dist"].append(smoothed_dist)
                        history["freq"].append(audio_state["freq"])

                        t_list = list(history["wall_time"])
                        line_h_time.set_data(t_list, list(history["time"]))
                        line_h_dist.set_data(t_list, list(history["dist"]))
                        line_h_freq.set_data(t_list, list(history["freq"]))

                        # Auto-Scale Y only (X is fixed at 0-45)
                        for ax, data_key in zip(
                            [ax_h_time, ax_h_dist, ax_h_freq], ["time", "dist", "freq"]
                        ):
                            # Only scale Y if window hasn't reached it or if data is visible
                            v_list = list(history[data_key])
                            if any(v > 0 for v in v_list):
                                ax.set_ylim(
                                    0,
                                    max(
                                        1.0 if data_key == "time" else 20.0,
                                        max(v_list) * 1.2,
                                    ),
                                )

                        dot_x = (2.0 * smoothed_dist) / (26.0 * SOUND_SPEED)
                        peak_dot.set_data(
                            [dot_x], [out_w_sync[int(min(BURST_SIZE - 1, dot_x))]]
                        )
                        dist_txt.set_text(f"Distance: {smoothed_dist:.1f} cm")
                    else:
                        audio_state["target_vol"] = 0.0
                        dist_txt.set_text("Searching...")

                line_in.set_ydata(in_w_sync)
                line_out.set_ydata(out_w_sync)

                for f in [fig_scope, fig_hist, fig_audio]:
                    if plt.fignum_exists(f.number):
                        f.canvas.draw_idle()
                        f.canvas.flush_events()
            time.sleep(0.01)

    except KeyboardInterrupt:
        pass
    finally:
        audio_state["running"] = False
        try:
            stream.stop()
            stream.close()
        except:
            pass
        ser.close()


if __name__ == "__main__":
    main()
