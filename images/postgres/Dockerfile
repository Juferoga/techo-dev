FROM postgres:17.12-alpine
COPY --chmod=0755 initdb/10-techo.sh /docker-entrypoint-initdb.d/10-techo.sh
COPY --chmod=0755 database.sql schema.sql /opt/techo/
