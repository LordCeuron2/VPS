#!/bin/bash
set -e

APP_DIR="/var/www/financeiro"
DOMAIN="seu-dominio.com"
MASTER_USER="lordceuron@gmail.com"
MASTER_PASS="Novavida@2"

echo "=== Atualizando sistema ==="
apt update && apt upgrade -y
apt install -y python3 python3-pip python3-venv nginx git

echo "=== Criando diretorio da app ==="
mkdir -p "$APP_DIR"
cd "$APP_DIR"

echo "=== Copiando arquivos ==="
cp -r ~/cfp/* "$APP_DIR/"

echo "=== Criando virtualenv ==="
python3 -m venv venv
source venv/bin/activate

echo "=== Instalando dependencias ==="
pip install --upgrade pip
pip install -r requirements.txt

echo "=== Configurando systemd ==="
cat > /etc/systemd/system/financeiro.service << 'SERVICE'
[Unit]
Description=CeuronFinance Flask App
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/var/www/financeiro
Environment="PATH=/var/www/financeiro/venv/bin"
Environment="PORT=8765"
ExecStart=/var/www/financeiro/venv/bin/gunicorn -c /var/www/financeiro/deploy/gunicorn.conf.py app:app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
SERVICE

systemctl daemon-reload
systemctl enable financeiro
systemctl start financeiro

echo "=== Configurando Nginx ==="
cat > /etc/nginx/sites-available/financeiro << 'NGINX'
server {
    listen 80;
    server_name _;

    location / {
        proxy_pass http://127.0.0.1:8765;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
NGINX

ln -sf /etc/nginx/sites-available/financeiro /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl restart nginx

echo "=== Configurando firewall ==="
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

echo ""
echo "=== DEPLOY CONCLUIDO ==="
echo "App rodando em http://$(curl -s ifconfig.me)"
echo ""
echo "Para configurar dominio:"
echo "1. Edite /etc/nginx/sites-available/financeiro"
echo "2. Troque 'server_name _;' por 'server_name $DOMAIN;'"
echo "3. systemctl restart nginx"
echo ""
echo "Para SSL (HTTPS):"
echo "apt install -y certbot python3-certbot-nginx"
echo "certbot --nginx -d $DOMAIN"
