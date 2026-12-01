#!/bin/bash
set -euo pipefail

base_url="http://127.0.0.1:17170"
directory="/opt/techo/directory.json"
admin_password="${LLDAP_LDAP_USER_PASS:?}"
demo_password="${DEMO_USER_PASSWORD:?}"
token=""

login() {
  curl --silent --fail --max-time 5 --header 'Content-Type: application/json' \
    --data "$(jq --null-input --arg password "$admin_password" '{username: "admin", password: $password}')" \
    "$base_url/auth/simple/login" | jq --raw-output '.token'
}

graphql() {
  local query="$1" variables="$2" response
  response="$(jq --null-input --arg query "$query" --argjson variables "$variables" \
    '{query: $query, variables: $variables}' |
    curl --silent --fail --max-time 10 --header "Authorization: Bearer $token" \
      --header 'Content-Type: application/json' --data @- "$base_url/api/graphql")"
  if [[ "$(jq 'has("errors")' <<<"$response")" == "true" ]]; then
    jq --raw-output '.errors[].message' <<<"$response" >&2
    return 1
  fi
  printf '%s' "$response"
}

group_id() {
  graphql 'query { groups { id displayName } }' '{}' |
    jq --raw-output --arg name "$1" '.data.groups[] | select(.displayName == $name) | .id'
}

ensure_group() {
  if [[ -z "$(group_id "$1")" ]]; then
    graphql 'mutation($name: String!) { createGroup(name: $name) { id } }' \
      "$(jq --null-input --arg name "$1" '{name: $name}')" >/dev/null
    echo "grupo creado: $1"
  fi
}

user_exists() {
  graphql 'query { users { id } }' '{}' |
    jq --exit-status --arg id "$1" 'any(.data.users[]; .id == $id)' >/dev/null
}

user_groups() {
  graphql 'query($id: String!) { user(userId: $id) { groups { displayName } } }' \
    "$(jq --null-input --arg id "$1" '{id: $id}')" |
    jq --raw-output '.data.user.groups[].displayName'
}

ensure_user() {
  local entry="$1" id domain profile group
  id="$(jq --raw-output '.id' <<<"$entry")"
  domain="$(jq --raw-output '.emailDomain' "$directory")"
  profile="$(jq --arg domain "$domain" \
    '{id, firstName, lastName, displayName: (.firstName + " " + .lastName), email: (.id + "@" + $domain)}' <<<"$entry")"
  if user_exists "$id"; then
    graphql 'mutation($user: UpdateUserInput!) { updateUser(user: $user) { ok } }' \
      "$(jq --null-input --argjson user "$profile" '{user: $user}')" >/dev/null
  else
    graphql 'mutation($user: CreateUserInput!) { createUser(user: $user) { id } }' \
      "$(jq --null-input --argjson user "$profile" '{user: $user}')" >/dev/null
    echo "usuario creado: $id"
  fi
  LLDAP_USER_PASSWORD="$demo_password" /app/lldap_set_password \
    --base-url "$base_url" --token "$token" --username "$id" >/dev/null
  group="$(jq --raw-output '.group' <<<"$entry")"
  if ! user_groups "$id" | grep -qxF -- "$group"; then
    graphql 'mutation($user: String!, $group: Int!) { addUserToGroup(userId: $user, groupId: $group) { ok } }' \
      "$(jq --null-input --arg user "$id" --argjson group "$(group_id "$group")" '{user: $user, group: $group}')" >/dev/null
    echo "usuario agregado a grupo: $id en $group"
  fi
}

for attempt in $(seq 1 120); do
  if token="$(login)" && [[ -n "$token" ]]; then
    break
  fi
  if [[ "$attempt" == "120" ]]; then
    echo "lldap no respondio a tiempo" >&2
    exit 1
  fi
  sleep 1
done

while read -r name; do
  ensure_group "$name"
done < <(jq --raw-output '.groups[]' "$directory")

while read -r entry; do
  ensure_user "$entry"
done < <(jq --compact-output '.users[]' "$directory")

echo "directorio de juguete listo"
