"""
Module 3 — Générateur de code serveur FastAPI
Entrée  : openapi.yaml (string) + manifest
Sortie  : dict {filename: content} — projet FastAPI complet
"""

import json
import re
from .llm_client import LLMClient

# ------------------------------------------------------------------
# Prompts
# ------------------------------------------------------------------

SYSTEM_PROMPT = """Tu es un développeur Python senior spécialisé en FastAPI.
Tu génères du code Python propre, complet et fonctionnel.
Chaque fichier que tu produis doit être directement exécutable sans
modification manuelle. Tu utilises SQLAlchemy pour l'ORM, Pydantic v2
pour la validation, PostgreSQL comme base de données."""

# Prompt pour générer l'application complète en une passe
CODE_PROMPT = """Génère une application FastAPI complète correspondant
à cette spécification OpenAPI :

{openapi_yaml}

Manifest des entités :
{manifest_json}

GÉNÈRE les fichiers suivants, en respectant EXACTEMENT ce format :

=== FILE: main.py ===
[contenu du fichier]

=== FILE: database.py ===
[contenu du fichier]

=== FILE: models.py ===
[contenu du fichier]

=== FILE: schemas.py ===
[contenu du fichier]

=== FILE: routers/{entity_lower}.py ===
[un fichier par entité]

=== FILE: requirements.txt ===
[dépendances]

=== FILE: tests/test_{entity_lower}.py ===
[tests pytest pour chaque entité]

Contraintes :
- FastAPI + SQLAlchemy (async avec asyncpg) + Pydantic v2
- PostgreSQL via DATABASE_URL depuis les variables d'environnement
- Authentification JWT avec python-jose (Bearer token)
- Gestion des erreurs HTTP (400, 404, 422, 500)
- Tests avec pytest + httpx (TestClient)
- Code PEP8 compatible pylint
- Commentaires en français

Commence directement par "=== FILE: main.py ===" sans texte introductif.
"""

FIX_PROMPT = """Le code Python suivant a produit ces erreurs lors des tests :

ERREURS :
{errors}

FICHIERS ACTUELS :
{files_summary}

Corrige les erreurs. Retourne UNIQUEMENT les fichiers modifiés,
en utilisant le même format :

=== FILE: nom_du_fichier.py ===
[contenu corrigé]

Ne retourne QUE les fichiers qui ont changé.
"""


# ------------------------------------------------------------------
# Classe principale
# ------------------------------------------------------------------

