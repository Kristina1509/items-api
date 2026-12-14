# Демонстраційні значення: PostgreSQL із чарту ЛР №4 (release "lab", namespace webapp-lab)
kubectl -n demo create secret generic users-db-connection \
  --from-literal=PGHOST=lab-postgres.webapp-lab.svc.cluster.local \
  --from-literal=PGPORT=5432 \
  --from-literal=PGDATABASE=itemsdb \
  --from-literal=PGUSER=items \
  --from-literal=PGPASSWORD=items-pass