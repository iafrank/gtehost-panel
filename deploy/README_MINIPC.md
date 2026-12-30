# Despliegue de GTEHOST en MiniPC (Debian 13)

## 1. Instalar Python, Git y los 3 Java (8, 17 y 21)
sudo apt update && sudo apt install -y git python3 python3-venv python3-pip wget apt-transport-https gpg

# Repositorio oficial de Adoptium (Temurin) para tener Java 8, 17 y 21
wget -qO - https://packages.adoptium.net/artifactory/api/gpg/key/public | gpg --dearmor | sudo tee /etc/apt/trusted.gpg.d/adoptium.gpg > /dev/null
echo "deb https://packages.adoptium.net/artifactory/deb bookworm main" | sudo tee /etc/apt/sources.list.d/adoptium.list
sudo apt update
sudo apt install -y temurin-8-jdk temurin-17-jdk temurin-21-jdk

## 2. Clonar el proyecto y preparar el entorno
git clone <URL_DE_TU_REPO> panel_minecraft
cd panel_minecraft/panel_minecraft
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Crear .env con DJANGO_DEBUG=False y las rutas de Java:
# JAVA_8_BIN=/usr/lib/jvm/temurin-8-jdk-amd64/bin/java
# JAVA_17_BIN=/usr/lib/jvm/temurin-17-jdk-amd64/bin/java
# JAVA_21_BIN=/usr/lib/jvm/temurin-21-jdk-amd64/bin/java
# MC_BASE_DIR=/srv/minecraft

python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser

## 3. Activar los 2 servicios 24/7 (Panel + Agente)
sudo cp deploy/gtehost-web.service /etc/systemd/system/
sudo cp deploy/gtehost-agent.service /etc/systemd/system/
# Editar ambos archivos para poner tu usuario real:
sudo nano /etc/systemd/system/gtehost-web.service
sudo nano /etc/systemd/system/gtehost-agent.service

sudo systemctl daemon-reload
sudo systemctl enable --now gtehost-agent gtehost-web

## 4. Publicar el Panel en Internet GRATIS (sin abrir puertos) — Tailscale Funnel
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale funnel --bg 8000
# Te dará una URL fija HTTPS tipo: https://minipc.xxxx.ts.net

## 5. Publicar Minecraft GRATIS (sin abrir puertos) — Playit.gg
curl -SsL https://playit-cloud.github.io/ppa/key.gpg | gpg --dearmor | sudo tee /etc/apt/trusted.gpg.d/playit.gpg > /dev/null
echo "deb [signed-by=/etc/apt/trusted.gpg.d/playit.gpg] https://playit-cloud.github.io/ppa/data ./" | sudo tee /etc/apt/sources.list.d/playit-cloud.list
sudo apt update && sudo apt install -y playit
sudo systemctl enable --now playit
# Corré 'playit' una vez para vincular tu cuenta y crear el túnel TCP al puerto 25565.
# Copiá la dirección fija (ej. xxxx.gl.joinmc.link) y pegala en Configuración > IP del Servidor.