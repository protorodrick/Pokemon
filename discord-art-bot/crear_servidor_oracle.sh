#!/bin/bash
# Crea en tu cuenta gratis de Oracle Cloud el servidor del bot "Solo Arte" y lo deja funcionando.
# Se ejecuta en Cloud Shell (la terminal de la página de Oracle) pegando el comando que copia
# preparar_servidor.bat. Solo crea cosas "Always Free" (gratis para siempre): una red, y un servidor
# Ampere de 1 OCPU y 1 GB (con 1 GB el bot usa más del 20 % de la memoria, así Oracle nunca lo
# considera "sin usar" y no lo apaga). Si algo ya existe, lo reutiliza: se puede volver a pegar el
# mismo comando sin problema: si el servidor ya existe, le manda tu .env nuevo y reinicia el bot.
set -u
INICIO_B64="${1:-}"  # el script que instala el bot en el servidor (lleva tu .env), en base64
LLAVE_B64="${2:-}"   # la llave pública SSH de tu laptop (para servidor.bat), en base64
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

# ¿Ya estaba creado?
ID=$(oci compute instance list -c "$C" --display-name "$NOMBRE" \
  --query "data[?\"lifecycle-state\"!='TERMINATED' && \"lifecycle-state\"!='TERMINATING'] | [0].id" --raw-output 2>/dev/null)
EXISTIA=no
if ! vacio "$ID"; then
  EXISTIA=si
  paso "Ya tienes un servidor llamado $NOMBRE: lo reviso."
  oci compute instance action --instance-id "$ID" --action START --wait-for-state RUNNING >/dev/null 2>&1
else
  # 1) Red con salida a internet
  paso "Preparando la red..."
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

  # 2) Ubuntu 24.04 para procesadores Ampere (ARM)
  IMAGEN=$(oci compute image list -c "$C" --operating-system "Canonical Ubuntu" --operating-system-version "24.04" \
    --shape "$FORMA" --sort-by TIMECREATED --sort-order DESC --query 'data[0].id' --raw-output 2>/dev/null)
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
