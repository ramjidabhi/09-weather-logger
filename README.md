# 09 - Weather Query & Logger

A city weather inspection dashboard with PostgreSQL history logging.

- **Backend**: Python 3.11 (Flask + Psycopg2 + Gunicorn)
- **Database**: PostgreSQL 16
- **Frontend**: Responsive Tailwind CSS UI with temperature display
- **Port**: `8009`

## Core Functionalities
1. **Weather Lookup**: Queries live meteorological conditions (temperature, condition, humidity) for any city.
2. **PostgreSQL History Logging**: Automatically records every query with timestamp and conditions for audit and tracking.

## Manual Docker Build & Run
```bash
# 1. Build your Docker image
docker build -t 09-weather-logger .

# 2. Run the container manually
docker run -d -p 8009:8009 --name 09-weather-logger-app 09-weather-logger
```
Visit: http://localhost:8009

