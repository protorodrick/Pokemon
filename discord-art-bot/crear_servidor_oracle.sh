#!/bin/bash
# Prepara tu cuenta gratis de Oracle Cloud para el servidor del bot "Solo Arte".
# Se ejecuta en Cloud Shell (la terminal de la página de Oracle) pegando el comando que copia
# preparar_servidor.bat. Solo crea cosas "Always Free" (gratis para siempre).
#
# Oracle casi nunca tiene libre un servidor gratis justo cuando uno lo pide, así que este script NO se
# queda esperando: crea la red, le da a tu laptop una llave para pedirle a Oracle el servidor, y le manda
# los datos de tu cuenta por un mensaje privado de Discord (no son secretos; la laptop lo lee y lo borra).
# Desde ahí, tu laptop intenta crear el servidor sola cada pocos minutos hasta conseguirlo, lo instala y
# te avisa (ver segundo_plano.py). Si el servidor ya existe, además le manda tu .env nuevo y reinicia el bot.
# (Con el comando de versiones anteriores, sin la llave de la laptop, intenta crear el servidor desde aquí.)
set -u
INICIO_B64="${1:-}"  # el script que instala el bot en el servidor (lleva tu .env), en base64
LLAVE_B64="${2:-}"   # la llave pública SSH de tu laptop (para servidor.bat), en base64
API_B64="${3:-}"     # la llave pública con la que tu laptop le pide cosas a Oracle, en base64
NOMBRE=solo-arte
FORMA=VM.Standard.A1.Flex
OCPUS=1
MEMORIA=1
MINUTOS_REINTENTO="${MINUTOS_REINTENTO:-45}"  # (Cloud Shell se cierra tras 60 minutos sin usarlo)
ESPERA_REINTENTO="${ESPERA_REINTENTO:-90}"    # segundos entre cada vuelta por todas las zonas
PAUSA_ZONAS="${PAUSA_ZONAS:-10}"              # segundos entre zona y zona (Oracle limita los intentos seguidos)
MINUTOS_INSTALACION="${MINUTOS_INSTALACION:-15}"
export SUPPRESS_LABEL_WARNING=True

paso() { echo; echo ">> $*"; }
fallar() { echo; echo "  *** $*"; echo; exit 1; }
fallar_oci() { echo; tail -n 6 "$ERR" 2>/dev/null | sed 's/^/    /'; fallar "$@"; }
vacio() { [ -z "$1" ] || [ "$1" = "null" ]; }

echo
echo "  =========================================================="
echo "    Creando el servidor del bot Solo Arte (gratis, Always Free)"
echo "    No cierres esta pagina hasta que diga LISTO."
echo "  =========================================================="
command -v oci >/dev/null || fallar "Esto se pega en Cloud Shell, la terminal de la pagina de Oracle Cloud."
vacio "$INICIO_B64" && fallar "Falta el codigo. Abre preparar_servidor.bat otra vez y vuelve a pegar."
TMP=$(mktemp -d) && trap 'rm -rf "$TMP"' EXIT
ERR="$TMP/error"  # los mensajes de Oracle se guardan aqui y solo se muestran si algo falla
echo "$INICIO_B64" | base64 -d > "$TMP/inicio.sh" 2>/dev/null && head -1 "$TMP/inicio.sh" | grep -q '^#!/bin/bash' \
  || fallar "El codigo pegado esta incompleto. Abre preparar_servidor.bat otra vez y vuelve a pegar."

# Tu cuenta (se crea todo en el compartimento principal)
C="${OCI_TENANCY:-}"
vacio "$C" && C=$(grep -m1 '^ *tenancy *=' "${OCI_CLI_CONFIG_FILE:-/etc/oci/config}" 2>/dev/null | cut -d= -f2 | tr -d ' ')
vacio "$C" && C=$(oci os ns get-metadata --query 'data."default-s3-compartment-id"' --raw-output 2>/dev/null)
vacio "$C" && fallar "No pude identificar tu cuenta de Oracle. Cierra Cloud Shell, abrelo de nuevo y vuelve a pegar."

