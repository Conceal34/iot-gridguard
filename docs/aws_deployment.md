# GridGuard Docker & AWS EC2 Deployment Guide

## 1. Local Full-Stack Run (Docker Compose)

1. Copy `.env.example` to `.env` and set strong values for `POSTGRES_PASSWORD`, `DATABASE_URL`, and `GRIDGUARD_API_KEY`:
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL, FastAPI backend (runs Alembic migrations automatically), React frontend, and Nginx proxy:
   ```bash
   docker compose --env-file .env -f infrastructure/docker-compose.yml up -d --build
   ```
   *(Passing `--env-file .env` ensures Compose variable substitution reads the repo-root `.env` rather than looking in `infrastructure/.env`.)*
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
  - `80/tcp` (HTTP — Let's Encrypt ACME validation + redirect to HTTPS)
  - `443/tcp` (HTTPS — ESP32 batches, Web dashboard, Android APK)
- **NEVER expose:** `5432/tcp` (PostgreSQL) or `8000/tcp` publicly (`docker-compose.yml` binds `8000` to `127.0.0.1` only).

### Provision & Deploy
1. Launch an Ubuntu EC2 instance (`t3.small` or `t3.micro` with swap for ML packages) and SSH in.
2. Clone the repository and run `bash infrastructure/aws/setup_ec2.sh`.
3. Create `.env` from `.env.example`:
   - Set `REQUIRE_API_KEY=true` and a strong `GRIDGUARD_API_KEY`.
   - Set a strong `POSTGRES_PASSWORD` and matching `DATABASE_URL`.
   - Set `CORS_ORIGINS=https://your-domain.com` (avoid `*` in production).
   - Optionally set `REQUIRE_API_KEY_FOR_READS=true` if dashboard reads should also require `X-API-Key`.
4. Obtain TLS certificates for your domain with Certbot:
   - Before starting `proxy` (or temporarily stopping `proxy`):
     `sudo certbot certonly --standalone -d your-domain.com`
   - Copy `fullchain.pem` and `privkey.pem` into `infrastructure/nginx/certs/` (`chmod 600` on `privkey.pem`), set `server_name your-domain.com;`, and uncomment the `443` server block + HTTP->HTTPS redirect in `infrastructure/nginx/default.conf`.
5. Launch:
   ```bash
   docker compose --env-file .env -f infrastructure/docker-compose.yml up -d --build
   ```
6. Copy `arduino/iot-gridguard-arduino/secrets.h.example` to `arduino/iot-gridguard-arduino/secrets.h` (gitignored), set `GRIDGUARD_WIFI_SSID`, `GRIDGUARD_WIFI_PASSWORD`, `GRIDGUARD_SERVER_URL` (`https://your-domain.com/api/v1/readings/batch`), and `GRIDGUARD_API_KEY`, then flash the ESP32. *(Note: `iot-gridguard-arduino.ino` currently calls `secureClient.setInsecure()` for `https://`; pin the root CA certificate for strict TLS validation.)*

### Backups & Evolution
- Schedule `bash /home/ubuntu/iot-gridguard/infrastructure/aws/backup_postgres.sh` via daily `cron` to dump gzipped SQL backups with 14-day retention.
- Future migration: swap `DATABASE_URL` in `.env` to point directly to Amazon RDS PostgreSQL without changing application code.
