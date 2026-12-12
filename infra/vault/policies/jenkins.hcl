# Jenkins (AppRole "jenkins"): read-only access to TatkalGuard secrets.
path "secret/data/tatkalguard/*" {
  capabilities = ["read"]
}
path "secret/metadata/tatkalguard/*" {
  capabilities = ["list", "read"]
}