# Llaves SSH: la de tu laptop (servidor.bat) y una de Cloud Shell (para revisar la instalacion desde aqui)
[ -f ~/.ssh/solo_arte ] || { mkdir -p ~/.ssh && ssh-keygen -q -t ed25519 -N "" -C cloudshell -f ~/.ssh/solo_arte; } >/dev/null 2>&1
{ vacio "$LLAVE_B64" || echo "$LLAVE_B64" | base64 -d; echo; cat ~/.ssh/solo_arte.pub; } 2>/dev/null | grep '^ssh-' > "$TMP/llaves.pub"
SSH="ssh -i $HOME/.ssh/solo_arte -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=10 -o LogLevel=ERROR"

ip_de() { oci compute instance list-vnics --instance-id "$1" --query 'data[0]."public-ip"' --raw-output 2>/dev/null; }

# 1) Red con salida a internet (si ya existe, se reutiliza)
preparar_red() {
  VCN=$(oci network vcn list -c "$C" --display-name solo-arte-red --query 'data[0].id' --raw-output 2>/dev/null)
  if vacio "$VCN"; then
    VCN=$(oci network vcn create -c "$C" --cidr-block 10.0.0.0/16 --display-name solo-arte-red --dns-label soloarte \
      --wait-for-state AVAILABLE --query 'data.id' --raw-output 2>"$ERR") || fallar_oci "No pude crear la red."
  fi
  IGW=$(oci network internet-gateway list -c "$C" --vcn-id "$VCN" --query 'data[0].id' --raw-output 2>/dev/null)
  if vacio "$IGW"; then
    IGW=$(oci network internet-gateway create -c "$C" --vcn-id "$VCN" --is-enabled true --display-name solo-arte-internet \
      --wait-for-state AVAILABLE --query 'data.id' --raw-output 2>"$ERR") || fallar_oci "No pude crear la salida a internet."
  fi
  RT=$(oci network vcn get --vcn-id "$VCN" --query 'data."default-route-table-id"' --raw-output 2>"$ERR")
  vacio "$RT" && fallar_oci "No pude leer la red."
  oci network route-table update --rt-id "$RT" --force --wait-for-state AVAILABLE \
    --route-rules "[{\"destination\":\"0.0.0.0/0\",\"destinationType\":\"CIDR_BLOCK\",\"networkEntityId\":\"$IGW\"}]" \
    >/dev/null 2>"$ERR" || fallar_oci "No pude conectar la red a internet."
  SUBRED=$(oci network subnet list -c "$C" --vcn-id "$VCN" --query 'data[0].id' --raw-output 2>/dev/null)
  if vacio "$SUBRED"; then
    SUBRED=$(oci network subnet create -c "$C" --vcn-id "$VCN" --cidr-block 10.0.0.0/24 --display-name solo-arte-subred \
      --dns-label publica --wait-for-state AVAILABLE --query 'data.id' --raw-output 2>"$ERR") || fallar_oci "No pude crear la subred."
  fi
}

