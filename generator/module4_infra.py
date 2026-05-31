"""
Module 4 — Générateur d'infrastructure
Entrée  : manifest JSON
Sortie  : Dockerfile, docker-compose.yml, manifests Kubernetes
Méthode : templates Jinja2 (pas de LLM — format trop structuré)
"""

import os
from jinja2 import Template

# ------------------------------------------------------------------
# Templates Jinja2
# ------------------------------------------------------------------

DOCKERFILE_TEMPLATE = """\
FROM python:3.11-slim

WORKDIR /app

# Dépendances système
RUN apt-get update && apt-get install -y \\
    gcc libpq-dev && \\
    rm -rf /var/lib/apt/lists/*

# Dépendances Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Code source
COPY . .

# Exposition du port
EXPOSE {{ port }}

# Lancement
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "{{ port }}"]
"""

DOCKER_COMPOSE_TEMPLATE = """\
version: "3.9"

services:

  {{ service_name }}:
    build: .
    container_name: {{ service_name }}
    ports:
      - "{{ port }}:{{ port }}"
    environment:
      - DATABASE_URL=postgresql+asyncpg://{{ db_user }}:{{ db_password }}@db:5432/{{ db_name }}
      - SECRET_KEY={{ secret_key }}
      - DEBUG=false
    depends_on:
      db:
        condition: service_healthy
    restart: unless-stopped

  db:
    image: postgres:16-alpine
    container_name: {{ service_name }}_db
    environment:
      - POSTGRES_USER={{ db_user }}
      - POSTGRES_PASSWORD={{ db_password }}
      - POSTGRES_DB={{ db_name }}
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U {{ db_user }} -d {{ db_name }}"]
      interval: 10s
      timeout: 5s
      retries: 5
    restart: unless-stopped

volumes:
  postgres_data:
"""

K8S_DEPLOYMENT_TEMPLATE = """\
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ service_name }}
  labels:
    app: {{ service_name }}
spec:
  replicas: 2
  selector:
    matchLabels:
      app: {{ service_name }}
  template:
    metadata:
      labels:
        app: {{ service_name }}
    spec:
      containers:
        - name: {{ service_name }}
          image: {{ image_name }}:latest
          ports:
            - containerPort: {{ port }}
          env:
            - name: DATABASE_URL
              valueFrom:
                secretKeyRef:
                  name: {{ service_name }}-secrets
                  key: database-url
            - name: SECRET_KEY
              valueFrom:
                secretKeyRef:
                  name: {{ service_name }}-secrets
                  key: secret-key
          livenessProbe:
            httpGet:
              path: /health
              port: {{ port }}
            initialDelaySeconds: 30
            periodSeconds: 10
          readinessProbe:
            httpGet:
              path: /health
              port: {{ port }}
            initialDelaySeconds: 5
            periodSeconds: 5
          resources:
            requests:
              memory: "128Mi"
              cpu: "100m"
            limits:
              memory: "512Mi"
              cpu: "500m"
"""

K8S_SERVICE_TEMPLATE = """\
apiVersion: v1
kind: Service
metadata:
  name: {{ service_name }}-svc
spec:
  selector:
    app: {{ service_name }}
  ports:
    - protocol: TCP
      port: 80
      targetPort: {{ port }}
  type: ClusterIP
"""

K8S_SECRET_TEMPLATE = """\
apiVersion: v1
kind: Secret
metadata:
  name: {{ service_name }}-secrets
type: Opaque
stringData:
  database-url: "postgresql+asyncpg://user:password@postgres-svc:5432/{{ db_name }}"
  secret-key: "changeme-in-production-use-strong-key"
"""

ENV_TEMPLATE = """\
# Variables d'environnement — {{ service_name }}
# Copier ce fichier en .env et renseigner les valeurs

DATABASE_URL=postgresql+asyncpg://{{ db_user }}:{{ db_password }}@localhost:5432/{{ db_name }}
SECRET_KEY=changeme-use-a-strong-random-key-in-production
DEBUG=true
PORT={{ port }}
"""

GITIGNORE_TEMPLATE = """\
__pycache__/
*.py[cod]
.env
.venv/
venv/
*.egg-info/
dist/
build/
.pytest_cache/
.coverage
htmlcov/
"""


# ------------------------------------------------------------------
# Classe principale
# ------------------------------------------------------------------

class InfraGenerator:
    """Module 4 : Génère les fichiers d'infrastructure via Jinja2."""

    DEFAULT_PORT     = 8000
    DEFAULT_DB_USER  = "appuser"
    DEFAULT_DB_PASS  = "apppassword"

    def __init__(self):
        pass  # Pas de LLM nécessaire pour ce module

    def generate(self, manifest: dict) -> dict:
        """
        Génère tous les fichiers d'infrastructure.
        Retourne {filename: content}
        """
        service_name = manifest.get("service_name", "myservice")
        db_name      = service_name.replace("-", "_").lower()
        image_name   = service_name.replace("_", "-").lower()

        ctx = {
            "service_name": service_name,
            "db_name":      db_name,
            "db_user":      self.DEFAULT_DB_USER,
            "db_password":  self.DEFAULT_DB_PASS,
            "secret_key":   "changeme-in-production",
            "port":         self.DEFAULT_PORT,
            "image_name":   image_name,
        }

        files = {
            "Dockerfile":                self._render(DOCKERFILE_TEMPLATE, ctx),
            "docker-compose.yml":        self._render(DOCKER_COMPOSE_TEMPLATE, ctx),
            "k8s/deployment.yaml":       self._render(K8S_DEPLOYMENT_TEMPLATE, ctx),
            "k8s/service.yaml":          self._render(K8S_SERVICE_TEMPLATE, ctx),
            "k8s/secret.yaml":           self._render(K8S_SECRET_TEMPLATE, ctx),
            ".env.example":              self._render(ENV_TEMPLATE, ctx),
            ".gitignore":                GITIGNORE_TEMPLATE.strip(),
        }

        return files

    def _render(self, template_str: str, context: dict) -> str:
        """Rend un template Jinja2."""
        return Template(template_str).render(**context)

    def save(self, files: dict, output_dir: str):
        """Sauvegarde tous les fichiers d'infrastructure."""
        for filepath, content in files.items():
            if filepath.startswith("_"):
                continue
            full_path = os.path.join(output_dir, filepath)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
        print(f"[Module4] Infrastructure générée dans : {output_dir}")
