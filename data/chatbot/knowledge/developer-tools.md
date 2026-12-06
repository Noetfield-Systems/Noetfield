# Developer tools - GEL and noetfield-gate

## Public developer entry points

- Developer orientation: https://www.noetfield.com/developers/
- GEL specialized lane: https://www.noetfield.com/gel/
- Public discovery and intake API documentation: https://www.noetfield.com/openapi.json
- Hosted GEL API base: https://api.noetfield.com
- Published developer sandbox: https://www.noetfield.com/start/

## noetfield-gate

The Python package is listed at https://pypi.org/project/noetfield-gate/.

```bash
pip install noetfield-gate
noetfield gate
noetfield decide --sample
```

The local gate command writes a local decision report. Hosted decisions require a provisioned API key. Consult the package documentation for current configuration and scope; never commit API keys or expose them in browser code.

## Environment

- NOETFIELD_API_URL: GEL API base URL; documented default https://api.noetfield.com.
- NOETFIELD_API_KEY: server-side hosted decision key.
- NOETFIELD_ROOT: optional full repository root override.

GEL is a specialized governance control layer, not a payment gateway, custody service, generic chatbot catalog, or exchange.
