"""
Backend for the Crop Health Dashboard.

Dashboard endpoints : GET /, /api/state, /api/image, POST /api/capture, /api/analyze, /api/upload
ESP32 endpoints     : POST /api/sensors      (sensor node, JSON)
                      GET  /api/cam/poll     (ESP32-CAM asks "should I capture?")
                      POST /api/cam/upload   (ESP32-CAM sends a JPEG)

Run:  py -3.13 -m pip install flask requests pillow numpy torch transformers scikit-learn
      CAM_URL=http://192.168.1.50/capture python server.py     # option A (backend pulls)
      python server.py                                          # option B (camera polls)

Risk model (Random Forest)
  Inputs : temperature_c, humidity_pct, soil_moisture_pct, symptom (the leaf model's P(non-healthy))
  Output : probability of Low / Moderate / High risk -> one 0-1 score for the dashboard gauge
  Data   : if risk_training_data.csv exists next to this file (or RISK_DATA points to one), the forest is
           trained on it. Columns: temperature_c,humidity_pct,soil_moisture_pct,symptom,risk
           where risk is Low, Moderate or High. Otherwise it is trained on generated example data.
  Saved  : risk_rf.joblib (retrained automatically when the CSV is newer than the saved model)
  Fallback: if scikit-learn is not installed, the old fixed formula is used instead.
"""
import csv
import datetime as dt
import io
import os
import threading

import numpy as np
import requests
from flask import Flask, abort, jsonify, request, send_file, send_from_directory
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
CAM_URL = os.environ.get("CAM_URL")      # ESP32-CAM stock example: http://<cam-ip>/capture
API_KEY = os.environ.get("API_KEY", "")  # optional shared secret for the ESP32s

app = Flask(__name__, static_folder=None)
lock = threading.Lock()
S = {"sensors": None, "image": None, "image_ts": None, "analysis": None,
     "want_capture": False, "risk_cache": None}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")


def device_auth():
    if API_KEY and request.headers.get("X-Key") != API_KEY:
        abort(401)


# ---------------------------------------------------------------- leaf model
MODEL_ID = os.environ.get("HF_MODEL", "linkanjarad/mobilenet_v2_1.0_224-plant-disease-identification")
MODEL, PROC, CLASSES = None, None, []
try:
    import torch
    from transformers import AutoModelForImageClassification
    MODEL = AutoModelForImageClassification.from_pretrained(MODEL_ID).eval()
    CLASSES = [MODEL.config.id2label[i] for i in range(len(MODEL.config.id2label))]
    print(f"Loaded {MODEL_ID}: {len(CLASSES)} classes, e.g. {CLASSES[:3]}")
except Exception as e:
    print("MODEL NOT LOADED (demo mode):", e)


def predict(jpeg):
    if MODEL is None:  # demo fallback so the dashboard works before you plug in a model
        return ["Demo: no model loaded"], np.array([1.0])
    im = Image.open(io.BytesIO(jpeg)).convert("RGB")
    # Same steps as HF's MobileNetV2 processor: resize short side to 256, center-crop 224,
    # scale to 0-1, then normalise with mean 0.5 / std 0.5
    w, h = im.size
    s = 256 / min(w, h)
    im = im.resize((max(224, round(w * s)), max(224, round(h * s))), Image.BILINEAR)
    w, h = im.size
    l, t = (w - 224) // 2, (h - 224) // 2
    im = im.crop((l, t, l + 224, t + 224))
    x = (np.asarray(im, dtype="float32") / 255.0 - 0.5) / 0.5
    x = torch.from_numpy(x).permute(2, 0, 1)[None]
    with torch.no_grad():
        logits = MODEL(pixel_values=x).logits
    return CLASSES, torch.softmax(logits, dim=-1)[0].numpy()


def pretty(s):
    return s.replace("___", " — ").replace("_", " ")


def analyze(jpeg, ts):
    labels, p = predict(jpeg)
    order = np.argsort(p)[::-1][:3]
    top3 = [{"label": pretty(labels[i]), "p": float(p[i])} for i in order]
    healthy_mass = sum(float(p[i]) for i, l in enumerate(labels) if "healthy" in l.lower())
    top = order[0]
    return {
        "image_ts": ts,
        "label": top3[0]["label"],
        "confidence": float(p[top]),
        "uncertain": bool(p[top] < 0.6),
        "is_healthy": "healthy" in labels[top].lower(),
        "top3": top3,
        "symptom": 1.0 - healthy_mass,  # P(any non-healthy class)
    }


