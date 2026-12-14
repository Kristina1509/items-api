import logging
import os
import queue
import threading
import time

from kubernetes import client, config, watch
from kubernetes.client.rest import ApiException

GROUP = "backup.example.com"
VERSION = "v1alpha1"
PLURAL = "databasebackups"
KIND = "DatabaseBackup"
NAMESPACE = os.getenv("WATCH_NAMESPACE", "demo")
BACKUP_IMAGE = os.getenv("BACKUP_IMAGE", "postgres:16-alpine")
RESYNC_SECONDS = int(os.getenv("RESYNC_SECONDS", "60"))
LABELS = {"app.kubernetes.io/managed-by": "databasebackup-controller"}
LABEL_SELECTOR = "app.kubernetes.io/managed-by=databasebackup-controller"

SCRIPT = r"""
set -eu
TS=$(date -u +%Y%m%dT%H%M%SZ)
TMP="/backups/.${PGDATABASE}-${TS}.tmp"
FINAL="/backups/${PGDATABASE}-${TS}.dump"
if pg_dump -Fc -f "$TMP"; then
  mv "$TMP" "$FINAL"
  echo "Backup completed: $FINAL"
else
  rm -f "$TMP"
  echo "pg_dump failed" >&2
  exit 1
fi
"""

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("controller")

config.load_incluster_config()
custom = client.CustomObjectsApi()
batch = client.BatchV1Api()


class WorkQueue:
    """Черга з дедуплікацією: однакові ключі не створюють дублікатів."""

    def __init__(self):
        self._q = queue.Queue()
        self._pending = set()
        self._lock = threading.Lock()

    def add(self, key):
        with self._lock:
            if key in self._pending:
                return
            self._pending.add(key)
        self._q.put(key)

    def get(self):
        key = self._q.get()
        with self._lock:
            self._pending.discard(key)
        return key


def key_of(item):
    meta = item["metadata"]
    return f"{meta['namespace']}/{meta['name']}"


def build_cronjob(backup):
    meta = backup["metadata"]
    spec = backup["spec"]
    name = meta["name"]
    return {
        "apiVersion": "batch/v1",
        "kind": "CronJob",
        "metadata": {
            "name": name,
            "namespace": meta["namespace"],
            "labels": LABELS,
            "ownerReferences": [{
                "apiVersion": f"{GROUP}/{VERSION}",
                "kind": KIND,
                "name": name,
                "uid": meta["uid"],
                "controller": True,
            }],
        },
        "spec": {
            "schedule": spec["schedule"],
            "timeZone": spec.get("timeZone", "Etc/UTC"),
            "concurrencyPolicy": "Forbid",
            "successfulJobsHistoryLimit": 3,
            "failedJobsHistoryLimit": 3,
            "jobTemplate": {"spec": {
                "backoffLimit": 0,
                "template": {"spec": {
                    "restartPolicy": "Never",
                    "containers": [{
                        "name": "pg-dump",
                        "image": BACKUP_IMAGE,
                        "command": ["sh", "-c", SCRIPT],
                        "envFrom": [{"secretRef": {"name": spec["connectionSecretName"]}}],
                        "volumeMounts": [{"name": "backups", "mountPath": "/backups"}],
                    }],
                    "volumes": [{
                        "name": "backups",
                        "persistentVolumeClaim": {"claimName": spec["backupPVCName"]},
                    }],
                }},
            }},
        },
    }


def needs_update(existing, desired):
    try:
        pod = existing.spec.job_template.spec.template.spec
        c = pod.containers[0]
        d_spec = desired["spec"]
        d_pod = d_spec["jobTemplate"]["spec"]["template"]["spec"]
        d_c = d_pod["containers"][0]
        return (
            existing.spec.schedule != d_spec["schedule"]
            or existing.spec.time_zone != d_spec["timeZone"]
            or existing.spec.concurrency_policy != d_spec["concurrencyPolicy"]
            or c.image != d_c["image"]
            or c.command != d_c["command"]
            or c.env_from[0].secret_ref.name != d_c["envFrom"][0]["secretRef"]["name"]
            or pod.volumes[0].persistent_volume_claim.claim_name
            != d_pod["volumes"][0]["persistentVolumeClaim"]["claimName"]
        )
    except (AttributeError, TypeError, IndexError):
        return True


