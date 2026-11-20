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
echo "1b/4 Backing up the risk engine (account data, journal, reports, failed writes)..."
docker exec risk-engine python -m risk_engine --db /data/risk.db dbbackup /data/risk-backup.db
docker cp risk-engine:/data/risk-backup.db "$DEST/risk.db"
docker exec risk-engine rm -f /data/risk-backup.db
JOURNAL_OK=""
for ATTEMPT in 1 2 3 4; do
  if docker exec risk-engine python -m risk_engine --db /data/risk.db journal-backup /data/journal-backup.db 2> "$DEST/journal-backup-error.txt"; then
    JOURNAL_OK=yes
    break
  fi
  echo "   journal backup attempt $ATTEMPT of 4 failed"
  if [ "$ATTEMPT" -lt 4 ]; then sleep 10; fi
done
if [ -n "$JOURNAL_OK" ]; then
  docker cp risk-engine:/data/journal-backup.db "$DEST/journal.db"
  rm -f "$DEST/journal-backup-error.txt"
else
  echo "   WARNING: journal backup failed 4 times. The exact error is in $DEST/journal-backup-error.txt"
  echo "   To retry later: docker exec risk-engine python -m risk_engine --db /data/risk.db journal-backup /data/journal-backup.db"
fi
docker exec risk-engine rm -f /data/journal-backup.db
if docker exec risk-engine test -d /data/reports; then docker cp risk-engine:/data/reports "$DEST/reports"; fi
if docker exec risk-engine test -d /data/failed; then docker cp risk-engine:/data/failed "$DEST/failed"; fi

echo "2/4 Snapshotting the n8n data volume (n8n pauses for about a minute)..."
docker compose stop n8n
docker run --rm -v n8n_cont:/data -v "$PWD/$DEST":/backup alpine tar czf /backup/n8n_volume.tar.gz -C /data .
docker compose start n8n

echo "3/4 Copying config files..."
cp docker-compose.yml .env "$DEST/"

echo "4/4 Restricting access to the backup folder..."
chmod -R go-rwx "$DEST"
echo "Done: $DEST"