# ---------------------------------------------------------------- risk helpers
# These work on single numbers and on numpy arrays, so they are used both for the
# dashboard's "what drives it" bars and for generating example training data.
def ramp(x, a, b):
    return np.clip((np.asarray(x, dtype=float) - a) / (b - a), 0.0, 1.0)


def temp_score(t):
    t = np.asarray(t, dtype=float)
    return np.clip(np.where(t < 15, 1 - (15 - t) / 10, np.where(t > 28, 1 - (t - 28) / 10, 1.0)), 0.0, 1.0)


def rule_score(t, h, m, sym):
    """The original fixed formula. Used as the fallback and to label the example data."""
    field = 0.5 * ramp(h, 60, 90) + 0.25 * temp_score(t) + 0.25 * ramp(m, 40, 80)
    return 0.6 * field + 0.4 * np.asarray(sym, dtype=float)


def level_of(score):
    return "Low" if score < 0.35 else "Moderate" if score < 0.65 else "High"


# ---------------------------------------------------------------- Random Forest risk model
FEATURES = ["temperature_c", "humidity_pct", "soil_moisture_pct", "symptom"]
LEVELS = ["Low", "Moderate", "High"]
CENTERS = np.array([0.15, 0.50, 0.85])  # where each class sits on the 0-1 gauge
RISK_MODEL_PATH = os.path.join(HERE, "risk_rf.joblib")
RISK_DATA_PATH = os.environ.get("RISK_DATA", os.path.join(HERE, "risk_training_data.csv"))
RF, RF_SOURCE = None, None

try:
    import joblib
    from sklearn.ensemble import RandomForestClassifier
except Exception as e:
    joblib = RandomForestClassifier = None
    print("scikit-learn not available, using the fixed risk formula:", e)


def synthetic_data(n=6000, seed=42):
    """Example data used until you have real labelled records. Labels come from the fixed
    formula plus noise, so the forest learns the same general rule (warm, humid, wet
    conditions and visible symptoms raise risk) but can also pick up curved, non-linear effects."""
    rng = np.random.default_rng(seed)
    t = rng.uniform(5, 40, n)
    h = rng.uniform(20, 100, n)
    m = rng.uniform(5, 100, n)
    sick = rng.random(n) < 0.5
    sym = np.where(sick, rng.beta(5, 1, n), rng.beta(1, 8, n))
    score = rule_score(t, h, m, sym) + rng.normal(0, 0.05, n)
    return np.column_stack([t, h, m, sym]), np.digitize(score, [0.35, 0.65])


def csv_data(path):
    X, y = [], []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            X.append([float(row[k]) for k in FEATURES])
            y.append(LEVELS.index(row["risk"].strip().title()))
    X, y = np.array(X), np.array(y)
    if len(y) < 30 or len(set(y)) < 2:
        raise ValueError("need at least 30 rows covering at least 2 risk levels")
    return X, y


def train_risk_model():
    source = "synthetic"
    X = y = None
    if os.path.exists(RISK_DATA_PATH):
        try:
            X, y = csv_data(RISK_DATA_PATH)
            source = "csv"
        except Exception as e:
            print(f"Could not use {RISK_DATA_PATH} ({e}); using generated example data instead.")
    if X is None:
        X, y = synthetic_data()

    def forest():
        return RandomForestClassifier(n_estimators=200, max_depth=8, min_samples_leaf=5,
                                      random_state=42, n_jobs=1)

    idx = np.random.default_rng(0).permutation(len(y))  # quick 80/20 check, then train on everything
    cut = int(0.8 * len(y))
    check = forest().fit(X[idx[:cut]], y[idx[:cut]])
    acc = float((check.predict(X[idx[cut:]]) == y[idx[cut:]]).mean())
    clf = forest().fit(X, y)
    joblib.dump({"model": clf, "source": source}, RISK_MODEL_PATH)
    print(f"Risk model: Random Forest trained on {source} data ({len(y)} rows, hold-out accuracy {acc:.2f})")
    return clf, source


def load_risk_model():
    if RandomForestClassifier is None:
        return None, "rule"
    try:
        newer_data = os.path.exists(RISK_DATA_PATH) and (
            not os.path.exists(RISK_MODEL_PATH) or os.path.getmtime(RISK_DATA_PATH) > os.path.getmtime(RISK_MODEL_PATH))
        if os.path.exists(RISK_MODEL_PATH) and not newer_data:
            d = joblib.load(RISK_MODEL_PATH)
            print(f"Risk model: loaded saved Random Forest ({d['source']} data)")
            return d["model"], d["source"]
        return train_risk_model()
    except Exception as e:
        print("Random Forest unavailable, using the fixed risk formula:", e)
        return None, "rule"