# 2) La llave de tu laptop y los datos de tu cuenta, para que la laptop cree el servidor sola
conectar_laptop() {
  paso "Conectando tu laptop con tu cuenta de Oracle..."
  echo "$API_B64" | base64 -d > "$TMP/api.pem" 2>/dev/null; grep -q "BEGIN PUBLIC KEY" "$TMP/api.pem" \
    || fallar "El codigo pegado esta incompleto. Abre preparar_servidor.bat otra vez y vuelve a pegar."
  local config="${OCI_CLI_CONFIG_FILE:-/etc/oci/config}" usuario="${OCI_CS_USER_OCID:-}" region="${OCI_REGION:-}" huella ya respuesta
  vacio "$usuario" && usuario=$(grep -m1 '^ *user *=' "$config" 2>/dev/null | cut -d= -f2 | tr -d ' ')
  if vacio "$usuario" && [ "$(oci iam user list -c "$C" --all --query 'length(data)' --raw-output 2>/dev/null)" = 1 ]; then
    usuario=$(oci iam user list -c "$C" --query 'data[0].id' --raw-output 2>/dev/null)
  fi
  vacio "$usuario" && fallar "No pude identificar tu usuario de Oracle. Mandame una captura de esta pantalla."
  vacio "$region" && region=$(grep -m1 '^ *region *=' "$config" 2>/dev/null | cut -d= -f2 | tr -d ' ')
  vacio "$region" && region=$(oci iam region-subscription list --tenancy-id "$C" \
    --query 'data[?"is-home-region"] | [0]."region-name"' --raw-output 2>/dev/null)
  vacio "$region" && fallar "No pude identificar la region de tu cuenta. Mandame una captura de esta pantalla."
  huella=$(python3 -c 'import base64, hashlib, re, sys
h = hashlib.md5(base64.b64decode(re.sub(r"-----[^-]+-----|\s", "", open(sys.argv[1]).read()))).hexdigest()
print(":".join(h[i:i + 2] for i in range(0, 32, 2)))' "$TMP/api.pem")
  ya=$(oci iam user api-key list --user-id "$usuario" --query "length(data[?fingerprint=='$huella'])" --raw-output 2>/dev/null)
  if [ "$ya" != 1 ]; then
    oci iam user api-key upload --user-id "$usuario" --key-file "$TMP/api.pem" >/dev/null 2>"$ERR" || {
      grep -qiE 'limit|maximum' "$ERR" && fallar_oci "Tu usuario de Oracle ya tiene 3 llaves API (el maximo). Borra una que no uses en:
      icono de tu perfil (arriba a la derecha) - Mi perfil - Claves API. Despues vuelve a pegar el comando."
      fallar_oci "Oracle no acepto la llave de tu laptop (mensaje de arriba). Mandame una captura."
    }
  fi
  # Los datos (no son secretos) van por un mensaje privado de Discord que el bot de tu laptop lee y borra
  respuesta=$(python3 - "$TMP/inicio.sh" "$C" "$usuario" "$region" "$SUBRED" "$huella" "$(cat ~/.ssh/solo_arte.pub 2>/dev/null)" <<'PY'
import base64, json, os, re, sys, urllib.error, urllib.request
inicio, tenancy, user, region, subred, huella, llave_cs = sys.argv[1:8]
api = os.environ.get("SOLO_ARTE_DISCORD_API") or "https://discord.com/api/v10"
m = re.search(r"\(umask 077; echo '([A-Za-z0-9+/=]+)' \| base64 -d > \.env\)", open(inicio).read())
token = None
for linea in (base64.b64decode(m.group(1)).decode("utf-8", "replace").splitlines() if m else []):
    clave, _, valor = linea.partition("=")
    if clave.strip().lstrip("\ufeff") == "DISCORD_TOKEN":
        token = valor.split("#")[0].strip().strip("\"'")
if not token:
    sys.exit(print("sintoken"))
def pedir(metodo, ruta, cuerpo=None):
    r = urllib.request.Request(api + ruta, method=metodo, data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                               headers={"Authorization": "Bot " + token, "Content-Type": "application/json",
                                        "User-Agent": "DiscordBot (https://github.com/protorodrick/Pokemon, 1)"})
    with urllib.request.urlopen(r, timeout=30) as x:
        return json.loads(x.read() or b"{}")
datos = {"tenancy": tenancy, "user": user, "region": region, "subred": subred, "fingerprint": huella, "llave_cs": llave_cs}
try:
    app = pedir("GET", "/oauth2/applications/@me")
    dueno = (app.get("team") or {}).get("owner_user_id") or app["owner"]["id"]
    canal = pedir("POST", "/users/@me/channels", {"recipient_id": dueno})["id"]
    pedir("POST", f"/channels/{canal}/messages", {"content": "\U0001F527 Datos de tu cuenta de Oracle para tu laptop (no son secretos: "
          "tu laptop los lee y borra este mensaje sola).\n`SOLO-ARTE-ORACLE " + base64.b64encode(json.dumps(datos).encode()).decode() + "`"})
    print("ok")
except urllib.error.HTTPError as e:
    cuerpo = e.read().decode("utf-8", "replace")
    print("token" if e.code == 401 else "dm" if "50007" in cuerpo else f"error {e.code} {cuerpo[:200]}")
except Exception as e:
    print(f"error {e}")
PY
)
  case "$respuesta" in
    ok) ;;
    sintoken|token) fallar "El token del bot de tu .env no funciona. Abre iniciar.bat en tu laptop (te pide el token si hace
      falta), despues preparar_servidor.bat, y vuelve a pegar aqui." ;;
    dm) fallar "El bot no pudo mandarte un mensaje privado de Discord. En Discord: clic derecho en tu servidor -
      Ajustes de privacidad - activa \"Mensajes directos\". Despues vuelve a pegar el comando aqui (Ctrl+V y Enter)." ;;
    *) fallar "No pude avisarle a tu laptop por Discord ($respuesta). Mandame una captura de esta pantalla." ;;
  esac
}

