#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077
# Definisce i parametri necessari per la preparazione
# dell'ambiente OpenStack e i percorsi delle chiavi SSH.
BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

IMAGE="${VMQ_IMAGE_NAME:-debian-13-cloud}"
FLAVOR="${VMQ_FLAVOR:-ds512M}"
VM="${VMQ_VM_NAME:-vm-security-compliance}"
NETWORK="${VMQ_NETWORK:-private}"
GROUP="${VMQ_QUARANTINE_GROUP:-quarantine-sg}"

ADMIN_KEY="$HOME/.ssh/vm-quarantine-key.pub"
MONITOR_KEY="$HOME/.ssh/vm-quarantine-monitor-key.pub"
# Crea una directory temporanea per i file di configurazione,
# che verra' eliminata alla terminazione dello script.
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT
# Verifica la disponibilita' delle chiavi SSH,
# l'autenticazione a OpenStack, l'immagine e il flavor.
[[ -f "$ADMIN_KEY" && -f "$MONITOR_KEY" ]]

openstack token issue -c expires -f value >/dev/null

openstack image show "$IMAGE" -c id -f value
openstack flavor show "$FLAVOR" -c id -f value
# Verifica che la VM e il Security Group di quarantena
# non siano gia' presenti, evitando la creazione di duplicati.
if openstack server show "$VM" >/dev/null 2>&1; then
    echo "VM gia presente: $VM" >&2
    exit 1
fi

if openstack security group show "$GROUP" >/dev/null 2>&1; then
    echo "Security Group gia presente: $GROUP" >&2
    exit 1
fi
# Crea il Security Group di quarantena eliminando
# tutte le regole predefinite e crea il Security Group
# utilizzato per il normale accesso alla VM.
echo "=== CREAZIONE SECURITY GROUP ==="

QSG="$(openstack security group create "$GROUP" \
    -f value -c id)"

RULES="$(openstack security group rule list "$QSG" \
    -f value -c ID)"

while IFS= read -r rule; do
    [[ -z "$rule" ]] ||
        openstack security group rule delete "$rule"
done <<< "$RULES"

NORMAL_SG="$(openstack security group create \
    vmq-demo-access -f value -c id)"
# Genera la configurazione Cloud-init necessaria
# per la configurazione iniziale della VM Debian.
echo "=== GENERAZIONE CLOUD-INIT ==="

python3 "$BASE_DIR/deployment/guest/generate_cloud_init.py" \
    --admin-key "$ADMIN_KEY" \
    --monitor-key "$MONITOR_KEY" \
    > "$TEMP_DIR/cloud-init.yaml"

# Crea la macchina virtuale Debian associandole
# la rete, il Security Group di accesso normale
# e la configurazione Cloud-init.
echo "=== CREAZIONE VM ==="

VM_ID="$(openstack server create \
    --image "$IMAGE" \
    --flavor "$FLAVOR" \
    --network "$NETWORK" \
    --security-group "$NORMAL_SG" \
    --user-data "$TEMP_DIR/cloud-init.yaml" \
    --wait -f value -c id "$VM")"

echo "VM creata: $VM_ID"
# Richiama generate_target.py per recuperare
# le informazioni identificative e di rete della VM.
"$BASE_DIR/.venv/bin/python" \
    "$BASE_DIR/deployment/host/generate_target.py" \
    --vm "$VM_ID" \
    --runtime-user "$(id -un)" \
    --group "$GROUP" \
    > "$TEMP_DIR/target.json"
# Recupera l'indirizzo IP della VM, il namespace di rete
# e l'indirizzo IP sorgente utilizzato per raggiungerla.
VM_IP="$(python3 -c \
    'import json,sys; print(json.load(open(sys.argv[1]))["vm_ip"])' \
    "$TEMP_DIR/target.json")"

NAMESPACE="$(python3 -c \
    'import json,sys; print(json.load(open(sys.argv[1]))["network_namespace"])' \
    "$TEMP_DIR/target.json")"

SOURCE_IP="$(sudo ip netns exec "$NAMESPACE" \
    ip -j -4 route get "$VM_IP" |
    python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["prefsrc"])')"
# Configura le regole di accesso SSH e ICMP
# nel Security Group normale, limitandole
# all'indirizzo IP sorgente autorizzato.
openstack security group rule create \
    --ingress --protocol tcp --dst-port 22 \
    --remote-ip "$SOURCE_IP/32" "$NORMAL_SG"

openstack security group rule create \
    --ingress --protocol icmp \
    --remote-ip "$SOURCE_IP/32" "$NORMAL_SG"
# Mostra le informazioni della VM appena creata
# e richiede di verificare il completamento
# della configurazione iniziale.
echo "=== VM DIMOSTRATIVA CREATA ==="
echo "VM: $VM"
echo "IP: $VM_IP"

echo "Verificare VMQ_GUEST_READY nella console"
echo "prima di configurare e avviare il monitor."
