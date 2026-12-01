#!/usr/bin/env bash
set +x
set -euo pipefail
umask 077

BASE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

IMAGE="${VMQ_IMAGE_NAME:-debian-13-cloud}"
FLAVOR="${VMQ_FLAVOR:-ds512M}"
VM="${VMQ_VM_NAME:-vm-security-compliance}"
NETWORK="${VMQ_NETWORK:-private}"
GROUP="${VMQ_QUARANTINE_GROUP:-quarantine-sg}"

ADMIN_KEY="$HOME/.ssh/vm-quarantine-key.pub"
MONITOR_KEY="$HOME/.ssh/vm-quarantine-monitor-key.pub"

TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT

[[ -f "$ADMIN_KEY" && -f "$MONITOR_KEY" ]]

openstack token issue -c expires -f value >/dev/null

openstack image show "$IMAGE" -c id -f value
openstack flavor show "$FLAVOR" -c id -f value

if openstack server show "$VM" >/dev/null 2>&1; then
    echo "VM gia presente: $VM" >&2
    exit 1
fi

if openstack security group show "$GROUP" >/dev/null 2>&1; then
    echo "Security Group gia presente: $GROUP" >&2
    exit 1
fi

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

echo "=== GENERAZIONE CLOUD-INIT ==="

python3 "$BASE_DIR/deployment/guest/generate_cloud_init.py" \
    --admin-key "$ADMIN_KEY" \
    --monitor-key "$MONITOR_KEY" \
    > "$TEMP_DIR/cloud-init.yaml"

echo "=== CREAZIONE VM ==="

VM_ID="$(openstack server create \
    --image "$IMAGE" \
    --flavor "$FLAVOR" \
    --network "$NETWORK" \
    --security-group "$NORMAL_SG" \
    --user-data "$TEMP_DIR/cloud-init.yaml" \
    --wait -f value -c id "$VM")"

echo "VM creata: $VM_ID"

"$BASE_DIR/.venv/bin/python" \
    "$BASE_DIR/deployment/host/generate_target.py" \
    --vm "$VM_ID" \
    --runtime-user "$(id -un)" \
    --group "$GROUP" \
    > "$TEMP_DIR/target.json"

VM_IP="$(python3 -c \
    'import json,sys; print(json.load(open(sys.argv[1]))["vm_ip"])' \
    "$TEMP_DIR/target.json")"

NAMESPACE="$(python3 -c \
    'import json,sys; print(json.load(open(sys.argv[1]))["network_namespace"])' \
    "$TEMP_DIR/target.json")"

SOURCE_IP="$(sudo ip netns exec "$NAMESPACE" \
    ip -j -4 route get "$VM_IP" |
    python3 -c 'import json,sys; print(json.load(sys.stdin)[0]["prefsrc"])')"

openstack security group rule create \
    --ingress --protocol tcp --dst-port 22 \
    --remote-ip "$SOURCE_IP/32" "$NORMAL_SG"

openstack security group rule create \
    --ingress --protocol icmp \
    --remote-ip "$SOURCE_IP/32" "$NORMAL_SG"

echo "=== VM DIMOSTRATIVA CREATA ==="
echo "VM: $VM"
echo "IP: $VM_IP"

echo "Verificare VMQ_GUEST_READY nella console"
echo "prima di configurare e avviare il monitor."
