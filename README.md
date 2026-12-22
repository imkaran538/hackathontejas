# IoT-Based Crop Health Monitoring & Disease Risk Prediction System

An IoT and Machine Learning-based crop monitoring system that combines environmental sensor data and leaf image analysis to estimate potential crop disease risk through a real-time web dashboard.

## Overview

This project integrates an ESP32-based IoT node, ESP32-CAM, Python backend, and Machine Learning models to monitor environmental conditions and analyse leaf images.

The system collects temperature, humidity, and soil moisture readings while capturing leaf images through an ESP32-CAM. A deep learning image classification model analyses the leaf, and a Random Forest model combines the environmental parameters with the visible-symptom signal to estimate the overall disease risk.

The results are displayed through an interactive web dashboard.

## System Architecture

```text
              FIELD MONITORING NODE
                      |
          +-----------+-----------+
          |                       |
       ESP32                  ESP32-CAM
          |                       |
   Sensor Readings          Leaf Image Capture
          |                       |
          +-----------+-----------+
                      |
                  Wi-Fi
                      |
               Python Backend
                 (Flask)
                      |
          +-----------+-----------+
          |                       |
     Sensor Data             Leaf Image
          |                       |
          |                MobileNetV2
          |              Image Classification
          |                       |
          +-----------+-----------+
                      |
             Random Forest Model
                      |
             Disease Risk Estimate
                      |
               Web Dashboard
                      |
           Real-Time Visualization
```

## Key Features

- **Environmental Monitoring:** Collects temperature, humidity, and soil moisture readings from the IoT node.
- **Leaf Image Acquisition:** Captures and uploads leaf images using ESP32-CAM.
- **Deep Learning-Based Analysis:** Uses a MobileNetV2-based image classification model to identify potential leaf conditions.
- **Disease Risk Estimation:** Combines environmental parameters and visible leaf symptoms using a Random Forest classifier.
- **Real-Time Dashboard:** Displays sensor readings, leaf analysis, model confidence, and estimated disease risk.
- **Remote Camera Triggering:** Allows users to request a new image capture directly from the web dashboard.
- **Hardware-Free Simulation:** Provides a Python simulator to test sensor communication and camera functionality without physical hardware.

## Technologies Used

| Category | Technology |
|---|---|
| Microcontroller | ESP32 |
| Camera Module | ESP32-CAM (AI-Thinker) |
| Programming Language | Python, C++ |
| Backend | Flask |
| Frontend | HTML, CSS, JavaScript |
| Deep Learning | MobileNetV2 |
| Machine Learning | Random Forest |
| ML Libraries | PyTorch, Transformers, Scikit-learn |
| Image Processing | Pillow, NumPy |
| Communication | Wi-Fi, HTTP/REST API |
| Development Environment | Arduino IDE, Python |

## Hardware Requirements

- ESP32-CAM (AI-Thinker)
- ESP32-compatible development environment
- Temperature and humidity sensing hardware
- Soil moisture sensing hardware
- Wi-Fi network
- Computer running the Python backend

**Note:** The current ESP32-CAM firmware uses predefined environmental sensor values for demonstration and integration testing. Actual sensor hardware integration can be implemented by replacing these fixed values with readings from physical sensors.

## Software Architecture

### 1. ESP32-CAM Firmware

File: `esp32_cam_node.ino`

The ESP32-CAM connects to the configured Wi-Fi network and communicates with the Flask backend.

Its primary functions include:

- Establishing and maintaining Wi-Fi connectivity.
- Sending environmental sensor values every 10 seconds.
- Polling the backend every 2 seconds for camera capture requests.
- Capturing leaf images when requested.
- Uploading JPEG images to the backend.
- Reporting camera availability through periodic polling.

The firmware uses the ESP32 camera interface and HTTPClient library.

### 2. Flask Backend

File: `server.py`

The Flask server acts as the central communication and processing unit.

Responsibilities:

- Receiving environmental sensor readings.
- Receiving and validating JPEG images.
- Processing leaf images using the MobileNetV2 model.
- Generating leaf classification results and confidence values.
- Calculating disease risk using a Random Forest classifier.
- Maintaining the latest sensor readings, image, and analysis.
- Serving dashboard data through REST API endpoints.

### 3. Machine Learning Models

**Leaf Disease Classification**

The project uses a pretrained MobileNetV2-based image classification model from Hugging Face:

`linkanjarad/mobilenet_v2_1.0_224-plant-disease-identification`

The model analyses uploaded leaf images and returns:

- Predicted leaf class.
- Classification confidence.
- Top three possible classifications.
- Visible-symptom probability.

**Disease Risk Prediction**

A Random Forest classifier with 200 decision trees estimates disease risk using four input features:

Temperature (°C)

Relative humidity (%)

Soil moisture (%)

**Visible-symptom probability**

The classifier produces probabilities for three risk categories:

Low

Moderate

High

The probabilities are converted into a continuous risk score between 0 and 1.

The model can be trained using labelled records from risk_training_data.csv. If this dataset is unavailable, generated example data is used.

If Scikit-learn is unavailable, the backend falls back to a predefined mathematical risk formula.

### Security and Configuration

The backend supports optional API-key authentication through the API_KEY environment variable.

ESP32 devices must provide the matching key through the X-Key HTTP header.

Do not commit Wi-Fi passwords, API keys, or other credentials to a public repository.

The backend restricts image uploads to 8 MB and validates uploaded images.

### Limitations

Environmental sensor readings in the current firmware are predefined demonstration values.

The Random Forest model initially uses generated example data unless a labelled training dataset is supplied.

The disease risk thresholds and environmental assumptions are generic and not calibrated against local outbreak records.

Image classification performance may vary with lighting, image quality, crop type, and field conditions.

A model prediction is an estimate and should not be treated as a confirmed agricultural diagnosis.

### Project Domain: Internet of Things (IoT) | Embedded Systems | Machine Learning | Deep Learning | Smart Agriculture
