# GridGuard Azure Linux VM Deployment Guide

## 1. Azure Portal Networking (NSG Inbound Rules)
In **Azure Portal -> Virtual Machine -> Networking -> Network settings**, add inbound port rules:
- **Allowed:** `22` (SSH — restrict source to your IP), `80` (HTTP), `443` (HTTPS).
- **Do NOT open:** `5432` (PostgreSQL) or `8000` (FastAPI is bound to `127.0.0.1` and proxied by Nginx).

---

## 2. Bootstrap the Azure Linux VM
SSH into your Azure VM:
```bash
ssh -i path/to/your-key.pem azureuser@<AZURE_VM_PUBLIC_IP>
```

Clone the repository and run the setup script (installs Docker, Compose, 2 GB swap for low-RAM VMs, and UFW firewall):
```bash
git clone https://github.com/Conceal34/iot-gridguard.git
cd iot-gridguard
bash infrastructure/azure/setup_azure_vm.sh
newgrp docker
```

---

## 3. Configure Secrets & Launch Stack
Create `.env` from `.env.example` (never commit `.env`):
```bash
cp .env.example .env
nano .env
```
Set strong values for:
- `POSTGRES_USER=gridguard`
- `POSTGRES_PASSWORD=<STRONG_DB_PASSWORD>`
- `DATABASE_URL=postgresql+psycopg://gridguard:<STRONG_DB_PASSWORD>@db:5432/gridguard`
- `GRIDGUARD_API_KEY=<STRONG_API_KEY>`
- `REQUIRE_API_KEY=true` (recommended for public cloud; set matching key in ESP32 `secrets.h` & APK Settings)

Start PostgreSQL, FastAPI (runs Alembic migrations automatically), React frontend, and Nginx proxy:
```bash
mkdir -p infrastructure/nginx/certs
docker compose -f infrastructure/docker-compose.yml up -d --build
```

Verify health:
```bash
curl http://localhost/api/v1/health
```
Open `http://<AZURE_VM_PUBLIC_IP>/` in your browser!

---

## 4. Enable HTTPS (When You Have a Domain)
1. Point an `A` DNS record (`your-domain.com`) to `<AZURE_VM_PUBLIC_IP>`.
2. Stop the `proxy` container temporarily, run Certbot, copy certs into `infrastructure/nginx/certs/`, and uncomment the `443` SSL block + HTTP-to-HTTPS redirect in `infrastructure/nginx/default.conf`:
   ```bash
   docker compose -f infrastructure/docker-compose.yml stop proxy
   sudo certbot certonly --standalone -d your-domain.com
   sudo cp /etc/letsencrypt/live/your-domain.com/fullchain.pem infrastructure/nginx/certs/
   sudo cp /etc/letsencrypt/live/your-domain.com/privkey.pem infrastructure/nginx/certs/
   docker compose -f infrastructure/docker-compose.yml up -d proxy
   ```

---

## 5. Point ESP32 & Android APK to Azure
- **ESP32 (`arduino/iot-gridguard-arduino/secrets.h`):**
  - `GRIDGUARD_SERVER_URL`: `"http://<AZURE_VM_PUBLIC_IP>/api/v1/readings/batch"` (or `"https://your-domain.com/api/v1/readings/batch"` once TLS is active)
  - `GRIDGUARD_API_KEY`: matching `GRIDGUARD_API_KEY` from `.env`
- **Android APK Settings:**
  - **API Base URL:** `http://<AZURE_VM_PUBLIC_IP>/api/v1` (or `https://your-domain.com/api/v1`)
  - **X-API-Key:** matching `GRIDGUARD_API_KEY`
