from flask import Flask, request, jsonify, render_template
import psycopg2
from psycopg2.extras import RealDictCursor
import os
import time
import hashlib
import random
import requests

app = Flask(__name__)

# BEGIN auto-monitoring
import monitoring
if not monitoring.init_monitoring(app):
    raise RuntimeError("auto-monitoring failed to attach to app")
# END auto-monitoring

DB_HOST = os.getenv("DB_HOST", "postgres")
DB_NAME = os.getenv("DB_NAME", "weatherdb")
DB_USER = os.getenv("DB_USER", "weatheruser")
DB_PASS = os.getenv("DB_PASS", "weatherpass")
DB_PORT = os.getenv("DB_PORT", "5432")

def get_db():
    retries = 5
    while retries > 0:
        try:
            return psycopg2.connect(
                host=DB_HOST,
                dbname=DB_NAME,
                user=DB_USER,
                password=DB_PASS,
                port=DB_PORT
            )
        except Exception:
            retries -= 1
            time.sleep(2)
    raise Exception("Could not connect to database")

def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS weather_logs (
            id SERIAL PRIMARY KEY,
            city VARCHAR(100) NOT NULL,
            temp_c NUMERIC(4,1) NOT NULL,
            condition VARCHAR(50) NOT NULL,
            humidity INT NOT NULL,
            queried_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.commit()
    cur.close()
    conn.close()

init_db()

def fetch_weather(city_name):
    # Try open-meteo geocoding, fallback to deterministic hash simulation if offline
    try:
        geo_url = f"https://geocoding-api.open-meteo.com/v1/search?name={city_name}&count=1"
        geo_res = requests.get(geo_url, timeout=3).json()
        if "results" in geo_res and len(geo_res["results"]) > 0:
            lat = geo_res["results"][0]["latitude"]
            lon = geo_res["results"][0]["longitude"]
            w_url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current_weather=true"
            w_res = requests.get(w_url, timeout=3).json()
            cw = w_res.get("current_weather", {})
            temp = cw.get("temperature", 22.0)
            code = cw.get("weathercode", 0)
            cond = "Sunny" if code <= 1 else ("Cloudy" if code <= 3 else "Rainy")
            return float(temp), cond, random.randint(45, 80)
    except Exception:
        pass

    # Deterministic simulation fallback
    h = int(hashlib.md5(city_name.lower().encode()).hexdigest(), 16)
    temp = round(10.0 + (h % 250) / 10.0, 1) # between 10.0 and 35.0 C
    conditions = ["Sunny", "Partly Cloudy", "Rainy", "Breezy", "Clear Sky"]
    cond = conditions[h % len(conditions)]
    humidity = 40 + (h % 50)
    return temp, cond, humidity

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/weather", methods=["GET"])
def get_logs():
    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM weather_logs ORDER BY queried_at DESC LIMIT 20")
    logs = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify(logs)

@app.route("/api/weather", methods=["POST"])
def query_weather():
    data = request.get_json() or {}
    city = data.get("city", "").strip()
    if not city:
        return jsonify({"error": "City name is required"}), 400

    temp, cond, humidity = fetch_weather(city)

    conn = get_db()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute(
        "INSERT INTO weather_logs (city, temp_c, condition, humidity) VALUES (%s, %s, %s, %s) RETURNING *",
        (city.title(), temp, cond, humidity)
    )
    result = cur.fetchone()
    conn.commit()
    cur.close()
    conn.close()

    return jsonify(result), 201

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8009)
