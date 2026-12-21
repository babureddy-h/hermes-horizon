# Horizon Gateway (Localhost Stub)

1. Install deps: `.venv/bin/pip install -r gateway/requirements.txt`
2. Generate dev TLS cert: `bash scripts/gen-dev-cert.sh`
3. Run HTTPS server (`127.0.0.1:8643`): `PYTHONPATH=gateway .venv/bin/python -m horizon_gateway.main`
4. Verify healthz: `curl -sk https://127.0.0.1:8643/healthz`
