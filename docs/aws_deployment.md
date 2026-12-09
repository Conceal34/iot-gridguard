# GridGuard Docker & AWS EC2 Deployment Guide

## 1. Local Full-Stack Run (Docker Compose)

1. Copy `.env.example` to `.env` and set strong values for `POSTGRES_PASSWORD` and `GRIDGUARD_API_KEY`:
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL, FastAPI backend (runs Alembic migrations automatically), React frontend, and Nginx proxy:
   ```bash
   docker compose -f infrastructure/docker-compose.yml up -d --build
   ```
3. Verify health:
   ```bash
   curl http://localhost/api/v1/health
   ```
   Open `http://localhost` for the web dashboard (or `?mode=mobile` for the mobile view).

---

## 2. AWS EC2 Production Deployment

### Security Group & Firewall Rules
- **Inbound allowed:**
  - `22/tcp` (SSH — restrict to your own IP)
  - `80/tcp` (HTTP — Let's Encrypt validation + redirect to HTTPS)
  - `443/tcp` (HTTPS — ESP32 batches, Web dashboard, Android APK)
- **NEVER expose:** `5432/tcp` (PostgreSQL) or `8000/tcp` publicly (`docker-compose.yml` binds `8000` to `127.0.0.1` only).

### Provision & Deploy
1. Launch an Ubuntu EC2 instance (`t3.small` or `t3.micro` with swap for ML packages) and SSH in.
2. Clone the repository and run `bash infrastructure/aws/setup_ec2.sh`.
3. Obtain TLS certificates for your domain with Certbot (`certbot certonly --standalone -d your-domain.com`), copy `fullchain.pem` and `privkey.pem` into `infrastructure/nginx/certs/`, and uncomment the `443` server block + HTTP redirect in `infrastructure/nginx/default.conf`.
4. Create `.env` from `.env.example` (`REQUIRE_API_KEY=true`, strong `GRIDGUARD_API_KEY`, strong `POSTGRES_PASSWORD`).
5. Launch:
   ```bash
   docker compose -f infrastructure/docker-compose.yml up -d --build
   ```
6. Update `SERVER_URL` (`https://your-domain.com/api/v1/readings/batch`) and `API_KEY` in `arduino/iot-gridguard-arduino/iot-gridguard-arduino.ino` and flash the ESP32.

### Backups & Evolution
- Run `bash infrastructure/aws/backup_postgres.sh` via daily `cron` to dump gzipped SQL backups.
- Future migration: swap `DATABASE_URL` in `.env` to point directly to Amazon RDS PostgreSQL without changing application code.
