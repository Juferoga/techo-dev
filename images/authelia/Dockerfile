FROM authelia/authelia:4.39.28
COPY --chmod=0755 configuration.yml /etc/authelia/configuration.yml
ENV X_AUTHELIA_CONFIG=/etc/authelia/configuration.yml \
    X_AUTHELIA_CONFIG_FILTERS=template
