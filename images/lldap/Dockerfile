FROM lldap/lldap:v0.6.3-alpine
COPY --chmod=0755 start.sh bootstrap.sh /opt/techo/
COPY --chmod=0644 directory.json /opt/techo/directory.json
ENTRYPOINT ["tini", "--", "/opt/techo/start.sh"]
CMD ["run", "--config-file", "/data/lldap_config.toml"]
