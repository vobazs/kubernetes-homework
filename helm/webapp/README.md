# Webapp Helm Chart

Deploys the two-tier web application (Nginx frontend, Python backend, HPA, and Python load generator).

## Usage

```bash
helm upgrade --install webapp ./helm/webapp --namespace bxtq84 --create-namespace
