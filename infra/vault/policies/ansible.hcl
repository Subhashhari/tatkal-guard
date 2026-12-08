# Ansible (AppRole "ansible"): read-only access to TatkalGuard secrets for K8s Secret rendering.
path "secret/data/tatkalguard/*" {
  capabilities = ["read"]
}