RF, RF_SOURCE = load_risk_model()


def risk():
    s, a = S["sensors"], S["analysis"]
    if not s or not a:
        return None
    t, h, m, sym = s["temperature_c"], s["humidity_pct"], s["soil_moisture_pct"], a["symptom"]
    key = (s["ts"], a["image_ts"], sym)
    if S["risk_cache"] and S["risk_cache"][0] == key:  # dashboard polls every 5 s, avoid re-predicting
        return S["risk_cache"][1]
    parts = {  # how strongly each condition favours disease (0-1), shown as bars on the dashboard
        "humidity": float(ramp(h, 60, 90)),
        "temperature": float(temp_score(t)),
        "soil": float(ramp(m, 40, 80)),
    }
    out = {"parts": parts, "symptom": sym, "method": "rule"}
    if RF is not None:
        probs = np.zeros(3)
        probs[RF.classes_.astype(int)] = RF.predict_proba([[t, h, m, sym]])[0]
        score = float(probs @ CENTERS)  # probability-weighted position on the 0-1 gauge
        out.update(
            method="rf",
            probs={LEVELS[i]: float(probs[i]) for i in range(3)},
            importance=dict(zip(["temperature", "humidity", "soil", "symptom"],
                                (float(v) for v in RF.feature_importances_))),
            trained_on=RF_SOURCE,
        )
    else:
        score = float(rule_score(t, h, m, sym))
    out.update(score=score, level=level_of(score))
    S["risk_cache"] = (key, out)
    return out


def store_image(jpeg):
    Image.open(io.BytesIO(jpeg)).verify()  # reject garbage / truncated uploads
    ts = now()
    a = analyze(jpeg, ts)
    with lock:
        S["image"], S["image_ts"], S["analysis"], S["want_capture"] = jpeg, ts, a, False


# ---------------------------------------------------------------- dashboard API
@app.get("/")
def index():
    return send_from_directory(HERE, "index.html")


@app.get("/api/state")
def state():
    with lock:
        return jsonify(analysis=S["analysis"], sensors=S["sensors"], risk=risk())


@app.get("/api/image")
def image():
    with lock:
        if not S["image"]:
            abort(404)
        r = send_file(io.BytesIO(S["image"]), mimetype="image/jpeg")
    r.headers["Cache-Control"] = "no-store"
    return r


@app.post("/api/capture")
def capture():
    if CAM_URL:  # option A: backend fetches the still from the camera's local IP
        try:
            store_image(requests.get(CAM_URL, timeout=10).content)
        except Exception as e:
            return jsonify(error=str(e)), 502
    else:        # option B: flag it; the camera picks it up on its next poll
        S["want_capture"] = True
    return jsonify(ok=True)


@app.post("/api/analyze")
def reanalyze():
    with lock:
        if not S["image"]:
            return jsonify(error="no photo"), 400
        S["analysis"] = analyze(S["image"], S["image_ts"])
    return jsonify(ok=True)


@app.post("/api/upload")
def upload():
    try:
        store_image(request.get_data())
    except Exception:
        return jsonify(error="bad image"), 400
    return jsonify(ok=True)


# ---------------------------------------------------------------- ESP32 API
@app.post("/api/sensors")
def sensors():
    device_auth()
    j = request.get_json(force=True)
    try:
        s = {k: float(j[k]) for k in ("temperature_c", "humidity_pct", "soil_moisture_pct")}
    except (KeyError, TypeError, ValueError):
        return jsonify(error="need temperature_c, humidity_pct, soil_moisture_pct"), 400
    s["ts"] = now()  # server clock, so the ESP32 needs no NTP
    with lock:
        S["sensors"] = s
    return jsonify(ok=True)


@app.get("/api/cam/poll")
def cam_poll():
    device_auth()
    with lock:
        want, S["want_capture"] = S["want_capture"], False
    return jsonify(capture=want)


@app.post("/api/cam/upload")
def cam_upload():
    device_auth()
    try:
        store_image(request.get_data())
    except Exception:
        return jsonify(error="bad image"), 400
    return jsonify(ok=True)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
