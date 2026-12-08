#!/bin/bash
# Balam: activa usuario y contraseña para entrar al panel web (autenticación básica de nginx).
# Uso:  bash deploy/activar-login.sh            (usuario "admin")
#       bash deploy/activar-login.sh alejandro  (otro usuario)
# Se puede volver a correr para cambiar la contraseña.
set -e
CONF=/etc/nginx/sites-available/sentinelos
CLAVES=/etc/nginx/balam.htpasswd
USUARIO="${1:-admin}"

echo "Escribe la contraseña para el usuario '$USUARIO' (no se ve mientras escribes):"
HASH=$(openssl passwd -apr1)
echo "$USUARIO:$HASH" | sudo tee "$CLAVES" >/dev/null
sudo chown root:www-data "$CLAVES"
sudo chmod 640 "$CLAVES"

if ! sudo grep -q "auth_basic" "$CONF"; then
  sudo cp "$CONF" "$CONF.antes-del-login"          # respaldo por si algo sale mal
  sudo python3 - "$CONF" <<'PY'
import sys
ruta = sys.argv[1]
lineas = open(ruta).read().splitlines(keepends=True)
for i, linea in enumerate(lineas):
    if "listen 80" in linea:
        sangria = linea[:len(linea) - len(linea.lstrip())]
        lineas[i + 1:i + 1] = [f'{sangria}auth_basic "Balam";\n',
                               f'{sangria}auth_basic_user_file /etc/nginx/balam.htpasswd;\n']
        break
else:
    sys.exit("No encontré la línea 'listen 80' en la configuración de nginx")
open(ruta, "w").write("".join(lineas))
PY
fi

if sudo nginx -t; then
  sudo systemctl reload nginx
  echo "Listo: el panel ahora pide usuario '$USUARIO' y su contraseña."
else
  echo "nginx encontró un error; restaurando la configuración anterior."
  [ -f "$CONF.antes-del-login" ] && sudo cp "$CONF.antes-del-login" "$CONF" && sudo nginx -t && sudo systemctl reload nginx
  exit 1
fi
