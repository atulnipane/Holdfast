#!/bin/bash
set -e
cd "$(dirname "$0")"
STAMP=$(date +%Y-%m-%d_%H%M)
DEST="backups/$STAMP"
mkdir -p "$DEST"

echo "1/4 Exporting workflows and credentials..."
docker exec n8n1 sh -c 'rm -rf /tmp/n8n-backup && mkdir -p /tmp/n8n-backup/workflows /tmp/n8n-backup/credentials'
docker exec n8n1 n8n export:workflow --backup --output=/tmp/n8n-backup/workflows/
docker exec n8n1 n8n export:credentials --backup --output=/tmp/n8n-backup/credentials/
docker cp n8n1:/tmp/n8n-backup/workflows "$DEST/"
docker cp n8n1:/tmp/n8n-backup/credentials "$DEST/"
docker exec n8n1 rm -rf /tmp/n8n-backup
echo "1b/4 Backing up the risk engine (account data)..."
docker exec risk-engine python -m risk_engine --db /data/risk.db dbbackup /data/risk-backup.db
docker cp risk-engine:/data/risk-backup.db "$DEST/risk.db"
docker exec risk-engine rm -f /data/risk-backup.db

echo "2/4 Snapshotting the n8n data volume (n8n pauses for about a minute)..."
docker compose stop n8n
docker run --rm -v n8n_cont:/data -v "$PWD/$DEST":/backup alpine tar czf /backup/n8n_volume.tar.gz -C /data .
docker compose start n8n

echo "3/4 Copying config files..."
cp docker-compose.yml .env "$DEST/"

echo "4/4 Restricting access to the backup folder..."
chmod -R go-rwx "$DEST"
echo "Done: $DEST"
