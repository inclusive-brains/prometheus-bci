#!/usr/bin/env python3
"""Smoke test: start the real application with simulated sensors and check that it works.

    python scripts/smoke_test.py

It starts `timeflux app.yaml` (dummy EEG, fake PPG, no camera, SSVEP and c-VEP
loaded), then, through the broker, as a page would:
  1. waits for every stream the pages rely on;
  2. sends an SSVEP trial and waits for the decoder's answer;
  3. runs a short motor imagery calibration and waits for the trained model's predictions;
  4. fails on any error in the application's log.
Exit code 0 when everything passes. Used by CI on the locked dependencies
(requirements.lock): it is what tells that a set of versions really runs.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STREAMS = ["eeg_raw", "eeg_filtered", "eeg_bandpower", "eeg_indices", "eeg_cognitiveload_metric",
           "eeg_attention_metric", "eeg_stress_metric", "eeg_arousal_metric", "ppg_filtered",
           "heart_peaks", "multimodal_stress"]
IGNORED_LOG_LINES = ("falling behind",)


class App:
    """The application in its own process group, and a client on its broker."""

    def __init__(self, workdir):
        import zmq

        # .env gives the other settings: Timeflux does not let it override what is already set here
        env = dict(os.environ, EEG_DEVICE="dummy", PPG_DEVICE="fake", CAMERA_ENABLE="false", VEP_ENABLE="true",
                   OSC_ENABLE="false", BASELINE_ENABLE="false", ECG="",
                   TIMEFLUX_LOG_FILE=str(workdir / "app.log"), TIMEFLUX_DATA_PATH=str(workdir / "data"))
        # Timeflux trains models in a child process started as "python": make that this interpreter
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        self.log = workdir / "app.log"
        self.output = open(workdir / "stdout.log", "w")
        timeflux = Path(sys.executable).parent / "timeflux"
        self.process = subprocess.Popen([str(timeflux), "-d", "app.yaml"], cwd=ROOT, env=env,
                                        stdout=self.output, stderr=subprocess.STDOUT, start_new_session=True)
        context = zmq.Context.instance()
        self.sub = context.socket(zmq.SUB)
        self.sub.connect("tcp://127.0.0.1:5560")
        self.sub.setsockopt(zmq.SUBSCRIBE, b"")
        self.pub = context.socket(zmq.PUB)
        self.pub.connect("tcp://127.0.0.1:5559")
        self.rows = {}
        self.events = []  # (topic, label, data)

    def send(self, label, data=None):
        import pandas as pd
        from timeflux.core.message import pickle_serialize

        frame = pd.DataFrame({"label": [label], "data": [json.dumps(data) if data is not None else None]},
                             index=[pd.Timestamp.now(tz="UTC").tz_convert(None)])
        self.pub.send_multipart(pickle_serialize([b"events", frame, {}]))

    def listen(self, seconds, until=None):
        """Read the broker for `seconds`, or until `until()` is true. Returns whether it became true."""
        from timeflux.core.message import pickle_deserialize

        end = time.time() + seconds
        while time.time() < end:
            if self.process.poll() is not None:
                raise RuntimeError(f"the application stopped (exit code {self.process.returncode})")
            if self.sub.poll(100):
                topic, data, _ = pickle_deserialize(self.sub.recv_multipart())
                topic = topic.decode() if isinstance(topic, bytes) else topic
                if data is None:
                    continue
                self.rows[topic] = self.rows.get(topic, 0) + len(data)
                if "label" in getattr(data, "columns", []):
                    for row in data.itertuples():
                        payload = row.data
                        if isinstance(payload, str):
                            try:
                                payload = json.loads(payload)
                            except ValueError:
                                pass
                        self.events.append((topic, row.label, payload))
            if until and until():
                return True
        return bool(until and until())

    def errors(self):
        lines = []
        for path in (self.log, Path(self.output.name)):
            if path.exists():
                for line in path.read_text(errors="replace").splitlines():
                    if ("ERROR" in line or "Traceback" in line or "CRITICAL" in line) and not any(s in line for s in IGNORED_LOG_LINES):
                        lines.append(line.strip()[:300])
        return lines

    def stop(self):
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGINT)
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.output.close()


def run():
    failures = []

    def check(name, passed, detail=""):
        print(f"  {'ok  ' if passed else 'FAIL'} {name}{' : ' + detail if detail else ''}", flush=True)
        if not passed:
            failures.append(name)

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        (workdir / "data").mkdir()
        app = App(workdir)
        try:
            print("1. Streams", flush=True)
            app.listen(40, until=lambda: all(app.rows.get(s, 0) > 0 for s in STREAMS))
            for stream in STREAMS:
                check(stream, app.rows.get(stream, 0) > 0, f"{app.rows.get(stream, 0)} rows")

            print("2. SSVEP trial", flush=True)
            app.send("ssvep_trial", {"target": "up", "phase": "test"})
            answered = app.listen(8, until=lambda: any(label == "ssvep_prediction" for _, label, _ in app.events))
            answer = next((d for _, label, d in app.events if label == "ssvep_prediction"), None)
            check("the decoder answers", answered and bool(answer) and answer.get("target") is not None, str(answer)[:120])

            print("3. Motor imagery calibration", flush=True)
            app.send("motor-training_begins")
            app.listen(0.5)
            for trial in range(8):
                app.send("trial_begins", {"id": ("LEFT", "RIGHT")[trial % 2], "message": ""})
                app.listen(1.3)
                app.send("trial_ends")
                app.listen(0.3)
            app.send("motor-training_ends")
            trained = app.listen(30, until=lambda: any(t == "model" and label in ("feedback", "predict") for t, label, _ in app.events))
            labels = sorted({label for t, label, _ in app.events if t == "model"})
            check("the model trains and predicts", trained, f"model events: {labels}")

            print("4. Application log", flush=True)
            errors = app.errors()
            check("no error", not errors, "; ".join(errors[:3]))
        except RuntimeError as error:
            check("the application keeps running", False, f"{error}; " + "; ".join(app.errors()[-3:]))
        finally:
            app.stop()
    return failures


if __name__ == "__main__":
    failed = run()
    print("\nSmoke test " + ("FAILED: " + ", ".join(failed) if failed else "passed"))
    sys.exit(1 if failed else 0)