# ¿Ya estaba creado?
ID=$(oci compute instance list -c "$C" --display-name "$NOMBRE" \
  --query "data[?\"lifecycle-state\"!='TERMINATED' && \"lifecycle-state\"!='TERMINATING'] | [0].id" --raw-output 2>/dev/null)
EXISTIA=no
vacio "$ID" || EXISTIA=si

if ! vacio "$API_B64"; then
  paso "Preparando la red del servidor..."
  preparar_red
  conectar_laptop
  if [ "$EXISTIA" = no ]; then
    echo
    echo "  =========================================================="
    echo "    LISTO: tu cuenta de Oracle quedo preparada."
    echo "    Ya puedes cerrar esta pagina."
    echo
    echo "    Ahora tu laptop intenta crear el servidor sola, cada pocos"
    echo "    minutos, hasta que Oracle tenga lugar (puede tardar horas o"
    echo "    dias). Te avisara por mensaje privado de Discord cuando el"
    echo "    bot ya funcione ahi. No tienes que hacer nada mas."
    echo "  =========================================================="
    echo
    exit 0
  fi
fi

if [ "$EXISTIA" = si ]; then
  paso "Ya tienes un servidor llamado $NOMBRE: lo reviso."
  oci compute instance action --instance-id "$ID" --action START --wait-for-state RUNNING >/dev/null 2>&1
else
  paso "Preparando la red..."
  preparar_red

  # 2) Ubuntu 24.04 para procesadores Ampere (ARM)
  IMAGEN=$(oci compute image list -c "$C" --operating-system "Canonical Ubuntu" --operating-system-version "24.04" \
    --shape "$FORMA" --sort-by TIMECREATED --sort-order DESC --query "data[?!contains(\"display-name\", 'Minimal')] | [0].id" \
    --raw-output 2>/dev/null)
  vacio "$IMAGEN" && fallar "No encontre Ubuntu 24.04 en tu region."

  # 3) El servidor (si Oracle no tiene servidores gratis libres en ese momento, se reintenta solo)
  ZONAS=$(oci iam availability-domain list -c "$C" --query "join(' ', data[].name)" --raw-output 2>"$ERR")
  vacio "$ZONAS" && fallar_oci "No pude ver las zonas de tu region."
  paso "Creando el servidor (Ampere, $OCPUS OCPU, $MEMORIA GB, Ubuntu 24.04)..."
  fin=$((SECONDS + MINUTOS_REINTENTO * 60)); intentos=0; espera=$ESPERA_REINTENTO
  while vacio "${ID:-}"; do
    frenar=no
    for ZONA in $ZONAS; do
      [ "$intentos" -gt 0 ] && sleep "$PAUSA_ZONAS"
      intentos=$((intentos + 1))
      salida=$(oci --no-retry compute instance launch -c "$C" --availability-domain "$ZONA" --display-name "$NOMBRE" \
        --shape "$FORMA" --shape-config "{\"ocpus\": $OCPUS, \"memoryInGBs\": $MEMORIA}" --image-id "$IMAGEN" \
        --subnet-id "$SUBRED" --assign-public-ip true --boot-volume-size-in-gbs 50 \
        --user-data-file "$TMP/inicio.sh" --ssh-authorized-keys-file "$TMP/llaves.pub" \
        --query 'data.id' --raw-output 2>"$ERR")
      case "$salida" in ocid1.instance*) ID="$salida"; break ;; esac
      case "$(cat "$ERR")" in
        *[Cc]apacity*) echo "   (zona ${ZONA##*:}: Oracle no tiene servidores gratis libres ahora)" ;;
        *TooManyRequests*|*'"status": 429'*) echo "   (Oracle pide ir mas despacio: espero un poco mas)"; frenar=si; break ;;
        *[Ll]imit*|*[Qq]uota*) fallar_oci "Oracle dice que tu cuenta no tiene cupo para este servidor. Si acabas de crear la cuenta,
      espera unos 30 minutos (Oracle termina de activarla) y vuelve a pegar el comando. Si no, mandame una captura." ;;
        *) fallar_oci "Oracle no acepto crear el servidor (mensaje de arriba). Mandame una captura." ;;
      esac
    done
    vacio "${ID:-}" || break
    [ "$SECONDS" -ge "$fin" ] && fallar "Ahora mismo Oracle no tiene servidores gratis libres (pasa seguido; no es un error tuyo).
      Mas tarde (mejor de noche o temprano en la manana) abre otra vez preparar_servidor.bat y pega
      de nuevo aqui: sigue desde donde quedo, sin repetir nada."
    if [ "$frenar" = si ]; then espera=$((espera * 2)); [ "$espera" -gt 600 ] && espera=600; else espera=$ESPERA_REINTENTO; fi
    echo "   Reintento en $espera segundos... (intento $intentos, llevo $((SECONDS / 60)) de $MINUTOS_REINTENTO minutos; deja esta pagina abierta)"
    sleep "$espera"
  done
  paso "Servidor creado. Esperando a que encienda..."
  oci compute instance get --instance-id "$ID" --wait-for-state RUNNING --max-wait-seconds 900 >/dev/null 2>&1
