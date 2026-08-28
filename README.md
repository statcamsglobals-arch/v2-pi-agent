# StatsCams Pi Agent — Deployment Guide

A step-by-step checklist for setting up `pi-agent` on a fresh Raspberry Pi.

---

## Prerequisites

- Fresh Raspberry Pi with Raspberry Pi OS
- SSH access to the Pi
- AWS credentials (Access Key, Secret Key, Region, Bucket)
- Access to the `pi-agent` repo or project folder

---

## Step 1 — SSH Into the Pi

```bash
ssh pi@<PI_IP>
```

---

## Step 2 — Clone / Copy the Code

```bash
cd ~
git clone <repo-url> pi-agent
cd pi-agent
```

> Alternatively, copy the project folder manually via `scp` or a USB drive.

---

## Step 3 — Create the Configuration File

```bash
mv config.example.py config.py
add
YOUTUBE_STREAM_KEY = os.environ.get("YOUTUBE_STREAM_KEY", "")
```

Verify it's there:

```bash
ls
# Expected output includes: config.py
```

---

## Step 4 — Create a Python Virtual Environment

Install `venv` if not already present:

```bash
sudo apt update
sudo apt install python3-venv python3-pip -y
```

Create and activate the environment:

```bash
cd ~/pi-agent
python3 -m venv venv
source venv/bin/activate
```

---

## Step 5 — Install Dependencies

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

If `requirements.txt` is incomplete, install manually:

```bash
pip install paho-mqtt
pip install psutil
```

Verify installed packages:

```bash
pip list
```

---

## Step 6 — Create the Video Storage Directory

> ⚠️ **This step was missing on the new Pi and caused a crash. Don't skip it.**

```bash
mkdir -p /home/pi/videos
sudo chown -R pi:pi /home/pi/videos
```

Verify:

```bash
ls -ld /home/pi/videos
```

---

## Step 7 — Configure AWS Credentials

The project reads the following environment variables:

| Variable | Description |
|---|---|
| `AWS_ACCESS_KEY` | AWS access key ID |
| `AWS_SECRET_KEY` | AWS secret access key |
| `AWS_REGION` | e.g. `ap-south-1` |
| `AWS_BUCKET` | e.g. `statslane-newdata` |

**Current setup:** inject them directly into the systemd service file (see Step 8).

---

## Step 8 — Create the systemd Service

```bash
sudo nano /etc/systemd/system/pi-agent.service
```

Paste the following, filling in your AWS credentials:

```ini
[Unit]
Description=Pi Agent Service
After=network.target

[Service]
User=pi
WorkingDirectory=/home/pi/pi-agent
ExecStart=/home/pi/pi-agent/venv/bin/python /home/pi/pi-agent/main.py
Restart=always
Environment=AWS_ACCESS_KEY=...
Environment=AWS_SECRET_KEY=...
Environment=AWS_REGION=ap-south-1
Environment=AWS_BUCKET=statslane-newdata
Environment=YOUTUBE_STREAM_KEY=your-actual-key-for-this-device

[Install]
WantedBy=multi-user.target
```

---

## Step 9 — Reload systemd

```bash
sudo systemctl daemon-reload
```

Enable auto-start on boot:

```bash
sudo systemctl enable pi-agent
```

---

## Step 10 — Start the Service

```bash
sudo systemctl start pi-agent
sudo systemctl status pi-agent
```

Expected output:

```
Active: active (running)
```

---

## Debugging

### View live logs

```bash
sudo journalctl -u pi-agent -f
```

### View recent logs

```bash
sudo journalctl -u pi-agent -n 100 --no-pager
```

### Service crashes with "Start request repeated too quickly"

```bash
sudo systemctl reset-failed pi-agent
sudo systemctl start pi-agent
```

---

## 🥇 Golden Rule — Test Manually First

Before fighting systemd, always run directly:

```bash
cd ~/pi-agent
source venv/bin/activate
python main.py
```

This gives you the **full Python traceback immediately**. Once it runs without errors manually, the service almost always works.

---

## Verify External Dependencies

### MQTT Broker

Configured in `config.py`:

```python
MQTT_BROKER = "43.204.227.80"
MQTT_PORT = 1883
```

Test connectivity:

```bash
ping 43.204.227.80
```

### AWS Credentials

Check what the service sees:

```bash
sudo systemctl cat pi-agent
# or
sudo systemctl show pi-agent | grep Environment
```

### Camera

```bash
libcamera-hello   # newer Raspberry Pi OS
# or
rpicam-hello      # older versions
```

---

## Common Issues & Fixes

| Error | Fix |
|---|---|
| `ModuleNotFoundError: paho` | `pip install paho-mqtt` |
| `ModuleNotFoundError: psutil` | `pip install psutil` |
| `AWS_ACCESS_KEY not set` | Add env vars to the systemd service file |
| `FileNotFoundError: /home/pi/videos` | `mkdir -p /home/pi/videos` |
| `Start request repeated too quickly` | `systemctl reset-failed pi-agent` |
