#!/usr/bin/env bash
set -euo pipefail

# Bootstrap Ubuntu Linux Azure VM (e.g., B1s / B2s) for GridGuard Docker deployment
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg ufw certbot git

# Add 2GB swap on small Azure VMs (B1s/B1ms) so pip & frontend Vite builds do not OOM
if ! swapon --show | grep -q '/swapfile'; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin

sudo usermod -aG docker "$USER"

# UFW Firewall: allow SSH, HTTP, HTTPS only (also open 80/443 in Azure Portal NSG).
# Never expose PostgreSQL (5432) or Uvicorn (8000) publicly.
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable

echo "Azure VM prepared. Re-login (or run 'newgrp docker'), clone repo, create .env, and run:"
echo "  docker compose -f infrastructure/docker-compose.yml up -d --build"