fi

IP=$(ip_de "$ID")
vacio "$IP" && fallar "El servidor no tiene IP publica. Avisame con una captura de esta pantalla."

# 4) Si el servidor ya existia: mandarle tu .env de ahora y reinstalar/reiniciar el bot
DESDE=1  # desde que linea de bot.log mirar (para no confundirse con mensajes viejos)
if [ "$EXISTIA" = si ]; then
  paso "Actualizando el bot del servidor con tus ajustes de ahora (.env)..."
  fin=$((SECONDS + 300))
  until $SSH "ubuntu@$IP" true 2>"$ERR"; do
    grep -q "Permission denied" "$ERR" && break
    [ "$SECONDS" -ge "$fin" ] && break
    sleep 10
  done
  N=$($SSH "ubuntu@$IP" 'cat /opt/solo-arte/bot.log 2>/dev/null | wc -l' 2>/dev/null)
  [[ "$N" =~ ^[0-9]+$ ]] && DESDE=$((N + 1))
  $SSH "ubuntu@$IP" 'sudo rm -f /var/log/solo-arte-instalacion.log; sudo bash -s' < "$TMP/inicio.sh" >/dev/null 2>&1
fi

# 5) Esperar a que el bot quede instalado y conectado
paso "Instalando el bot en el servidor (tarda unos 5 minutos)..."
fin=$((SECONDS + MINUTOS_INSTALACION * 60)); estado=""
while [ "$SECONDS" -lt "$fin" ]; do
  registro=$($SSH "ubuntu@$IP" "cat /var/log/solo-arte-instalacion.log 2>/dev/null; echo ===; tail -n +$DESDE /opt/solo-arte/bot.log 2>/dev/null | tail -n 40" 2>&1)
  if grep -q "Conectado como" <<<"$registro"; then estado=conectado; break; fi
  if grep -qE '^[0-9-]{10} [0-9:]{8}  ERROR' <<<"${registro%%===*}"; then estado=error; break; fi
  if grep -q '^\*\*\* ' <<<"${registro#*===}"; then estado=aviso; break; fi
  if grep -q "Permission denied" <<<"$registro"; then estado=sinacceso; break; fi
  sleep 20; printf "."
done
echo
case "$estado" in
  conectado)
    echo
    echo "  =========================================================="
    echo "    LISTO: el bot esta funcionando en tu servidor, 24/7."
    grep "Conectado como" <<<"$registro" | tail -1 | sed 's/^/    /'
    echo
    echo "    IP del servidor (para servidor.bat): $IP"
    echo "    Ya puedes cerrar esta pagina."
    echo "  =========================================================="
    echo ;;
  error) echo "${registro%%===*}" | grep -A3 '  ERROR' | head -8; fallar "La instalacion fallo (mensaje de arriba). Mandame una captura." ;;
  aviso) echo "${registro#*===}" | grep '^\*\*\*' | tail -8; fallar "El bot necesita algo (mensaje de arriba). Corrigelo en el .env de tu laptop,
      abre preparar_servidor.bat otra vez y vuelve a pegar aqui: el servidor se actualiza solo." ;;
  sinacceso) echo "  El servidor $NOMBRE esta creado (IP: $IP), pero no puedo revisarlo desde aqui."
     echo "  Mira si el bot aparece en linea en Discord." ;;
  *) echo "  El servidor esta creado (IP: $IP), pero el bot todavia no termina de conectarse."
     echo "  Espera unos minutos y mira si aparece en linea en Discord. Si no, vuelve a pegar el comando." ;;
esac