def reconcile(key):
    ns, name = key.split("/", 1)
    try:
        backup = custom.get_namespaced_custom_object(GROUP, VERSION, ns, PLURAL, name)
    except ApiException as e:
        if e.status == 404:
            log.info("DatabaseBackup %s видалено, CronJob прибере garbage collector", key)
            return
        raise

    desired = build_cronjob(backup)
    try:
        existing = batch.read_namespaced_cron_job(name, ns)
    except ApiException as e:
        if e.status == 404:
            batch.create_namespaced_cron_job(ns, desired)
            log.info("CronJob %s створено", key)
            return
        raise

    uid = backup["metadata"]["uid"]
    if not any(o.uid == uid for o in (existing.metadata.owner_references or [])):
        log.error("Конфлікт: CronJob %s вже існує і не належить DatabaseBackup", key)
        return

    if needs_update(existing, desired):
        batch.patch_namespaced_cron_job(name, ns, desired)
        log.info("CronJob %s оновлено", key)
    else:
        log.info("CronJob %s відповідає бажаному стану", key)


def watch_backups(wq):
    while True:
        try:
            snapshot = custom.list_namespaced_custom_object(
                group=GROUP, version=VERSION, namespace=NAMESPACE, plural=PLURAL)
            for item in snapshot["items"]:
                wq.add(key_of(item))
            rv = snapshot["metadata"]["resourceVersion"]
            w = watch.Watch()
            try:
                for event in w.stream(
                        custom.list_namespaced_custom_object,
                        group=GROUP, version=VERSION, namespace=NAMESPACE,
                        plural=PLURAL, resource_version=rv, timeout_seconds=30):
                    if event["type"] == "ERROR":
                        log.warning("watch повернув ERROR, виконую новий list")
                        break
                    if event["type"] in {"ADDED", "MODIFIED", "DELETED"}:
                        wq.add(key_of(event["object"]))
            finally:
                w.stop()
        except ApiException as e:
            if e.status == 410:
                log.warning("410 Gone: повторюю list і watch")
                continue
            log.error("Помилка API: %s", e)
            time.sleep(5)
        except Exception:
            log.exception("Помилка спостереження за DatabaseBackup")
            time.sleep(5)


def watch_cronjobs(wq):
    """Відстежує керовані CronJob, щоб відновити видалений."""
    while True:
        try:
            snapshot = batch.list_namespaced_cron_job(NAMESPACE, label_selector=LABEL_SELECTOR)
            rv = snapshot.metadata.resource_version
            w = watch.Watch()
            try:
                for event in w.stream(
                        batch.list_namespaced_cron_job,
                        namespace=NAMESPACE, label_selector=LABEL_SELECTOR,
                        resource_version=rv, timeout_seconds=30):
                    if event["type"] == "ERROR":
                        break
                    wq.add(f"{NAMESPACE}/{event['object'].metadata.name}")
            finally:
                w.stop()
        except ApiException as e:
            if e.status != 410:
                log.error("Помилка API: %s", e)
                time.sleep(5)
        except Exception:
            log.exception("Помилка спостереження за CronJob")
            time.sleep(5)


def resync(wq):
    """Періодична повна звірка."""
    while True:
        time.sleep(RESYNC_SECONDS)
        try:
            snapshot = custom.list_namespaced_custom_object(
                group=GROUP, version=VERSION, namespace=NAMESPACE, plural=PLURAL)
            for item in snapshot["items"]:
                wq.add(key_of(item))
        except Exception:
            log.exception("Помилка періодичної звірки")


def main():
    wq = WorkQueue()
    for target in (watch_backups, watch_cronjobs, resync):
        threading.Thread(target=target, args=(wq,), daemon=True).start()
    log.info("Контролер запущено, namespace=%s", NAMESPACE)
    while True:
        key = wq.get()
        try:
            reconcile(key)
        except Exception:
            log.exception("Помилка звірки %s", key)


if __name__ == "__main__":
    main()