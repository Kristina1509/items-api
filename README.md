## Items: клієнт, API, база даних і Helm Chart

Застосунок складається з:
- **frontend** — односторінковий клієнт (HTML + JavaScript, nginx), працює з API за відносним шляхом `/api/items`;
- **api** — REST API на FastAPI з ORM SQLAlchemy (Code-First);
- **PostgreSQL** — база даних (StatefulSet із PersistentVolumeClaim);
- **migrator** — консольний застосунок на Alembic, який застосовує міграції (запускається як Kubernetes Job);
- **Helm Chart** у каталозі `k8s/` описує всі компоненти.

Образи: `kristinaks23/items-api`, `kristinaks23/items-frontend`, `kristinaks23/items-migrator`.

### Як упакувати Helm Chart

```bash
helm lint k8s
helm package k8s --destination dist
```
У CI архів `webapp-<версія>.tgz` зберігається в артефактах запуску GitHub Actions (`helm-chart`).
Версія чарту й застосунку задається у `k8s/Chart.yaml`.

### Як встановити

```bash
helm upgrade --install lab k8s -n webapp-lab --create-namespace --wait --timeout 5m
kubectl -n webapp-lab get pods,svc,pvc,ingress
```
Додайте у файл `hosts` рядок `127.0.0.1 webapp.lab.test` і відкрийте `http://webapp.lab.test`.
Параметри (образи, кількість реплік, пароль БД, хост Ingress) задаються у `k8s/values.yaml`.

### Як запустити тести

```bash
python -m pytest
```