class CodeGenerator:
    """Module 3 : Génère un projet FastAPI complet depuis openapi.yaml."""

    def __init__(self, llm_client: LLMClient):
        self.llm = llm_client

    def generate(self, openapi_yaml: str, manifest: dict) -> dict:
        """
        Génère tous les fichiers du projet FastAPI.
        Retourne {filename: content, "_meta": {...}}
        """
        # Noms des entités pour le prompt
        entities = manifest.get("entities", [])
        entity_names = [e["name"].lower() for e in entities]

        # Construction du prompt
        clean_manifest = {k: v for k, v in manifest.items()
                          if not k.startswith("_")}
        prompt = CODE_PROMPT.format(
            openapi_yaml=openapi_yaml[:6000],  # Limite contexte
            manifest_json=json.dumps(clean_manifest, indent=2,
                                     ensure_ascii=False),
            entity_lower=entity_names[0] if entity_names else "resource"
        )

        response = self.llm.complete(prompt, system=SYSTEM_PROMPT)
        files = self._parse_files(response.content)

        # Assure que les fichiers de base sont présents
        files = self._ensure_base_files(files, manifest)

        files["_meta"] = {
            "input_tokens":  response.input_tokens,
            "output_tokens": response.output_tokens,
            "latency_s":     response.latency_s,
            "model":         response.model,
        }
        return files

    def fix(self, files: dict, errors: str) -> dict:
        """
        Demande au LLM de corriger les fichiers en fonction des erreurs.
        Retourne les fichiers mis à jour.
        """
        # Résumé des fichiers pour le contexte (limité à 4000 chars)
        files_summary = self._files_summary(files, max_chars=4000)

        prompt = FIX_PROMPT.format(
            errors=errors[:2000],
            files_summary=files_summary
        )

        response = self.llm.complete(prompt, system=SYSTEM_PROMPT)
        fixed_files = self._parse_files(response.content)

        # Fusion : on remplace uniquement les fichiers modifiés
        for fname, content in fixed_files.items():
            if fname != "_meta":
                files[fname] = content

        files["_meta_fix"] = {
            "input_tokens":  response.input_tokens,
            "output_tokens": response.output_tokens,
            "latency_s":     response.latency_s,
        }
        return files

    # ------------------------------------------------------------------
    # Parsing de la réponse LLM
    # ------------------------------------------------------------------

    def _parse_files(self, content: str) -> dict:
        """
        Parse la réponse LLM pour extraire les fichiers.
        Format attendu :
          === FILE: nom_fichier.py ===
          [contenu]
        """
        files = {}
        pattern = re.compile(
            r"=== FILE: (.+?) ===\n(.*?)(?==== FILE:|\Z)",
            re.DOTALL
        )
        matches = pattern.findall(content)

        if not matches:
            # Fallback : essai avec des blocs ```python
            code_blocks = re.findall(
                r"```(?:python)?\n(.*?)```", content, re.DOTALL
            )
            if code_blocks:
                files["main.py"] = code_blocks[0]
            return files

        for filename, file_content in matches:
            filename = filename.strip()
            file_content = file_content.strip()
            if filename and file_content:
                files[filename] = file_content

        return files

    def _ensure_base_files(self, files: dict, manifest: dict) -> dict:
        """Ajoute les fichiers manquants avec un contenu minimal."""
        service_name = manifest.get("service_name", "app")

        if "main.py" not in files:
            files["main.py"] = self._default_main(service_name)

        if "database.py" not in files:
            files["database.py"] = self._default_database()

        if "requirements.txt" not in files:
            files["requirements.txt"] = self._default_requirements()

        return files

    def _files_summary(self, files: dict, max_chars: int = 4000) -> str:
        """Crée un résumé textuel des fichiers pour le prompt de correction."""
        parts = []
        total = 0
        for fname, content in files.items():
            if fname.startswith("_"):
                continue
            snippet = content[:500] + ("…" if len(content) > 500 else "")
            block = f"=== {fname} ===\n{snippet}\n"
            if total + len(block) > max_chars:
                break
            parts.append(block)
            total += len(block)
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # Fichiers par défaut (fallback si le LLM ne les génère pas)
    # ------------------------------------------------------------------

    def _default_main(self, service_name: str) -> str:
        return f'''"""Point d\'entrée principal — {service_name}"""
from fastapi import FastAPI
from database import engine, Base

app = FastAPI(
    title="{service_name}",
    description="Microservice généré automatiquement",
    version="1.0.0"
)

@app.on_event("startup")
async def startup():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

@app.get("/health")
async def health():
    return {{"status": "ok", "service": "{service_name}"}}
'''

    def _default_database(self) -> str:
        return '''"""Configuration de la base de données PostgreSQL."""
import os
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://user:password@localhost:5432/appdb"
)

engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = sessionmaker(
    engine, class_=AsyncSession, expire_on_commit=False
)
Base = declarative_base()

async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
'''

    def _default_requirements(self) -> str:
        return """fastapi>=0.111.0
uvicorn[standard]>=0.29.0
sqlalchemy[asyncio]>=2.0.0
asyncpg>=0.29.0
pydantic>=2.7.0
python-jose[cryptography]>=3.3.0
passlib[bcrypt]>=1.7.4
python-dotenv>=1.0.1
httpx>=0.27.0
pytest>=8.0.0
pytest-asyncio>=0.23.0
"""
